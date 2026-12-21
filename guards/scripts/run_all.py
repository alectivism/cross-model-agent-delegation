#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import time
from pathlib import Path


SHELL_GUARDS = (
    "secret_output_guard", "rm_guard", "git_push_guard",
    "pkill_guard", "git_attribution_guard",
)
_REQUIRED_ON_AGY = {"secret_output_guard", "rm_guard"}
_ERROR_REASON = "This check hit an internal error, so the command was not verified."


def _agy_required(payload):
    try:
        if json.loads(payload).get("toolCall", {}).get("name") != "run_command":
            return set()
    except (ValueError, AttributeError):
        return set()
    if os.environ.get("AGENT_GUARDS_OFF") == "1":
        return set()
    config_path = os.environ.get("AGENT_GUARDS_CONFIG") or "~/.config/agent-guards/settings.json"
    try:
        config = json.loads(Path(config_path).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        config = {}
    if not isinstance(config, dict):
        config = {}
    disabled = config.get("disabled_guards")
    required = set()
    for guard in _REQUIRED_ON_AGY:
        if isinstance(disabled, list) and guard in disabled:
            continue
        if os.environ.get("AGENT_GUARDS_" + guard.upper() + "_OFF") == "1":
            continue
        overrides = config.get(guard)
        if not isinstance(overrides, dict) or overrides.get("on_error") != "none":
            required.add(guard)
    return required


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "--harness":
        return
    harness = sys.argv[2]
    if harness not in ("claude", "codex", "agy"):
        return
    payload = sys.stdin.buffer.read()
    required = _agy_required(payload) if harness == "agy" else set()
    deadline = time.monotonic() + 14
    pending_ask = None
    for guard in SHELL_GUARDS:
        remaining = deadline - time.monotonic()
        try:
            if remaining <= 0:
                raise ValueError()
            result = subprocess.run(
                [sys.executable, str(Path(__file__).with_name(guard + ".py")),
                 "--harness", harness],
                input=payload, capture_output=True, timeout=remaining,
            )
            if result.returncode:
                raise ValueError()
            if not result.stdout and harness != "agy":
                continue
            output = json.loads(result.stdout)
            if harness == "agy":
                decision = output.get("decision")
                if decision not in ("allow", "deny") or (
                    decision == "deny" and not isinstance(output.get("reason"), str)
                ):
                    raise ValueError()
            else:
                decision = output.get("hookSpecificOutput", {}).get("permissionDecision")
            if decision == "deny":
                print(json.dumps(output))
                return
            if decision == "ask" and pending_ask is None:
                pending_ask = output
        except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
            if guard in required:
                print(json.dumps({"decision": "deny", "reason": _ERROR_REASON}))
                return
    if pending_ask is not None:
        print(json.dumps(pending_ask))
    elif harness == "agy":
        print(json.dumps({"decision": "allow"}))


if __name__ == "__main__":
    main()
