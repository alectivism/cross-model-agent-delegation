#!/usr/bin/env python3
"""Block commands and tool reads that expose secret values."""
import fnmatch
import re
import shlex

# BEGIN SETTINGS
SETTINGS = {
    "source_tag": "guards-v1.0.0",
    "product": "",
    "help_suffix": "",
    "load_user_config": True,
    "default_harness": "",
    "on_error": "ask",
    "block_process_listings": True,
    "mention_override": True,
    "allow_inline_override": True,
    "redactor_command": "",
    "config_files": [
        "~/.codex/config.toml",
        "claude_desktop_config.json",
        "~/.claude.json",
        ".mcp.json",
    ],
}
# END SETTINGS

_SECRET_NAME = re.compile(
    r"(?:^|_)(?:TOKEN|SECRET|PASS(?:WORD|WD|PHRASE)?|APIKEY|KEY|"
    r"PRIVATE|CREDENTIALS?|COOKIE|SESSION|AUTH|XOX[PB])(?:_|$)",
    re.IGNORECASE,
)
_PRINTERS = set(
    "cat head tail less more bat nl base64 xxd od hexdump strings sort uniq "
    "diff grep rg sed awk jq yq type get-content gc cut".split()
)
_ENV_TEMPLATES = {
    name for variant in ("example", "sample", "template", "dist")
    for name in (f".env.{variant}", f"{variant}.env")
}
_SECRET_BASENAMES = {
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    ".netrc", "_netrc", ".npmrc", ".pypirc", ".git-credentials",
}
_SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx"}
_CREDENTIAL_JSON = re.compile(r"(?:credentials|service-account|serviceaccount).*\.json$")
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*=")
_VARIABLE = re.compile(r"\$(?:\{([A-Za-z_]\w*)[^}]*\}|([A-Za-z_]\w*))")


def _env_file(target):
    base = _basename(target).lower()
    return (base.endswith(".env") or base.startswith((".env.", ".env*"))) and base not in _ENV_TEMPLATES


def _secret_path(path, cwd, glob, search):
    base = _basename(path).lower()
    if not base or base in _ENV_TEMPLATES:
        return False
    config_names = set()
    for config in SETTINGS["config_files"]:
        config = config.replace("\\", "/")
        if config == "~/.claude.json":
            config_names.add(".claude.json")
        elif config == "~/.codex/config.toml":
            if ("/" + path.lower()).endswith("/.codex/config.toml"):
                return True
        elif "/" in config:
            configured = _resolved_path(config, cwd)
            if configured and configured == _resolved_path(path, cwd):
                return True
        else:
            config_names.add(config.lower())
    path = path.lower()
    if (
        _env_file(path)
        or base in _SECRET_BASENAMES or base in config_names or _CREDENTIAL_JSON.fullmatch(base)
        or any(base.endswith(suffix) for suffix in _SECRET_SUFFIXES)
        or path == ".aws/credentials" or path.endswith("/.aws/credentials")
    ):
        return True
    if not glob or not any(char in base for char in "*?["):
        return False
    if search:
        return base.startswith((
            ".env", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc",
            ".npmrc", ".pypirc", ".git-credentials", "credentials",
            "service-account", "serviceaccount", *config_names,
        ))
    examples = _SECRET_BASENAMES | config_names | {
        ".env", ".env.local", "private.pem", "private.key", "private.p12",
        "private.pfx", "credentials.json", "service-account.json", "serviceaccount.json",
    }
    return bool(base.strip("*?[]")) and any(fnmatch.fnmatchcase(example, base) for example in examples)


def _resolved_path(path, cwd):
    try:
        return (Path(cwd) / Path(path).expanduser()).resolve().as_posix()
    except (OSError, ValueError, RuntimeError):
        return None


def is_secret_file(target, cwd, glob=False, search=False, names_only=False):
    if not target:
        return False
    path = target.replace("\\", "/").rstrip("/")
    return any(
        candidate and _secret_path(candidate, cwd, glob, search)
        and not (names_only and _env_file(candidate))
        for candidate in (path, _resolved_path(path, cwd))
    )


