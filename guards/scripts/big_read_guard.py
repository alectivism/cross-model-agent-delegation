#!/usr/bin/env python3
"""Ask for a scoped read or a summary of large text files."""
import codecs
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

try:
    import fcntl
except ImportError:
    fcntl = None

# BEGIN SETTINGS
SETTINGS = {
    "source_tag": "guards-v1.0.0",
    "product": "",
    "help_suffix": "",
    "load_user_config": True,
    "default_harness": "",
    "on_error": "none",
    "max_bytes": 65536,
    "retry_window_seconds": 0,
    "summarizer_agent": "",
    "state_dir": "",
}
# END SETTINGS

_SKIP_EXTENSIONS = set(
    ".pdf .ipynb .nb .png .jpg .jpeg .gif .webp .heic .heif .tiff .tif .bmp .svg .ico "
    ".docx .xlsx .pptx .doc .xls .xlsm .ppt .pages .numbers .key .rtf "
    ".odt .ods .odp .zip .gz .tgz .tar .7z .dmg .rar".split()
)

_SECRET_FILENAMES = {
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    ".netrc", "_netrc", ".npmrc", ".pypirc", ".git-credentials",
    "claude_desktop_config.json", ".claude.json", ".mcp.json",
}
_ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template", ".env.dist"}


def _is_secret_file(target):
    path = target.replace("\\", "/").lower()
    base = path.rsplit("/", 1)[-1]
    return (
        base in _SECRET_FILENAMES
        or base == ".env"
        or base.startswith(".env.") and base not in _ENV_TEMPLATES
        or base.endswith((".pem", ".key", ".p12", ".pfx"))
        or bool(re.fullmatch(r"(?:credentials|service-account|serviceaccount).*\.json", base))
        or any(path == suffix or path.endswith("/" + suffix)
               for suffix in (".aws/credentials", ".codex/config.toml"))
    )


def _is_text(sample):
    if sample.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        encoding = "utf-32"
    elif sample.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        return b"\0" not in sample
    # The sample can end mid-character. Keep that trailing fragment buffered.
    decoder = codecs.getincrementaldecoder(encoding)()
    return "\0" not in decoder.decode(sample, final=False)


def _consume_retry(path, session_id, window):
    where = Path(SETTINGS["state_dir"] or Path(__file__).resolve().parent / "state" / "big-read")
    where = where.expanduser()
    where.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = hashlib.sha256(json.dumps([session_id, str(path)]).encode()).hexdigest()
    if fcntl is None:
        return _update_markers(where, key, window)
    directory = os.open(where, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        return _update_markers(where, key, window)
    finally:
        os.close(directory)


def _update_markers(where, key, window):
    now = time.time()
    for marker in where.iterdir():
        if not re.fullmatch(r"[0-9a-f]{64}", marker.name):
            continue
        try:
            info = marker.lstat()
            if stat.S_ISREG(info.st_mode) and info.st_mtime < now - window:
                marker.unlink()
        except FileNotFoundError:
            continue
    marker = where / key
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        info = marker.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise OSError("Retry marker is not a regular file")
        marker.unlink()
        return True
    os.close(fd)
    return False


def evaluate(tool_name, tool_input, cwd, harness):
    if harness != "claude" or tool_name != "Read":
        return "none", ""
    target = tool_input.get("file_path")
    if not target or any(tool_input.get(field) is not None for field in ("offset", "limit")):
        return "none", ""

    try:
        path = (Path(cwd) / Path(target).expanduser()).resolve()
        if (path.suffix.lower() in _SKIP_EXTENSIONS
                or _is_secret_file(target) or _is_secret_file(str(path))):
            return "none", ""
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size <= SETTINGS["max_bytes"]:
            return "none", ""
        with path.open("rb") as stream:
            if not _is_text(stream.read(8192)):
                return "none", ""
        window = SETTINGS["retry_window_seconds"]
        if window > 0 and _consume_retry(path, tool_input.get("session_id") or "", window):
            return "none", ""
    except (OSError, RuntimeError, UnicodeError):
        return "none", ""

    agent = SETTINGS["summarizer_agent"]
    summary = "delegate to " + agent + " for a summary" if agent else "delegate a summary to a subagent"
    return "deny", (
        f"This unscoped read is {info.st_size:,} bytes. "
        f"Use Read with offset and limit, locate the relevant lines with Grep then read that range, or {summary}."
    )

# BEGIN ADAPTER
import json
import math
import os
import sys
from pathlib import Path


def _adapter_output(harness, decision, reason=""):
    if decision in ("deny", "ask") and harness != "claude":
        if decision == "ask":
            reason += " This needs a person's OK: ask the user, or they can run it themselves."
        decision = "deny"
    if harness == "agy":
        output = {"decision": "allow"}
        if decision == "deny":
            output = {"decision": "deny", "reason": reason}
        print(json.dumps(output))
    elif decision == "deny" or (harness == "claude" and decision in ("ask", "allow")):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
        }}))


