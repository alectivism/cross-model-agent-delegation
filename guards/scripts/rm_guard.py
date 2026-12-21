"""Check shell commands that delete files."""

import fnmatch
import ntpath
import os
import re
import shlex
import stat
import time


# BEGIN SETTINGS
SETTINGS = {
    "source_tag": "guards-v1.0.0",
    "product": "",
    "help_suffix": "",
    "load_user_config": True,
    "default_harness": "",
    "on_error": "ask",
    "protected_action": "deny",
    "max_mb": 100,
    "max_files": 500,
    "deadline_seconds": 3,
    "extra_protected": [],
}
# END SETTINGS


ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
UNRESOLVED = re.compile(r"[$`]|%[A-Za-z_][A-Za-z0-9_]*%")
HOME_VAR = re.compile(r"\$\{HOME\}|\$HOME\b|\$USERPROFILE\b|%USERPROFILE%", re.I)
DELETE_COMMANDS = {"rm", "rmdir", "unlink", "trash", "remove-item", "ri", "rd", "del"}


def command_name(token):
    return ntpath.basename(token).lower().removesuffix(".exe")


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


_SHELL_PREFIXES = {"if", "then", "else", "elif", "fi", "while", "until",
                   "do", "done", "esac", "!", "{", "}"}


def _shell_pipelines(source, depth=0):
    """Yield pipelines of (raw command, words, redirects, substitutions)."""
    index = start = 0
    pipeline, words, redirects, substitutions, heredocs = [], [], [], [], []
    redirect = ""
    case_pattern = False
    while index <= len(source):
        if source.startswith("\\\n", index):
            index += 2
            continue
        char = source[index:index + 1]
        operator = _SHELL_REDIRECT.match(source, index)
        separator = _SHELL_SEPARATOR.match(source, index)
        if char == "(" and not (words or redirect or case_pattern):
            end = _shell_substitution(source, index, depth)
            words = ["<subshell>", source[index + 1:end]]
            index = end + 1
        elif operator:
            redirect = operator[0]
            index = operator.end()
        elif not char or separator or char == "#":
            boundary = separator[0] if separator else ""
            if case_pattern and boundary == ")":
                words = []
                substitutions = []
                case_pattern = False
            if words and words[0] == "case":
                case_pattern = boundary != ")"
                words = []
            if words and words[0] == "for":
                words = []
            if words or redirects or substitutions:
                pipeline.append((source[start:index], words, redirects, substitutions))
            if boundary not in {"|", "|&"} and pipeline:
                yield pipeline
                pipeline = []
            if not char:
                break
            words, redirects, substitutions = [], [], []
            redirect = ""
            if boundary in {";;", ";&", ";;&"}:
                case_pattern = True
            if char == "#":
                newline = source.find("\n", index)
                index = len(source) if newline < 0 else newline
            else:
                index = separator.end()
                if boundary == "\n" and heredocs:
                    index, _ = _shell_heredocs(source, index, heredocs)
                    heredocs.clear()
            start = index
        elif char.isspace():
            index += 1
        else:
            end, word, nested = _shell_word(source, index, depth)
            substitutions.extend(nested)
            if redirect:
                redirects.append((redirect, word))
                operator_name = redirect.lstrip("0123456789")
                if operator_name in {"<<", "<<-"}:
                    heredocs.append((word, operator_name == "<<-"))
                redirect = ""
            elif case_pattern and source[index:end] == "esac":
                case_pattern = False
            elif not words and word in _SHELL_PREFIXES and source[index:end] == word:
                start = end
            elif not case_pattern:
                words.append(word)
            index = end


def _shell_code(program, args):
    if program == "eval":
        return " ".join(args)
    if program in {"sh", "bash", "zsh"}:
        for index, option in enumerate(args[:-1]):
            if not option.startswith("-") or option == "--":
                break
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", option):
                return args[index + 1]
    return None


