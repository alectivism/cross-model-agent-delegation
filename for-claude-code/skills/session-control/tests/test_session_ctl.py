"""Offline tests for session_ctl.py: a pretend pane, no cmux, no claude process, no network."""
import base64
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "session_ctl.py")
sys.path.insert(0, os.path.dirname(SCRIPT))
import session_ctl as s  # noqa: E402

SID = "11111111-1111-1111-1111-111111111111"
SID2 = "11111111-2222-2222-2222-222222222222"
LINE = "─" * 60


def usage_line(inp, read, create, sidechain=False):
    return json.dumps({"type": "assistant", "isSidechain": sidechain,
                       "message": {"usage": {"input_tokens": inp, "cache_read_input_tokens": read,
                                             "cache_creation_input_tokens": create}}})


class ContextTests(unittest.TestCase):
    def test_last_main_thread_turn_wins(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write(usage_line(1000, 100_000, 0) + "\n")
            f.write(usage_line(2000, 200_000, 50_000) + "\n")
            f.write(usage_line(5, 5, 5, sidechain=True) + "\n")
        self.assertAlmostEqual(s.context_k(f.name), 252.0)
        os.unlink(f.name)

    def test_right_after_a_compaction(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.jsonl")
            hint = lambda: subprocess.run([sys.executable, os.path.join(os.path.dirname(SCRIPT), "ctx-hint.py")], input=json.dumps({"transcript_path": path}),
                                          capture_output=True, text=True, timeout=30).stdout
            with open(path, "w") as f:
                f.write(usage_line(1000, 300_000, 0) + "\n")
            self.assertIn("CONTEXT 301k (>=250k)", hint())
            with open(path, "a") as f:
                f.write('{"type":"system","subtype":"compact_boundary","compactMetadata":{"preTokens":301000,"postTokens":16000}}\n{"type":"user"}\n')
            self.assertEqual(s.context_k(path), 16.0)
            self.assertEqual(hint(), "")

    def test_missing_or_empty(self):
        self.assertIsNone(s.context_k(None))
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write('{"type":"user"}\n')
        self.assertIsNone(s.context_k(f.name))
        os.unlink(f.name)


HELP = """Options:
  --add-dir <directories...>            More directories
  --chrome                              Browser
  -c, --continue                        Continue
  -d, --debug [filter]                  Debug
  --model <model>                       Model
  --allowedTools, --allowed-tools <tools...>
      Tools
"""


class FlagTests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(s, "run", return_value=mock.Mock(stdout=HELP))
        p.start()
        self.addCleanup(p.stop)

    def test_strips_resume_continue_session(self):
        argv = ["--chrome", "--resume", "abc", "--model", "opus", "-c", "--session-id=x", "-r", "y"]
        self.assertEqual(s.launch_flags(argv), ["--chrome", "--model", "opus"])

    def test_bare_resume_keeps_next_flag(self):
        self.assertEqual(s.launch_flags(["--resume", "--model", "opus"]), ["--model", "opus"])
        self.assertEqual(s.launch_flags(["--chrome", "-r"]), ["--chrome"])

    def test_the_opening_message_is_not_sent_again(self):
        for argv in (["--chrome", "fix the bug", "--model", "opus"], ["--model", "opus", "--chrome", "--", "--fix the bug"], ["fix the bug", "--model", "opus", "--chrome"]):
            self.assertEqual(sorted(s.launch_flags(argv)), ["--chrome", "--model", "opus"], argv)
        self.assertEqual(s.launch_flags(["--add-dir", "/a", "/b", "--model", "opus", "hello"]), ["--add-dir", "/a", "/b", "--model", "opus"])

    def test_no_help_means_no_guess(self):
        with mock.patch.object(s, "run", return_value=mock.Mock(stdout="")):
            with self.assertRaises(s.Stop):
                s.launch_flags(["--chrome", "fix the bug"])

    def test_env_decoding(self):
        raw = base64.b64encode("\0".join(["claude", "--chrome", "--resume", "id"]).encode()).decode()
        with mock.patch.dict(os.environ, {"CMUX_AGENT_LAUNCH_ARGV_B64": raw}):
            self.assertEqual(s.launch_flags(), ["--chrome"])

    def test_launcher(self):
        self.assertEqual(s.launcher("main"), "claude")
        self.assertEqual(s.launcher("personal"), "claude-personal")


class CompactModeTests(unittest.TestCase):
    def test_auto(self):
        self.assertEqual(s.compact_mode("auto", 150, 200, False), "no")
        self.assertEqual(s.compact_mode("auto", 300, 200, False), "before")
        self.assertEqual(s.compact_mode("auto", 300, 200, True), "after")
        self.assertEqual(s.compact_mode("auto", None, 200, False), "before")

    def test_forced(self):
        self.assertEqual(s.compact_mode("no", 900, 200, False), "no")


def box(text="", above="⏺ done", below="  ? for shortcuts", name=""):
    top = f"──── {name} ─" if name else LINE
    return f"{above}\n\n{top}\n❯\xa0{text}\n{LINE}\n{below}\n"


class PromptTests(unittest.TestCase):
    def test_empty_box(self):
        self.assertEqual(s.prompt_text(box()), "")
        self.assertEqual(s.prompt_text(box(name="signup form")), "")
        self.assertEqual(s.prompt_text(f"⏺ done\n\n A long session name that fills the whole line… ─\n❯ \n{LINE}\n"), "")

    def test_text_in_the_box(self):
        self.assertEqual(s.prompt_text(box("half a thought")), "half a thought")
        self.assertEqual(s.squash(s.prompt_text(box("/compact keep the\n  file names"))), "/compactkeepthefilenames")

    def test_no_box(self):
        for screen in ("", None, "~ % ", "Trust this folder?\n ❯ No, exit\n   Yes\n enter to confirm", f"{LINE}\n❯ cut off"):
            self.assertIsNone(s.prompt_text(screen), screen)

    def test_an_old_prompt_above_a_dialog_does_not_count(self):
        self.assertIsNone(s.prompt_text("❯ /exit\n⏺ bye\nDelete it?\n ❯ 1. Yes\n   2. No\n"))

    def test_a_text_longer_than_the_box(self):
        words = " ".join(f"word{i}" for i in range(80))
        screen = f"⏺ done\n─── ↑ 2 more {LINE}\n  {words[60:]}\n{LINE}\n  hint\n"
        self.assertTrue(s.holds(screen, words))
        self.assertFalse(s.holds(screen, words + " more"))
        self.assertFalse(s.holds(screen.replace("word50", "word5"), words))

    def test_one_line(self):
        self.assertEqual(s.one_line("keep\n  a.py\tand b"), "keep a.py and b")
        self.assertNotRegex(s.one_line(r"C:\new\reports and \today"), r"\\[nrt]")


class FakePane:
    """cmux and the process table, as session_ctl sees them. Claude is process 100 in front of shell 50."""

    def __init__(self, test):
        self.shown, self.text, self.sent, self.keys = box, "", [], []
        self.table = {50: s.Process(1, "Ss", "ttys001", "Mon", "zsh"), 100: s.Process(50, "S+", "ttys001", "Tue", "claude")}
        self.status, self.session, self.refuse, self.on_enter = "idle", SID, 0, lambda text: None
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.now = 1_800_000_000.0
        clock = types.SimpleNamespace(time=lambda: self.now, sleep=self.sleep, strftime=lambda *_: "now")
        for name, value in (("cmux", self.cmux), ("processes", lambda: dict(self.table)), ("time", clock), ("STATE", self.tmp.name), ("LOG", os.path.join(self.tmp.name, "log")),
                            ("record", lambda pid: {"sessionId": self.session, "status": self.status}), ("transcripts", lambda session: [self.transcript(session)]),
                            ("run", mock.Mock(return_value=mock.Mock(returncode=0, stdout="", stderr="")))):
            p = mock.patch.object(s, name, value)
            p.start()
            test.addCleanup(p.stop)
        self.write(usage_line(1000, 300_000, 0))
        self.pane = s.Pane("surface:1", 100, SID)
        self.print = mock.patch("builtins.print")
        self.print.start()
        test.addCleanup(self.print.stop)

    def sleep(self, seconds):
        self.now += seconds

    def transcript(self, session=SID):
        path = os.path.join(self.tmp.name, f"{session}.jsonl")
        open(path, "a").close()
        return path

    def write(self, line, session=SID):
        with open(self.transcript(session), "a") as f:
            f.write(line + "\n")

    def cmux(self, *args):
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        if args[0] == "read-screen":
            ok.stdout = self.shown(self.text) if callable(self.shown) else self.shown
        elif args[0] == "send":
            if self.refuse and "--force" not in args:
                self.refuse -= 1
                return mock.Mock(returncode=1, stdout="", stderr="prompt holds text")
            self.sent.append(args[-1])
            self.text += args[-1]
        elif args[0] == "send-key":
            self.keys.append(args[-1])
            text, self.text = self.text, ""
            self.on_enter(text)
        return ok

    def log(self):
        with open(s.LOG) as f:
            return f.read()


class TypingTests(unittest.TestCase):
    def setUp(self):
        self.f = FakePane(self)

    def nothing_typed(self, message):
        with self.assertRaisesRegex(s.Stop, message):
            self.f.pane.type_line("/compact", timeout=30)
        self.assertEqual((self.f.sent, self.f.keys), ([], []))

    def test_claude_codes_own_hint_is_not_a_draft(self):
        self.f.shown, self.f.refuse = lambda text: box(text or 'Try "fix lint errors"'), 99
        self.f.pane.type_line("/mcp enable docs")
        self.assertEqual((self.f.sent, self.f.keys), (["/mcp enable docs"], ["enter"]))

    def test_types_and_presses_enter(self):
        self.f.pane.type_line("/compact keep a.py")
        self.assertEqual((self.f.sent, self.f.keys), (["/compact keep a.py"], ["enter"]))

    def test_a_grey_argument_hint_is_not_text(self):
        self.f.shown = lambda text: box(text + (" [instructions]" if text else ""))
        self.f.pane.type_line("/compact")
        self.assertEqual(self.f.keys, ["enter"])

    def test_a_long_line_goes_in_pieces(self):
        line = "/compact " + "keep this too " * 80
        self.f.pane.type_line(line.strip())
        self.assertEqual("".join(self.f.sent), line.strip())
        self.assertLessEqual(max(map(len, self.f.sent)), s.PIECE)
        self.assertEqual(self.f.keys, ["enter"])

    def test_claude_ended(self):
        del self.f.table[100]
        self.nothing_typed("has ended")

    def test_process_number_reused(self):
        self.f.table[100] = s.Process(50, "S+", "ttys001", "Wed", "claude")
        self.nothing_typed("has ended")

    def test_another_program_in_front(self):
        self.f.table[100] = s.Process(50, "T", "ttys001", "Tue", "claude")
        self.nothing_typed("no idle prompt")

    def test_another_conversation(self):
        self.f.session = SID2
        self.nothing_typed("another conversation")

    def test_a_draft_in_the_box(self):
        self.f.shown, self.f.refuse = box("half a thought"), 99  # cmux refuses
        self.nothing_typed("holds text")

    def test_a_grey_suggestion_is_replaced(self):
        self.f.shown = lambda text: box(text or "continue with the signup form")  # cmux types over it
        self.f.pane.type_line("/compact")
        self.assertEqual(self.f.keys, ["enter"])

    def test_a_dialog(self):
        self.f.shown = "Do you want to proceed?\n ❯ 1. Yes\n   2. No\n"
        self.nothing_typed("no idle prompt")

    def test_working(self):
        self.f.shown = box(above="✻ Thinking… (12s · esc to interrupt)")
        self.nothing_typed("no idle prompt")
        self.f.shown, self.f.status = box(), "busy"
        self.nothing_typed("no idle prompt")

    def test_unreadable_pane(self):
        self.f.shown = ""
        self.nothing_typed("no idle prompt")

    def test_someone_types_at_the_same_moment(self):
        self.f.shown = lambda text: box(text and text + "wait, first")
        with self.assertRaisesRegex(s.Stop, "Enter was not pressed"):
            self.f.pane.type_line("/exit")
        self.assertEqual(self.f.keys, [])

    def test_retries_while_cmux_refuses(self):
        self.f.refuse = 2
        self.f.pane.type_line("/exit")
        self.assertEqual(self.f.keys, ["enter"])


class CompactTests(unittest.TestCase):
    def setUp(self):
        self.f = FakePane(self)
        self.f.on_enter = lambda text: self.f.write('{"type":"system","subtype":"compact_boundary"}')

    def test_compacts_once_per_cooldown(self):
        self.assertTrue(s.compact(self.f.pane, "keep\na.py", min_k=250))
        self.assertEqual(self.f.sent, ["/compact keep a.py"])
        with mock.patch.object(s.os.path, "getmtime", return_value=self.f.now - 600):
            self.assertFalse(s.compact(self.f.pane, "", min_k=0))
            self.assertIn("10 min ago", self.f.log())
            self.assertTrue(s.compact(self.f.pane, "", force=True))

    def test_small_context(self):
        self.assertFalse(s.compact(self.f.pane, "", min_k=400))
        self.assertEqual(self.f.sent, [])

    def test_a_stale_request_is_dropped(self):
        self.f.shown = box(above="✻ Thinking… (12s · esc to interrupt)")
        self.assertFalse(s.compact(self.f.pane, "", expire=300))
        self.assertIn("within 300s of asking", self.f.log())

    def test_a_draft_that_stays_past_the_deadline(self):
        self.f.refuse = 999
        with self.assertRaisesRegex(s.Stop, "nothing was typed"):
            s.compact(self.f.pane, "", expire=60)
        self.assertLess(self.f.now, 1_800_000_000 + 90)

    def test_a_compaction_that_did_not_happen_frees_the_cooldown(self):
        self.f.on_enter = lambda text: None
        with self.assertRaisesRegex(s.Stop, "did not compact"):
            s.compact(self.f.pane, "")
        self.assertFalse([f for f in os.listdir(s.STATE) if f.startswith("last-compact")])


class SwitchTests(unittest.TestCase):
    MESSAGE = "First line with 'quotes' and $HOME.\n\nSecond \\n paragraph."

    def setUp(self):
        self.f = FakePane(self)
        self.f.on_enter = self.enter
        self.shell_command = ""
        self.new = dict(session=SID2, status="busy")
        real = self.f.cmux

        def cmux(*args):
            if args[0] == "send" and 100 not in self.f.table and 200 not in self.f.table:
                self.shell_command = args[-1]
                self.f.table[50] = s.Process(1, "Ss", "ttys001", "Mon", "zsh")
                self.f.table[200] = s.Process(50, "S+", "ttys001", "Fri", "claude")
                self.f.shown, self.f.text = box, ""
                self.f.session, self.f.status = self.new["session"], self.new["status"]
                words = subprocess.run(["bash", "-c", "printf '%s\\0' " + self.shell_command[:-2]], capture_output=True, text=True).stdout.split("\0")[:-1]
                if "--" in words:
                    self.f.write(json.dumps({"type": "user", "message": {"content": words[-1]}}), SID2)
                return mock.Mock(returncode=0)
            return real(*args)
        p = mock.patch.object(s, "cmux", cmux)
        p.start()
        self.addCleanup(p.stop)

    def enter(self, text):
        if text == "/exit":
            del self.f.table[100]
            self.f.table[50] = s.Process(1, "Ss+", "ttys001", "Mon", "zsh")
            self.f.shown = box("/exit") + "~ % "
        elif text.startswith("/compact"):
            self.f.write('{"type":"system","subtype":"compact_boundary"}', self.f.session)

    def options(self, **more):
        base = dict(to="side", compact="no", min_k=200, work_closed=False, cont="", verify="", focus="", allow_live_tasks=False)
        return types.SimpleNamespace(**{**base, **more})

    def switch(self, **more):
        s.switch(self.f.pane, self.options(**more), 50, ["--model", "opus"])

    def messages(self):
        folder = os.path.join(s.STATE, "switch-messages")
        return os.listdir(folder) if os.path.isdir(folder) else []

    def test_plain(self):
        self.new["status"] = "idle"
        self.switch()
        self.assertEqual(self.f.sent, ["/exit"])
        self.assertEqual(self.shell_command, f"claude-side --resume {SID} --model opus\\n")
        self.assertIn("open again as claude-side", self.f.log())

    def test_a_long_message_arrives_exactly(self):
        text = self.MESSAGE + "\n" + "word " * 5000
        self.switch(cont=text)
        self.assertIn('-- "$(cat ', self.shell_command)
        self.assertIn("exactly as written", self.f.log())
        self.assertEqual(self.messages(), [])

    def test_a_huge_message_is_named_by_its_file(self):
        self.switch(cont="x" * (s.MAX_ARG + 1))
        self.assertIn("Read the whole file", self.shell_command)
        self.assertEqual(len(self.messages()), 1)

    def test_compact_after_sends_the_message_last(self):
        self.new["status"] = "idle"
        self.switch(compact="after", cont="go on with step 3")
        self.assertNotIn(" -- ", self.shell_command)
        self.assertEqual(self.f.sent, ["/exit", "/compact", "go on with step 3"])
        self.assertEqual(self.messages(), [])

    def test_verify_stops_the_message(self):
        self.new["status"] = "idle"
        with self.assertRaisesRegex(s.Stop, "nothing else was sent"):
            self.switch(verify="side account", cont="go on")
        self.assertEqual(self.f.sent, ["/exit"])
        self.assertEqual(len(self.messages()), 1)

    def test_running_work_blocks_it(self):
        with mock.patch.object(s, "still_running", return_value=["background task (process 7)"]):
            with self.assertRaisesRegex(s.Stop, "process 7"):
                self.switch()
        self.assertEqual(self.f.sent, [])

    def test_exit_that_does_not_end_claude(self):
        self.f.on_enter = lambda text: None
        with self.assertRaisesRegex(s.Stop, "still on the old login"):
            self.switch()
        self.assertEqual(self.shell_command, "")

    def test_the_account_question_is_left_to_the_user(self):
        self.new["status"] = "idle"
        asked = "This session belongs to another account\n ❯ 1. Exit\n   2. Copy to Side and continue\n enter to confirm"
        reads = []

        def later(text):
            reads.append(1)
            return asked if len(reads) < 5 else box(text)
        real = s.Pane.follow

        def follow(pane, pid):
            real(pane, pid)
            self.f.shown = later
        with mock.patch.object(s.Pane, "follow", follow):
            self.switch()
        self.assertIn("The user answers that", self.f.log())
        self.assertEqual(self.f.keys, ["enter"])  # only the one after /exit


class StillRunningTests(unittest.TestCase):
    def test_a_background_task_of_this_chat(self):
        table = {1: s.Process(0, "Ss", "??", "Mon", "launchd"), 100: s.Process(1, "S+", "ttys001", "Tue", "claude"), 101: s.Process(100, "S", "??", "Tue", "zsh"),
                 102: s.Process(101, "S", "??", "Tue", "sleep"), 103: s.Process(100, "S", "??", "Tue", "node"), 200: s.Process(1, "S", "??", "Tue", "sleep")}
        path = f"/private/tmp/claude-501/-acme-site/{SID2}/tasks/b7.output"
        lsof = mock.Mock(return_value=mock.Mock(returncode=0, stdout=f"p101\nf1\nn{path}\np102\nf1\nn{path}\np103\nf1\nn/dev/null\n"))
        with mock.patch.object(s, "processes", return_value=table), mock.patch.object(s, "run", lsof), mock.patch.object(s, "transcripts", return_value=[]):
            self.assertEqual(s.still_running(SID, 100), ["background task b7"])
        self.assertEqual(lsof.call_args[0][-1], "101,102,103")  # only what this chat started
        with mock.patch.object(s, "processes", return_value=table), mock.patch.object(s, "run", return_value=mock.Mock(returncode=127, stderr="timed out")):
            with self.assertRaisesRegex(s.Stop, "timed out"):
                s.still_running(SID, 100)

    def test_a_fresh_subagent_counts_and_an_old_one_does_not(self):
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, SID, "subagents")
            os.makedirs(folder)
            for name, age in (("agent-new", 5), ("agent-old", 900)):
                path = os.path.join(folder, name + ".jsonl")
                open(path, "w").close()
                os.utime(path, (time.time() - age,) * 2)
            with mock.patch.object(s, "transcripts", return_value=[os.path.join(d, SID + ".jsonl")]), mock.patch.object(s, "processes", return_value={}):
                self.assertEqual(s.still_running(SID, 100), ["subagent agent-new"])


class CommandLineTests(unittest.TestCase):
    def run_it(self, *args, **env):
        with tempfile.TemporaryDirectory() as home:
            return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60, cwd="/",
                                  env={"HOME": home, "PATH": "/usr/bin:/bin", "SESSION_CTL_LOG": os.path.join(home, "log"), **env})

    def test_outside_cmux(self):
        r = self.run_it("compact")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not inside cmux", r.stderr)

    def test_a_nested_claude_is_refused(self):
        r = self.run_it("compact", CMUX_SURFACE_ID="surface:1", CMUX_CLAUDE_PID="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not belong to the chat", r.stderr)

    def test_ctx_without_a_session(self):
        self.assertEqual(self.run_it("ctx").stdout.strip(), "unknown")

    def test_hint_copes_with_empty_input(self):
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(SCRIPT), "ctx-hint.py")], input="", capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


class DiscoveryTests(unittest.TestCase):
    def test_newest_transcript_for_cwd(self):
        with tempfile.TemporaryDirectory() as home:
            cwd = os.path.join(home, "work", "repo.x")
            os.makedirs(cwd)
            slug = s.re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(cwd))
            pdir = os.path.join(home, ".claude", "projects", slug)
            os.makedirs(pdir)
            old, new = (os.path.join(pdir, n + ".jsonl") for n in ("old", "new"))
            for i, p in enumerate((old, new)):
                open(p, "w").close()
                os.utime(p, (1000 + i, 1000 + i))
            with mock.patch.dict(os.environ, {"HOME": home, "CLAUDE_CONFIG_DIR": ""}):
                self.assertEqual(s.newest_transcript(cwd), new)
                self.assertEqual(s.transcript_for("old"), os.path.realpath(old))


if __name__ == "__main__":
    unittest.main()