def _user_config():
    path = os.environ.get("AGENT_GUARDS_CONFIG") or "~/.config/agent-guards/settings.json"
    try:
        with Path(path).expanduser().open(encoding="utf-8") as stream:
            config = json.load(stream)
        return config if isinstance(config, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _valid_override(key, value, default):
    if key == "on_error":
        return value in ("none", "ask", "deny")
    if type(default) in (int, float):
        return type(value) in (int, float) and 0 <= value <= sys.maxsize and math.isfinite(value)
    if type(value) is not type(default):
        return False
    return not isinstance(value, list) or all(isinstance(item, str) for item in value)


def _adapter_main():
    if len(sys.argv) == 3 and sys.argv[1] == "--harness":
        harness = sys.argv[2]
    elif len(sys.argv) == 1:
        harness = SETTINGS.get("default_harness", "")
    else:
        return
    if harness not in ("claude", "codex", "agy"):
        return
    try:
        _adapter_output(harness, *_adapter_decision(harness))
    except Exception:
        _adapter_output(harness, "none")


def _adapter_decision(harness):
    name = Path(__file__).stem
    if (os.environ.get("AGENT_GUARDS_OFF") == "1" or
            os.environ.get("AGENT_GUARDS_" + name.upper() + "_OFF") == "1"):
        return "none", ""
    config = _user_config() if SETTINGS["load_user_config"] else {}
    disabled = config.get("disabled_guards")
    enabled = config.get("enabled_guards")
    if isinstance(disabled, list) and name in disabled:
        return "none", ""
    if not SETTINGS.get("default_enabled", True):
        if not isinstance(enabled, list) or name not in enabled:
            return "none", ""
    overrides = config.get(name)
    if isinstance(overrides, dict):
        for key, value in overrides.items():
            if key in SETTINGS and key not in ("load_user_config", "default_enabled", "source_tag"):
                if _valid_override(key, value, SETTINGS[key]):
                    SETTINGS[key] = value

    payload = json.load(sys.stdin)
    if harness == "agy":
        call = payload.get("toolCall", {})
        if call.get("name") != "run_command":
            return "none", ""
        args = call.get("args", {})
        tool = "Bash"
        tool_input = {"command": args.get("CommandLine", "")}
        cwd = args.get("Cwd") or args.get("cwd") or payload.get("cwd")
    else:
        tool = payload["tool_name"]
        tool_input = dict(payload.get("tool_input", {}))
        tool_input["session_id"] = payload.get("session_id") or ""
        cwd = payload.get("cwd")

    if tool not in ("Bash", "Read", "Grep"):
        return "none", ""
    try:
        decision, reason = evaluate(tool, tool_input, cwd or os.getcwd(), harness)
    except Exception:
        return SETTINGS.get("on_error", "none"), (
            "This check hit an internal error, so the command was not verified."
        )
    if decision in ("deny", "ask"):
        if SETTINGS["product"]:
            reason = SETTINGS["product"] + ": " + reason
        if SETTINGS["help_suffix"]:
            reason += " " + SETTINGS["help_suffix"]
    return decision, reason


if __name__ == "__main__":
    _adapter_main()
# END ADAPTER
