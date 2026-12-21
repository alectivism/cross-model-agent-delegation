#!/usr/bin/env python3
"""Guard against process kills based on broad searches."""

import ast
import re
import shlex

# BEGIN SETTINGS
SETTINGS = {
    "source_tag": "guards-v1.0.0",
    "product": "",
    "help_suffix": "",
    "load_user_config": True,
    "default_harness": "",
    "on_error": "none",
    "mention_override": True,
    "allow_inline_override": True,
}
# END SETTINGS

FIX = ("Stop only a PID you started (`kill <pid>`) or the port's listener: "
       "`lsof -tnP -iTCP:<port> -sTCP:LISTEN`.")

SHELLS = {"bash", "sh", "zsh"}
PYTHONS = {"python", "python3"}
LOOKUP = r"(?:sudo\s+)?(?:/[\w./-]+/)?(pgrep|ps|lsof)\b([^)`|;\n]*)"
KILL_WORD = r"(?<![\w-])(?<!docker )(?<!tmux )kill\b"
PYTHON_RUNNERS = {
    "call", "check_call", "check_output", "getoutput", "getstatusoutput",
    "popen", "Popen", "run", "system",
}


def parent_only(args):
    """Require a literal positive PID on a parent selector before any pattern."""
    for index, arg in enumerate(args):
        if arg == "--" or not arg.startswith("-"):
            break
        if arg == "-P":
            return index + 1 < len(args) and valid_pids(args[index + 1])
        if arg.startswith("-P"):
            return valid_pids(arg[2:])
    return False


def valid_pids(value):
    return re.fullmatch(r"[1-9]\d*(?:,[1-9]\d*)*", value) is not None


def python_kill(code):
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name = getattr(call.func, "attr", getattr(call.func, "id", None))
        if name not in PYTHON_RUNNERS:
            continue
        args = call.args[0] if call.args else next(
            (keyword.value for keyword in call.keywords if keyword.arg == "args"), None
        )
        try:
            value = ast.literal_eval(args)
        except (TypeError, ValueError, SyntaxError):
            continue
        if isinstance(value, str) and problems(value, depth=3):
            return True
        if isinstance(value, (list, tuple)) and value and all(isinstance(arg, str) for arg in value):
            found = []
            check_segment(list(value), found, depth=3)
            if found:
                return True
    return False


def risky_lookup(prog, args):
    """A process search whose result is not safe to kill."""
    return not (prog == "lsof" and re.search(r"(?:^|\s)-sTCP:LISTEN(?:\s|$)", args))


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


def _shell_substitution(source, start, depth, heredoc_spans):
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
            index = _shell_substitution(source, index, depth + 1, heredoc_spans)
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
                    index, marker, _ = _shell_word(source, index, depth + 1, heredoc_spans)
                    heredocs.append((marker, name == "<<-"))
                word_start = True
                continue
            if char == "\n" and heredocs:
                body_start = index + 1
                index, _ = _shell_heredocs(source, body_start, heredocs)
                heredoc_spans.append((body_start, index))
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


def _shell_word(source, start, depth, heredoc_spans):
    index = start
    quote = ""
    encoded = []
    substitutions = []
    while index < len(source):
        char = source[index]
        if char == "\\" and quote != "'":
            pair = source[index:index + 2]
            if pair != "\\\n":
                encoded.append(pair)
            index += 2
            continue
        if quote != "'" and (source.startswith("$(", index) or char == "`"):
            end = _shell_substitution(source, index, depth, heredoc_spans)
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
    heredoc_spans = []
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
                raw_parts = []
                cursor = start
                for body_start, body_end in heredoc_spans:
                    raw_parts.append(source[cursor:body_start])
                    cursor = body_end
                raw_parts.append(source[cursor:comment if comment is not None else index])
                raw = "".join(raw_parts)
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
            heredoc_spans.clear()
            words, redirects, substitutions = [], [], []
            redirect = ""
        elif char.isspace():
            index += 1
        else:
            try:
                index, word, nested = _shell_word(source, index, 0, heredoc_spans)
            except ValueError:
                # Recover at a separator so a malformed segment cannot hide a later one.
                boundary = _SHELL_SEPARATOR.search(source, index)
                index = boundary.start() if boundary else len(source)
                words, redirects, substitutions = [], [], []
                heredoc_spans.clear()
                continue
            substitutions.extend(nested)
            if not redirect:
                words.append(word)
            elif redirect.lstrip("0123456789") in {"<<", "<<-"}:
                redirects.append((word, redirect.endswith("-")))
            redirect = ""


_WRAPPER_OPTIONS = {
    "sudo": {"-u", "--user", "-g", "--group", "-h", "--host", "-D", "--chdir",
             "-C", "--close-from", "-p", "--prompt", "-R", "--chroot", "-T", "--command-timeout"},
    "env": {"-u", "--unset", "-C", "--chdir"},
    "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "time": {"-f", "--format", "-o", "--output"},
    "command": set(),
    "exec": {"-a"},
    "nohup": set(),
}
_PREFIXES = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "$"}


