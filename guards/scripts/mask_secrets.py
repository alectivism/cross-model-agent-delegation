#!/usr/bin/env python3
"""Mask keys and passwords in a tool's output before the model reads it.

This is a post-tool hook, unlike the guards beside it: the command has already run. It masks
  1. well-known key formats (Anthropic, OpenAI, GitHub, AWS, Google, Slack, Stripe, JWTs, private keys, ...),
  2. the value after a name that says it is a secret: NAME_KEY=value, "apiKey": "value", --token value,
  3. passwords in scheme://user:password@host and in Authorization headers,
  4. the value of every secret-named variable in this process's environment, wherever it shows up.
Off by default: list "mask_secrets" under enabled_guards. Any error leaves the output unchanged.
"""

import functools
import json
import os
import re
import sys
from pathlib import Path

# BEGIN SETTINGS
SETTINGS = {
    "source_tag": "guards-v1.1.0",
    "load_user_config": True,
    "default_harness": "",
    "default_enabled": False,
    "mask_environment_values": True,
}
# END SETTINGS

NOTE = ("agent-guards masked what looks like a secret in this output. The real value is still where it was: "
        "do not write the mask into a file, and pass secrets between commands without printing them.")
# The model wrote these inputs itself, so their results hold nothing new to it.
OWN_TEXT = {"Edit", "MultiEdit", "NotebookEdit", "Write", "edit_file", "write_file"}

FORMATS = re.compile(
    r"(?:(?<![A-Za-z0-9_-])|(?<=\\[nrt]))(?:"
    r"sk-(?:ant|proj|svcacct|admin|or-v1)-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{32,}"
    r"|[sr]k_(?:live|test)_[A-Za-z0-9]{16,}|whsec_[A-Za-z0-9+/=]{20,}"
    r"|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_-]{20,}"
    r"|xox[abeprs]-[A-Za-z0-9-]{20,}|xapp-\d-[A-Za-z0-9-]{20,}"
    r"|A[KS]IA[0-9A-Z]{16}(?![0-9A-Za-z])|AIza[A-Za-z0-9_-]{35}|GOCSPX-[A-Za-z0-9_-]{20,}|ya29\.[A-Za-z0-9_-]{20,}"
    r"|npm_[A-Za-z0-9]{36}|pypi-[A-Za-z0-9_-]{50,}|hf_[A-Za-z0-9]{30,}|SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"
    r"|sbp_[a-f0-9]{40}|sb_secret_[A-Za-z0-9_-]{20,}|ntn_[A-Za-z0-9]{40,}|dop_v1_[a-f0-9]{64}|shpat_[a-f0-9]{32}"
    r"|(?:xai|pplx)-[A-Za-z0-9]{40,}|tvly-(?:dev-|prod-)?[A-Za-z0-9]{24,}|gsk_[A-Za-z0-9]{40,}|lin_api_[A-Za-z0-9]{32,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
)
PRIVATE_KEY = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----)"
    r"((?:(?!-----)(?:\\+[nrt]|[A-Za-z0-9+/=\s:,.|-]))*)"
)
HEADER = re.compile(
    r"\b(authorization\\*[\"']?\s{0,3}:\s{0,3}\\*[\"']?(?:(?:bearer|basic|token)\s+)?|bearer\s+)([A-Za-z0-9._~+/-]{16,}=*)", re.I)
URL_PASSWORD = re.compile(r"\b([a-z][a-z0-9+.-]{0,20}://)([^\s:/@\"'<>\\]*):([^\s/@\"'<>\\]+)@", re.I)

NAME = re.compile(r"(?<![A-Za-z0-9_.$-])(?:--)?[A-Za-z_][A-Za-z0-9_.-]{2,80}")
SUFFIX = re.compile(r"(?:_(?:V?\d+|BASE|LIVE|TEST|PROD|PRODUCTION|DEV|STAGING|OLD|NEW|VALUE|PRIMARY|SECONDARY))+$")
STRONG = re.compile(
    r"(?:^|_)(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD|PASSPHRASE|PASSCODE|CREDENTIALS?"
    r"|(?:SECRET|ACCESS|PRIVATE|ENCRYPTION|SIGNING|AUTH|SERVICE|SERVICE_ROLE|MASTER|LICENSE|DEPLOY)_?KEY)$"
    r"|_(?:PASS|PWD)$|(?:GITHUB|GH|GITLAB|AZURE|ADO|REPO)_PAT$")
WEAK = re.compile(r"_KEY$")
PASSWORD = re.compile(r"PASS|PWD")
NOT_SECRET = re.compile(
    r"PUBLIC|PUBLISHABLE|(?:^|_)ANON_"
    r"|(?:^|_)(?:NEXT|PREV|PAGE|PAGINATION|RESUME|SYNC|START|STARTING|CONTINUATION|CURSOR|CLIENT|CANCELLATION|CANCEL|DESIGN|CSRF|XSRF"
    r"|EOS|BOS|PAD|UNK|MASK|SEP|CLS|SPECIAL|STOP|MAX|MIN|PER)_?TOKEN$"
    r"|(?:^|_)(?:CACHE|PRIMARY|FOREIGN|SORT|PARTITION|IDEMPOTENCY|OBJECT|HOT|SHORTCUT|LOOKUP|INDEX|ROW|GROUP|ROUTING"
    r"|DEDUPE|STORAGE|QUERY|SITE|MAP|ITEM|FEATURE|ISSUE|PROJECT|TRANSLATION|MESSAGE|REGISTRY)_?KEY$")

