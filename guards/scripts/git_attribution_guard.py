#!/usr/bin/env python3
"""Check attribution and identity overrides on authoring commands."""

import os
import re
import shlex
import subprocess

# BEGIN SETTINGS
SETTINGS = {
    "source_tag": "guards-v1.0.0",
    "product": "",
    "help_suffix": "",
    "load_user_config": True,
    "default_harness": "",
    "on_error": "none",
    "default_enabled": False,
}
# END SETTINGS

AUTHORS = r"Claude|Anthropic|Codex|OpenAI|ChatGPT|GPT|Gemini|Antigravity"
ATTRIBUTION = re.compile(
    r"Co-?Authored-?By:[^\n]*(?:" + AUTHORS + r")\b"
    r"|Claude-Session:"
    r"|Generated with.{0,20}(?:Claude Code|Codex|Gemini|Antigravity)"
    r"|(?:noreply|claude)@" r"anthropic\.com"
    r"|(?:noreply|codex|chatgpt|gpt)@" r"openai\.com"
    r"|\U0001f916\s*Generated|https?://claude\.ai/code/session_",
    re.IGNORECASE,
)
CODE_SPANS = re.compile(r"(`+)(?:(?!\1)[\s\S])*?\1(?!`)")
GIT_AUTHORING = {"am", "cherry-pick", "commit", "merge", "rebase", "revert", "tag"}
GH_AUTHORING = {"pr", "release", "issue"}
GH_ACTIONS = {"create", "edit", "comment"}
WRAPPERS = {"command", "env", "exec", "nohup", "sudo", "time"}
GIT_VALUE_OPTIONS = {"--git-dir", "--work-tree", "--namespace", "--config-env"}
IDENTITY = re.compile(r"^GIT_(?:AUTHOR|COMMITTER)_(\w+)=(.*)$", re.DOTALL)


# Embedded in the shell guards so each can run on its own.
_SHELL_DEPTH = 20
_SHELL_REDIRECT = re.compile(r"(?:&>>?|[0-9]*(?:<<<|<<-|<<|<>|<\&|>>|>\&|>\||[<>]))")
_SHELL_SEPARATOR = re.compile(r"&&|\|\||\|&|;;&|;;|;&|[;&|()\n]")


def _shell_heredocs(source, index, heredocs):
    """Read pending here-documents after the command line ends."""
    bodies = []
    for marker, strip_tabs in heredocs:
        start = index
        while index < len(source):
            end = source.find("\n", index)
            end = len(source) if end < 0 else end
            line = source[index:end]
            if (line.lstrip("\t") if strip_tabs else line) == marker:
                bodies.append(source[start:index])
                index = min(end + 1, len(source))
                break
            index = min(end + 1, len(source))
        else:
            bodies.append(source[start:index])
    return index, bodies


def _shell_substitution(source, start, depth):
    """Return the closing offset for a command substitution."""
    if depth >= _SHELL_DEPTH:
        raise ValueError("Shell nesting exceeds the inspection limit")
    backtick = source[start] == "`"
    index = start + (2 if source.startswith("$(", start) else 1)
    quote = ""
    parens = 1
    word_start = True
    heredocs = []
    while index < len(source):
        char = source[index]
        if char == "\\" and quote != "'":
            if source[index:index + 2] != "\\\n":
                word_start = False
            index += 2
            continue
        if backtick and char == "`":
            return index
        if quote != "'" and (source.startswith("$(", index) or char == "`"):
            index = _shell_substitution(source, index, depth + 1)
            word_start = False
        elif char == quote:
            quote = ""
        elif not quote and char in "'\"":
            quote = char
            word_start = False
        elif not quote:
            if char == "#" and word_start:
                index = source.find("\n", index)
                if index < 0:
                    break
                continue
            operator = _SHELL_REDIRECT.match(source, index)
            if operator:
                index = operator.end()
                name = operator[0].lstrip("0123456789")
                if name in {"<<", "<<-"}:
                    while source[index:index + 1] in (" ", "\t"):
                        index += 1
                    index, marker, _ = _shell_word(source, index, depth + 1)
                    heredocs.append((marker, name == "<<-"))
                word_start = True
                continue
            if char == "\n" and heredocs:
                index, _ = _shell_heredocs(source, index + 1, heredocs)
                heredocs.clear()
                word_start = True
                continue
            if not backtick and char == "(":
                parens += 1
            elif not backtick and char == ")":
                parens -= 1
                if not parens:
                    return index
            word_start = char.isspace() or char in ";&|()<>"
        index += 1
    raise ValueError("Unclosed shell substitution")


def _shell_word(source, start, depth, windows_path=False):
    index = start
    quote = ""
    encoded = []
    substitutions = []
    while index < len(source):
        char = source[index]
        if char == "\\" and quote != "'":
            pair = source[index:index + 2]
            if pair != "\\\n":
                encoded.append("/" if windows_path else pair)
            if windows_path:
                index += 1
                continue
            index += 2
            continue
        if quote != "'" and (source.startswith("$(", index) or char == "`"):
            end = _shell_substitution(source, index, depth)
            opener = 1 if char == "`" else 2
            substitutions.append(source[index + opener:end])
            # Preserve an unresolved marker without exposing the inner words to shlex.
            encoded.append("$()")
            index = end + 1
            continue
        if char == quote:
            quote = ""
        elif not quote and char in "'\"":
            quote = char
        elif not quote and (char.isspace() or char in ";&|()<>"):
            break
        encoded.append(char)
        index += 1
    words = shlex.split("".join(encoded))
    return index, words[0] if words else "", substitutions