def unwrap(tokens, cwd):
    """Skip environment assignments and options belonging to command wrappers."""
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if ASSIGNMENT.match(token):
            index += 1
            continue
        name = command_name(token)
        if name not in {"sudo", "env", "command", "nohup", "time"}:
            break
        index += 1
        while index < len(tokens):
            option = tokens[index]
            if option == "--":
                index += 1
                break
            if not option.startswith("-"):
                break
            if name == "command" and option in {"-v", "-V"}:
                return [], cwd
            index += 1
            if (name, option) in {("env", "-C"), ("env", "--chdir"), ("sudo", "-D"), ("sudo", "--chdir")}:
                if index == len(tokens):
                    return [], cwd
                cwd = os.path.abspath(os.path.join(cwd, tokens[index]))
                index += 1
            elif option.startswith("--chdir=") and name in {"env", "sudo"}:
                cwd = os.path.abspath(os.path.join(cwd, option.partition("=")[2]))
            elif (name, option) in {
                ("sudo", "-u"), ("sudo", "--user"), ("sudo", "-g"), ("sudo", "--group"),
                ("env", "-u"), ("env", "--unset"), ("time", "-o"), ("time", "-f"),
            }:
                index += 1
    return tokens[index:], cwd


def delete_operands(name, args):
    recursive = False
    targets = []
    positional = False
    windows = name in {"remove-item", "ri", "rd", "del"} or any(
        option.lower() in {"-recurse", "/s"} for option in args
    )
    skip_value = False
    for arg in args:
        if skip_value:
            skip_value = False
        elif not positional and arg == "--":
            positional = True
        elif not positional and arg.startswith("-") and arg != "-":
            flag = arg.lower()
            recursive |= flag in {"--recursive", "-recurse"} or (
                not arg.startswith("--")
                and "r" in flag[1:] and set(flag[1:]) <= set("rfdviw")
            )
            skip_value = windows and flag in {"-filter", "-include", "-exclude"}
        elif not positional and windows and arg.lower() in {"/s", "/q", "/f", "/p", "/a"}:
            recursive |= arg.lower() == "/s"
        else:
            targets.append(arg.replace("\\", "/") if windows else arg)
    return recursive, targets


def find_deletions(args):
    roots = []
    index = 0
    while index < len(args):
        token = args[index]
        if token in {"-H", "-L", "-P", "-O0", "-O1", "-O2", "-O3", "--"}:
            index += 1
            continue
        if token.startswith("-") or token in {"!", "("}:
            break
        roots.append(token)
        index += 1
    roots = roots or ["."]
    while index < len(args):
        token = args[index]
        if token == "-delete":
            yield True, False, roots
        if token in {"-exec", "-execdir"}:
            end = index + 1
            while end < len(args) and args[end] not in {";", "+"}:
                end += 1
            command = args[index + 1:end]
            if command and command_name(command[0]) == "rm":
                _, targets = delete_operands("rm", command[1:])
                if any("{}" in target for target in targets) or (
                    token == "-execdir" and any(not os.path.isabs(target) for target in targets)
                ):
                    yield True, False, roots
                yield True, False, [target for target in targets if target != "{}"]
            index = end
        index += 1


def clean_deletions(args, cwd):
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "clean":
            break
        if arg == "-C" and index + 1 < len(args):
            cwd = os.path.abspath(os.path.join(cwd, args[index + 1]))
            index += 1
        elif arg == "-c":
            index += 1
        elif not arg.startswith("-"):
            return
        index += 1
    else:
        return
    flags = set()
    targets = []
    positional = False
    options = iter(args[index + 1:])
    for arg in options:
        if positional or not arg.startswith("-"):
            targets.append(arg)
        elif arg in {"--dry-run", "--interactive"}:
            return
        elif arg == "--":
            positional = True
        elif arg == "--exclude":
            next(options, None)
        elif not arg.startswith("--"):
            short_flags, exclude, pattern = arg[1:].partition("e")
            if set(short_flags) & {"n", "i"}:
                return
            flags.update(short_flags)
            if exclude and not pattern:
                next(options, None)
    if not targets or flags & {"x", "X", "d"} or any(
        os.path.abspath(os.path.join(cwd, expand_target(target))) == cwd for target in targets
    ):
        yield cwd, True, False, targets or ["."], True