_PROGRAM_OPTIONS = {
    "grep": {"-e", "--regexp"}, "rg": {"-e", "--regexp"},
    "sed": {"-e", "--expression"}, "awk": {"-e", "--source"},
    "jq": set(), "yq": {"--expression"},
}
_PROGRAM_FILES = {"-f", "--file", "--from-file"}
_GLOB_OPTIONS = {"-g", "--glob", "--iglob"}
_OTHER_OPTIONS = {
    "grep": dict.fromkeys("-A -B -C -m -D -d --after-context --before-context --context "
                         "--max-count --devices --directories --include --exclude --exclude-dir "
                         "--label --group-separator".split(), 1),
    "rg": dict.fromkeys("-A -B -C -m -t -T -r -E -j --after-context --before-context --context "
                       "--max-count --type --type-not --replace --encoding --threads "
                       "--max-depth --max-filesize --sort --sortr --color --colors --pre --pre-glob "
                       "--type-add --type-clear --path-separator --field-match-separator "
                       "--field-context-separator --context-separator --dfa-size-limit --regex-size-limit".split(), 1),
    "sed": {},
    "awk": dict.fromkeys(("-F", "-v", "--field-separator", "--assign"), 1),
    "jq": {"-L": 1, "--indent": 1, **dict.fromkeys(("--arg", "--argjson"), 2)},
    "yq": dict.fromkeys("-I -o -p --indent --output-format --input-format --front-matter".split(), 1),
}
_INPUT_FILE_OPTIONS = {
    "grep": {"--exclude-from"}, "rg": {"--ignore-file"},
    "jq": {"--rawfile", "--slurpfile", "--argfile"},
}
_SEARCH_SUMMARY_OPTIONS = {
    "-q", "--quiet", "--silent", "-c", "--count", "-l", "--files-with-matches",
}


def _printer_operands(program, args):
    """Return file operands, their indexes, include globs and output suppression."""
    if program not in _PROGRAM_OPTIONS:
        return args, set(range(len(args))), [], False
    operands, files, globs = [], [], []
    explicit_program = False
    summary = in_place = debug = False
    parse_options = True
    positional_args_start = len(args)
    index = 0
    while index < len(args):
        word = args[index]
        index += 1
        if parse_options and word == "--":
            parse_options = False
            continue
        if not parse_options or not word.startswith("-") or word == "-":
            operands.append((index - 1, word))
            continue
        if word == "--files" and program == "rg":
            explicit_program = True
        if program == "jq" and word in {"--args", "--jsonargs"}:
            positional_args_start = min(positional_args_start, index)
        option, equals, value = word.partition("=") if word.startswith("--") else (word, "", "")
        short = not word.startswith("--")
        while option:
            if short:
                option, value = option[:2], option[2:]
            if program in {"grep", "rg"} and option in _SEARCH_SUMMARY_OPTIONS:
                summary = True
            if program == "sed" and option == "--debug":
                debug = True
            if program == "sed" and option in {"-i", "--in-place"}:
                in_place = True
                if not (value or equals) and args[index:index + 1] == [""]:
                    index += 1
                break
            program_file = option in _PROGRAM_FILES
            expression = option in _PROGRAM_OPTIONS[program]
            include_glob = program == "rg" and option in _GLOB_OPTIONS
            input_file = option in _INPUT_FILE_OPTIONS.get(program, ())
            if program_file or expression:
                explicit_program = True
            extra = _OTHER_OPTIONS[program].get(option, 0)
            if program == "jq" and input_file:
                index += 1  # The variable name precedes the file operand.
            if program_file or expression or include_glob or input_file or extra:
                value_index = index - 1
                if not (value or equals) and index < len(args):
                    value, value_index = args[index], index
                    index += 1
                if program_file or input_file:
                    files.append((value_index, value))
                if include_glob and not value.startswith("!"):
                    globs.append(value)
                index += max(0, extra - 1)
                break
            option = "-" + value if short and value else ""
    if program == "yq" and operands and operands[0][1] in {"eval", "e", "eval-all", "ea"}:
        operands = operands[1:]
    implicit_yq_expression = program == "yq" and len(operands) == 1
    file_operands = operands if explicit_program or implicit_yq_expression else operands[1:]
    files.extend((position, path) for position, path in file_operands if position < positional_args_start)
    silent_edit = (
        in_place and not (explicit_program or debug) and bool(operands)
        and _silent_sed_edit(operands[0][1])
    )
    return [path for _, path in files], {position for position, _ in files}, globs, summary or silent_edit