PLACEHOLDER = re.compile(
    r"your|example|placeholder|change[-_ ]?(?:me|this)|replace|redacted|masked|dummy|fake|sample|insert|xxxx|\.\.\.|\*\*\*|…|[<>]|\{\{"
    r"|^(?:test|mock|demo|my|some|stub|invalid|wrong|expired)[-_ ]|^(?:abc123|123456)", re.I)
PLAIN = re.compile(
    r"(?:true|false|null|none|nil|undefined|unset|empty|missing|required|optional|enabled|disabled|default|yes|no"
    r"|string|str|text|bytes|password|passwd|passphrase|pass|pwd|secret|token|key|test|testing|postgres|root|admin|user|(.)\1*)$", re.I)
# Not the secret itself: $VAR, %VAR%, /path, ~/path, ./path, C:\path, op://, arn:, sha256-..., ^1.2.3
REFERENCE = re.compile(
    r"[$%@~/&*=]|\.{1,2}/|[A-Za-z]:\\|[a-z][a-z0-9+.-]*://|(?:arn|env|file|vault|sha\d+|md5)[:-]|projects/"
    r"|[\^v]?\d+\.\d+\.\d", re.I)
CODE = re.compile(r"[A-Za-z_]\w*(?:\??\.[A-Za-z_]\w*)+$")  # config.apiKey
HASH_OR_UUID = re.compile(
    r"(?:[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{56}|[0-9a-f]{64}|[0-9a-f]{96}|[0-9a-f]{128}"
    r"|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$", re.I)
RANDOM = re.compile(r"(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9]{16,}")
SEPARATOR = re.compile(r"(\\*[\"'])?[ \t]{0,4}(=>|:=|[:=])[ \t]{0,4}")
FLAG_SEPARATOR = re.compile(r"\\*[\"']\s*,\s*|=|[ \t]+")
QUOTE = re.compile(r"\\*[\"']")
ENV_WORD = re.compile(r"[^\s\"'`\\]+")
QUERY_WORD = re.compile(r"[^\s\"'\\&#]+")
WORD = re.compile(r"[^\s\"'`\\,;(){}\[\]<>|&]+")


@functools.lru_cache(maxsize=10000)
def name_strength(name):
    """2 for a name that says secret, 1 for some other ..._KEY, 0 for the rest."""
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name.lstrip("-"))
    words = SUFFIX.sub("", re.sub(r"[-.]", "_", words).upper())
    if NOT_SECRET.search(words):
        return 0, words
    return (2 if STRONG.search(words) else 1 if WEAK.search(words) else 0), words


def is_literal(value):
    return not (PLACEHOLDER.search(value) or PLAIN.match(value) or REFERENCE.match(value))


def mixed(value):
    return bool(re.search(r"\d", value) and re.search(r"[A-Za-z]", value))


def is_secret_value(name, value, style):
    """Whether `value`, found after `name`, is worth masking. style: env, quoted or bare."""
    strength, words = name_strength(name)
    if not strength or not is_literal(value) or value.upper().replace("-", "_") == words:
        return False
    if strength == 1:
        return bool(RANDOM.search(value)) and not HASH_OR_UUID.match(value)
    if value.isdigit():
        return bool(PASSWORD.search(words)) and len(value) >= 4
    if style == "env":
        return len(value) >= 6
    if style == "quoted":
        return len(value) >= 8 and mixed(value) and not re.search(r"\s", value)
    return len(value) >= 10 and mixed(value) and len(re.findall(r"\d", value)) >= 2 and not CODE.match(value)


def quoted_end(text, start, quote):
    """Where the string opened by `quote` ends: at its closing quote, or before the end of a string around it.

    A quote inside JSON inside JSON carries 1, 3, 7... backslashes.
    """
    depth = len(quote) - 1
    for found in re.compile(r"(\\*)([\"\n" + quote[-1] + "])").finditer(text, start):
        slashes = len(found[1])
        if found[2] == "\n" or found[2] != quote[-1] or slashes < depth:
            return found.start()
        if slashes % (2 * (depth + 1)) == depth:
            return found.end() - depth - 1
    return len(text)


