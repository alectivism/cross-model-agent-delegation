"""codex-run.sh, agy-run.sh and grok-run.sh against fake CLIs: which flags reach the CLI, and what comes back.

No network and no real CLI. Each fake writes its arguments to a file and answers the way the real one does.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
JQ = shutil.which("jq")

CODEX = r"""#!/bin/sh
case "$1" in
  features) shift; shift
    for f in apps plugins remote_plugin computer_use browser_use shell_tool; do
      off=false; want=false
      for a in "$@"; do [ "$want" = true ] && [ "$a" = "$f" ] && off=true; [ "$a" = --disable ] && want=true || want=false; done
      if [ $off = true ]; then echo "$f stable false"; else echo "$f stable true"; fi
    done; [ -z "$FAKE_LEAKY" ] || echo "secret_browser stable true" ;;
  exec) printf '%s\n' "$@" > "$HOME/codex-args"; env > "$HOME/codex-env"
    while [ $# -gt 1 ]; do [ "$1" = -o ] && out="$2"; shift; done
    echo "fake answer" > "$out"
    echo '{"type":"thread.started","thread_id":"11111111-1111-1111-1111-111111111111"}'
    exit ${FAKE_EXIT:-0} ;;
esac
"""
AGY = r"""#!/bin/sh
printf '%s\n' "$@" > "$HOME/agy-args"; pwd > "$HOME/agy-pwd"; env > "$HOME/agy-env"
for a in "$@"; do [ "$a" = --add-dir ] && next=1 && continue; [ "$next" = 1 ] && lean="$a" && next=0; done
cat "${lean:-.}/.agents/agents/delegated-worker.md" > "$HOME/agy-agent"
good='{"status":"SUCCESS","response":"fine","conversation_id":"c1","usage":{"total_tokens":5}}'
echo "${FAKE_JSON:-$good}"
"""
GROK = r"""#!/bin/sh
case "$1" in --version) echo "grok ${FAKE_VERSION:-2.0.31} (x)"; exit 0 ;; models) echo "  * grok-4.7 (default)"; exit 0 ;; esac
n=$(cat "$HOME/grok-runs" 2>/dev/null || echo 0); echo $((n + 1)) > "$HOME/grok-runs"
printf '%s\n' "$@" > "$HOME/grok-args"; env > "$HOME/grok-env"
echo "{\"type\":\"result\",\"subtype\":\"success\",\"stopReason\":\"end_turn\",\"text\":\"${FAKE_TEXT:-fine}\"}"
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        os.makedirs(os.path.join(self.home, ".grok"))
        open(os.path.join(self.home, ".grok", "auth.json"), "w").close()
        for name, body in (("codex", CODEX), ("agy", AGY), ("grok", GROK)):
            self.cli(name, body)
        self.env = {"HOME": self.home, "PATH": self.bin + ":/usr/bin:/bin" + (":" + os.path.dirname(JQ) if JQ else ""),
                    "TMPDIR": self.home, "OPENAI_API_KEY": "x", "CODEX_MODEL": "gpt-9-test"}

    def cli(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(body)
        os.chmod(path, 0o755)

    def run_it(self, script, *args, **env):
        return subprocess.run([os.path.join(SCRIPTS, script), *args], env={**self.env, **env}, capture_output=True, text=True, timeout=60)

    def read(self, name):
        with open(os.path.join(self.home, name)) as f:
            return f.read()

    def args(self, cli):
        return self.read(cli + "-args").splitlines()

    def out(self, r):
        path = r.stdout.strip().splitlines()[-1]
        self.assertTrue(path.startswith("OUT="), r.stdout + r.stderr)
        with open(path[4:]) as f:
            return f.read()


class Help(Base):
    def test_help_starts_nothing(self):
        for script in ("codex-run.sh", "agy-run.sh", "grok-run.sh", "codex-models.sh", "doctor.sh"):
            r = self.run_it(script, "--help")
            self.assertEqual((r.returncode, r.stderr), (0, ""), script)
            self.assertTrue(r.stdout.startswith(script))
        self.assertEqual([f for f in os.listdir(self.home) if f.endswith("-args")], [])


class Codex(Base):
    def test_read_only_run_skips_the_git_check_and_a_write_run_does_not(self):
        self.assertEqual(self.out(self.run_it("codex-run.sh", "review", "look")), "fake answer\n")
        self.assertIn("--skip-git-repo-check", self.args("codex"))
        self.assertIn('approval_policy="never"', self.args("codex"))
        self.run_it("codex-run.sh", "implement", "change it")
        self.assertNotIn("--skip-git-repo-check", self.args("codex"))
        self.run_it("codex-run.sh", "review", "--write", "change it")
        self.assertNotIn("--skip-git-repo-check", self.args("codex"))

    def test_service_tier(self):
        for args, env, want in ((["commit", "x"], {}, "default"), (["commit", "--priority", "x"], {}, "priority"),
                                (["commit", "x"], {"CODEX_PRIORITY": "1"}, "priority"), (["commit", "--standard", "x"], {"CODEX_PRIORITY": "1"}, "default")):
            self.run_it("codex-run.sh", *args, **env)
            self.assertIn(f'service_tier="{want}"', self.args("codex"), (args, env))

    def test_headless_flags_and_no_api_key(self):
        self.run_it("codex-run.sh", "explore", "x")
        a = self.args("codex")
        for f in ("apps", "plugins", "remote_plugin", "computer_use", "browser_use"):
            self.assertEqual(a[a.index(f) - 1], "--disable")
        self.assertNotIn("OPENAI_API_KEY", self.read("codex-env"))

    def test_a_feature_that_stays_on_stops_the_run(self):
        r = self.run_it("codex-run.sh", "explore", "x", FAKE_LEAKY="1")
        self.assertEqual(r.returncode, 3)
        self.assertIn("nothing was sent", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "codex-args")))

    def test_prompt_that_starts_with_dashes(self):
        self.assertEqual(self.run_it("codex-run.sh", "explore", "--wat").returncode, 2)
        self.run_it("codex-run.sh", "explore", "--", "--wat")
        self.assertEqual(self.args("codex")[-2:], ["--", "--wat"])

    @unittest.skipUnless(JQ, "needs jq")
    def test_session_and_resume(self):
        sid = "11111111-1111-1111-1111-111111111111"
        self.assertIn(f"SESSION={sid}\nOUT=", self.run_it("codex-run.sh", "review", "--session", "x").stdout)
        self.run_it("codex-run.sh", "review", "--resume", sid, "again")
        self.assertEqual(self.args("codex")[-4:], ["resume", sid, "--", "again"])
        self.assertIn("--skip-git-repo-check", self.args("codex"))

    def test_failed_run_still_names_out(self):
        r = self.run_it("codex-run.sh", "review", "x", FAKE_EXIT="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("OUT=", r.stdout)

    def test_native_binary_behind_the_npm_launcher_answers_the_checks(self):
        pkg = os.path.join(self.home, "lib/@openai/codex")
        native = os.path.join(pkg, "node_modules/@openai/codex-test/vendor/any/bin")
        os.makedirs(native), os.makedirs(os.path.join(pkg, "bin"))
        os.rename(os.path.join(self.bin, "codex"), os.path.join(native, "codex"))
        with open(os.path.join(pkg, "bin/codex.js"), "w") as f:
            f.write('#!/bin/sh\necho "$1" >> "$HOME/launcher-calls"\nexec "%s/codex" "$@"\n' % native)
        os.chmod(os.path.join(pkg, "bin/codex.js"), 0o755)
        os.symlink(os.path.join(pkg, "bin/codex.js"), os.path.join(self.bin, "codex"))
        self.assertEqual(self.run_it("codex-run.sh", "review", "x").returncode, 0)
        self.assertEqual(self.read("launcher-calls"), "exec\n")

    def quota(self, used):
        import time
        folder = os.path.join(self.home, ".cache/cross-model-delegation")
        os.makedirs(folder, exist_ok=True)
        now = int(time.time())
        with open(os.path.join(folder, "quota-codex.json"), "w") as f:
            json.dump({"windows": [{"name": "7d", "used": used, "resets_at": now + 5 * 86400}], "observed_at": now, "checked_at": now}, f)

    def test_quota_gate(self):
        self.quota(80)
        self.assertEqual(self.run_it("codex-run.sh", "commit", "x").returncode, 0)  # off unless asked for
        os.remove(os.path.join(self.home, "codex-args"))
        r = self.run_it("codex-run.sh", "review", "x", CODEX_QUOTA_GATE="1")
        self.assertEqual((r.returncode, len(r.stderr.strip().splitlines())), (3, 1))
        self.assertIn("TIGHT (7d 80% used", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "codex-args")))
        self.assertEqual(self.run_it("codex-run.sh", "review", "x", CODEX_QUOTA_GATE="1", CODEX_ALLOW_TIGHT="1").returncode, 0)
        self.quota(10)
        self.assertEqual(self.run_it("codex-run.sh", "review", "x", CODEX_QUOTA_GATE="1").returncode, 0)


