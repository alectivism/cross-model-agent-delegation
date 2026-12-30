"""The script behind the list of background commands: against a made-up process table, and once against the real one."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "background_runs.py"
WRAP = "/bin/zsh -c source /tmp/snapshot.sh && eval '{}' < /dev/null"


class BackgroundRuns(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / "bin").mkdir()
        self.fake("lsof", "")

    def fake(self, name, output):
        """A stand-in for a command: it prints `output` whatever it is asked."""
        (self.home / f"{name}.txt").write_text(output, encoding="utf-8")
        program = self.home / "bin" / name
        program.write_text(f'#!/bin/sh\n/bin/cat "{self.home}/{name}.txt"\n')
        program.chmod(0o755)

    def look(self, table, *commands):
        self.fake("ps", "".join(f"{pid:>7} {parent:>7} {elapsed:>12} {command}\n" for pid, parent, elapsed, command in table))
        calls = [{"id": f"b{n}", "command": command} for n, command in enumerate(commands, 1)]
        r = subprocess.run([sys.executable, str(SCRIPT), "42"], input=json.dumps(calls), capture_output=True, text=True,
                           env={"PATH": str(self.home / "bin"), "HOME": str(self.home)})
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return json.loads(r.stdout)

    def test_a_running_command_is_listed_with_its_time_and_an_ended_one_is_not(self):
        rows = self.look([(100, 42, "01:05", WRAP.format("npm run build")), (101, 100, "01:05", "node build.js")],
                         "npm run build", "npm test")
        self.assertEqual(rows, [{"id": "b1", "elapsed": "1m", "agent": "", "step": ""}])

    def test_every_form_of_elapsed_time(self):
        for elapsed, spoken in (("00:07", "7s"), ("59:59", "59m"), ("02:03:04", "2h 3m"), ("1-01:00:00", "25h 0m")):
            self.assertEqual(self.look([(100, 42, elapsed, WRAP.format("make all"))], "make all")[0]["elapsed"], spoken)

    def test_quotes_line_breaks_and_accents_in_a_command_still_match(self):
        command = 'echo "it\'s ready" && ./deploy-preview --site acme-site\necho "fin é"'
        shown = "/bin/zsh -c eval 'echo \"it'\\''s ready\" && ./deploy-preview --site acme-site\\012echo \"fin \\M-C\\M-)\"'"
        self.assertEqual(len(self.look([(100, 42, "00:09", shown)], command)), 1)

    def test_a_command_run_twice_gives_two_rows_oldest_first(self):
        same = WRAP.format("./watch.sh acme-site")
        rows = self.look([(100, 42, "00:05", same), (900, 42, "10:00", same)], "./watch.sh acme-site", "./watch.sh acme-site")
        self.assertEqual([(row["id"], row["elapsed"]) for row in rows], [("b1", "10m"), ("b2", "5s")])

    def test_another_sessions_command_and_a_server_are_not_mistaken_for_it(self):
        table = [(100, 77, "00:05", WRAP.format("npm test")), (101, 42, "00:05", "npm test --server")]
        self.assertEqual(self.look(table, "npm test"), [])

    def codex(self, *items):
        log = self.home / "sessions" / "2026" / "rollout-1.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("".join(json.dumps({"payload": item}) + "\n" for item in items) + '{"payload": {"type": "function_c')
        self.fake("lsof", f"p102\nn/usr/lib/libz.so\nn{log}\n")
        table = [(100, 42, "03:00", WRAP.format("codex exec Fix it")), (101, 100, "03:00", "node /opt/bin/codex exec Fix it"),
                 (102, 101, "03:00", "/opt/vendor/codex exec Fix it")]
        return self.look(table, "codex exec Fix it")[0]

    @unittest.skipIf(os.path.isdir("/proc/self/fd"), "Linux reads /proc instead of lsof")
    def test_codex_shows_its_latest_step(self):
        call = lambda command: {"type": "function_call", "arguments": json.dumps({"cmd": command})}
        message = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "The header is\nfixed."}]}
        self.assertEqual(self.codex(call("ls"), call("python3 -m pytest -q"))["step"], "running tests")
        self.assertEqual(self.codex(call("sed -n 1,40p src/header.tsx"))["step"], "reading header.tsx")
        self.assertEqual(self.codex({"type": "custom_tool_call", "input": "*** Begin Patch\n*** Update File: src/nav.css\n"})["step"],
                         "editing nav.css")
        self.assertEqual(self.codex(call("ls"), message), {"id": "b1", "elapsed": "3m", "agent": "Codex", "step": "The header is fixed."})
        self.assertEqual(self.codex({"type": "reasoning"})["step"], "thinking")

    def test_antigravity_counts_its_steps_where_the_system_tells_a_files_birth(self):
        log = self.home / ".gemini/antigravity-cli/brain/c1/.system_generated/logs/transcript.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text("{}\n{}\n")
        row = self.look([(100, 42, "00:04", WRAP.format("agy -p Hello")), (101, 100, "00:04", "/opt/bin/agy -p Hello")], "agy -p Hello")[0]
        self.assertEqual((row["agent"], row["step"]),
                         ("Antigravity", "2 steps so far" if hasattr(log.stat(), "st_birthtime") else ""))

    def test_without_ps_it_says_what_to_install(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "42"], input="[]", capture_output=True, text=True, env={"PATH": str(self.home)})
        self.assertEqual(r.returncode, 2)
        self.assertIn("install procps", r.stderr)

    def test_a_real_process(self):
        command = f"sleep 20; echo '{self.home.name}'"
        child = subprocess.Popen(["/bin/sh", "-c", f"true && eval {json.dumps(command)}"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        time.sleep(0.3)
        ask = lambda: json.loads(subprocess.run([sys.executable, str(SCRIPT), str(os.getpid())], capture_output=True, text=True,
                                                input=json.dumps([{"id": "b1", "command": command}])).stdout)
        self.assertEqual([row["id"] for row in ask()], ["b1"])
        child.kill()
        child.wait()
        self.assertEqual(ask(), [])


if __name__ == "__main__":
    unittest.main()
