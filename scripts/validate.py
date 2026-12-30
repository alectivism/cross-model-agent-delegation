#!/usr/bin/env python3
"""Check this marketplace before a push: manifests, skills, versions, unsafe flags and leaked personal data.

  python3 scripts/validate.py          everything (exit 1 on any finding)
  python3 scripts/validate.py --leaks  only the scan for personal data and bypass flags

What it catches, each one a way an install breaks or a private setup leaks:
  1. SKILL.md or agent frontmatter that a strict YAML parser rejects. Codex then skips the whole plugin silently.
  2. A skill whose `name:` differs from its folder, a description over 1,024 characters or with angle brackets, or a
     top-level key that Anthropic's own checker refuses.
  3. A plugin folder no manifest lists, a manifest entry with no folder, or versions that disagree.
  4. A plugin without README.md.
  5. A file named in a SKILL.md (scripts/..., references/...) that the skill's own folder doesn't hold. Skills are also
     installed one at a time with `npx skills`, so a skill can't lean on files outside its folder.
  6. A script without its executable bit.
  7. Flags that turn off an agent's permission prompts or sandbox.
  8. Home folders, email addresses, keys, and ids from somebody's own machine.
"""
import glob
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLAUDE_ONLY = {"prompt-extras"}  # plugins built on Claude Code's own hooks and interface

BYPASS = re.compile(r"--dangerously-(?!bypass-hook-trust)[a-z-]+|--yolo\b|--full-auto\b|\bbypassPermissions\b|danger-full-access|--allow-dangerously[a-z-]*")
LEAKS = [
    ("home folder", re.compile(r"/Users/(?!you\b|me\b|name\b|example\b|runner\b|<)[A-Za-z][\w.-]*|/home/(?!you\b|me\b|user\b|name\b|example\b|runner\b|<)[a-z][\w.-]*")),
    ("email address", re.compile(r"\b[\w.+-]+@(?!example\.(?:com|org|net)\b|users\.noreply\.github\.com\b)[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|ai|dev|co|edu|gov)\b")),
    ("key", re.compile(r"\b(?:sk-(?:ant-|proj-)?[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|xox[abprs]-[\w-]{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{35})")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("session or tab id", re.compile(r"\b(?!0{8}|1{8}|a{8}|11111111|12345678|AAAAAAAA|BBBBBBBB|01234567)[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-9a-fA-F][0-9a-fA-F]{3}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")),
    ("tab ref from a real machine", re.compile(r"\bsurface:\d{4,}\b")),
]
# Lines that need an exception carry this marker and a reason: `leak-ok: <why>`.
OK = re.compile(r"\bleak-ok: \S+")

# What Anthropic's own checker (skill-creator's quick_validate.py) accepts; an upload to claude.ai can fail on other keys.
SKILL_KEYS = {"name", "description", "license", "allowed-tools", "metadata", "compatibility"}
problems = []


def add(text):
    problems.append(text)


def tracked():
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True, check=True).stdout
    return [p for p in out.splitlines() if os.path.isfile(os.path.join(ROOT, p))]


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def load(path):
    try:
        return json.loads(read(path))
    except (OSError, ValueError) as e:
        add(f"{path}: {e}")
        return {}


def frontmatter(path):
    import yaml
    text = read(path)
    if not text.startswith("---\n"):
        add(f"{path}: must start with '---' on line 1")
        return {}
    try:
        meta = yaml.safe_load(text.split("\n---", 1)[0][4:])
    except yaml.YAMLError as e:
        add(f"{path}: frontmatter is not valid YAML: {str(e).splitlines()[0]}")
        return {}
    if not isinstance(meta, dict):
        add(f"{path}: frontmatter is not a mapping")
        return {}
    for key in ("name", "description"):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            add(f"{path}: {key} is missing")
    if len(str(meta.get("description") or "")) > 1024:
        add(f"{path}: description is over 1,024 characters")
    if path.endswith("SKILL.md"):
        for key in sorted(set(meta) - SKILL_KEYS):
            add(f"{path}: the key '{key}' is not allowed, put it under 'metadata'")
        if re.search("[<>]", str(meta.get("description"))):
            add(f"{path}: no angle brackets in a description")
    return meta


