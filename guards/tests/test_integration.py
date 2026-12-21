import ast
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
FIXTURES = Path(__file__).with_name("fixtures")
ASK_SUFFIX = " This needs a person's OK: ask the user, or they can run it themselves."


def region(source, name):
    return source.split("# BEGIN " + name + "\n", 1)[1].split("# END " + name, 1)[0]


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.config = self.home / "settings.json"
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith(("AGENT_GUARDS_", "GIT_"))
        }
        self.env.update(HOME=str(self.home), AGENT_GUARDS_CONFIG=str(self.config),
                        GIT_CONFIG_NOSYSTEM="1", USERPROFILE=str(self.home))

    def invoke(self, script, args, payload=""):
        process = subprocess.run(
            [sys.executable, str(script), *args], input=payload, text=True,
            capture_output=True, cwd=self.home, env=self.env, check=True,
        )
        self.assertEqual(process.stderr, "")
        return process.stdout.strip()

    def hook(self, script, harness, payload):
        args = ["--harness", harness] if harness else []
        output = self.invoke(SCRIPTS / (script + ".py"), args, payload)
        return json.loads(output) if output else None

    def fixture(self, name):
        return (FIXTURES / (name + ".json")).read_text()

    def test_harness_fixtures(self):
        for fixture in FIXTURES.glob("*.json"):
            harness = fixture.name.split("-")[0]
            with self.subTest(fixture=fixture.name):
                result = self.hook("secret_output_guard", harness, fixture.read_text())
                if harness == "agy":
                    self.assertEqual(set(result), {"decision", "reason"})
                    self.assertEqual(result["decision"], "deny")
                else:
                    self.assertEqual(set(result), {"hookSpecificOutput"})
                    output = result["hookSpecificOutput"]
                    self.assertEqual(set(output), {
                        "hookEventName", "permissionDecision", "permissionDecisionReason",
                    })
                    self.assertEqual(output["hookEventName"], "PreToolUse")
                    self.assertEqual(output["permissionDecision"], "deny")

    def test_codex_manifest_command_blocks_and_can_be_disabled(self):
        manifest = json.loads((ROOT / ".codex-plugin/plugin.json").read_text())
        hooks = json.loads((ROOT / manifest["hooks"]).read_text())["hooks"]["PreToolUse"]
        self.assertTrue(all(entry["matcher"] == "Bash" for entry in hooks))
        command = hooks[0]["hooks"][0]["command"]
        self.env["PLUGIN_ROOT"] = str(ROOT)
        for disabled in (False, True):
            if disabled:
                self.env["AGENT_GUARDS_OFF"] = "1"
            output = subprocess.run(
                ["/bin/sh", "-c", command], input=self.fixture("codex-bash"), text=True,
                capture_output=True, cwd=self.home, env=self.env, check=True,
            )
            self.assertEqual(output.stderr, "")
            if disabled:
                self.assertEqual(output.stdout, "")
            else:
                decision = json.loads(output.stdout)["hookSpecificOutput"]["permissionDecision"]
                self.assertEqual(decision, "deny")

    def test_agy_working_directory_precedence(self):
        work = self.home / "work"
        (work / "build").mkdir(parents=True)
        args = {"CommandLine": "rm -rf " + str(work / "build")}
        payload = {"toolCall": {"name": "run_command", "args": args}, "cwd": str(work)}
        self.assertEqual(self.hook("rm_guard", "agy", json.dumps(payload)),
                         {"decision": "allow"})
        args["cwd"] = str(self.home / "elsewhere")
        self.assertEqual(self.hook("rm_guard", "agy", json.dumps(payload))["decision"], "deny")
        args["Cwd"] = str(work)
        self.assertEqual(self.hook("rm_guard", "agy", json.dumps(payload)),
                         {"decision": "allow"})

    def test_adapter_decisions_and_exception(self):
        adapter = region((SCRIPTS / "rm_guard.py").read_text(), "ADAPTER")
        script = self.home / "probe.py"
        script.write_text(
            "SETTINGS = dict(load_user_config=False, product='', help_suffix='')\n"
            "def evaluate(tool_name, tool_input, cwd, harness):\n"
            "    return tool_input['command'], 'reason'\n" + adapter
        )
        for harness in ("claude", "codex", "agy"):
            for decision in ("none", "allow", "ask", "deny"):
                payload = ({"toolCall": {"name": "run_command",
                                         "args": {"CommandLine": decision}}}
                           if harness == "agy" else
                           {"tool_name": "Bash", "tool_input": {"command": decision}})
                with self.subTest(harness=harness, decision=decision):
                    output = self.invoke(script, ["--harness", harness], json.dumps(payload))
                    if harness == "claude" and decision != "none":
                        self.assertEqual(json.loads(output)["hookSpecificOutput"],
                                         {"hookEventName": "PreToolUse",
                                          "permissionDecision": decision,
                                          "permissionDecisionReason": "reason"})
                    elif harness == "codex" and decision in ("ask", "deny"):
                        self.assertEqual(json.loads(output)["hookSpecificOutput"],
                                         {"hookEventName": "PreToolUse",
                                          "permissionDecision": "deny",
                                          "permissionDecisionReason":
                                              "reason" + (ASK_SUFFIX if decision == "ask" else "")})
                    elif harness == "agy":
                        expected = {"decision": "allow"}
                        if decision in ("ask", "deny"):
                            expected = {"decision": "deny",
                                        "reason": "reason" + (ASK_SUFFIX if decision == "ask" else "")}
                        self.assertEqual(json.loads(output), expected)
                    else:
                        self.assertEqual(output, "")
            invalid = self.invoke(script, ["--harness", harness], "garbage")
            if harness == "agy":
                self.assertEqual(json.loads(invalid), {"decision": "allow"})
            else:
                self.assertEqual(invalid, "")
        self.assertEqual(self.invoke(script, [], "{}"), "")

    def test_evaluation_errors_and_invalid_payloads(self):
        reason = "This check hit an internal error, so the command was not verified."
        for script in ("secret_output_guard", "rm_guard"):
            for harness in ("claude", "codex", "agy"):
                payload = ({"toolCall": {"name": "run_command", "args": {"CommandLine": 42}}}
                           if harness == "agy" else
                           {"tool_name": "Bash", "tool_input": {"command": 42}})
                result = self.hook(script, harness, json.dumps(payload))
                if harness == "agy":
                    self.assertEqual(result, {"decision": "deny", "reason": reason + ASK_SUFFIX})
                else:
                    output = result["hookSpecificOutput"]
                    self.assertEqual(output["permissionDecision"], "ask" if harness == "claude" else "deny")
                    self.assertEqual(output["permissionDecisionReason"],
                                     reason if harness == "claude" else reason + ASK_SUFFIX)
            self.config.write_text(json.dumps({script: {"on_error": "none"}}))
            malformed = json.dumps({"tool_name": "Bash", "tool_input": {"command": 42}})
            self.assertIsNone(self.hook(script, "claude", malformed))
            self.config.unlink()
            self.assertIsNone(self.hook(script, "claude", "broken"))
            self.assertIsNone(self.hook(script, "claude", '{"tool_name": "Other"}'))
        self.config.write_text(json.dumps({
            "secret_output_guard": {"on_error": ["deny"], "config_files": [42]},
            "rm_guard": {"deadline_seconds": "wrong"},
        }))
        safe = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo clean; cat notes.txt; rm file"}})
        for script in ("secret_output_guard", "rm_guard", "pkill_guard"):
            self.assertIsNone(self.hook(script, "claude", safe))
        self.assertIsNone(self.hook("pkill_guard", "claude", malformed))
        self.config.write_text('{"pkill_guard": {"on_error": "deny"}}')
        result = self.hook("pkill_guard", "claude", malformed)["hookSpecificOutput"]
        self.assertEqual(result["permissionDecision"], "deny")
        self.assertEqual(result["permissionDecisionReason"], reason)

    def test_nested_evaluation_limit(self):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "eval " * 30 + "true"}})
        for script in ("secret_output_guard", "rm_guard"):
            with self.subTest(script=script):
                result = self.hook(script, "claude", payload)["hookSpecificOutput"]
                self.assertEqual(result["permissionDecision"], "ask")
                self.assertIn("internal error", result["permissionDecisionReason"])

    def test_agy_runner_guard_failures(self):
        spec = importlib.util.spec_from_file_location("run_all", SCRIPTS / "run_all.py")
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        payload = b'{"toolCall":{"name":"run_command","args":{"CommandLine":"echo safe"}}}'
        allow = {"decision": "allow"}
        deny = {"decision": "deny",
                "reason": "This check hit an internal error, so the command was not verified."}

        def run(failing, outcome, expected, times=None, data=payload):
            def fake_guard(args, **kwargs):
                if Path(args[1]).stem == failing:
                    if isinstance(outcome, Exception):
                        raise outcome
                    return outcome
                return subprocess.CompletedProcess(args, 0, b'{"decision":"allow"}')

            output = io.StringIO()
            with patch.dict(os.environ, self.env, clear=True), redirect_stdout(output), \
                    patch.object(sys, "argv", ["run_all", "--harness", "agy"]), \
                    patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))), \
                    patch.object(runner.time, "monotonic", side_effect=times, return_value=0), \
                    patch.object(runner.subprocess, "run", side_effect=fake_guard):
                runner.main()
            self.assertEqual(json.loads(output.getvalue()), expected)

        failures = [subprocess.CompletedProcess([], 1, b""), subprocess.TimeoutExpired([], 1)]
        failures.extend(subprocess.CompletedProcess([], 0, stdout)
                        for stdout in (b"", b"broken", b"[]", b"{}", b'{"decision":"deny"}'))
        for failure in failures:
            for guard in ("secret_output_guard", "rm_guard", "pkill_guard"):
                with self.subTest(guard=guard, failure=failure):
                    run(guard, failure, allow if guard == "pkill_guard" else deny)
        run("", None, deny, times=[0, 0, 15])
        run("", None, allow, times=[0, 0, 0, 15, 15, 15])
        self.config.write_text('{"rm_guard": {"on_error": "none"}}')
        run("rm_guard", failures[0], allow)
        self.config.write_text('{"disabled_guards": ["rm_guard"]}')
        run("rm_guard", failures[0], allow)
        self.config.write_text("{broken")
        run("", None, allow)
        run("rm_guard", failures[0], allow, data=b"broken")
        run("rm_guard", failures[0], allow, data=b'{"toolCall":{"name":"other"}}')

    def test_settings_switches(self):
        script = "secret_output_guard"
        payload = self.fixture("claude-bash")
        self.config.write_text(json.dumps({script: {"product": "Probe", "help_suffix": "Done."}}))
        result = self.hook(script, "claude", payload)
        reason = result["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertTrue(reason.startswith("Probe: "))
        self.assertTrue(reason.endswith(" Done."))
        self.config.write_text("{ broken")
        self.assertIsNotNone(self.hook(script, "claude", payload))
        for switch in ("AGENT_GUARDS_OFF", "AGENT_GUARDS_SECRET_OUTPUT_GUARD_OFF"):
            self.env[switch] = "1"
            self.assertIsNone(self.hook(script, "claude", payload))
            del self.env[switch]
        self.config.write_text(json.dumps({"disabled_guards": [script]}))
        self.assertIsNone(self.hook(script, "claude", payload))
        source = (SCRIPTS / (script + ".py")).read_text()
        settings_source = region(source, "SETTINGS")
        settings = ast.literal_eval(ast.parse(settings_source).body[0].value)
        settings["load_user_config"] = False
        copy = self.home / (script + ".py")
        copy.write_text(source.replace(settings_source, "SETTINGS = " + repr(settings) + "\n"))
        result = self.invoke(copy, ["--harness", "claude"], payload)
        self.assertEqual(json.loads(result)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_opt_in_and_runner(self):
        script = "git_attribution_guard"
        command = 'git commit -m "Generated with Codex"'
        payload = json.dumps({"toolCall": {"name": "run_command",
                                           "args": {"CommandLine": command}}})
        self.assertEqual(self.hook(script, "agy", payload), {"decision": "allow"})
        self.config.write_text(json.dumps({"enabled_guards": [script]}))
        direct = self.hook(script, "agy", payload)
        self.assertEqual(direct["decision"], "deny")
        self.assertEqual(self.hook("run_all", "agy", payload), direct)
        self.config.write_text(json.dumps({"disabled_guards": [script], "enabled_guards": [script]}))
        self.assertEqual(self.hook("run_all", "agy", payload), {"decision": "allow"})

    def test_shell_guards_after_comments_and_substitutions(self):
        subprocess.run(["git", "init", "-q", str(self.home)], check=True, env=self.env)
        subprocess.run(
            ["git", "-C", str(self.home), "symbolic-ref", "HEAD", "refs/heads/topic"],
            check=True, env=self.env,
        )
        self.config.write_text(json.dumps({"enabled_guards": ["git_attribution_guard"]}))
        shapes = (
            "# Don't treat this comment as shell syntax\n{command}",
            "echo ready # Don't treat this comment as shell syntax\n{command}",
            """git commit -m "$(cat <<'EOF'
Fix "don't close the subshell ) here"
EOF
)" && {command}""",
            """git commit -m "$(printf '%s' "$(echo "don't close early")")" && {command}""",
            """git commit -m "$(echo ready # Don't close on )
)" && {command}""",
        )
        cases = {
            "git_push_guard": "git push origin main",
            "git_attribution_guard": "git commit -m 'Co-Authored-By: Claude'",
            "pkill_guard": "pkill -f worker",
            "rm_guard": "rm -rf ~/.ssh",
            "secret_output_guard": "cat .env",
        }
        for script, blocked in cases.items():
            for shape in shapes:
                for command, expected in ((blocked, "deny"), ("echo harmless", None)):
                    with self.subTest(script=script, shape=shape, command=command):
                        payload = {"tool_name": "Bash",
                                   "tool_input": {"command": shape.format(command=command)}}
                        result = self.hook(script, "claude", json.dumps(payload))
                        decision = result["hookSpecificOutput"]["permissionDecision"] if result else None
                        self.assertEqual(decision, expected)
            payload = {"tool_name": "Bash", "tool_input": {"command": f"# {blocked}\necho harmless"}}
            with self.subTest(script=script, comment_only=True):
                self.assertIsNone(self.hook(script, "claude", json.dumps(payload)))

    def test_installer_preserves_groups_and_backs_up(self):
        path = self.home / "hooks.json"
        original = '{"other": {"PreToolUse": [{"matcher": "other"}]}}\n'
        path.write_text(original)
        installer = ROOT / "install/agy.py"
        for action in ("install", "install", "status"):
            self.assertEqual(self.invoke(installer, [action, "--hooks-file", str(path)]),
                             "installed")
        groups = json.loads(path.read_text())
        self.assertEqual(groups.pop("other"), json.loads(original)["other"])
        self.assertEqual(list(groups), ["agent-guards"])
        self.assertEqual(groups["agent-guards"]["PreToolUse"][0]["matcher"], "run_command")
        backups = list(self.home.glob("hooks.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), original)
        installed = path.read_text()
        self.assertEqual(self.invoke(installer, ["uninstall", "--hooks-file", str(path)]),
                         "not installed")
        self.assertEqual(json.loads(path.read_text()), json.loads(original))
        self.assertCountEqual([p.read_text() for p in self.home.glob("*.bak")],
                              [original, installed])

    def test_regions_are_portable(self):
        marketplace = json.loads((ROOT.parent / ".claude-plugin/marketplace.json").read_text())
        version, = (plugin["version"] for plugin in marketplace["plugins"]
                    if plugin["name"] == "agent-guards")
        adapters = set()
        scripts = sorted(SCRIPTS.glob("*_guard.py"))
        self.assertEqual(len(scripts), 6)
        for script in scripts:
            source = script.read_bytes()
            adapters.add(source.split(b"# BEGIN ADAPTER\n", 1)[1].split(b"# END ADAPTER", 1)[0])
            module = ast.parse(region(source.decode(), "SETTINGS"))
            self.assertEqual(len(module.body), 1)
            assignment = module.body[0]
            self.assertIsInstance(assignment, ast.Assign)
            self.assertEqual([target.id for target in assignment.targets], ["SETTINGS"])
            settings = ast.literal_eval(assignment.value)
            self.assertEqual(ast.literal_eval(repr(settings)), settings)
            self.assertEqual(settings["source_tag"], f"guards-v{version}")
            self.assertEqual(settings["on_error"], "ask" if script.stem in (
                "secret_output_guard", "rm_guard"
            ) else "none")
            self.assertEqual(settings["product"], "")
            self.assertEqual(settings["help_suffix"], "")
            self.assertIs(settings["load_user_config"], True)
        self.assertEqual(len(adapters), 1)

    def test_no_private_identifiers(self):
        patterns = [r"[/]Users/", r"[/]home/[\w.-]+", r"C:[\\]+Users[\\]+",
                    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"]
        extra = os.environ.get("AGENT_GUARDS_PRIVATE_TERMS", "").split(",")
        patterns.extend(re.escape(term.strip()) for term in extra if term.strip())
        private = re.compile("|".join(patterns), re.IGNORECASE)
        for path in ROOT.rglob("*"):
            # Manifests carry the public author block and README links to the
            # public repo; both are checked by hand before release.
            if (path.is_file() and "__pycache__" not in path.parts
                    and not path.name.startswith(".env")
                    and path.name not in ("plugin.json", "README.md")):
                if private.search(path.read_text(encoding="utf-8")):
                    self.fail(f"Private identifier in {path.relative_to(ROOT)}")


if __name__ == "__main__":
    unittest.main()