def unwrap(words):
    index = 0
    while index < len(words):
        word = words[index]
        name = word.rsplit("/", 1)[-1]
        if re.match(r"^[A-Za-z_]\w*=", word) or word in _PREFIXES:
            index += 1
            continue
        if name not in _WRAPPER_OPTIONS:
            break
        index += 1
        while index < len(words) and words[index].startswith("-") and words[index] != "-":
            option = words[index]
            index += 1
            if option == "--":
                break
            if name == "command" and option in {"-v", "-V"}:
                return []
            if option in _WRAPPER_OPTIONS[name]:
                index += 1
        if name == "timeout":
            index += 1
    return words[index:]


def harmless_signal(args):
    if not args:
        return False
    if args[0] in {"-0", "-l", "-L", "--list", "--table", "-s0", "--signal=0"}:
        return True
    return args[:2] in (["-s", "0"], ["--signal", "0"])


def check_segment(words, out, depth):
    words = unwrap(words)
    if not words:
        return
    prog = words[0].rsplit("/", 1)[-1]
    args = words[1:]
    if prog in ("pkill", "killall"):
        if prog == "pkill" and parent_only(args):
            return
        out.append("A process kill selects targets by name or pattern.")
    elif prog in SHELLS and "-c" in args:
        idx = args.index("-c")
        if idx + 1 < len(args) and depth < 3:
            out.extend(problems(args[idx + 1], depth + 1))
    elif prog in PYTHONS and "-c" in args and depth < 3:
        idx = args.index("-c")
        if idx + 1 < len(args) and python_kill(args[idx + 1]):
            out.append("Python runs a process kill with an unsafe target.")
    elif prog == "kill" and not harmless_signal(args) and ("-1" in args[1:] or args == ["-1"]):
        out.append("`kill -1` can signal every process the current user can signal.")


def check_lookups(cmd, out):
    for m in re.finditer(KILL_WORD + r"([^;\n|&]*?)(?:\$\(|`)\s*" + LOOKUP, cmd):
        if not harmless_signal(m.group(1).split()) and risky_lookup(m.group(2), m.group(3)):
            out.append("A process search supplies the PIDs for a kill.")
    for m in re.finditer(r"\b" + LOOKUP + r"(?:\|[^;\n|]*)*?\|\s*(?:xargs\b[^;\n]*?|while\b(?:(?!\bdone\b)[\s\S])*?)" + KILL_WORD + r"([^;\n|&]*)", cmd):
        if not harmless_signal(m.group(3).split()) and risky_lookup(m.group(1), m.group(2)):
            out.append("A process search supplies the PIDs for a kill.")
    names = set()
    for m in re.finditer(r"\b(\w+)=[\"']?(?:\$\(|`)\s*" + LOOKUP, cmd):
        if risky_lookup(m.group(2), m.group(3)):
            names.add(m.group(1))
    for m in re.finditer(r"\bfor\s+(\w+)\s+in\s+[\"']?(?:\$\(|`)\s*" + LOOKUP, cmd):
        if risky_lookup(m.group(2), m.group(3)):
            names.add(m.group(1))
    for name in names:
        if any(not harmless_signal(match[1].split()) for match in re.finditer(
            KILL_WORD + r"([^;\n|&]*?)\$\{?" + re.escape(name) + r"\b", cmd
        )):
            out.append("A process search supplies the PIDs for a kill.")


def problems(cmd, depth=0):
    out = []
    raw = []
    for words, separator, documents, substitutions, source in _shell_stages(cmd):
        check_segment(words, out, depth)
        raw.append(source + (separator or "\n"))
        if depth >= 3:
            continue
        for code in substitutions:
            out.extend(problems(code, depth + 1))
        unwrapped = unwrap(words)
        if unwrapped:
            program = unwrapped[0].rsplit("/", 1)[-1]
            for body in documents:
                if program in SHELLS:
                    out.extend(problems(body, depth + 1))
                elif program in PYTHONS and python_kill(body):
                    out.append("Python runs a process kill with an unsafe target.")
    check_lookups("".join(raw), out)
    return list(dict.fromkeys(out))


def evaluate(tool_name, tool_input, cwd, harness):
    if tool_name != "Bash":
        return "none", ""
    command = tool_input.get("command", "")
    if SETTINGS["allow_inline_override"] and re.match(r"^\s*PKILL_GUARD_OK=1(?:\s|$)", command):
        return "none", ""
    found = problems(command)
    if not found:
        return "none", ""
    reason = " ".join(found) + " " + FIX
    if SETTINGS["allow_inline_override"] and SETTINGS["mention_override"]:
        reason += " Prefix the command with PKILL_GUARD_OK=1 to override this check."
    return "deny", reason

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
