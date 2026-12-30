"""alt-run.sh against a fake claude-<name> launcher: flags, the child's environment, and failures. No network."""
import json
import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "alt-run.sh")
SID = "11111111-1111-1111-1111-111111111111"
FAKE = r"""#!/bin/sh
printf '%s\n' "$@" > "$HOME/args"; env > "$HOME/env"; pwd > "$HOME/pwd"
echo "${FAKE_JSON:-$GOOD}"
exit ${FAKE_EXIT:-0}
"""
GOOD = {"subtype": "success", "is_error": False, "result": "fine", "session_id": SID, "total_cost_usd": 0.5, "num_turns": 3, "duration_ms": 2000}


class AltRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir="/var/tmp")  # not /tmp: the script treats folders there as temporary
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.project = os.path.join(self.home, "acme-site")
        self.temp = os.path.join(self.home, "tmp")
        for d in (self.project, self.temp, os.path.join(self.home, ".local/bin")):
            os.makedirs(d)
        for name in ("personal", "side"):
            path = os.path.join(self.home, ".local/bin", "claude-" + name)
            with open(path, "w") as f:
                f.write(FAKE)
            os.chmod(path, 0o755)
        self.env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "TMPDIR": self.temp, "GOOD": json.dumps(GOOD), "KEEP_ME": "yes"}

    def run_it(self, *args, cwd=None, **env):
        return subprocess.run(["bash", SCRIPT, *args], env={**self.env, **env}, cwd=cwd or self.project, capture_output=True, text=True, timeout=60)

    def read(self, name):
        with open(os.path.join(self.home, name)) as f:
            return f.read()

    def args(self):
        return self.read("args").splitlines()

    def out(self, r):
        path = r.stdout.strip().splitlines()[-1]
        self.assertTrue(path.startswith("OUT="), r.stdout + r.stderr)
        with open(path[4:]) as f:
            return f.read()

    def test_plain_run(self):
        r = self.run_it("do it")
        self.assertEqual((r.returncode, self.out(r)), (0, "fine"))
        self.assertIn(f"SESSION={SID}\nOUT=", r.stdout)
        self.assertIn("cost=$0.50 at API prices", r.stderr)
        self.assertIn("turns=3", r.stderr)
        self.assertEqual(self.args(), ["-p", "--output-format", "json", "--max-budget-usd", "20", "--", "do it"])

    def test_options(self):
        extra = os.path.join(self.home, "extra")
        os.makedirs(extra)
        self.run_it("--name", "side", "--model", "sonnet", "--effort", "high", "--mode", "plan", "--budget", "4.5", "--add-dir", extra, "--resume", SID,
                    "--allow-account-switch", "--mcp", "none", "do it")
        a = self.args()
        for name, value in (("--model", "sonnet"), ("--effort", "high"), ("--permission-mode", "plan"), ("--max-budget-usd", "4.5"), ("--add-dir", extra), ("--resume", SID)):
            self.assertEqual(a[a.index(name) + 1], value)
        self.assertIn("--strict-mcp-config", a)
        self.assertIn("--allow-account-switch", a)
        self.assertEqual(a[-2:], ["--", "do it"])

    def test_budget_default_and_none(self):
        self.run_it("x", CLAUDE_RUN_BUDGET_USD="7")
        self.assertIn("7", self.args())
        self.run_it("--budget", "none", "x")
        self.assertNotIn("--max-budget-usd", self.args())

    def test_mcp_is_off_in_a_temp_folder_only(self):
        self.run_it("x")
        self.assertNotIn("--strict-mcp-config", self.args())
        self.run_it("-C", self.temp, "x", cwd=self.project)
        self.assertIn("--strict-mcp-config", self.args())
        self.run_it("--mcp", "all", "-C", self.temp, "x")
        self.assertNotIn("--strict-mcp-config", self.args())

    def test_the_child_is_its_own_session(self):
        parent = {"CLAUDE_CODE_SESSION_ID": "p", "CLAUDE_CODE_MESSAGING_SOCKET": "p", "CLAUDE_CODE_CHILD_SESSION": "1", "CLAUDECODE": "1", "CLAUDE_EFFORT": "max",
                  "CMUX_SURFACE_ID": "p", "CMUX_CLAUDE_PID": "1"}
        self.run_it("x", **parent)
        names = {line.split("=", 1)[0] for line in self.read("env").splitlines()}
        self.assertEqual(names & set(parent), set())
        self.assertIn("KEEP_ME", names)

    def test_budget_stop_says_how_to_go_on(self):
        r = self.run_it("x", FAKE_JSON=json.dumps({**GOOD, "subtype": "error_max_budget_usd", "is_error": True, "result": None, "total_cost_usd": 20.4}), FAKE_EXIT="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("STOPPED at its budget: $20.40 at API prices, turns: 3", self.out(r))
        self.assertIn(f"--resume {SID} --budget", self.out(r))

    def test_help_starts_nothing(self):
        for script in ("alt-run.sh", "setup.sh"):
            r = subprocess.run(["bash", os.path.join(os.path.dirname(SCRIPT), script), "--help"], env=self.env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0)
            self.assertTrue(r.stdout.startswith(script))
        self.assertFalse(os.path.exists(os.path.join(self.home, "args")))
        self.assertEqual([f for f in os.listdir(self.home) if "help" in f], [])
        r = subprocess.run(["bash", os.path.join(os.path.dirname(SCRIPT), "setup.sh"), "-x"], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 2)

    def test_failures(self):
        r = self.run_it("x", FAKE_JSON="Not logged in", FAKE_EXIT="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("claude-personal auth status", self.out(r))
        r = self.run_it("--name", "nobody", "x")
        self.assertEqual(r.returncode, 2)
        self.assertIn("setup.sh nobody", r.stderr)
        for bad in (["--budget", "lots"], ["--mcp", "some"], ["--mode", "yolo"], ["--effort", "huge"], ["--what", "x"], ["--add-dir", "/no/such/dir"]):
            self.assertEqual(self.run_it(*bad, "x").returncode, 2, bad)
        self.assertEqual(self.run_it("--model", "sonnet").returncode, 2)  # no prompt


if __name__ == "__main__":
    unittest.main()