def _shell_stages(source):
    """Yield words, following separator, heredoc bodies, substitutions and raw text."""
    index = start = 0
    words, redirects, substitutions, pending, staged = [], [], [], [], []
    redirect = ""
    comment = None
    while index <= len(source):
        if source.startswith("\\\n", index):
            index += 2
            continue
        char = source[index:index + 1]
        operator = _SHELL_REDIRECT.match(source, index)
        separator = _SHELL_SEPARATOR.match(source, index)
        if char == "#":
            comment = index
            newline = source.find("\n", index)
            index = len(source) if newline < 0 else newline
            continue
        if operator:
            redirect = operator[0]
            index = operator.end()
        elif not char or separator:
            boundary = separator[0] if separator else ""
            documents = []
            if words or redirects or substitutions:
                raw = source[start:comment if comment is not None else index]
                staged.append((words, boundary, documents, substitutions, raw))
                pending.extend((documents, marker) for marker in redirects)
            if not char or boundary == "\n":
                if pending and char:
                    index, bodies = _shell_heredocs(source, index + 1, [item[1] for item in pending])
                    for (document, _), body in zip(pending, bodies):
                        document.append(body)
                elif char:
                    index += 1
                yield from staged
                staged, pending = [], []
            else:
                index = separator.end()
                if not pending:
                    yield from staged
                    staged = []
            if not char:
                break
            start = index
            comment = None
            words, redirects, substitutions = [], [], []
            redirect = ""
        elif char.isspace():
            index += 1
        else:
            try:
                index, word, nested = _shell_word(source, index, 0)
            except ValueError:
                # Recover at a separator so a malformed segment cannot hide a later one.
                boundary = _SHELL_SEPARATOR.search(source, index)
                index = boundary.start() if boundary else len(source)
                words, redirects, substitutions = [], [], []
                continue
            substitutions.extend(nested)
            if not redirect:
                words.append(word)
            elif redirect.lstrip("0123456789") in {"<<", "<<-"}:
                redirects.append((word, redirect.endswith("-")))
            redirect = ""


def _substitution_text(substitutions, depth=0):
    if depth >= _SHELL_DEPTH:
        return
    for code in substitutions:
        for words, _, documents, nested, _ in _shell_stages(code):
            yield " ".join(words)
            yield from documents
            yield from _substitution_text(nested, depth + 1)


def authoring_command(words, cwd):
    overrides = []
    while words:
        match = IDENTITY.fullmatch(words[0])
        if match:
            overrides.append((match[1].lower(), match[2]))
        elif not (
            os.path.basename(words[0]) in WRAPPERS or re.match(r"^[A-Za-z_]\w*=", words[0])
        ):
            break
        words = words[1:]
    if not words:
        return None
    program, *args = words
    program = os.path.basename(program)
    if program == "gh":
        if len(args) > 1 and args[0] in GH_AUTHORING and args[1] in GH_ACTIONS:
            return cwd, []
        return None
    if program != "git":
        return None

    options = iter(args)
    for word in options:
        if word == "-C":
            cwd = os.path.join(cwd, os.path.expanduser(next(options, "")))
        elif word == "-c":
            key, _, value = next(options, "").partition("=")
            if key.lower() in {"user.name", "user.email"}:
                overrides.append((key[5:].lower(), value))
        elif word in GIT_VALUE_OPTIONS:
            next(options, None)
        elif not word.startswith("-"):
            if word not in GIT_AUTHORING:
                return None
            break
    else:
        return None
    for word in options:
        if word == "--":
            break
        if word == "--author":
            overrides.append(("author", next(options, "")))
        elif word.startswith("--author="):
            overrides.append(("author", word.partition("=")[2]))
        elif word in {"-m", "-F", "--message", "--file", "--trailer"}:
            next(options, None)
    return cwd, overrides


def configured_value(cwd, key):
    result = subprocess.run(
        ["git", "-C", cwd, "config", "--get", "user." + key],
        capture_output=True, text=True, timeout=5, check=False,
    )
    return result.stdout.rstrip("\r\n") if result.returncode == 0 else None


def matches_identity(cwd, overrides):
    values = {key: configured_value(cwd, key) for key in ("name", "email")}
    for kind, value in overrides:
        if kind == "author":
            match = re.fullmatch(r"(.*?)\s*<([^<>]+)>", value)
            if not match or match[1] != values["name"] or match[2] != values["email"]:
                return False
        elif value != values.get(kind):
            return False
    return True


def evaluate(tool_name, tool_input, cwd, harness):
    if tool_name != "Bash":
        return "none", ""
    command = tool_input.get("command", "")
    for words, _, documents, substitutions, _ in _shell_stages(command):
        invocation = authoring_command(words, cwd)
        if invocation is None:
            continue
        text = "\n".join([" ".join(words), *documents, *_substitution_text(substitutions)])
        if ATTRIBUTION.search(CODE_SPANS.sub("", text)):
            return "deny", "Remove AI attribution from the commit, tag, pull request, or release text."
        repo, overrides = invocation
        if overrides and not matches_identity(repo, overrides):
            return "deny", "Remove the identity override or use the configured Git name and email."
    return "none", ""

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