def mask_named(text):
    out, done = [], 0
    for found in NAME.finditer(text):
        name = found[0]
        if found.start() < done or not name_strength(name)[0]:
            continue
        flag = name.startswith("--")
        separator = (FLAG_SEPARATOR if flag else SEPARATOR).match(text, found.end())
        if not separator:
            continue
        name_quote = None if flag else separator[1]
        start = separator.end()
        opening = QUOTE.match(text, start)
        env = not name_quote and separator[0] == "=" and name == name.upper()
        if opening:
            start = opening.end()
            end = quoted_end(text, start, opening[0])
            style = "env" if env else "quoted"
        else:
            query = found.start() > 0 and text[found.start() - 1] in "?&"
            word = (QUERY_WORD if query else ENV_WORD if env or flag else WORD).match(text, start)
            if not word:
                continue
            end = word.end()
            style = "env" if env else "quoted" if flag or query else "bare"
            if style == "bare" and text[end:end + 1] in tuple("([{"):  # a call or an index: code
                continue
        value = text[start:end]
        # A bare value after a quoted name is a JSON number, or code.
        if name_quote and not opening and not value.isdigit():
            continue
        if not is_secret_value(name, value, style):
            continue
        mask = "[masked secret]"
        if name_quote and not opening:
            mask = name_quote + mask + name_quote
        out.append(text[done:start] + mask)
        done = end
    return "".join(out) + text[done:]


def environment_values():
    found = {}
    if not SETTINGS["mask_environment_values"]:
        return []
    for name, value in os.environ.items():
        value = value.strip()
        if len(value) >= 12 and "\n" not in value and mixed(value) and is_secret_value(name, value, "env"):
            found[value] = found[json.dumps(value)[1:-1]] = name
    return sorted(found.items(), key=lambda item: -len(item[0]))


def mask_text(text, values=()):
    for value, name in values:
        if value in text:
            text = text.replace(value, "[masked " + re.sub(r"\W", "", name) + "]")

    def private_key(found):
        if not re.search(r"[A-Za-z0-9+/]{32}", found[2]):  # only talks about private keys
            return found[0]
        return found[1] + "[masked key]"

    def header(found):
        value = found[2]
        if not mixed(value) or not is_literal(value) or CODE.match(value):
            return found[0]
        return found[1] + "[masked secret]"

    def url(found):
        if found[2] == found[3] or not is_literal(found[3]):
            return found[0]
        return found[1] + found[2] + ":[masked secret]@"

    text = PRIVATE_KEY.sub(private_key, text)
    text = FORMATS.sub(
        lambda found: "[masked key]" if re.search(r"\d", found[0]) and not PLACEHOLDER.search(found[0]) else found[0], text)
    text = URL_PASSWORD.sub(url, text)
    text = HEADER.sub(header, text)
    return mask_named(text)


def mask(node, values=(), name=""):
    if isinstance(node, str):
        if name and is_secret_value(name, node, "quoted"):
            return "[masked secret]"
        return mask_text(node, values)
    if isinstance(node, list):
        return [mask(item, values) for item in node]
    if isinstance(node, dict):
        # Pictures and documents: their base64 text is data, and one changed character breaks them.
        if node.get("isImage") is True or node.get("type") in ("image", "audio", "base64", "pdf"):
            return node
        return {key: mask(item, values, key) for key, item in node.items()}
    return node


def enabled():
    if os.environ.get("AGENT_GUARDS_OFF") == "1" or os.environ.get("AGENT_GUARDS_MASK_SECRETS_OFF") == "1":
        return False
    config = {}
    if SETTINGS["load_user_config"]:
        path = os.environ.get("AGENT_GUARDS_CONFIG") or "~/.config/agent-guards/settings.json"
        try:
            config = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            pass
        config = config if isinstance(config, dict) else {}

    def listed(key):
        return isinstance(config.get(key), list) and "mask_secrets" in config[key]

    own = config.get("mask_secrets")
    if isinstance(own, dict) and isinstance(own.get("mask_environment_values"), bool):
        SETTINGS["mask_environment_values"] = own["mask_environment_values"]
    return not listed("disabled_guards") and (SETTINGS["default_enabled"] or listed("enabled_guards"))


def answer(harness, payload):
    """The hook's output, or None to leave the tool's output alone."""
    if harness == "agy":
        before = payload.get("result")
        if not isinstance(before, str) or (payload.get("toolCall") or {}).get("name") in OWN_TEXT:
            return None
    else:
        before = payload.get("tool_response")
        if before is None or payload.get("tool_name") in OWN_TEXT:
            return None
    after = mask(before, environment_values())
    if after == before:
        return None
    if harness == "agy":
        return {"overwriteResult": after + "\n\n" + NOTE}
    return {"hookSpecificOutput": {
        "hookEventName": "PostToolUse", "updatedToolOutput": after, "additionalContext": NOTE,
    }}


def main():
    harness = sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == "--harness" else SETTINGS["default_harness"]
    if harness not in ("claude", "agy"):
        return
    output = None
    try:
        if enabled():
            output = answer(harness, json.load(sys.stdin))
    except Exception:  # never cost the user a tool result
        output = None
    if output is not None:
        print(json.dumps(output))
    elif harness == "agy":
        print("{}")


if __name__ == "__main__":
    main()
