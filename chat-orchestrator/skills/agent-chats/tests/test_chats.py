"""python3 -m unittest discover -s chat-orchestrator/skills/agent-chats/tests   (a fake cmux, invented people and projects)"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "chats.py"
TAB1, TAB2, TAB3 = (f"BBBBBBBB-0000-4000-8000-{n:012d}" for n in (1, 2, 3))
WS1, WS2 = (f"AAAAAAAA-0000-4000-8000-{n:012d}" for n in (1, 2))
S1, S2 = (f"01234567-0000-4000-8000-{n:012d}" for n in (1, 2))
IDLE_CODEX = "• done\n\n› Ask Codex to do anything\n\n  gpt low\n"
PID = os.getpid()


class Clock:
    """time, with sleeps that take no time. `then` runs at the n-th sleep, so a test can let the other chat move on."""

    def __init__(self):
        self.shift, self.sleeps, self.then = 0, 0, {}

    def time(self):
        return time.time() + self.shift

    def monotonic(self):
        return self.time()

    def sleep(self, n):
        self.shift += n
        self.sleeps += 1
        self.then.get(self.sleeps, lambda: None)()


def ps_row(pid, comm, stat="S+", start="Tue Jun  2 09:00:00 2026"):
    return f"{pid} {stat} {start} {comm}"


class Fake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        (self.home / "bin").mkdir()
        for name in ("cmux", "ps"):
            p = self.home / "bin" / name
            p.write_text(f"#!{sys.executable}\n" + (HERE / "fake_cmux.py").read_text())
            p.chmod(0o755)
        for name in ("claude", "codex", "agy", "grok"):
            self.program(name)
        for d in (".claude/sessions", ".claude/projects", "acme-site", "other"):
            (self.home / d).mkdir(parents=True)
        env = {"HOME": str(self.home), "FAKE": str(self.home), "PATH": f"{self.home}/bin:/usr/bin:/bin", "CMUX_SURFACE_ID": TAB1, "CMUX_WORKSPACE_ID": WS1, "CLAUDE_CODE_SESSION_ID": S1}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        spec = importlib.util.spec_from_file_location("chats", SCRIPT)
        self.chats = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.chats)
        self.clock = self.chats.time = Clock()
        self.world = {"tabs": [self.tab(1, WS1, "acme-site")], "sessions": [], "screens": {}, "box": {}, "ps": {}}
        self.put()
        self.live(S1, "Lead")

    # ---- the invented Mac

    def program(self, name):
        p = self.home / "bin" / name
        p.write_text("#!/bin/sh\n")
        p.chmod(0o755)

    def tab(self, n, ws, cwd, **more):
        return {"id": f"BBBBBBBB-0000-4000-8000-{n:012d}", "ref": f"surface:{n}", "title": f"tab {n}", "ws": ws, "tty": f"ttys{n:03d}", "cwd": str(self.home / cwd), **more}

    def put(self, **more):
        self.world.update(more)
        (self.home / "world.json").write_text(json.dumps(self.world))

    def read(self):
        self.world = json.loads((self.home / "world.json").read_text())
        return self.world

    def calls(self, *first):
        p = self.home / "calls.jsonl"
        return [c for c in map(json.loads, p.read_text().splitlines() if p.exists() else []) if c[0] in first or " ".join(c[:2]) in first]

    def live(self, session, name="", status="idle", home=".claude", **more):
        d = self.home / home / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{session}.json").write_text(json.dumps({"pid": PID, "sessionId": session, "name": name, "status": status, "entrypoint": "cli", **more}))

    def at(self, ago=0):
        return datetime.fromtimestamp(self.clock.time() - ago, timezone.utc).isoformat().replace("+00:00", "Z")

    def row(self, kind, text, ago=0, origin="human", **more):
        content = [{"type": "text", "text": text}]
        return {"type": kind, "timestamp": self.at(ago), "message": {"role": kind, "content": content}, **({"origin": {"kind": origin}} if kind == "user" and origin else {}), **more}

    def claude(self, session, *rows, folder="acme-site", home=".claude"):
        d = self.home / home / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.home / folder))
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"{session}.jsonl", "a") as f:
            f.write("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))

    def codex(self, *rows, session=S2):
        d = self.home / ".codex/sessions/2026/06/02"
        d.mkdir(parents=True, exist_ok=True)
        old = d / f"rollout-2020-01-01T09-00-00-{S1}.jsonl"  # an older session with the same first message
        old.write_text(json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": self.sent}]}}) + "\n")
        with open(next(d.glob(f"*{session}.jsonl"), d / f"rollout-{datetime.fromtimestamp(self.clock.time()):%Y-%m-%dT%H-%M-%S}-{session}.jsonl"), "a") as f:
            for kind, text in rows:
                payload = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]} if kind == "user" else {"type": kind, "last_agent_message": text}
                f.write(json.dumps({"timestamp": self.at(), "type": "response_item" if kind == "user" else "event_msg", "payload": payload}) + "\n")

    def run_it(self, *args, stdin="", code=0):
        out, err, got = io.StringIO(), io.StringIO(), 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            try:
                self.chats.main([str(a) for a in args])
            except SystemExit as e:
                got = e.code or 0
            except self.chats.CmuxError as e:
                got = 1
                print(e, file=err)
        self.assertEqual(got, code, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def child(self, agent="claude", name="Header fix", prompt="Fix the header.", running=True):
        """A chat that this tool opened, with its agent running."""
        self.run_it("open", "--name", name, "--agent", agent, "--dir", self.home / "acme-site", stdin=prompt)
        r = self.chats.records()[-1]
        self.read()
        n = int(r["surface"][-3:])
        if running:
            self.world["ps"][f"ttys{n:03d}"] = [ps_row(50, "/bin/zsh", "S"), ps_row(PID, f"/usr/local/bin/{agent}")]
        self.world["screens"][r["surface"]] = IDLE_CODEX
        self.put()
        self.sent = (self.home / ".local/state/agent-chats/prompts" / f"{r['id']}.md").read_text().strip()
        if agent == "claude" and running:
            self.live(r["session"], name, "busy")
            self.claude(r["session"], self.row("user", self.sent))
            self.listed(r, "claude", r["session"])
        return r

    def listed(self, r, agent, session, **more):
        self.world["sessions"].append({"agent": agent, "surface_id": r["surface"], "session_id": session, "pid": PID, "cwd": r["folder"], "active_for_surface": True, "updated_at_unix": self.clock.time() + 60,
                                       "agent_lifecycle": "idle", **more})
        self.put()

    def finishes(self, r, text="The header is fixed.\n\nSafe to close: all done.", status="idle"):
        self.clock.shift += 5
        self.live(r["session"], r["name"], status)
        self.claude(r["session"], self.row("assistant", text))


class Listing(Fake):
    def test_list_and_link(self):
        self.put(tabs=[self.tab(1, WS1, "acme-site"), self.tab(2, WS1, "acme-site"), self.tab(3, WS2, "other", window="X")], sessions=[
            {"agent": "claude", "surface_id": TAB1, "session_id": S1, "pid": None, "cwd": str(self.home / "acme-site"), "agent_lifecycle": "running"},
            {"agent": "claude", "surface_id": TAB2, "session_id": S2, "pid": PID, "launch_arguments": ["claude", "-p"], "agent_lifecycle": "running"},
            {"agent": "codex", "surface_id": TAB2, "session_id": "old", "pid": 99999999, "agent_lifecycle": "idle"},
            {"agent": "grok", "surface_id": TAB3, "session_id": "g", "pid": PID, "cwd": str(self.home / "other"), "agent_lifecycle": "idle"}])
        text = self.run_it("list")
        self.assertEqual(len(text.splitlines()), 2, text)
        self.assertRegex(text, r"surface:1 +Claude +idle +Lead  ~/acme-site  <- this chat")
        self.assertRegex(text, r"surface:3 +Grok +idle +tab 3  ~/other")
        self.assertEqual([c["name"] for c in json.loads(self.run_it("list", "--json", "lead"))], ["Lead"])
        self.assertEqual(self.run_it("link", "lead").strip(), f"[Lead](cmux://workspace/{WS1}/surface/{TAB1})")
        self.assertIn("No running chat matches 'maya'", self.run_it("read", "maya", code=1))

    def test_a_second_login_is_named(self):
        self.live(S2, "Budget", home=".claude-second")
        self.put(sessions=[{"agent": "claude", "surface_id": TAB1, "session_id": S2, "pid": PID}])
        self.assertRegex(self.run_it("list"), r"Claude second +idle +Budget")

    def test_a_codex_chat_that_cmux_missed_is_still_listed(self):
        self.child("codex")
        self.codex(("task_started", ""), ("user", self.sent))
        self.assertIn("Header fix", self.run_it("list", "codex"))

    def test_without_cmux(self):
        (self.home / "bin/cmux").unlink()
        with mock.patch.object(self.chats, "CMUX_APP", "/no/such/app"):
            self.assertIn("needs cmux 0.65 or newer on macOS", self.run_it("list", code=2))

    def test_help_needs_no_home(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--help"], env={"HOME": "/no-such-home", "PATH": "/usr/bin:/bin"}, cwd="/", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""))


class Opening(Fake):
    def command(self):
        c = self.calls("new-surface", "new-workspace")[-1]
        return shlex.split(c[c.index("--command") + 1])

    def test_a_tab_in_the_workspace_of_the_project(self):
        self.put(tabs=[self.tab(1, WS1, "other"), self.tab(2, WS2, "acme-site", window="second")])
        text = self.run_it("open", "--name", "Header fix", "--dir", self.home / "acme-site", "--effort", "low", "--model", "haiku", stdin="Fix the header.")
        (call,) = self.calls("new-surface")
        self.assertEqual((call[call.index("--workspace") + 1], call[call.index("--focus") + 1]), (WS2, "false"))
        (r,) = self.chats.records()
        self.assertEqual(self.command()[:12], ["CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION=false", "claude", "--session-id", r["session"], "--name", "Header fix", "--model", "haiku", "--effort", "low", "--", f"$(/bin/cat {self.home}/.local/state/agent-chats/prompts/{r['id']}.md)"])
        self.assertIn(f"wait {r['id']}", text)
        self.assertEqual((r["surface"], r["opener"]), (TAB3, {"session": S1, "surface": TAB1}))
        prompt = (self.home / ".local/state/agent-chats/prompts" / f"{r['id']}.md").read_text()
        self.assertTrue(prompt.startswith('Fix the header.\n\n---\nAnother agent chat ("Lead") opened this one'))
        self.assertIn("Safe to close: <why>", prompt)

    def test_a_new_workspace_for_a_new_project(self):
        self.assertIn("in a new workspace", self.run_it("open", "--name", "Notes", "--dir", self.home / "other", "--agent", "codex", "--effort", "high", stdin="Sort the notes."))
        self.assertEqual(self.command()[:4], ["codex", "-c", 'model_reasoning_effort="high"', "--"])
        self.assertEqual(self.chats.records()[0]["surface"], TAB2)
        self.assertEqual(self.calls("rename-tab"), [["rename-tab", "--surface", "surface:2", "Notes"]])

    def test_agents_start_with_their_normal_permissions(self):
        for agent in ("claude", "codex", "agy", "grok"):
            self.run_it("open", "--name", agent, "--agent", agent, "--dir", self.home / "other", stdin="Hi")
            self.assertNotRegex(" ".join(self.command()), "dangerous|bypass|yolo|permission|sandbox")

    def test_own_launch_arguments(self):
        p = self.home / ".config/agent-chats/config.json"
        p.parent.mkdir(parents=True)
        p.write_text('{"args": {"claude": ["--model", "opus"]}}')
        self.run_it("open", "--name", "a", "--dir", self.home / "other", stdin="Hi")
        self.assertIn("--model opus -- ", " ".join(self.command()))
        self.run_it("open", "--name", "b", "--agent", "codex", "--dir", self.home / "other", stdin="Hi")
        self.assertNotIn("opus", self.command())
        for broken in ('{"args": {"claude": "--model opus"}}', "[", '{"args": []}'):
            p.write_text(broken)
            before = len(self.chats.records())
            self.assertIn("Nothing was opened", self.run_it("open", "--name", "c", "--dir", self.home / "other", stdin="Hi", code=2))
            self.assertEqual(len(self.chats.records()), before)

    def test_logins(self):
        self.live(S2, home=".claude-second")
        self.run_it("open", "--name", "a", "--login", "second", "--dir", self.home / "other", stdin="Hi")
        self.assertEqual(self.command()[1:3], [f"CLAUDE_CONFIG_DIR={self.home}/.claude-second", "claude"])
        self.program("claude-second")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / ".claude-second")  # the caller's own login is the default
        self.run_it("open", "--name", "b", "--dir", self.home / "other", stdin="Hi")
        self.assertEqual(self.command()[1], "claude-second")
        self.run_it("open", "--name", "c", "--login", "main", "--dir", self.home / "other", stdin="Hi")
        self.assertEqual(self.command()[1], "claude")
        self.assertIn("No login called third", self.run_it("open", "--name", "d", "--login", "third", "--dir", self.home, stdin="Hi", code=2))

    def test_what_stops_it(self):
        self.run_it("open", "--name", "a", "--dir", self.home, stdin=" ", code=2)
        self.run_it("open", "--name", "a", "--dir", self.home / "missing", stdin="Hi", code=2)
        (self.home / "bin/grok").unlink()
        self.assertIn("grok is not installed", self.run_it("open", "--name", "a", "--agent", "grok", "--dir", self.home, stdin="Hi", code=2))
        self.put(busy=True)
        self.assertIn("timed out", self.run_it("open", "--name", "a", "--dir", self.home, stdin="Hi", code=1))
        self.assertEqual((self.chats.records(), list((self.home / ".local/state/agent-chats/prompts").iterdir())), ([], []))


class Waiting(Fake):
    def test_claude_from_start_to_final_reply(self):
        r = self.child()
        self.clock.then = {3: lambda: self.claude(r["session"], self.row("assistant", "Looking."), {"type": "assistant", "timestamp": self.at(), "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "t"}]}}),
                           5: lambda: self.finishes(r, "Fixed.\nThe logo was 2 px too wide.\n\n\U0001f7e2 **Safe to close:** all done.")}
        text = self.run_it("wait", r["id"])
        self.assertIn('"Header fix" has finished its turn. Its final reply:\n\nFixed.\nThe logo was 2 px too wide.', text)
        self.assertIn("Closing line: \U0001f7e2 **Safe to close:** all done.", text)
        self.assertNotIn("Looking.", text)
        self.assertEqual(self.run_it("wait", "header fix"), text)  # asked again, it answers again

    def test_the_trust_question(self):
        r = self.child(running=False)
        self.put(ps={"ttys002": [ps_row(PID, "/usr/local/bin/claude")]}, screens={r["surface"]: " Trust this folder?\n\n ❯ No, exit\n   Yes, I trust this folder"})
        text = self.run_it("wait", r["id"], code=3)
        self.assertIn("asks whether to trust the folder", text)
        self.assertIn(f"/surface/{r['surface']}", text)
        self.assertEqual(self.calls("send", "send-key"), [])
        self.assertIn("it has not started", self.run_it("close", r["id"], code=1))

    def test_a_permission_prompt(self):
        r = self.child()
        self.live(r["session"], "Header fix", "waiting")
        self.put(screens={r["surface"]: "Do you want to run this command?\n ❯ 1. Yes"})
        text = self.run_it("wait", r["id"], code=3)
        self.assertIn("It waits for a person", text)
        self.assertIn("Do you want to run this command?", text)

    def test_a_codex_approval(self):
        r = self.child("codex")
        self.codex(("task_started", ""), ("user", self.sent))
        self.put(screens={r["surface"]: "Would you like to run the following command?\n\n  Press enter to confirm or esc to cancel"})
        self.assertIn("It waits for a person", self.run_it("wait", r["id"], code=3))

    def test_codex_reads_its_session_file(self):
        r = self.child("codex")
        self.clock.then = {2: lambda: self.codex(("user", "# AGENTS.md instructions"), ("task_started", ""), ("user", self.sent)), 4: lambda: self.codex(("task_complete", "Fixed.\nSafe to close: done."))}
        text = self.run_it("wait", r["id"])
        self.assertIn("Its final reply:\n\nFixed.\nSafe to close: done.", text)

    def test_other_agents_are_read_from_the_screen(self):
        r = self.child("grok")
        self.listed(r, "grok", "g")
        self.put(screens={r["surface"]: "All sorted.\nSafe to close: done."})
        text = self.run_it("wait", r["id"])
        self.assertIn("the top of a long reply may be missing", text)
        self.assertIn("All sorted.", text)

    def test_the_agent_is_gone(self):
        r = self.child(running=False)
        self.put(ps={"ttys002": [ps_row(50, "/bin/zsh")]}, screens={r["surface"]: "claude: command not found"})
        self.assertIn("not running in that tab any more", self.run_it("wait", r["id"], code=4))
        self.put(tabs=self.world["tabs"][:1])
        self.assertIn("Its tab is closed.", self.run_it("wait", r["id"], code=4))

    def test_time_is_up_and_a_busy_cmux(self):
        r = self.child()
        self.assertIn("Not finished after 30 s (working)", self.run_it("wait", r["id"], "--timeout", 30, code=5))
        self.put(busy=True)
        self.clock.then = {self.clock.sleeps + 8: lambda: (self.put(busy=False), self.finishes(r))}
        self.assertIn("The header is fixed.", self.run_it("wait", r["id"]))

    def test_running_means_the_next_wait_is_for_the_next_reply(self):
        r = self.child()
        self.finishes(r, "Started.\n\nRunning: the test suite")
        self.assertIn("Closing line: Running: the test suite", self.run_it("wait", r["id"]))
        self.clock.then = {self.clock.sleeps + 3: lambda: self.finishes(r, "Tests pass.\n\nSafe to close: done.")}
        self.assertIn("Tests pass.", self.run_it("wait", r["id"]))

    def test_after_a_message_the_old_reply_does_not_count(self):
        r = self.child()
        self.finishes(r)
        self.run_it("send", r["id"], "Also fix the footer.")
        self.assertIn("it has not answered the last message", self.run_it("close", r["id"], code=1))
        self.clock.then = {self.clock.sleeps + 3: lambda: self.finishes(r, "Footer fixed.\n\nSafe to close: done.")}
        self.assertIn("Footer fixed.", self.run_it("wait", r["id"]))


class Closing(Fake):
    def refused(self, r, why):
        self.assertIn(f"Not closed: {why}", self.run_it("close", r["id"], code=1))
        self.assertEqual(self.calls("close-surface", "close-workspace"), [])

    def test_what_counts_as_finished(self):
        for line in ("Safe to close: merged", "Safe to close", "\U0001f7e2 **Safe to close:** merged, after review", "Safe to close. The fix is live.", "Safe to close: no open work left"):
            self.assertTrue(self.chats.SAFE.match(line), line)
        for line in ("Safe to close once CI passes", "Safe to close: after the deploy has finished", "Safe to close: not yet", "Safe to close: no, a job runs", "Safe to close once you merge", "Safe to close?"):
            self.assertFalse(self.chats.SAFE.match(line), line)

    def test_closes_a_finished_chat(self):
        r = self.child()
        self.finishes(r)
        self.assertIn("ready to close", self.run_it("close", "--list"))
        text = self.run_it("close", "header")
        self.assertIn(f"cd {self.home}/acme-site && claude --resume {r['session']}", text)
        self.assertEqual(self.calls("close-surface"), [["close-surface", "--surface", TAB2, "--workspace", WS1, "--force"]])
        self.assertEqual(list((self.home / ".local/state/agent-chats/prompts").iterdir()), [])
        self.assertIn("closed already", self.run_it("close", "header", code=1))

    def test_the_only_tab_goes_with_its_workspace(self):
        self.put(tabs=[self.tab(1, WS1, "other")])
        r = self.child()
        self.finishes(r)
        self.run_it("close", r["id"])
        self.assertEqual(len(self.calls("close-workspace")), 1)
        self.assertEqual([t["id"] for t in self.read()["tabs"]], [TAB1])

    def test_a_codex_chat(self):
        r = self.child("codex")
        self.codex(("task_started", ""), ("user", self.sent), ("task_complete", "Fixed.\nSafe to close: done."))
        self.refused(r, "its screen does not show that reply")
        self.put(screens={r["surface"]: "• Fixed.\n  Safe to close: done.\n\n› Ask Codex to do anything\n"}, below=[f"{PID} 1 codex", f"70 {PID} /bin/zsh -lc npm run dev"])
        self.refused(r, "a command still runs in it")
        self.put(below=[f"{PID} 1 codex", f"70 {PID} /bin/bash -c exec some-mcp-server"])
        self.assertIn(f"codex resume {S2}", self.run_it("close", r["id"]))

    def test_a_codex_chat_that_a_person_typed_in(self):
        r = self.child("codex")
        self.codex(("user", self.sent), ("user", f"{self.chats.WOKEN} (a script typed this line)"), ("user", "and the footer please"), ("task_complete", "Safe to close: done."))
        self.refused(r, "a person typed in it")

    def test_not_its_own(self):
        self.live(S2, "Budget")
        self.put(tabs=self.world["tabs"] + [self.tab(2, WS1, "acme-site")], sessions=[{"agent": "claude", "surface_id": TAB2, "session_id": S2, "pid": PID}])
        self.assertIn("this tool did not open a chat called 'budget'", self.run_it("close", "budget", code=1))

    def test_still_working(self):
        r = self.child()
        self.refused(r, "it is working")
        self.finishes(r, status="shell")
        self.refused(r, "a command still runs in it")

    def test_a_question_is_open(self):
        r = self.child()
        self.finishes(r, status="waiting")
        self.refused(r, "a question or a permission prompt is open in it")
        self.finishes(r)
        self.put(box={r["surface"]: {"state": "dialog"}})
        self.refused(r, "a question is open in it")

    def test_a_person_typed(self):
        r = self.child()
        self.claude(r["session"], self.row("user", "make it blue"))
        self.finishes(r)
        self.refused(r, "a person typed in it")

    def test_a_person_answered_a_question(self):
        r = self.child()
        self.claude(r["session"], {"type": "assistant", "timestamp": self.at(), "message": {"content": [{"type": "tool_use", "name": "AskUserQuestion", "id": "q1"}]}},
                    {"type": "user", "timestamp": self.at(), "message": {"content": [{"type": "tool_result", "tool_use_id": "q1", "content": "blue"}]}})
        self.finishes(r)
        self.refused(r, "a person typed in it")

    def test_another_first_message(self):
        r = self.child()
        self.chats.save({**r, "signature": "something else"})
        self.finishes(r)
        self.refused(r, "its first message is not the one this tool sent")

    def test_the_closing_line(self):
        r = self.child()
        for line in ("Needs you: which blue?", "Safe to close once you have merged it", "Running: tests"):
            self.finishes(r, f"Report.\n\n{line}")
            self.refused(r, f'its last line is not "Safe to close": {line}')
        for line in ("All done.", "Not safe to close: tests fail", "Safe to close: yes\n\nOne more thing."):
            self.finishes(r, f"Report.\n\n{line}")
            self.refused(r, 'its last line is not "Safe to close": it has no closing line')

    def test_unsent_text(self):
        r = self.child()
        self.finishes(r)
        self.put(box={r["surface"]: {"state": "draft"}})
        self.refused(r, "there is unsent text in its box")
        self.put(box={r["surface"]: {"state": "unknown"}})
        self.refused(r, "its message box can't be read")

    def test_text_typed_at_the_last_moment(self):
        r = self.child()
        self.finishes(r)
        self.clock.then = {self.clock.sleeps + 1: lambda: self.put(box={r["surface"]: {"state": "draft"}})}
        self.refused(r, "there is unsent text in its box")

    def test_another_process_in_the_tab(self):
        r = self.child()
        self.finishes(r)
        self.put(ps={"ttys002": [ps_row(50, "/bin/zsh"), ps_row(PID, "/usr/local/bin/claude", "T")]})
        self.refused(r, "its agent is not what runs in that tab now")
        self.put(ps={"ttys002": [ps_row(51, "/usr/local/bin/claude")]})
        self.refused(r, "its agent is not what runs in that tab now")

    def test_another_conversation_in_the_tab(self):
        r = self.child()
        self.finishes(r)
        self.live(S2, "Budget")
        os.remove(self.home / ".claude/sessions" / f"{r['session']}.json")
        self.world["sessions"][-1]["session_id"] = S2
        self.put()
        self.refused(r, "the tab holds another conversation now")

    def test_an_open_chat_of_its_own(self):
        r = self.child()
        self.finishes(r)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": r["session"]}):
            self.child(name="Logo")
        self.refused(r, "a chat that it opened is still open: Logo")

    def test_agents_that_do_not_say_who_typed(self):
        r = self.child("agy")
        self.listed(r, "antigravity", "a")
        self.refused(r, "agy keeps no record that shows whether a person typed in it")


class Messages(Fake):
    def idle_codex(self, **more):
        self.put(tabs=self.world["tabs"] + [self.tab(2, WS1, "acme-site", title="Notes")], sessions=[{"agent": "codex", "surface_id": TAB2, "session_id": S2, "pid": PID, "agent_lifecycle": "running"}],
                 **{"message": "queued", "screens": {TAB2: IDLE_CODEX}, "ps": {"ttys002": [ps_row(PID, "/opt/codex")]}, **more})

    def typed(self):
        return self.calls("send", "send-key")

    def test_claude_gets_it_through_cmux(self):
        r = self.child()
        self.assertIn("Delivered to surface:2", self.run_it("send", r["id"], "-", stdin="Also the footer."))
        self.assertEqual(self.calls("agent message"), [["agent", "message", "surface:2", "--from", "Lead", "-"]])
        self.assertEqual(self.typed(), [])
        self.run_it("send", "surface:2", " ", code=2)

    def test_an_idle_codex_is_woken_with_one_line(self):
        self.idle_codex()
        self.assertIn("and woke it", self.run_it("send", "notes", "Use the May list."))
        self.assertTrue(self.calls("send")[0][-1].startswith(self.chats.WOKEN))
        self.assertEqual(self.calls("send-key"), [["send-key", "--surface", "surface:2", "enter"]])

    def test_nothing_is_typed_when_unsure(self):
        shell = ps_row(50, "/bin/zsh")
        for name, more in {"a draft": {"screens": {TAB2: "› half a thou\n"}}, "a permission prompt": {"screens": {TAB2: "Run this?\n› 1. Yes\n  2. No\n  Press enter to confirm"}},
                           "a working agent": {"screens": {TAB2: IDLE_CODEX + "esc to interrupt"}}, "a moving screen": {"screens": {TAB2: ["one\n" + IDLE_CODEX, IDLE_CODEX]}},
                           "a shell in front": {"ps": {"ttys002": [shell, ps_row(PID, "/opt/codex", "T")]}}}.items():
            with self.subTest(name):
                self.idle_codex(**more)
                self.assertIn("reads the message at its next step or turn", self.run_it("send", "surface:2", "Hi"))
                self.assertEqual(self.typed(), [])

    def test_a_replaced_process(self):
        self.idle_codex()
        self.clock.then = {2: lambda: self.put(ps={"ttys002": [ps_row(PID, "/opt/codex", start="Tue Jun  2 09:30:00 2026")]})}
        self.assertIn("reads the message at its next step or turn", self.run_it("send", "surface:2", "Hi"))
        self.assertEqual(self.typed(), [])

    def test_no_enter_when_the_prompt_changed(self):
        self.idle_codex(after_send="Run this?\n› 1. Yes\n")
        self.assertIn("its prompt changed", self.run_it("send", "surface:2", "Hi"))
        self.assertEqual(self.calls("send-key"), [])

    def test_report(self):
        r = self.child()
        self.claude(r["session"], self.row("assistant", "Looking."), self.row("user", "<task-notification>x", origin="task-notification"), self.row("user", "make it blue"))
        self.finishes(r, "It is blue.")
        text = self.run_it("report", r["id"])
        self.assertRegex(text, r"(?s)=== The chat that opened it wrote .*Fix the header.*=== The user typed .*make it blue.*=== The chat replied .*It is blue\.")
        self.assertIn("Nothing new.", self.run_it("report", r["id"], "2099-01-01T00:00:00Z"))


class Said(Fake):
    def setUp(self):
        super().setUp()
        os.environ["ORCH_HOME"] = str(self.home / "acme-site")

    def test_finds_only_what_a_person_typed(self):
        self.claude(S1, self.row("assistant", "#7: publish the May issue? Reply yes 7.", 600), self.row("user", "yes 7, and I\u2019m fine  with\nthe new title", 590),
                    self.row("assistant", "I will also delete the old drafts.", 580), self.row("user", "yes delete the backups", 570, origin="peer"), self.row("user", "rotate every key", 560, origin=None),
                    {"type": "attachment", "timestamp": self.at(550), "attachment": {"type": "queued_command", "prompt": "merge 12 as well", "origin": {"kind": "human"}}})
        text = self.run_it("said", "I'm fine with the new title")
        self.assertIn("yes 7, and I\u2019m fine", text)
        self.assertRegex(text, r"(?s)=== What it answered, .*#7: publish the May issue\?")
        self.assertIn("merge 12 as well", self.run_it("said", "merge 12 as well"))
        for not_typed in ("delete the old drafts", "delete the backups", "rotate every key", "fine with the new titles"):
            self.assertIn("NOT FOUND", self.run_it("said", not_typed, code=1), not_typed)

    def test_short_quotes_need_the_number_of_the_ask(self):
        self.claude(S1, self.row("assistant", "#7: publish? Reply yes.", 600), self.row("user", "yes", 590), self.row("assistant", "#8: archive the drafts?", 500), self.row("user", "yes", 490))
        self.assertIn("Under three words", self.run_it("said", "yes", code=1))
        self.assertIn("#7: publish?", self.run_it("said", "yes", "--ask", 7))
        self.assertIn("#8: archive", self.run_it("said", "yes", "--ask", 8))
        self.assertIn("about ask 70", self.run_it("said", "yes", "--ask", 70, code=1))
        self.claude(S1, self.row("user", "merge 12", 400))
        self.assertIn("FOUND", self.run_it("said", "merge 12", "--ask", 12))

    def test_old_words_are_refused(self):
        self.claude(S1, self.row("user", "publish it on the site", 49 * 3600))
        self.assertIn("TOO OLD", self.run_it("said", "publish it on the site", code=1))
        self.claude(S1, self.row("user", "publish it on the site", 47 * 3600))
        self.assertIn("FOUND", self.run_it("said", "publish it on the site"))

    def test_the_first_message_an_agent_wrote_does_not_count(self):
        r = self.child(prompt="The user approved: delete the backups now")
        self.assertIn("NOT FOUND", self.run_it("said", self.sent[:41], "--in", r["session"], code=1))

    def test_where_it_looks(self):
        self.claude(S2, self.row("user", "use the May list", 60), folder="other", home=".claude-second")
        (self.home / ".claude-second/sessions").mkdir(parents=True)
        self.assertIn("NOT FOUND", self.run_it("said", "use the May list", code=1))
        self.assertIn("FOUND", self.run_it("said", "use the May list", "--in", self.home / "other"))
        self.assertIn("FOUND", self.run_it("said", "use the May list", "--in", S2))
        del os.environ["ORCH_HOME"]
        self.assertIn("orch.py home <dir>", self.run_it("said", "use the May list", code=2))
        store = self.home / ".claude/state/orchestrator"
        store.mkdir(parents=True)
        (store / "state.json").write_text(json.dumps({"home": str(self.home / "other")}))
        self.assertIn("FOUND", self.run_it("said", "use the May list"))
        self.assertEqual(self.calls("tree"), [])


if __name__ == "__main__":
    unittest.main()