class Agy(Base):
    def model(self, *args):
        self.run_it("agy-run.sh", *args)
        a = self.args("agy")
        return a[a.index("--model") + 1]

    def test_models_and_escalation(self):
        self.assertEqual(self.model("review", "x"), "gemini-4-neon-medium")
        self.assertEqual(self.model("--escalate", "review", "x"), "gemini-4-neon-high")
        self.assertEqual(self.model("--escalate", "image", "x"), "gemini-4-neon-high")
        self.assertEqual(self.model("hardest", "x"), "gemini-4-carbon-high")
        self.assertEqual(self.model("--escalate", "--model", "any", "review", "x"), "any")

    def test_a_plain_run_has_no_shell_and_no_mcp(self):
        r = self.run_it("agy-run.sh", "review", "-starts with a dash")
        self.assertEqual(self.out(r), "fine\n")
        agent = self.read("agy-agent")
        self.assertIn("inheritMcp: false", agent)
        self.assertIn("inheritCustomizations: false", agent)
        self.assertNotIn("run_command", agent)
        a = self.args("agy")
        self.assertEqual(a[a.index("--agent") + 1], "delegated-worker")
        self.assertEqual(json.loads(a[a.index("--settings") + 1]), {"toolPermission": "request-review", "allowNonWorkspaceAccess": False})
        self.assertIn("--disable-slash-commands", a)
        self.assertEqual(a[-1], "--print=-starts with a dash")
        self.assertNotIn("OPENAI_API_KEY", self.read("agy-env"))
        self.assertFalse(os.path.exists(self.read("agy-pwd").strip()))  # the temp folder is gone again

    def test_a_folder_run_works_in_that_folder_and_leaves_no_agent_file_there(self):
        folder = os.path.join(self.home, "my project")
        os.makedirs(folder)
        self.run_it("agy-run.sh", "-C", folder, "task", "x")
        self.assertEqual(self.read("agy-pwd").strip(), folder)
        self.assertIn("run_command", self.read("agy-agent"))
        self.assertEqual(os.listdir(folder), [])

    def test_failure_says_why(self):
        r = self.run_it("agy-run.sh", "review", "x", FAKE_JSON='{"status":"ERROR","error":"not recognized"}')
        self.assertEqual(r.returncode, 1)
        self.assertIn("not recognized", self.out(r))


