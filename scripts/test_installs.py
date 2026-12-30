#!/usr/bin/env python3
"""Install every plugin and skill the way a stranger would, into empty homes, and check that each one loads.

  python3 scripts/test_installs.py [source] [--only claude|codex|npx]
      source: this checkout (default), or what a user would type, such as owner/repo or owner/repo@branch

No sign-in and no model call: Claude Code reports the skills, agents and plugins it loaded before it asks who you are, and
`codex debug prompt-input` prints what the model would see. A CLI that is not installed is skipped and named at the end.
"""
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
problems, done, skipped = [], [], []


def run(args, env=None, cwd=None, timeout=300, stdin=""):
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "CMUX", "CODEX")) and not k.endswith(("_KEY", "_TOKEN"))}
    try:
        r = subprocess.run(args, env={**keep, **(env or {})}, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + ("\n" + r.stderr if r.stderr else "")
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout} s"


def plugins(manifest):
    """{plugin: (folder, [skills], [agents])}"""
    with open(os.path.join(ROOT, manifest)) as f:
        entries = json.load(f)["plugins"]
    out = {}
    for p in entries:
        src = os.path.normpath(p["source"] if isinstance(p["source"], str) else p["source"]["path"])

        def names(sub, test, clean):
            d = os.path.join(ROOT, src, sub)
            return sorted(clean(n) for n in (os.listdir(d) if os.path.isdir(d) else []) if test(os.path.join(d, n)))
        out[p["name"]] = (src, names("skills", lambda d: os.path.exists(d + "/SKILL.md"), str), names("agents", lambda f: f.endswith(".md"), lambda n: n[:-3]))
    return out


def smoke(folder, label):
    """Run the installed scripts from another folder: a missing file or a bad path shows up here, not on a user's machine."""
    for base, _, files in os.walk(folder):
        if os.path.basename(base) != "scripts":
            continue
        for name in sorted(files):
            path = os.path.join(base, name)
            if name.endswith(".sh"):
                code, out = run(["bash", "-n", path])
            elif name.endswith(".py"):
                code, out = run([sys.executable, path, "--help"], env={"HOME": tempfile.gettempdir() + "/no-such-home"}, cwd="/", timeout=30)
                code = 1 if "Traceback" in out or code == 124 else 0
            else:
                continue
            if code:
                problems.append(f"{label}: {name} fails from the installed copy: {out.strip().splitlines()[-1][:200]}")


def claude(source, tmp):
    home = os.path.join(tmp, "claude")
    work = os.path.join(tmp, "claude-work")
    os.makedirs(home), os.makedirs(work)
    env = {"CLAUDE_CONFIG_DIR": home}
    market = plugins(".claude-plugin/marketplace.json")
    for name in market:  # one at a time: they share one settings file
        code, out = run(["claude", "plugin", "install", name, "--marketplace", source], env, work)
        if code:
            problems.append(f"claude: install {name} failed: {out.strip()[-300:]}")
    _, out = run(["claude", "-p", "--output-format", "stream-json", "--verbose", "hi"], env, work, 90)
    init = {}
    for line in out.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("subtype") == "init":
            init = e
    loaded = {p["name"] for p in init.get("plugins", [])}
    for name, (_, skills, agents) in market.items():
        if name not in loaded:
            problems.append(f"claude: {name} is installed but did not load")
        for s in skills:
            if f"{name}:{s}" not in init.get("skills", []):
                problems.append(f"claude: skill {name}:{s} did not load")
        for a in agents:
            if f"{name}:{a}" not in init.get("agents", []):
                problems.append(f"claude: agent {name}:{a} did not load")
    for e in init.get("plugin_errors") or []:
        problems.append(f"claude: {e}")
    smoke(os.path.join(home, "plugins", "cache"), "claude")
    done.append(f"Claude Code: {len(market)} plugins, {sum(len(m[1]) for m in market.values())} skills, {sum(len(m[2]) for m in market.values())} agents")