def check_manifests():
    claude = load(".claude-plugin/marketplace.json")
    codex = load(".agents/plugins/marketplace.json")
    listed = {p["name"]: p for p in claude.get("plugins", [])}
    folders = {}
    for name, p in listed.items():
        src = os.path.normpath(p["source"])
        folders[name] = src
        for manifest in [m for m in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json") if os.path.exists(os.path.join(ROOT, src, m))] or [".claude-plugin/plugin.json"]:
            d = load(f"{src}/{manifest}")
            if d.get("name") != name:
                add(f"{src}/{manifest}: name is {d.get('name')!r}, the marketplace says {name!r}")
            if d.get("version") != p.get("version"):
                add(f"{src}/{manifest}: version {d.get('version')}, the marketplace says {p.get('version')}")
        if not os.path.exists(os.path.join(ROOT, src, "README.md")):
            add(f"{src}: no README.md")
    in_codex = {p["name"]: os.path.normpath(p["source"]["path"]) for p in codex.get("plugins", [])}
    for name in sorted(set(listed) - set(in_codex) - CLAUDE_ONLY):
        add(f".agents/plugins/marketplace.json: {name} is missing")
    for name, src in in_codex.items():
        if folders.get(name) != src:
            add(f".agents/plugins/marketplace.json: {name} points at {src}, not {folders.get(name)}")
        if name in CLAUDE_ONLY:
            add(f".agents/plugins/marketplace.json: {name} works only in Claude Code")
    for path in glob.glob(os.path.join(ROOT, "*/.claude-plugin/plugin.json")):
        src = os.path.relpath(os.path.dirname(os.path.dirname(path)), ROOT)
        if src not in folders.values():
            add(f"{src}: a plugin that no marketplace lists")


def check_skills(files):
    names = {}
    for path in files:
        if os.path.basename(path) == "SKILL.md":
            folder = os.path.dirname(path)
            meta = frontmatter(path)
            if meta.get("name") != os.path.basename(folder):
                add(f"{path}: name is {meta.get('name')!r}, the folder is {os.path.basename(folder)!r}")
            if meta.get("name") in names:
                add(f"{path}: a second skill named {meta['name']} (also {names[meta['name']]})")
            names[meta.get("name")] = path
            for ref in set(re.findall(r"(?<![\w/.-])(?:\$\{CLAUDE_SKILL_DIR\}/)?((?:scripts|references|assets)/[\w./-]*\w)", read(path))):
                if not os.path.exists(os.path.join(ROOT, folder, ref)):
                    add(f"{path}: names {ref}, which is not in the skill's folder")
        elif re.search(r"(^|/)agents/[^/]+\.md$", path):
            meta = frontmatter(path)
            if meta.get("name") != os.path.basename(path)[:-3]:
                add(f"{path}: name is {meta.get('name')!r}")
            if not meta.get("model"):
                add(f"{path}: no model pinned")
        if "/skills/" in path and "/scripts/" in path and read(path).startswith("#!") and not os.access(os.path.join(ROOT, path), os.X_OK):
            add(f"{path}: not executable")


def check_leaks(files):
    for path in files:
        if path == "scripts/validate.py" or path.endswith((".png", ".jpg", ".gif", ".ico")):
            continue
        try:
            text = read(path)
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if OK.search(line):
                continue
            if BYPASS.search(line):
                add(f"{path}:{n}: a flag that turns off permission prompts or the sandbox: {BYPASS.search(line)[0]}")
            for what, pattern in LEAKS:
                hit = pattern.search(line)
                if hit:
                    add(f"{path}:{n}: {what}: {hit[0][:12]}…")


def main():
    files = tracked()
    if "--leaks" not in sys.argv:
        check_manifests()
        check_skills(files)
    check_leaks(files)
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)." if problems else "Everything checks out.")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
