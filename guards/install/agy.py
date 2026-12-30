#!/usr/bin/env python3
import argparse
import json
import os
import shlex
import shutil
import sys
import tempfile
from pathlib import Path


GROUP = "agent-guards"


def registration():
    scripts = Path(__file__).resolve().parents[1] / "scripts"

    def run(script, matcher):
        return [{"matcher": matcher, "hooks": [{
            "type": "command",
            "command": "python3 " + shlex.quote(str(scripts / script)) + " --harness agy",
            "timeout": 15,
        }]}]

    return {"PreToolUse": run("run_all.py", "run_command"), "PostToolUse": run("mask_secrets.py", "*")}


def write_hooks(path, hooks):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=path.name + ".", suffix=".bak", delete=False,
        ) as backup:
            with path.open("rb") as original:
                shutil.copyfileobj(original, backup)

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(hooks, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        if path.exists():
            shutil.copymode(path, temporary)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("install", "uninstall", "status"))
    parser.add_argument("--hooks-file", type=Path,
                        default=Path("~/.gemini/config/hooks.json"))
    args = parser.parse_args()
    path = args.hooks_file.expanduser().resolve()
    try:
        try:
            with path.open(encoding="utf-8") as stream:
                hooks = json.load(stream)
        except FileNotFoundError:
            hooks = {}
        if not isinstance(hooks, dict):
            raise ValueError()
        if args.action == "install":
            group = registration()
            if hooks.get(GROUP) != group:
                hooks[GROUP] = group
                write_hooks(path, hooks)
        elif args.action == "uninstall" and GROUP in hooks:
            del hooks[GROUP]
            write_hooks(path, hooks)
        print("installed" if GROUP in hooks else "not installed")
    except (OSError, ValueError):
        print("Could not read or update the hooks file.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
