"""claude-run.sh and claude-guard.sh against a fake claude: which flags reach it, and what comes back. No network."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
SID = "11111111-1111-1111-1111-111111111111"
JQ = shutil.which("jq")
FAKE = r"""#!/bin/sh
printf '%s\n' "$(basename "$0")" "$@" > "$HOME/args"; cat > "$HOME/prompt"; env > "$HOME/env"; pwd > "$HOME/pwd"
echo "${FAKE_JSON:-$GOOD}"
exit ${FAKE_EXIT:-0}
"""
GOOD = {"type": "result", "subtype": "success", "is_error": False, "result": "fine", "session_id": SID, "total_cost_usd": 0.02, "num_turns": 2,
        "modelUsage": {"claude-haiku-5-5": {}}}


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        self.cli("claude")
        self.env = {"HOME": self.home, "PATH": self.bin + ":/usr/bin:/bin", "TMPDIR": self.home, "GOOD": json.dumps(GOOD), "ANTHROPIC_API_KEY": "x",
                    "CLAUDE_CODE_SESSION_ID": "parent", "CMUX_SURFACE_ID": "parent", "CLAUDE_CONFIG_DIR": "/tmp/other"}

    def cli(self, name):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(FAKE)
        os.chmod(path, 0o755)

    def run_it(self, *args, **env):
        return subprocess.run([os.path.join(SCRIPTS, "claude-run.sh"), *args], env={**self.env, **env}, capture_output=True, text=True, timeout=60)

    def read(self, name):
        with open(os.path.join(self.home, name)) as f:
            return f.read()

    def flag(self, name):
        args = self.read("args").split("\n")
        return args[args.index(name) + 1] if name in args else None

    def out(self, r):
        path = r.stdout.strip().splitlines()[-1]
        self.assertTrue(path.startswith("OUT="), r.stdout + r.stderr)
        with open(path[4:]) as f:
            return f.read()

    def test_classes(self):
        for args, model, effort, perm in (
                (["commit"], "claude-haiku-5-5", "low", "dontAsk"), (["review"], "claude-sonnet-5-6", "high", "dontAsk"),
                (["hardest"], "claude-opus-5-6", "high", "dontAsk"), (["hardest", "--escalate"], "claude-opus-5-6", "max", "dontAsk"),
                (["review", "--escalate"], "claude-opus-5-6", "high", "dontAsk"), (["implement"], "claude-sonnet-5-6", "high", "acceptEdits"),
                (["explore", "--write", "--effort", "low"], "claude-sonnet-5-6", "low", "acceptEdits")):
            r = self.run_it(*args, "x")
            self.assertEqual((self.flag("--model"), self.flag("--effort"), self.flag("--permission-mode")), (model, effort, perm), args)
            self.assertEqual((r.returncode, self.out(r)), (0, "fine\n"))

    def test_tools(self):
        self.run_it("review", "x")
        self.assertEqual(self.flag("--tools"), "Read,Glob,Grep")
        self.run_it("review", "--web", "x")
        self.assertEqual(self.flag("--tools"), "Read,Glob,Grep,WebSearch,WebFetch")
        self.assertEqual(self.flag("--allowedTools"), "WebSearch,WebFetch")
        self.run_it("review", "--no-tools", "x")
        self.assertEqual(self.flag("--tools"), "")
        for bad in (["implement", "--no-tools"], ["review", "--no-tools", "--web"], ["review", "--write", "--no-tools"]):
            self.assertEqual(self.run_it(*bad, "x").returncode, 2, bad)

    def test_prompt_goes_in_on_stdin_and_the_parent_stays_out(self):
        folder = os.path.join(self.home, "my project")
        os.makedirs(folder)
        self.run_it("review", "-C", folder, "--", "--looks like a flag")
        self.assertEqual(self.read("prompt"), "--looks like a flag")
        self.assertEqual(self.read("pwd").strip(), folder)
        env = self.read("env")
        for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_SESSION_ID", "CMUX_SURFACE_ID"):
            self.assertNotIn(name + "=", env)
        self.assertIn("CLAUDE_CONFIG_DIR=/tmp/other", env)  # no --login: the login you are on

    def test_sessions(self):
        self.assertNotIn("SESSION=", self.run_it("review", "x").stdout)
        self.assertIn("--no-session-persistence", self.read("args"))
        self.assertIn(f"SESSION={SID}\nOUT=", self.run_it("review", "--session", "x").stdout)
        self.assertNotIn("--no-session-persistence", self.read("args"))
        self.assertIn(f"SESSION={SID}\nOUT=", self.run_it("review", "--resume", SID, "x").stdout)
        self.assertEqual(self.flag("--resume"), SID)
        self.assertNotIn("--allow-account-switch", self.read("args"))  # never by itself
        self.run_it("review", "--resume", SID, "--allow-account-switch", "x")
        self.assertIn("--allow-account-switch", self.read("args"))
        self.assertEqual(self.run_it("review", "--resume", "latest", "x").returncode, 2)

    def test_login(self):
        r = self.run_it("review", "--login", "side", "x")
        self.assertEqual(r.returncode, 2)
        self.assertIn("claude-side", r.stderr)
        self.cli("claude-side")
        self.assertEqual(self.run_it("review", "--login", "side", "x").returncode, 0)
        self.assertTrue(self.read("args").startswith("claude-side\n"))
        self.assertNotIn("CLAUDE_CONFIG_DIR=", self.read("env"))  # the launcher sets its own

    def test_budget(self):
        self.run_it("review", "x")
        self.assertEqual(self.flag("--max-budget-usd"), "20")
        self.run_it("review", "x", CLAUDE_RUN_BUDGET_USD="3.5")
        self.assertEqual(self.flag("--max-budget-usd"), "3.5")
        self.run_it("review", "--budget", "none", "x")
        self.assertIsNone(self.flag("--max-budget-usd"))
        self.assertEqual(self.run_it("review", "--budget", "lots", "x").returncode, 2)
        stopped = json.dumps({**GOOD, "subtype": "error_max_budget_usd", "is_error": True, "result": None, "total_cost_usd": 3.61})
        r = self.run_it("review", "--session", "x", FAKE_JSON=stopped, FAKE_EXIT="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("STOPPED at its budget: $3.61", self.out(r))
        self.assertIn(f"--resume {SID}", self.out(r))

    def test_failures_say_why(self):
        r = self.run_it("review", "x", FAKE_JSON="Invalid API key", FAKE_EXIT="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("claude auth status", self.out(r))
        r = self.run_it("review", "x", FAKE_JSON=json.dumps({"is_error": True, "subtype": "error_during_execution", "errors": ["no such session"]}))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no such session", self.out(r))

    def test_json(self):
        self.assertEqual(json.loads(self.out(self.run_it("review", "--json", "x")))["result"], "fine")

    def test_claude_missing(self):
        os.remove(os.path.join(self.bin, "claude"))
        r = self.run_it("review", "x")
        self.assertEqual((r.returncode, len(r.stderr.strip().splitlines())), (2, 1))
        self.assertIn("not installed", r.stderr)


@unittest.skipUnless(JQ, "needs jq")
class Guard(unittest.TestCase):
    def decide(self, command):
        r = subprocess.run([os.path.join(SCRIPTS, "claude-guard.sh")], input=command if command == "" else json.dumps({"tool_input": {"command": command}}),
                           capture_output=True, text=True, timeout=30, env={**os.environ, "PATH": os.path.dirname(JQ) + ":/usr/bin:/bin"})
        self.assertEqual(r.returncode, 0)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout else "allow"

    def test_guard(self):
        for command, want in (("claude -p 'x'", "deny"), ("cd /tmp && claude --model haiku --print x", "deny"), ("claude-side -p x", "deny"), ("~/.local/bin/claude -p x", "deny"),
                              ("CLAUDE_RAW=1 claude -p x", "allow"), ("claude mcp list", "allow"), ("/x/claude-run.sh review x", "allow"), ("", "allow")):
            self.assertEqual(self.decide(command), want, command)


if __name__ == "__main__":
    unittest.main()