class Grok(Base):
    def tools(self):
        a = self.args("grok")
        return a[a.index("--tools") + 1].split(",")

    def test_read_only_tools_and_no_search(self):
        self.assertEqual(self.out(self.run_it("grok-run.sh", "review", "x")), "fine\n")
        self.assertEqual(self.tools(), ["read_file", "grep", "list_dir"])
        self.assertIn("--disable-web-search", self.args("grok"))
        self.assertNotIn("OPENAI_API_KEY", self.read("grok-env"))

    def test_search_tools_by_version(self):
        self.run_it("grok-run.sh", "research", "x")
        self.assertEqual(self.tools()[3:], ["web_fetch", "web_search", "XSearch"])
        self.assertNotIn("--disable-web-search", self.args("grok"))
        self.run_it("grok-run.sh", "--web", "review", "x")
        self.assertEqual(self.tools()[3:], ["web_search", "XSearch"])
        self.run_it("grok-run.sh", "research", "x", FAKE_VERSION="1.0.100")
        self.assertEqual(self.tools()[3:], ["web_fetch"])

    def test_a_run_without_search_fails_plainly(self):
        r = self.run_it("grok-run.sh", "research", "x", FAKE_TEXT="NO WEB SEARCH TOOL.")
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing was looked up", self.out(r))
        self.assertEqual(self.run_it("grok-run.sh", "review", "x", FAKE_TEXT="NO WEB SEARCH TOOL.").returncode, 0)

    def test_retries_when_the_background_service_does_not_start(self):
        self.cli("sleep", "#!/bin/sh\nexit 0\n")
        r = self.run_it("grok-run.sh", "review", "x", FAKE_TEXT="background service exited during startup")
        self.assertEqual(self.read("grok-runs").strip(), "3")
        self.assertEqual(r.stderr.count("trying again"), 2)


@unittest.skipUnless(JQ, "needs jq")
class Guard(Base):
    def test_guard(self):
        for command, want in (("codex exec 'x'", "deny"), ("cd /tmp && codex e x", "deny"), ("CODEX_RAW=1 codex exec x", ""), ("codex login status", ""), ("/x/codex-run.sh review x", ""), ("", "")):
            r = subprocess.run([os.path.join(SCRIPTS, "codex-guard.sh")], input=command and json.dumps({"tool_input": {"command": command}}), env=self.env,
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout else "", want, command)


if __name__ == "__main__":
    unittest.main()
