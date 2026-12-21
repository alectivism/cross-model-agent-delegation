#!/usr/bin/env python3
"""Check named source branches before a Git push."""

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
}
# END SETTINGS

PUSH_OPTIONS = {
    "-o", "--push-option", "--receive-pack", "--exec", "--recurse-submodules",
}
WRAPPERS = {"command", "env", "exec", "nohup", "sudo", "time"}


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


def git_invocation(words, cwd):
    index = 0
    while index < len(words):
        word = words[index]
        if not (os.path.basename(word) in WRAPPERS or re.match(r"^[A-Za-z_]\w*=", word)):
            break
        index += 1
    if index == len(words) or os.path.basename(words[index]) != "git":
        return None, []
    index += 1
    while index < len(words):
        option = words[index]
        if option == "-C" and index + 1 < len(words):
            cwd = os.path.join(cwd, os.path.expanduser(words[index + 1]))
        elif option in ("--git-dir", "--work-tree", "--namespace", "--config-env", "-c"):
            pass
        elif option.startswith("-"):
            index += 1
            continue
        else:
            return cwd, words[index:]
        index += 2
    return None, []


def push_refspecs(args):
    positionals = []
    remote_option = False
    args = iter(args)
    for word in args:
        if word in ("-d", "--delete"):
            return []
        if word == "--":
            positionals.extend(args)
            break
        if word.startswith("--repo=") or word == "--repo":
            remote_option = True
            if word == "--repo":
                next(args, None)
        elif word in PUSH_OPTIONS:
            next(args, None)
        elif not word.startswith("-"):
            positionals.append(word)
    refs = iter(positionals if remote_option else positionals[1:])
    targets = []
    for ref in refs:
        if ref == "tag":
            next(refs, None)
        else:
            targets.append(ref)
    return targets


def ref_exists(repo, ref):
    result = subprocess.run(
        ["git", "-C", repo, "show-ref", "--verify", "--quiet", ref],
        capture_output=True, timeout=5, check=False,
    )
    return result.returncode == 0


def tag_only(repo, target):
    return target.startswith("refs/tags/") or (
        not target.startswith("refs/")
        and ref_exists(repo, "refs/tags/" + target)
        and not ref_exists(repo, "refs/heads/" + target)
    )


def switched_branch(repo, action, args):
    if not args or "--" in args:
        return None
    create_options = {
        "checkout": {"-b", "-B"},
        "switch": {"-c", "-C", "--create", "--force-create"},
    }[action]
    option, equals, value = args[0].partition("=")
    if option in create_options:
        if equals and option.startswith("--") and len(args) <= 2:
            branch = value
        elif not equals and 2 <= len(args) <= 3:
            branch = args[1]
        else:
            return None
        if not branch or branch.startswith("-") or re.search(r"[$`*?\[{}]", branch):
            return None
        if option in {"-b", "-c", "--create"} and ref_exists(repo, "refs/heads/" + branch):
            return None
        result = subprocess.run(
            ["git", "-C", repo, "check-ref-format", "--branch", branch],
            capture_output=True, timeout=5, check=False,
        )
        return branch if result.returncode == 0 else None
    if len(args) == 1 and not args[0].startswith("-") and ref_exists(repo, "refs/heads/" + args[0]):
        return args[0]
    return None


def evaluate(tool_name, tool_input, cwd, harness):
    if tool_name != "Bash":
        return "none", ""
    command = tool_input.get("command", "")
    if "git" not in command or "push" not in command:
        return "none", ""
    return check_pushes(command, cwd, {}, 0)


def check_pushes(command, cwd, branch_overrides, depth):
    if depth >= _SHELL_DEPTH:
        return "none", ""
    tracking_separators = {"&&", ";", "\n"}
    for words, separator, _, substitutions, _ in _shell_stages(command):
        for nested in substitutions:
            decision, reason = check_pushes(nested, cwd, branch_overrides.copy(), depth + 1)
            if decision != "none":
                return decision, reason
        if not words:
            continue
        if words[0] == "cd" and separator in tracking_separators:
            args = words[2:] if words[1:2] == ["--"] else words[1:]
            if len(args) == 1 and args[0] != "-" and not re.search(r"[$`*?\[{}]", args[0]):
                destination = os.path.join(cwd, os.path.expanduser(args[0]))
                if os.path.isdir(destination):
                    cwd = os.path.realpath(destination)
            continue
        repo, invocation = git_invocation(words, cwd)
        if not invocation:
            continue
        action, *args = invocation
        repo = os.path.realpath(repo)
        if action in {"switch", "checkout"} and separator in tracking_separators:
            branch = switched_branch(repo, action, args)
            if branch:
                branch_overrides[repo] = branch
        if action != "push":
            continue
        targets = [ref.lstrip("+") for ref in push_refspecs(args) if ":" not in ref]
        if not targets:
            continue
        branch = branch_overrides.get(repo)
        if branch is None:
            result = subprocess.run(
                ["git", "-C", repo, "symbolic-ref", "--quiet", "--short", "HEAD"],
                capture_output=True, text=True, timeout=5, check=False,
            )
            if result.returncode != 0:
                continue
            branch = result.stdout.strip()
        if any(
            target not in (branch, "HEAD", "refs/heads/" + branch) and not tag_only(repo, target)
            for target in targets
        ):
            return "deny", (
                "This push names a source branch other than the checked-out branch. "
                "Switch to the source branch or use an explicit source:destination refspec."
            )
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