def _silent_sed_edit(script):
    # Recognize edits without commands or flags that can print to a device or execute code.
    address = r"(?:[0-9]+|\$|/(?:[^/\\\n]|\\[^\n])*/)"
    field = r"(?:(?!(?P=delimiter))[^\\\n]|\\[^\n])*(?P=delimiter)"
    edit = re.compile(
        rf"[ \t]*(?:{address}(?:[ \t]*,[ \t]*{address})?[ \t]*!?[ \t]*)?"
        rf"(?:d|s(?P<delimiter>[^\\\n]){field}{field}[0-9giI]*)"
        r"[ \t]*(?P<separator>[;\n]|$)"
    )
    index = 0
    while index < len(script):
        match = edit.match(script, index)
        if match is None:
            return False
        index = match.end()
    return bool(script)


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


_GROUP_END = {"(": ")", "{": "}", "if": "fi", "while": "done", "until": "done", "for": "done"}
_GROUP_START = re.compile(r"\(|(?:\{|if|while|until)(?=\s)")


def _shell_group(source, start, opener, depth):
    if opener == "(":
        end = _shell_substitution(source, start, depth)
        return end, end + 1
    index = start + len(opener)
    closing = [_GROUP_END[opener]]
    command_start = True
    while index < len(source):
        char = source[index]
        if char.isspace() or char in ";&|()<>":
            if char in "\n;&|()":
                command_start = True
            index += 1
            continue
        if char == "#":
            index = source.find("\n", index)
            if index == -1:
                break
            continue
        end, _, _ = _shell_word(source, index, depth)
        token = source[index:end]
        if command_start:
            if token == closing[-1]:
                closing.pop()
                if not closing:
                    return index, end
            elif token in _GROUP_END:
                closing.append(_GROUP_END[token])
        command_start = command_start and token in {"if", "then", "else", "elif", "while", "until", "do", "{", "!"}
        index = end
    return None, None


def _shell_pipelines(source, depth=0):
    """Yield commands with redirects, substitutions and the following pipe operator."""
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
        group_end = None
        if not (redirect or case_pattern) and (not words or words in (["time"], ["time", "-p"])):
            opening = _GROUP_START.match(source, index)
            if opening:
                group_end, after_group = _shell_group(source, index, opening[0], depth)
        if group_end is not None:
            opener = opening[0]
            body = source[index + len(opener):group_end]
            if opener != "(" and opener != "{":
                body = opener + body
            words.extend(["<compound>", body])
            index = after_group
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
                pipeline.append((source[start:index], words, redirects, substitutions, boundary))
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
            program, _, _ = _stage(words)
            windows_path = _basename(program).lower() in {"type", "get-content", "gc"}
            end, word, nested = _shell_word(source, index, depth, windows_path)
            substitutions.extend((code, len(words), redirect) for code in nested)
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
    if program == "<compound>":
        return args[0]
    if program == "eval":
        return " ".join(args)
    if program in {"sh", "bash", "zsh"}:
        for index, option in enumerate(args[:-1]):
            if not option.startswith("-") or option == "--":
                break
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", option):
                return args[index + 1]
    return None


def _basename(word):
    return word.replace("\\", "/").rsplit("/", 1)[-1]


