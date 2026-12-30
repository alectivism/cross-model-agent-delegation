#!/usr/bin/env python3
"""grok-models.py: pick the newest Grok model from grok's own model list.

grok-run.sh calls `resolve` when no --model is given, so a new release (grok-4.8,
grok-5) is used on the next run with no edit, the way codex-models.sh follows
Codex's catalog.

Rule: from `grok models`, take slugs shaped exactly grok-<major>[.<minor>] and
pick the highest version. Variants with a suffix (grok-4.7-build-fast, which
costs twice the usage) are never auto-picked; pass them with --model.

`grok models` makes no model turn. Its list is cached for 24 hours in
$XDG_CACHE_HOME/cross-model-delegation/grok-models.json (~/.cache by default). If a refresh fails, the last cached pick is used (source=STALE);
with no cache, FALLBACK below (source=FALLBACK). GROK_MODEL=<slug> overrides.

Usage:
  grok-models.py resolve   -> prints the slug; source on stderr
  grok-models.py check     -> refreshes now; prints the list and the pick
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

FALLBACK = "grok-4.7"
TTL = 24 * 3600
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                     "cross-model-delegation", "grok-models.json")
PLAIN = re.compile(r"^grok-(\d+)(?:\.(\d+))?$")


def grok_path():
    override = os.environ.get("GROK_PATH")
    if override:
        return os.path.abspath(override)
    p = os.path.expanduser("~/.grok/bin/grok")
    return p if os.access(p, os.X_OK) else shutil.which("grok")


def list_models():
    """Run `grok models` without API-key variables and with a browser guard; return slugs."""
    exe = grok_path()
    if not exe:
        raise RuntimeError("grok not installed")
    with tempfile.TemporaryDirectory(prefix="grok-models-") as tmp:
        bindir = os.path.join(tmp, "bin")
        os.mkdir(bindir)
        for name in ("open", "xdg-open"):
            p = os.path.join(bindir, name)
            with open(p, "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(p, 0o755)
        env = {k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_TOKEN"))}
        env.update(GROK_DISABLE_AUTOUPDATER="1", BROWSER=os.path.join(bindir, "open"),
                   PATH=bindir + os.pathsep + env.get("PATH", ""))
        r = subprocess.run([exe, "models"], cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=45, check=True)
    slugs, default, in_list = [], None, False
    for line in r.stdout.splitlines():
        if line.strip().lower().startswith("available models"):
            in_list = True
            continue
        m = re.match(r"^\s*[*-]\s+(\S+)(.*)$", line) if in_list else None
        if m:
            slugs.append(m.group(1))
            if "default" in m.group(2):
                default = m.group(1)
    if not slugs:
        raise RuntimeError(f"no models parsed from `grok models` (exit {r.returncode})")
    return slugs, default


def pick(slugs):
    plain = [(tuple(int(x or 0) for x in PLAIN.match(s).groups()), s) for s in slugs if PLAIN.match(s)]
    if not plain:
        raise RuntimeError("no plain grok-X.Y model in the list")
    return max(plain)[1]


def refresh():
    slugs, default = list_models()
    doc = {"models": slugs, "grok_default": default, "chosen": pick(slugs),
           "observed_at": int(time.time())}
    cache_dir = os.path.dirname(CACHE)
    os.makedirs(cache_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=cache_dir, prefix=".grok-models-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f, indent=1)
        os.replace(tmp, CACHE)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return doc


def load():
    try:
        with open(CACHE) as f:
            doc = json.load(f)
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None
    chosen = doc.get("chosen")
    observed_at = doc.get("observed_at")
    if not isinstance(chosen, str) or not chosen or type(observed_at) not in (int, float):
        return None
    return doc


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "resolve"
    if cmd == "check":
        doc = refresh()
        print("models:", ", ".join(doc["models"]))
        print("grok's default:", doc["grok_default"])
        print("auto-pick:", doc["chosen"])
        return 0
    if cmd != "resolve":
        print(__doc__, file=sys.stderr)
        return 2
    if os.environ.get("GROK_MODEL"):
        print(os.environ["GROK_MODEL"])
        print(f"grok-models: {os.environ['GROK_MODEL']} (GROK_MODEL override)", file=sys.stderr)
        return 0
    doc = load()
    if doc and doc.get("chosen") and time.time() - doc.get("observed_at", 0) < TTL:
        print(doc["chosen"])
        print(f"grok-models: {doc['chosen']} (cached list)", file=sys.stderr)
        return 0
    try:
        doc = refresh()
        source = "fresh list"
    except Exception as e:
        if doc and doc.get("chosen"):
            source = f"STALE: refresh failed ({e})"
        else:
            doc, source = {"chosen": FALLBACK}, f"FALLBACK: refresh failed ({e})"
    print(doc["chosen"])
    print(f"grok-models: {doc['chosen']} ({source})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] in (["-h"], ["--help"]):
        print(__doc__.strip())
        sys.exit(0)
    sys.exit(main())
