#!/usr/bin/env python3
"""List the Claude Code chats on this computer and what each one is waiting for.

  home_chats.py list [--days 3] [--limit 25] [--all]  chats waiting on you, then the ones still working
  home_chats.py show N                                the whole last message of chat N
  home_chats.py to N                                  the name to send chat N's answer to
  home_chats.py done N                                hide chat N until it says something new

Reads Claude's own session files and never changes them. Its one file, home-chat.json in the
Claude settings folder, keeps each chat's number, so "3 yes" means the same chat tomorrow.
Standard library only, no network calls. Text that looks like a key is removed.
Every line of a chat's message starts with "| ", so text inside one can't pass for another entry.
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser()
STORE = HOME / "home-chat.json"
TAIL = 600_000
KEY = re.compile(r"sk-[A-Za-z0-9_-]{16,}|sk_live_\w+|gh[opsu]_[A-Za-z0-9]{20,}|xox[abp]-[\w-]{8,}|AKIA[A-Z0-9]{12,}|AIza[\w-]{30,}")
NOTES = {"permission": "a permission box or question is open in that chat", "you": "your turn",
         "working": "still working", "stopped": "stopped before it answered"}


def load(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def alive(pid):
    if os.name == "nt":
        return True  # no safe check without extra tools; the status file is the best signal
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError):
        return False


def open_sessions():
    """Chats that are open now, by session ID. Only the .json files are read."""
    found = {}
    for path in (HOME / "sessions").glob("*.json"):
        row = load(path, {})
        if isinstance(row, dict) and row.get("sessionId") and row.get("kind") == "interactive" and alive(row.get("pid")):
            found[row["sessionId"]] = row
    return found


def words(content):
    if isinstance(content, str):
        return content.strip()
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text").strip()


def read_chat(path):
    """The end of a transcript: title, folder, last message, and whose turn it is."""
    size = path.stat().st_size
    with open(path, "rb") as handle:
        handle.seek(max(0, size - TAIL))
        lines = handle.read().decode("utf-8", "replace").splitlines()
    chat = {"id": path.stem, "title": "", "folder": "", "app": "", "text": "", "at": 0.0, "turn": ""}
    for line in lines[1:] if size > TAIL else lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("isSidechain"):
            continue
        chat["title"] = row.get("customTitle") or row.get("aiTitle") or chat["title"]
        chat["app"] = row.get("entrypoint") or chat["app"]
        chat["folder"] = row.get("cwd") or chat["folder"]
        if row.get("type") not in ("user", "assistant") or row.get("isMeta") or row.get("isCompactSummary"):
            continue
        message = row.get("message") or {}
        text = words(message.get("content"))
        try:
            at = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError, AttributeError):
            continue
        if row["type"] == "assistant":
            tools = any(isinstance(b, dict) and b.get("type") == "tool_use" for b in message.get("content") or [])
            chat["turn"] = "claude" if tools else "you" if text else chat["turn"]
            if text:
                chat["text"], chat["at"] = text, at
        elif text and not text.startswith("<"):  # commands and notices start with a tag
            chat["turn"] = "claude"
            chat["at"] = max(chat["at"], at)
    return chat


def chats(days, me):
    live, cutoff, found = open_sessions(), time.time() - days * 86400, []
    for path in (HOME / "projects").glob("*/*.jsonl"):
        try:
            if path.stem == me or (path.stat().st_mtime < cutoff and path.stem not in live):
                continue
            chat = read_chat(path)
        except OSError:
            continue
        session = live.get(chat["id"])
        if not chat["text"] or (not session and chat["app"] not in ("cli", "claude-desktop")):
            continue  # background helpers and empty chats
        chat["name"] = one_line((session or {}).get("name") or chat["title"] or Path(chat["folder"]).name or "Untitled chat")
        chat["open"] = bool(session)
        status = (session or {}).get("status")
        chat["state"] = ("permission" if status == "waiting" else "working" if status in ("busy", "shell") else
                         "you" if chat["turn"] == "you" else "stopped")
        found.append(chat)
    return sorted(found, key=lambda c: -c["at"])


def save(store):
    temp = STORE.with_name(STORE.name + ".tmp")
    temp.write_text(json.dumps(store, indent=1), encoding="utf-8")
    os.replace(temp, STORE)


def number(store, chat):
    if chat["id"] not in store["numbers"]:
        store["next"] += 1
        store["numbers"][chat["id"]] = store["next"]
    return store["numbers"][chat["id"]]


def ago(at):
    minutes = int((time.time() - at) / 60)
    return "%d min" % minutes if minutes < 60 else "%d h" % (minutes // 60) if minutes < 2880 else "%d days" % (minutes // 1440)


def clean(text, limit=None):
    text = KEY.sub("[key removed]", text)
    # The end of a message holds the question, so cut from the start.
    return text if not limit or len(text) <= limit else "[start cut] ..." + text[-limit:]


def quote(text):
    return "\n".join("| " + line for line in text.splitlines())


def one_line(text):
    return " ".join(text.split())


def place(chat):
    """The folder's name on one line: a name with a line break could pass for another chat's entry."""
    return one_line(Path(chat["folder"]).name)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("list", "show", "to", "done"))
    parser.add_argument("number", nargs="?", type=int)
    parser.add_argument("--days", type=float, default=3)
    parser.add_argument("--limit", type=int, default=25, help="How many waiting chats to print, newest first")
    parser.add_argument("--all", action="store_true", help="Include chats marked done")
    parser.add_argument("--self", dest="me", default=os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    args = parser.parse_args()
    if not HOME.is_dir():
        print("PROBLEM: %s does not exist, so there are no Claude Code chats to list. Install Claude Code, or set CLAUDE_CONFIG_DIR." % HOME)
        return 2
    store = load(STORE, {})
    if not (isinstance(store, dict) and isinstance(store.get("numbers"), dict) and isinstance(store.get("done"), dict) and isinstance(store.get("next"), int)):
        store = {"numbers": {}, "done": {}, "next": 0}
    if args.command == "list":
        rows = chats(args.days, args.me)
        waiting = [c for c in rows if c["state"] != "working" and (args.all or c["at"] > store["done"].get(c["id"], 0))]
        for chat in waiting[:args.limit]:
            print("=== %d. %s\nfolder: %s | %s | %s ago | %s\n%s\n" % (
                number(store, chat), chat["name"], place(chat), NOTES[chat["state"]], ago(chat["at"]),
                "open" if chat["open"] else "closed", quote(clean(chat["text"], 1200))))
        working = [c for c in rows if c["state"] == "working"]
        for chat in working:
            print("working: %d. %s (%s)" % (number(store, chat), chat["name"], place(chat)))
        print("%d waiting, %d working." % (len(waiting), len(working)) + (" Only the newest %d are shown: --limit %d shows all." % (args.limit, len(waiting)) if len(waiting) > args.limit else ""))
        save(store)
        return 0
    ident = next((i for i, n in store["numbers"].items() if n == args.number), None)
    path = next((HOME / "projects").glob("*/%s.jsonl" % ident), None) if ident else None
    if not path:
        print("PROBLEM: there is no chat %s. Run list first." % args.number)
        return 2
    chat = read_chat(path)
    if args.command == "show":
        print("%s\n%s" % (one_line(chat["title"]), quote(clean(chat["text"]))))
    elif args.command == "to":
        # The number belongs to the session ID, so a chat can't take another one's answer by copying its name.
        live = {i: one_line(row.get("name") or "") for i, row in open_sessions().items()}
        name = live.get(ident)
        if not name:
            print("PROBLEM: chat %d is closed or has no name. The person has to answer in that chat." % args.number)
            return 2
        if sum(other.casefold() == name.casefold() for other in live.values()) > 1:
            print("PROBLEM: more than one open chat is called %s. The person has to answer in chat %d itself, "
                  "in folder %s." % (name, args.number, place(chat)))
            return 2
        print("SEND TO: " + name)
    else:
        store["done"][ident] = chat["at"]
        save(store)
        print("Chat %d is hidden until it says something new." % args.number)
    return 0


if __name__ == "__main__":
    sys.exit(main())