_WRAPPER_OPTIONS = {
    "sudo": {"-u", "--user", "-g", "--group", "-D", "--chdir"},
    "env": {"-u", "--unset", "-C", "--chdir"},
    "time": {"-f", "-o"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "nice": {"-n", "--adjustment"},
    "command": set(),
    "nohup": set(),
}


def _stage(words, cwd=None):
    index = 0
    while index < len(words):
        word = words[index]
        index += 1
        if _ASSIGNMENT.match(word):
            continue
        wrapper = _basename(word)
        if wrapper not in _WRAPPER_OPTIONS:
            return word, words[index:], cwd
        start = index
        while index < len(words) and words[index].startswith("-") and words[index] != "-":
            option = words[index]
            index += 1
            if option == "--":
                break
            if wrapper == "command" and option in {"-v", "-V"}:
                return "", [], cwd
            if wrapper == "env" and option.partition("=")[0] in {"-S", "--split-string", "--help", "--version"}:
                return word, words[start:], cwd
            name, separator, value = option.partition("=") if option.startswith("--") else (option[:2], "", option[2:])
            if name in _WRAPPER_OPTIONS[wrapper]:
                if not (separator or value) and index < len(words):
                    value = words[index]
                    index += 1
                if cwd is not None and (wrapper == "env" and name in {"-C", "--chdir"}
                                        or wrapper == "sudo" and name in {"-D", "--chdir"}):
                    cwd = _resolved_path(value, cwd) or cwd
        if wrapper == "timeout":
            index += 1  # The duration precedes the command.
        if wrapper == "env":
            if words[index:index + 1] == ["-"]:
                index += 1
            while index < len(words) and _ASSIGNMENT.match(words[index]):
                index += 1
            if index == len(words):
                return word, words[start:], cwd
    return "", [], cwd


def _names_only(command, args):
    if command == "cut":
        options = []
        words = iter(args)
        for word in words:
            if word == "--":
                break
            if word in ("-d", "-f"):
                word += next(words, "")
            if word.startswith("-") and word != "-":
                options.append(word)
        return sorted(options) == ["-d=", "-f1"]
    if command == "sed":
        if args[:1] == ["-E"]:
            args = args[1:]
        return args[:1] == ["s/=.*//"] and all(not arg.startswith("-") for arg in args[1:])
    if command == "awk":
        if args[:2] == ["-F", "="]:
            args = args[2:]
        elif args[:1] == ["-F="]:
            args = args[1:]
        else:
            return False
        return (bool(args) and bool(re.fullmatch(r"\{\s*print\s+\$1\s*\}", args[0]))
                and all(not arg.startswith("-") and "=" not in arg for arg in args[1:]))
    return False


def _environment_dump(command, args):
    if command == "env":
        args = iter(args)
        for arg in args:
            if arg in ("-u", "--unset", "-C", "--chdir"):
                next(args, None)
            elif arg.partition("=")[0] in ("-S", "--split-string", "--help", "--version"):
                return False
            elif arg != "--" and not arg.startswith("-") and not _ASSIGNMENT.match(arg):
                return False
        return True
    if command == "printenv":
        return all(arg.startswith("-") for arg in args) and not set(args) & {"--help", "--version"}
    if command == "export":
        return "-p" in args or not args
    if command in ("declare", "typeset"):
        flags = [arg[1:] for arg in args if re.fullmatch(r"-[A-Za-z]+", arg)]
        return any("p" in flag for flag in flags) or len(flags) + args.count("--") == len(args)
    return command == "set" and not args


def _secret_name(name):
    return name.upper() != "SSH_AUTH_SOCK" and _SECRET_NAME.search(name) is not None


def _secret_variable(raw):
    # Single-quoted strings, escaped characters and shell comments do not expand.
    expandable = []
    quote = ""
    index = 0
    while index < len(raw):
        char = raw[index]
        if char == "\\" and quote != "'":
            expandable.append(" ")
            index += 2
            continue
        if char == quote:
            quote = ""
        elif not quote and char in "\"'":
            quote = char
        elif quote != "'":
            expandable.append(char)
        index += 1
    return any(
        _secret_name(match.group(1) or match.group(2))
        and ":+" not in match.group(0)
        for match in _VARIABLE.finditer("".join(expandable))
    )


def _ps_options(args):
    formats, flags = [], []
    words = iter(args)
    for arg in words:
        if arg == "--format" or re.fullmatch(r"-?[aAxXeo]*o", arg):
            formats.append(next(words, ""))
            if not arg.startswith("-") and "e" in arg:
                flags.append(arg[:-1])  # BSD e still appends the environment.
        elif arg.startswith("--format="):
            formats.append(arg.partition("=")[2])
        elif re.match(r"^-[aAxXeo]*o.", arg):
            formats.append(arg.split("o", 1)[1])
        elif arg in {"-p", "-t", "-u", "-U"}:
            next(words, None)
        else:
            flags.append(arg)
    return formats, flags


def _process_environment(command, args):
    return command == "ps" and any(
        re.fullmatch(r"(?:-[a-zA-Z]*E[a-zA-Z]*|[a-zA-Z]*e[a-zA-Z]*)", arg)
        for arg in _ps_options(args)[1]
    )


def _process_listing(command, args):
    flags = "".join(arg[1:] for arg in args if arg.startswith("-") and not arg.startswith("--"))
    if command == "pgrep":
        return "f" in flags and ("a" in flags or "l" in flags)
    if command != "ps":
        return False
    formats, flags = _ps_options(args)
    if formats:
        return any(re.search(r"(?:^|[ ,])(?:args|command|cmd)(?:$|[ ,=|])", fmt) for fmt in formats)
    return any(
        re.fullmatch(r"-?[a-zA-Z]+", arg)
        and any(flag in arg for flag in ("efE" if arg.startswith("-") else "uvef"))
        for arg in flags
    )


def _manager_read(command, args):
    if command == "op":
        return (
            args[:1] == ["read"]
            or args[:2] == ["environment", "read"]
            or args[:2] in (["item", "get"], ["environment", "secret"]) and "--reveal" in args
        )
    return command == "security" and args[:1] == ["find-generic-password"] and any(
        re.fullmatch(r"-[agw]*w[agw]*", arg) for arg in args[1:]
    )


def _deny(reason):
    if SETTINGS["allow_inline_override"] and SETTINGS["mention_override"]:
        reason += " For a deliberate exception, prefix the command with ALLOW_SECRET_OUTPUT=1."
    return "deny", reason


_HIDDEN, _NAMES, _VALUES = range(3)
_TTY = re.compile(r"/dev/(?:stderr|tty|stdout|fd/\d+)")
_POWERSHELL_ENV = re.compile(
    r"(?:^|[;&|])\s*(?:get-childitem|gci|dir|ls)\s+"
    r"""(?:-(?:literal)?path\s+)?['"]?env:(?=[/\\\s'";|&]|$)""",
    re.IGNORECASE,
)
_POWERSHELL_PRINT = re.compile(
    r"(?:^|[;&|])\s*(?:write-output|echo)\s+[^;&|]*", re.IGNORECASE
)


def _windows_dump(program, args):
    program = program.lower().removesuffix(".exe")
    if program == "cmd":
        for index, option in enumerate(args):
            if option.lower() in {"/c", "//c"}:
                code = " ".join(args[index + 1:]).strip('"')
                return bool(re.search(r"(?:^|[&|])\s*@?set\s*(?=[&|]|$)", code, re.I))
        return False
    if program in {"powershell", "pwsh"}:
        for index, option in enumerate(args):
            if option.lower() in {"-c", "-command"}:
                args = args[index + 1:]
                break
        else:
            return False
    elif program not in {"get-childitem", "gci", "dir", "ls", "write-output", "echo"}:
        return False
    else:
        args = [program, *args]
    code = " ".join(args)
    return bool(_POWERSHELL_ENV.search(code)) or any(
        _secret_name(name)
        for match in _POWERSHELL_PRINT.finditer(code)
        for name in re.findall(r"\$env:([A-Za-z_]\w*)", match[0], re.IGNORECASE)
    )


def _output_routes(redirects, stdout, stderr, pipe_stderr):
    descriptors = {1: stdout, 2: stderr}
    for operator, target in redirects:
        match = re.fullmatch(r"(\d*)(&>>?|>&|>>|>\||>)", operator)
        if not match:
            continue
        fd, mode = match.groups()
        if mode == ">&" and (target.isdecimal() or target == "-"):
            visibility = descriptors.get(int(target), _HIDDEN) if target.isdecimal() else _HIDDEN
        elif target == "/dev/stdout":
            visibility = descriptors[1]
        elif target == "/dev/stderr":
            visibility = descriptors[2]
        elif target.startswith("/dev/fd/") and target[8:].isdecimal():
            visibility = descriptors.get(int(target[8:]), _VALUES)
        else:
            visibility = _VALUES if _TTY.fullmatch(target) else _HIDDEN
        if mode.startswith("&") or mode == ">&" and not fd and not (target.isdecimal() or target == "-"):
            descriptors[1] = descriptors[2] = visibility
        else:
            descriptors[int(fd or 1)] = visibility
    if pipe_stderr:
        descriptors[2] = descriptors[1]
    return descriptors[1], descriptors[2]


def _substitution_paths(source, depth):
    for pipeline in _shell_pipelines(source, depth):
        for _, words, _, substitutions, _ in pipeline:
            for word in words[1:]:
                yield word
                if word.startswith(("-name=", "-iname=")):
                    yield word.partition("=")[2]
            for nested, _, _ in substitutions:
                yield from _substitution_paths(nested, depth + 1)


def _inspect(command, cwd, depth=0, stdout=_VALUES, stderr=_VALUES):
    """Return a denial reason and how much of stdin can reach visible output."""
    if depth >= _SHELL_DEPTH:
        raise ValueError("Shell nesting exceeds the inspection limit")
    input_visibility = _HIDDEN
    for pipeline in _shell_pipelines(command, depth):
        pipe_output = stdout
        for raw, words, redirects, substitutions, boundary in reversed(pipeline):
            program_path, args, stage_cwd = _stage(words, cwd)
            program = _basename(program_path)
            out, err = _output_routes(redirects, pipe_output, stderr, boundary == "|&")
            names_only = _names_only(program, args)
            redactor = SETTINGS["redactor_command"]
            operands, positions, globs, silent = [], set(), [], False
            if program.lower() in _PRINTERS:
                operands, positions, globs, silent = _printer_operands(program, args)
            pipe_output = out
            if silent or program == "wc" or redactor and (
                program_path == redactor or program == redactor
            ):
                pipe_output = _HIDDEN
            elif names_only:
                pipe_output = min(out, _NAMES)
            elif program == "tee" and any(_TTY.fullmatch(arg) for arg in args):
                pipe_output = _VALUES
            code = _shell_code(program, args)
            if code is not None:
                reason, pipe_output = _inspect(code, stage_cwd, depth + 1, out, err)
                if reason:
                    return reason, _HIDDEN
            if any(operator.lstrip("0123456789") in {"<", "<>", "<<", "<<-", "<<<"}
                   for operator, _ in redirects):
                pipe_output = _HIDDEN
            first_arg = len(words) - len(args)
            environment_dump = _environment_dump(program, args)
            declarations = not environment_dump and program in {
                "export", "declare", "typeset", "local", "readonly",
            }
            for nested, word_index, redirect in substitutions:
                captured = redirect or (
                    (word_index < first_arg or declarations) and _ASSIGNMENT.match(words[word_index])
                )
                reason, _ = _inspect(nested, cwd, depth + 1, _HIDDEN if captured else out, err)
                if reason:
                    return reason, _HIDDEN
            if (out == _VALUES and environment_dump
                    or out and _windows_dump(program, args)):
                return ("This command prints environment values. List names with env | cut -d= -f1."), _HIDDEN
            if out and ((program == "printenv" and any(_secret_name(arg) for arg in args))
                        or (program in ("echo", "printf", "print") and _secret_variable(raw))):
                return ("This command would print the value of a variable whose name looks like a key or token. Check it is set with [ -n \"$NAME\" ] && echo set, or pass it straight to the command that needs it."), _HIDDEN
            paths = [path for operator, path in redirects if operator.lstrip("0123456789") in {"<", "<>"}]
            for nested, word_index, redirect in substitutions:
                if not redirect and word_index - first_arg in positions:
                    operands.extend(_substitution_paths(nested, depth + 1))
            # Keep checking explicit file reads that write to a file directly.
            direct_file_redirect = stdout and any(
                operator.startswith((">", "&>", "1>")) and ">&" not in operator and target != "/dev/null"
                for operator, target in redirects
            )
            if not silent and program != "wc" and (out or direct_file_redirect) and (
                any(is_secret_file(path, base_dir, glob=True, names_only=names_only or out == _NAMES)
                    for candidates, base_dir in ((paths, cwd), (operands, stage_cwd))
                    for path in candidates)
                or any(is_secret_file(glob, stage_cwd, glob=True, search=True) for glob in globs)
            ):
                return ("This command would print a file that can hold keys or passwords. Count its contents with wc, or pass the file to the program that needs it without printing it."), _HIDDEN
            if not (out or direct_file_redirect):
                continue
            if _manager_read(program, args):
                return ("This command would print a value from a password manager or keychain. Capture it in a variable (VAR=$(...)) and pass that to the command that needs it."), _HIDDEN
            if _process_environment(program, args) or (
                SETTINGS["block_process_listings"] and _process_listing(program, args)
            ):
                return ("This process listing can expose secrets. Use ps -axo pid,ppid,%cpu,%mem,comm."), _HIDDEN
            if program == "vercel" and args[:2] == ["project", "protection"]:
                return ("This command displays a project protection bypass secret."), _HIDDEN
        input_visibility = max(input_visibility, pipe_output)
    return "", input_visibility


def evaluate(tool_name, tool_input, cwd, harness):
    if tool_name == "Read" and is_secret_file(tool_input.get("file_path") or "", cwd):
        return _deny("This file can hold keys or passwords, so reading it would put them in the chat.")
    if tool_name == "Grep" and (
        is_secret_file(tool_input.get("path") or "", cwd, glob=True, search=True)
        or any(is_secret_file(glob, cwd, glob=True, search=True)
               for glob in (tool_input.get("glob") or "").split() if not glob.startswith("!"))
    ):
        return _deny("This search covers files that can hold keys or passwords, so matches would put them in the chat. Search other files.")
    if tool_name != "Bash":
        return "none", ""
    command = tool_input.get("command") or ""
    if SETTINGS["allow_inline_override"] and re.match(r"^\s*ALLOW_SECRET_OUTPUT=1(?:\s|$)", command):
        return "none", ""
    reason, _ = _inspect(command, cwd)
    return _deny(reason) if reason else ("none", "")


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
