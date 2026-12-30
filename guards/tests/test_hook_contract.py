"""Run every hook command exactly as it is registered, with the JSON its host sends, and check what comes back."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SECRET = "Zq7" + "hunter" + "Xw9"
BLOCKED = {  # one command each shell guard stops
    "secret_output_guard": "printenv",
    "rm_guard": "rm -rf ~/.ssh",
    "git_push_guard": "git push origin main",
    "pkill_guard": "pkill -f worker",
    "git_attribution_guard": "git commit -m 'Co-Authored-By: Claude'",
}


def claude(event, tool, tool_input, response=None):
    payload = {"session_id": "session-1", "transcript_path": "/tmp/session-1.jsonl", "cwd": "", "permission_mode": "default",
               "hook_event_name": event, "tool_name": tool, "tool_input": tool_input, "tool_use_id": "toolu_1"}
    return payload if response is None else {**payload, "tool_response": response, "duration_ms": 12}


def codex(command):
    return {"session_id": "session-1", "turn_id": "turn-1", "transcript_path": "/tmp/rollout-1.jsonl", "cwd": "",
            "model": "gpt-test", "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_use_id": "call-1", "tool_input": {"command": command}}


def agy(event, command, result=None):
    payload = {"toolCall": {"id": "call-1", "name": "run_command", "args": {
        "CommandLine": command, "WaitMsBeforeAsync": 5000, "toolSummary": "Run it"}}, "stepIdx": 5, "hookEventName": event,
        "cwd": "", "conversationId": "conversation-1", "workspacePaths": [""], "modelName": "gemini-test"}
    return payload if result is None else {**payload, "result": result, "error": ""}


class HookContractTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("AGENT_GUARDS_", "GIT_"))}
        self.env.update(HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1", CLAUDE_PLUGIN_ROOT=str(ROOT), PLUGIN_ROOT=str(ROOT))
        subprocess.run(["git", "init", "-q", str(self.home)], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.home), "symbolic-ref", "HEAD", "refs/heads/topic"], check=True, env=self.env)

    def enable(self, *guards):
        settings = self.home / ".config/agent-guards/settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({"enabled_guards": guards}))

    def run_hook(self, command, payload):
        payload = json.loads(json.dumps(payload).replace('"cwd": ""', '"cwd": ' + json.dumps(str(self.home))))
        done = subprocess.run(["/bin/sh", "-c", command], input=json.dumps(payload), text=True, capture_output=True,
                              cwd=self.home, env=self.env, timeout=30)
        self.assertEqual((done.returncode, done.stderr), (0, ""), command)
        return json.loads(done.stdout) if done.stdout else None

    def registered(self, name, event):
        """{script: (matcher, command)} from one hooks file."""
        groups = json.loads((ROOT / "hooks" / name).read_text())["hooks"][event]
        return {hook["command"].split("/scripts/")[1].split(".py")[0]: (group["matcher"], hook["command"])
                for group in groups for hook in group["hooks"]}

    def check_refusal(self, output, decisions=("deny",)):
        self.assertEqual(set(output), {"hookSpecificOutput"})
        output = output["hookSpecificOutput"]
        self.assertEqual(set(output), {"hookEventName", "permissionDecision", "permissionDecisionReason"})
        self.assertEqual(output["hookEventName"], "PreToolUse")
        self.assertIn(output["permissionDecision"], decisions)
        self.assertTrue(output["permissionDecisionReason"])

    def test_claude_before_a_tool(self):
        hooks = self.registered("hooks.json", "PreToolUse")
        self.assertEqual(set(hooks), {*BLOCKED, "big_read_guard"})
        big = self.home / "big.txt"
        big.write_text("line\n" * 20000)
        self.enable("git_attribution_guard")
        for script, (matcher, command) in hooks.items():
            with self.subTest(script=script):
                if "Bash" in matcher:
                    self.assertIsNone(self.run_hook(command, claude("PreToolUse", "Bash", {"command": "ls -la", "description": "List files"})))
                    self.check_refusal(self.run_hook(command, claude("PreToolUse", "Bash", {"command": BLOCKED[script]})), ("deny", "ask"))
                if "Read" in matcher:
                    path = big if script == "big_read_guard" else self.home / ".env"
                    self.assertIsNone(self.run_hook(command, claude("PreToolUse", "Read", {"file_path": str(self.home / "notes.txt")})))
                    self.check_refusal(self.run_hook(command, claude("PreToolUse", "Read", {"file_path": str(path)})))
                if "Grep" in matcher:
                    self.check_refusal(self.run_hook(command, claude("PreToolUse", "Grep", {"pattern": "=", "glob": ".env*"})))

    def test_claude_after_a_tool(self):
        (matcher, command), = self.registered("hooks.json", "PostToolUse").values()
        self.assertEqual(matcher, "*")
        responses = {
            "Bash": {"stdout": f"API_KEY={SECRET}", "stderr": "", "interrupted": False, "isImage": False},
            "Read": {"type": "text", "file": {"filePath": "/x/.env", "content": f"API_KEY={SECRET}", "numLines": 1, "startLine": 1}},
            "Grep": {"mode": "content", "numFiles": 0, "filenames": [], "content": f".env:1:API_KEY={SECRET}", "numLines": 1},
            "mcp__files__read": [{"type": "text", "text": f'{{"apiKey": "{SECRET}"}}'}],
        }
        for enabled in (False, True):
            if enabled:
                self.enable("mask_secrets")
            for tool, response in responses.items():
                with self.subTest(tool=tool, enabled=enabled):
                    output = self.run_hook(command, claude("PostToolUse", tool, {}, response))
                    if not enabled:
                        self.assertIsNone(output)
                        continue
                    self.assertEqual(set(output), {"hookSpecificOutput"})
                    output = output["hookSpecificOutput"]
                    self.assertEqual(set(output), {"hookEventName", "updatedToolOutput", "additionalContext"})
                    self.assertEqual(output["hookEventName"], "PostToolUse")
                    after = output["updatedToolOutput"]
                    self.assertEqual(json.dumps(after).replace("[masked secret]", SECRET), json.dumps(response))
        self.assertIsNone(self.run_hook(command, claude("PostToolUse", "Bash", {}, {"stdout": "clean", "stderr": ""})))

    def test_codex(self):
        hooks = self.registered("codex-hooks.json", "PreToolUse")
        self.assertEqual(set(hooks), set(BLOCKED))
        self.enable("git_attribution_guard")
        for script, (matcher, command) in hooks.items():
            with self.subTest(script=script):
                self.assertEqual(matcher, "Bash")
                self.assertIsNone(self.run_hook(command, codex("ls -la")))
                self.check_refusal(self.run_hook(command, codex(BLOCKED[script])))

    def test_agy(self):
        spec = importlib.util.spec_from_file_location("agy_installer", ROOT / "install/agy.py")
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        group = installer.registration()
        self.assertEqual(set(group), {"PreToolUse", "PostToolUse"})
        (before,), (after,) = group["PreToolUse"], group["PostToolUse"]
        self.assertEqual((before["matcher"], after["matcher"]), ("run_command", "*"))
        command = before["hooks"][0]["command"]
        self.enable("git_attribution_guard", "mask_secrets")
        self.assertEqual(self.run_hook(command, agy("PreToolUse", "ls -la")), {"decision": "allow"})
        for script, blocked in BLOCKED.items():
            with self.subTest(script=script):
                output = self.run_hook(command, agy("PreToolUse", blocked))
                self.assertEqual(set(output), {"decision", "reason"})
                self.assertEqual(output["decision"], "deny")
        command = after["hooks"][0]["command"]
        self.assertEqual(self.run_hook(command, agy("PostToolUse", "ls", "clean")), {})
        output = self.run_hook(command, agy("PostToolUse", "cat x", f"API_KEY={SECRET}\n"))
        self.assertEqual(set(output), {"overwriteResult"})
        self.assertNotIn(SECRET, output["overwriteResult"])


if __name__ == "__main__":
    unittest.main()