def codex(source, tmp):
    home = os.path.join(tmp, "codex")
    work = os.path.join(tmp, "codex-work")
    os.makedirs(home), os.makedirs(work)
    env = {"CODEX_HOME": home}
    market = plugins(".agents/plugins/marketplace.json")
    with open(os.path.join(ROOT, ".agents/plugins/marketplace.json")) as f:
        title = json.load(f)["name"]
    code, out = run(["codex", "plugin", "marketplace", "add", source], env, work)
    if code:
        problems.append(f"codex: marketplace add failed: {out.strip()[-300:]}")
        return
    for name in market:
        code, out = run(["codex", "plugin", "add", f"{name}@{title}"], env, work)
        if code:
            problems.append(f"codex: add {name} failed: {out.strip()[-300:]}")
    _, seen = run(["codex", "debug", "prompt-input", "hi"], env, work, 90)
    for name, (_, skills, _) in market.items():
        for s in skills:
            if not re.search(rf"\b{re.escape(name)}:{re.escape(s)}\b|/{re.escape(s)}/SKILL\.md", seen):
                problems.append(f"codex: skill {name}:{s} is not in what the model sees")
    smoke(os.path.join(home, "plugins", "cache"), "codex")
    done.append(f"Codex: {len(market)} plugins, {sum(len(m[1]) for m in market.values())} skills")


def npx(source, tmp):
    home = os.path.join(tmp, "npx-home")
    os.makedirs(home)
    env = {"HOME": home, "npm_config_cache": os.path.join(tmp, "npm"), "DISABLE_TELEMETRY": "1"}
    skills = sorted({s for _, names, _ in plugins(".claude-plugin/marketplace.json").values() for s in names})
    source = re.sub(r"^([\w.-]+/[\w.-]+)@", r"\1#", source)  # npx skills writes a branch as owner/repo#branch

    def one(s, command):
        work = os.path.join(tmp, "npx", s)
        own_home = os.path.join(tmp, "npx-homes", s)
        os.makedirs(work), os.makedirs(own_home)
        code, out = run([*command, "add", source, "--skill", s, "-a", "claude-code", "-a", "codex", "-y"],
                        {**env, "HOME": own_home}, work)
        for spot in (".claude/skills", ".agents/skills"):
            if not os.path.exists(os.path.join(work, spot, s, "SKILL.md")):
                problems.append(f"npx: {s} is not in {spot} after the install: {out.strip()[-200:]}")
        got = sorted(os.listdir(os.path.join(work, ".agents/skills"))) if os.path.isdir(os.path.join(work, ".agents/skills")) else []
        if got != [s]:
            problems.append(f"npx: asked for {s}, got {got}")
        smoke(os.path.join(work, ".agents/skills"), "npx")

    # The first install is the command a person types. npx runs that share a cache trip over each other, so the rest
    # use one installed copy of the same tool, several at a time, each in its own home.
    one(skills[0], ["npx", "-y", "skills"])
    tool = os.path.join(tmp, "skills-cli")
    code, out = run(["npm", "install", "--no-fund", "--no-audit", "--prefix", tool, "skills"], env)
    if code:
        problems.append(f"npx: npm install skills failed: {out.strip()[-200:]}")
        return
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda s: one(s, [os.path.join(tool, "node_modules/.bin/skills")]), skills[1:]))
    done.append(f"npx skills: {len(skills)} skills, one at a time")


def main():
    args = sys.argv[1:]
    if "-h" in args or "--help" in args:
        print(__doc__)
        return
    only = args.pop(args.index("--only") + 1) if "--only" in args else ""
    args = [a for a in args if a != "--only"]
    source = args[0] if args else ROOT
    tmp = tempfile.mkdtemp(prefix="installs-")
    jobs = {"claude": claude, "codex": codex, "npx": npx}
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        waits = []
        for name, job in jobs.items():
            if only and name != only:
                continue
            if not shutil.which(name):
                skipped.append(name)
                continue
            waits.append(pool.submit(job, source, tmp))
        for w in waits:
            w.result()
    shutil.rmtree(tmp, ignore_errors=True)
    for line in done:
        print("checked", line)
    for name in skipped:
        print(f"SKIPPED {name}: not installed")
    for p in problems:
        print("PROBLEM", p)
    sys.exit(1 if problems or not done else 0)


if __name__ == "__main__":
    main()