def deletions(line, cwd, depth=0, prev_cwd=None):
    if depth >= _SHELL_DEPTH:
        raise ValueError("Shell nesting exceeds the inspection limit")
    line = re.sub(
        r"(?i)(?:[A-Z]:|%USERPROFILE%)(?:\\[^\s\"';&|()<>]*)",
        lambda match: match[0].replace("\\", "/"), line,
    )
    for _, tokens, _, substitutions in (
        stage for pipeline in _shell_pipelines(line, depth) for stage in pipeline
    ):
        for code in substitutions:
            yield from deletions(code, cwd, depth + 1, prev_cwd)
        tokens, command_cwd = unwrap(tokens, cwd)
        if not tokens:
            continue
        name = command_name(tokens[0])
        args = tokens[1:]
        code = _shell_code(name, args)
        if name == "<subshell>":
            yield from deletions(args[0], command_cwd, depth + 1, prev_cwd)
        elif code is not None:
            yield from deletions(code, command_cwd, depth + 1)
        elif name == "cd":
            options = iter(args)
            for operand in options:
                if operand == "--":
                    operand = next(options, "")
                    break
                if operand not in {"-L", "-P"}:
                    break
            else:
                operand = ""
            if operand == "-":
                if prev_cwd is not None:
                    cwd, prev_cwd = prev_cwd, cwd
            else:
                prev_cwd, cwd = cwd, os.path.abspath(
                    os.path.join(cwd, expand_target(operand or "~"))
                )
        elif name in DELETE_COMMANDS:
            recursive, targets = delete_operands(name, args)
            yield command_cwd, recursive, name == "trash", targets, False
        elif name == "find":
            for recursive, trash, targets in find_deletions(args):
                yield command_cwd, recursive, trash, targets, False
        elif name == "xargs":
            command = xargs_command(args)
            command, command_cwd = unwrap(command, command_cwd)
            if command and command_name(command[0]) == "rm":
                recursive, targets = delete_operands("rm", command[1:])
                yield command_cwd, recursive, False, targets + ["$unresolved"], False
        elif name == "git":
            yield from clean_deletions(args, command_cwd)


def xargs_command(args):
    value_flags = {"a", "d", "E", "I", "L", "n", "P", "s"}
    long_flags = {
        "--arg-file", "--delimiter", "--eof", "--replace", "--max-lines",
        "--max-args", "--max-procs", "--max-chars",
    }
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            return args[index + 1:]
        if not arg.startswith("-"):
            return args[index:]
        if arg in long_flags or (len(arg) == 2 and arg[1] in value_flags):
            index += 1
        index += 1
    return []


def expand_target(target):
    home = os.path.expanduser("~")
    profile = os.environ.get("USERPROFILE", home)
    target = HOME_VAR.sub(lambda match: profile if "profile" in match[0].lower() else home, target)
    return os.path.expanduser(target)


def under(path, root, separator=os.sep):
    return path == root or path.startswith(root.rstrip(separator) + separator)


def protected(path, recursive, trash, git_clean, single_file):
    home = os.path.expanduser("~")
    profile = os.environ.get("USERPROFILE") or home
    drive, remainder = ntpath.splitdrive(path)
    separator = "/" if drive else os.sep
    if drive:
        if remainder in {"", "/", "\\"}:
            return "deny"
        path = ntpath.normcase(ntpath.normpath(path)).replace("\\", "/")
        homes = {ntpath.normcase(ntpath.normpath(profile)).replace("\\", "/")}
    else:
        homes = {os.path.realpath(home), os.path.abspath(home)}
        if os.path.isabs(profile):
            homes.update({os.path.realpath(profile), os.path.abspath(profile)})
    for extra in SETTINGS["extra_protected"]:
        root = os.path.abspath(expand_target(extra))
        if fnmatch.fnmatchcase(path, root) or under(path, root):
            return "deny"
    if path == os.path.sep:
        return "deny"
    if not git_clean and (recursive or trash) and os.path.exists(os.path.join(path, ".git")):
        return "deny"
    for base in homes:
        if not under(path, base, separator):
            continue
        relative = path[len(base):].lstrip(separator).lower()
        parts = relative.split(separator)
        top = parts[0]
        if relative in {"", ".config", "documents", "desktop", "downloads", "dropbox",
                        "google drive", "box"} or top in {".ssh", ".gnupg", ".aws"}:
            return "deny"
        if len(parts) == 1 and top.startswith("onedrive"):
            return "deny"
        if top == "library":
            if parts[1:2] == ["cloudstorage"]:
                if len(parts) <= 3:
                    return "deny"
                break
            if parts[1:3] == ["mobile documents", "com~apple~clouddocs"]:
                if len(parts) == 3:
                    return "deny"
                break
            if single_file and len(parts) > 2 and parts[1] in {"caches", "logs"}:
                return "ask"
            return "deny"
    if ".git" in path.split(separator):
        parent, _, filename = path.rpartition(separator)
        if single_file and filename != ".git":
            if parent.split(separator)[-1] == ".git" and filename.endswith(".lock"):
                return "none"
            return "ask"
        return "deny"
    return "none"


