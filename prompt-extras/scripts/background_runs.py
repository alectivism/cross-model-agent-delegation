#!/usr/bin/env python3
"""Which background commands of a Claude Code session are still running, for the list above the prompt.

  echo '[{"id": "b1", "command": "npm test"}]' | background_runs.py CLAUDE_PID

Prints one JSON row for each command still in the process table: its id, how long it has run and, when Codex or
Antigravity (agy) runs inside it, that agent's name and latest step. A Codex step comes from the session log Codex
holds open, an agy step count from the conversation log it started. macOS and Linux.
"""
import glob
import json
import os
import re
import subprocess
import sys
import time

HOME = os.path.expanduser("~")


def run(*args):
    try:
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=4).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def processes():
    """{pid: (parent, elapsed, command)}"""
    found, last = {}, None
    for line in run("ps", "-axww", "-o", "pid=,ppid=,etime=,command=").splitlines():
        row = re.match(r"\s*(\d+)\s+(\d+)\s+([\d:-]+)\s+(.*)", line)
        if row:
            last = int(row[1])
            found[last] = (int(row[2]), row[3], row[4])
        elif last:  # a command with a line break in it continues here
            parent, elapsed, command = found[last]
            found[last] = (parent, elapsed, command + "\n" + line)
    return found


def seconds(elapsed):
    parts = [int(part) for part in re.split(r"[-:]", elapsed)]
    return sum(part * unit for part, unit in zip(reversed(parts), (1, 60, 3600, 86400)))


def spoken(total):
    if total < 60:
        return f"{total}s"
    return f"{total // 60}m" if total < 3600 else f"{total // 3600}h {total % 3600 // 60}m"


def plain(command):
    """The longest stretch that ps shows as typed: quotes are re-quoted, and other characters may be escaped."""
    return max((part.strip() for part in re.split(r"[^ -~]|['\"\\$`!]", command)), key=len, default="")


def short(text, size=70):
    text = re.sub(r"\s+", " ", text).strip()
    return text[:size - 1] + "…" if len(text) > size else text


def command_step(command):
    if re.search(r"apply_patch|\*\*\* (?:Update|Add) File", command):
        files = re.findall(r"\*\*\* (?:Update|Add) File: (\S+?)(?:\\n|\s|$)", command)
        return "editing " + ", ".join(dict.fromkeys(os.path.basename(name) for name in files[:3])) if files else "editing files"
    if re.search(r"\b(?:npm (?:run )?test|playwright|pytest|unittest|node --test|vitest|cargo test|go test)\b", command):
        return "running tests"
    if re.search(r"\b(?:tsc|eslint|ruff|mypy|npm run lint)\b", command):
        return "checking types and lint"
    if re.search(r"\bgit (?:diff|status|log|show)\b", command):
        return "looking at changes"
    files = re.findall(r"[\w./-]*/([\w.-]+\.(?:tsx?|jsx?|mjs|py|go|rs|sh|md|json|css|html))\b", command)
    if files:
        return "reading " + ", ".join(dict.fromkeys(files[:2]))
    return "reading files" if re.search(r"\b(?:rg|grep|sed -n|cat|head|tail|ls|find|fd)\b", command) else "working"


def open_files(pid):
    try:
        return [os.readlink(link) for link in glob.glob(f"/proc/{pid}/fd/*")] if os.path.isdir("/proc/self/fd") else \
            [line[1:] for line in run("lsof", "-p", str(pid), "-Fn").splitlines() if line.startswith("n")]
    except OSError:
        return []


def tail(path, size=200_000):
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - size))
        return f.read().decode("utf-8", "ignore").splitlines()


def codex_step(pid):
    log = next((name for name in open_files(pid) if "/sessions/" in name and name.endswith(".jsonl")), None)
    if not log:
        return "starting"
    for line in reversed(tail(log)):
        try:
            item = json.loads(line).get("payload") or {}
        except (ValueError, AttributeError):
            continue
        if item.get("type") in ("function_call", "custom_tool_call"):
            command = item.get("arguments") or item.get("input") or ""
            try:
                fields = json.loads(command)
                command = fields.get("cmd") or fields.get("command") or command
            except (ValueError, AttributeError):
                pass
            return command_step(" ".join(map(str, command)) if isinstance(command, list) else str(command))
        if item.get("type") == "message" and item.get("role") == "assistant":
            text = " ".join(part.get("text", "") for part in item.get("content") or [] if isinstance(part, dict))
            if text.strip():
                return short(text)
    return "thinking"


def agy_step(started):
    logs = {}
    for name in glob.glob(f"{HOME}/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl"):
        born = getattr(os.stat(name), "st_birthtime", 0)  # Linux does not tell when a file was made
        if born >= started - 5:
            logs[born] = name
    if not logs:
        return ""
    with open(logs[min(logs)], errors="ignore") as f:
        steps = sum(1 for _ in f)
    return f"{steps} step{'' if steps == 1 else 's'} so far"


def agent(pid, table, children):
    """(name, latest step) of the agent running under a command, or two empty strings."""
    waiting = [pid]
    while waiting:
        pid = waiting.pop(0)
        waiting += children.get(pid, [])
        command = table[pid][2]
        program = os.path.basename(command.split(" ")[0])
        if program == "codex" and re.search(r"\s(?:exec|e|review)\s", command + " "):
            return "Codex", codex_step(pid)
        if program == "agy":
            return "Antigravity", agy_step(time.time() - seconds(table[pid][1]))
    return "", ""


def main():
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        print(__doc__)
        return
    calls = json.load(sys.stdin)
    table, children = processes(), {}
    if not table:
        print("background_runs.py needs a ps that lists every process: install procps", file=sys.stderr)
        sys.exit(2)
    for pid, (parent, _, _) in table.items():
        children.setdefault(parent, []).append(pid)
    # Claude Code runs each command as `<shell> -c "... eval '<command>'"`, a child of its own. Oldest first, as in calls.
    shells = [pid for pid in children.get(int(sys.argv[1]), []) if " -c " in table[pid][2]]
    shells.sort(key=lambda pid: (-seconds(table[pid][1]), pid))
    rows, taken = [], set()
    for call in calls:
        text = plain(call["command"])
        pid = next((pid for pid in shells if text and pid not in taken and text in table[pid][2]), None)
        if pid is None:
            continue
        taken.add(pid)
        try:
            name, step = agent(pid, table, children)
        except OSError:  # its log went away while we looked
            name, step = "", ""
        rows.append({"id": call["id"], "elapsed": spoken(seconds(table[pid][1])), "agent": name, "step": step})
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