def size_check(path, deadline):
    """Return the first limit hit, using a deadline shared across targets."""
    max_bytes = SETTINGS["max_mb"] * 1024 * 1024
    max_files = SETTINGS["max_files"]
    total = count = 0
    pending = [path]
    while pending:
        if time.monotonic() >= deadline:
            return "The delete targets could not be sized within the time limit."
        item = pending.pop()
        try:
            info = os.lstat(item)
        except FileNotFoundError:
            continue
        except OSError:
            return "A delete target could not be inspected."
        if stat.S_ISDIR(info.st_mode):
            try:
                with os.scandir(item) as entries:
                    for entry in entries:
                        if time.monotonic() >= deadline:
                            return "The delete targets could not be sized within the time limit."
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                            continue
                        count += 1
                        total += entry.stat(follow_symlinks=False).st_size
                        if count > max_files or total > max_bytes:
                            return "A recursive delete exceeds the configured size or file count limit."
            except OSError:
                return "A delete target could not be inspected."
        else:
            count += 1
            total += info.st_size
            if count > max_files or total > max_bytes:
                return "A recursive delete exceeds the configured size or file count limit."
    return ""


def evaluate(tool_name, tool_input, cwd, harness):
    if tool_name != "Bash":
        return "none", ""
    cwd = os.path.abspath(cwd)
    root = os.path.realpath(cwd)
    deadline = time.monotonic() + SETTINGS["deadline_seconds"]
    ask = ""
    for command_cwd, recursive, trash, targets, git_clean in deletions(tool_input.get("command", ""), cwd):
        for raw in targets:
            target = expand_target(raw)
            drive, _ = ntpath.splitdrive(target)
            literal = target if drive else os.path.abspath(os.path.join(command_cwd, target))
            resolved = literal if drive else os.path.realpath(literal)
            if git_clean and (
                resolved == os.path.realpath(command_cwd)
                or os.path.exists(os.path.join(resolved, ".git"))
            ):
                ask = ask or "Git clean removes untracked files from the working tree."
                continue
            paths = {literal, resolved}
            single_file = (
                len(targets) == 1 and not recursive and not trash
                and not any(char in target for char in "*?[") and not UNRESOLVED.search(target)
                and not any(os.path.isdir(path) for path in paths)
            )
            actions = {protected(path, recursive, trash, git_clean, single_file) for path in paths}
            if "deny" in actions:
                reason = "This targets a protected path in the home, system, credential, cloud-sync, or Git directories."
                if trash or SETTINGS["protected_action"] == "ask":
                    ask = reason
                    continue
                return "deny", reason
            if "ask" in actions:
                ask = ask or "This deletes a file in a protected Git, cache, or log directory."
            if recursive and (UNRESOLVED.search(target) or UNRESOLVED.search(command_cwd)):
                ask = ask or "Use a literal path so the delete target can be checked."
            elif recursive and (os.path.normpath(target) in {".", ".."} or any(c in target for c in "*?[")):
                ask = ask or "The recursive delete uses a broad path or wildcard."
            elif recursive and (drive or not under(resolved, root)):
                ask = ask or "The recursive delete targets a path outside the working directory."
            elif recursive and not ask:
                ask = size_check(literal, deadline)
    return ("ask", ask) if ask else ("none", "")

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
