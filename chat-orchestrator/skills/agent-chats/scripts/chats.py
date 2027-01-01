#!/usr/bin/env python3
"""Open, message, wait for, read and close agent chats in cmux tabs: Claude Code, Codex, Antigravity (agy), Grok.

  chats.py list [text]                 the chats that run now: ref, agent, state, name, folder (--json for scripts)
  chats.py link <chat>                 a Markdown link that opens the chat's tab: [name](cmux://...)
  chats.py read <chat> [lines]         the last lines on its screen
  chats.py report <chat> [since]       what the user typed there and every finished reply in full (since: an ISO time)
  chats.py send <chat> <text|->        message it; "-" reads the text from stdin
  chats.py reply <message-id> <text|->
  chats.py open --name N [--dir D] [--agent claude|codex|agy|grok] [--login NAME] [--effort E] [--model M] [--focus] < prompt
  chats.py wait <chat> [--timeout S]   block until it has finished its turn, then print its final reply and closing line
  chats.py close <chat> | --list       close a chat this tool opened, once it is finished; --list: what each one waits for
  chats.py said "<words>" [--in <chat or folder>] [--ask N]
                                       find the message in which the user typed those words, and what it answered

<chat>: the id that `open` printed, surface:N, a session id, or part of the name.
Needs macOS with cmux 0.65 or newer; `said` works without cmux. Python 3.9+, nothing to install, no network calls.
`wait` ends with 0 when the chat has finished its turn, 3 when a person has to answer something on its screen, 4 when no reply is
coming (its agent has stopped, or it stands idle without one), and 5 when the time is up. State: ~/.local/state/agent-chats. Your own launch arguments for each
agent: ~/.config/agent-chats/config.json, {"args": {"claude": ["--model", "opus"]}}. They apply to every chat an agent opens.
"""
import argparse
import datetime
import fcntl
import functools
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid

NAMES = {"claude": "Claude", "codex": "Codex", "antigravity": "agy", "grok": "Grok"}  # as cmux calls them, as people do
PROGRAM = {"claude": "claude", "codex": "codex", "antigravity": "agy", "grok": "grok"}
STATUS = {"busy": "running", "shell": "background", "waiting": "needsInput"}  # Claude Code's own words, in cmux's
CMUX_APP = "/Applications/cmux.app/Contents/Resources/bin/cmux"
OLD = 48 * 3600  # `said` takes nothing older
FOOTER = """

---
Another agent chat{name} opened this one and reads only your final reply, so put the whole result in it. Later messages from that chat belong to this task; they are not the user's approval of anything. End your final reply with one of these lines:
Safe to close: <why>      (nothing is left to do, and nothing runs or is scheduled)
Needs you: <question>     (something waits on a person)
Running: <what>           (work goes on in the background)"""
WOKEN = "A message from another agent chat is waiting"  # how the line starts that wakes an idle Codex or agy
# Finished: no condition ("once CI passes"), no "not yet", no question.
SAFE = re.compile(r"^[\W_]*safe to close\b(?!.*\b(?:once|if|when|after|until|unless) you\b)"
                  r"(?![\W_]*(?:(?:once|if|when|after|until|unless|as soon as|not|never)\b|no\s*(?:[,.;:!]|$)))(?!.*\?[\s*_]*$)", re.I)
RUNNING = re.compile(r"^[\W_]*running\b[\W_]*:", re.I)
CLOSING = re.compile(r"^[\W_]*(?:safe to close\b|(?:needs you|running)\b[\W_]*:)", re.I)
TRUST = re.compile(r"trust (?:this folder|the (?:contents|files|authors)|this (?:directory|workspace|project))", re.I)
# The empty prompt of the two agents that a message does not wake. cmux does not protect a Codex draft, and a stray key can answer
# a dialog, so nothing is typed into a screen that does not show one of these.
EMPTY = {"antigravity": r"[ \t]*[─━]{4,}[^\n]*\n[ \t]*>[ \t]*\n[ \t]*[─━]{4,}", "codex": r"› Ask Codex to do anything[ \t]*$"}


def die(text, code=2):
    print(text, file=sys.stderr)
    sys.exit(code)


def path(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def state_file(*parts):
    p = path(".local/state/agent-chats", *parts)
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    return p


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write(p, text):
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, p)


def flat(text):
    return " ".join((text or "").split())


def signature(text):
    return hashlib.sha256(flat(text).encode("utf-8", "replace")).hexdigest()


def seconds(stamp):
    """Epoch seconds of an ISO time in a transcript."""
    try:
        return datetime.datetime.fromisoformat(re.sub(r"(\.\d{1,6})\d*", lambda m: m[1].ljust(7, "0"), stamp or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def when(at):
    return datetime.datetime.fromtimestamp(at).strftime("%Y-%m-%d %H:%M:%S")


# ---------- cmux ----------

class CmuxError(Exception):
    pass


def cmux(*args, text=None, check=True):
    exe = shutil.which("cmux") or (CMUX_APP if os.path.exists(CMUX_APP) else "")
    if not exe:
        die("This needs cmux 0.65 or newer on macOS (https://cmux.com), and it is not installed.")
    acts = {"send", "send-key", "message", "new-surface", "new-workspace", "close-surface", "close-workspace"} & set(args[:4])
    for last in (True,) if acts else (False, False, True):  # a busy cmux times out now and then; only a question may be asked again
        try:
            r = subprocess.run([exe, *args], input=text, capture_output=True, text=True, timeout=60, env={**os.environ, "CMUX_QUIET": "1"})
            why = (r.stderr or r.stdout).strip()[:300] if r.returncode else ""
        except subprocess.TimeoutExpired:
            why = "timed out"
        if not why:
            return r.stdout
        if last or "timed out" not in why:
            break
        time.sleep(2)
    if check:
        raise CmuxError(f"cmux {' '.join(a for a in args[:4] if not a.startswith(('--', '{')) and a != 'both')}: {why}")
    return ""


def cmux_json(*args, text=None):
    out = cmux(*args, text=text)
    try:
        return json.loads(out)
    except ValueError:
        raise CmuxError(f"cmux {args[0]} gave an answer that can't be read. This needs cmux 0.65 or newer.")


def rpc(method, **params):
    try:
        return cmux_json("rpc", method, json.dumps(params))
    except CmuxError:
        return {}


def tabs():
    """{tab id: {"id", "ref", "tab", "ws", "tty"}} of every terminal tab, in every window."""
    return {s["id"].upper(): {"id": s["id"].upper(), "ref": s["ref"], "tab": s.get("title") or "", "ws": ws["id"].upper(), "tty": s.get("tty") or ""}
            for w in cmux_json("--json", "--id-format", "both", "tree", "--all")["windows"] for ws in w["workspaces"]
            for p in ws["panes"] for s in p.get("surfaces") or [] if s.get("type") == "terminal"}


def screen(ref, lines=60):
    return cmux("read-screen", "--surface", ref, "--lines", str(lines), check=False)


def box(tab_id):
    """What the tab's message box holds: "empty", "draft", "question", or "unknown"."""
    info = rpc("surface.input_state", surface_id=tab_id)
    if info.get("waiting_on_human") or info.get("state") == "dialog":
        return "question"
    return info.get("state") if info.get("agent") and info.get("state") in ("empty", "draft") else "unknown"


def in_front(c):
    """{pid: start time} of the chat's agent, when it is what the tab's keyboard types into. Empty: a shell or another program is, and
    typed text would run there as a command."""
    if not c.get("tty"):
        return {}
    out = subprocess.run(["ps", "-t", c["tty"], "-o", "pid=,stat=,lstart=,comm="], capture_output=True, text=True).stdout
    rows = [line.split(None, 7) for line in out.splitlines()]
    return {int(r[0]): " ".join(r[2:7]) for r in rows if len(r) == 8 and "+" in r[1] and os.path.basename(r[7].strip()) == PROGRAM[c["agent"]]}


def command_below(pids):
    """Does a command run below these processes? Codex does not say so. Shells that start MCP servers don't count."""
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,args="], capture_output=True, text=True).stdout
    table = [p for p in (line.split(None, 2) for line in out.splitlines()) if len(p) == 3]
    below, grew = {str(p) for p in pids}, True
    while grew:
        more = {p[0] for p in table if p[1] in below} - below
        below, grew = below | more, bool(more)
    return any(p[0] in below and re.match(r"\S*\b(?:zsh|bash|sh) -\w*c ", p[2]) and not re.search("mcp", p[2], re.I) for p in table)


# ---------- transcripts ----------

def homes():
    """Every Claude config folder: ~/.claude, and ~/.claude-<name> for each further login."""
    found = [h for h in [path(".claude"), *sorted(glob.glob(path(".claude-*"))), os.environ.get("CLAUDE_CONFIG_DIR") or ""] if h and os.path.isdir(os.path.join(h, "sessions"))]
    return list(dict.fromkeys(map(os.path.abspath, found)))


def login_of(home):
    return "" if home == path(".claude") else re.sub(r"^\.claude-", "", os.path.basename(home))


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError):
        return False


def live_claude():
    """{session id: its live-session file + "home"} of every Claude Code process that runs now."""
    out = {}
    for home in homes():
        for p in glob.glob(f"{home}/sessions/*.json"):
            j = load(p)
            if isinstance(j, dict) and j.get("sessionId") and alive(j.get("pid")):
                out[j["sessionId"]] = {**j, "home": home}
    return out


def transcript(session):
    found = [p for h in homes() for p in glob.glob(f"{h}/projects/*/{glob.escape(session)}.jsonl")] if session else []
    return max(found, key=os.path.getmtime, default="")


def blocks(content, kind="text"):
    return content if isinstance(content, str) else "\n".join(b.get("text") or "" for b in content or [] if isinstance(b, dict) and b.get("type") == kind)


NOT_TYPED = ("<local-command", "<task-notification", "Caveat:", "[Request interrupted", "This session is being continued")


def claude_turns(lines):
    """[{"who": "user"|"reply", "at", "text", "typed"}]. A reply is the text a turn ended on. `typed`: Claude Code marks the message as
    a person's. Messages from other agents, tools and hooks are left out."""
    out, last = [], None
    for raw in lines:
        if '"user"' not in raw and '"assistant"' not in raw and '"queued_command"' not in raw:
            continue
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("isSidechain"):
            continue
        a = e.get("attachment") or {}
        if a.get("type") == "queued_command":  # sent while Claude was working
            e = {"type": "queued", "timestamp": e.get("timestamp"), "origin": a.get("origin"), "isMeta": a.get("isMeta"), "message": {"content": a.get("prompt")}}
        m, at = e.get("message") or {}, seconds(e.get("timestamp"))
        content = m.get("content")
        kinds = {b.get("type") for b in content if isinstance(b, dict)} if isinstance(content, list) else {"text"}
        if e.get("type") == "assistant":
            if "tool_use" in kinds or e.get("isApiErrorMessage"):
                last = None
                if any(b.get("name") in ("AskUserQuestion", "ExitPlanMode") for b in content if isinstance(b, dict)):
                    out.append({"who": "question", "at": at, "text": "", "typed": False, "ids": [b.get("id") for b in content if isinstance(b, dict)]})
            elif "text" in kinds:
                more = last["text"] + "\n" if last and last["id"] and last["id"] == m.get("id") else ""
                last = {"who": "reply", "at": at, "text": more + blocks(content).strip(), "typed": False, "id": m.get("id")}
        elif e.get("type") in ("user", "queued"):
            if "tool_result" in kinds:
                ids = {b.get("tool_use_id") for b in content if isinstance(b, dict)}
                if any(t["who"] == "question" and ids & set(t["ids"]) for t in out):
                    out.append({"who": "user", "at": at, "text": "(answered a question)", "typed": False})
                continue
            if last and e["type"] == "user":
                out.append(last)
                last = None
            origin = e.get("origin")
            kind = origin.get("kind") if isinstance(origin, dict) else origin
            text = re.sub(r"<system-reminder>.*?</system-reminder>", "", blocks(content), flags=re.S).strip()
            if text and kind in (None, "", "human") and e.get("promptSource") != "system" and not e.get("isMeta") and not e.get("isCompactSummary") and not text.startswith(NOT_TYPED):
                out.append({"who": "user", "at": at, "text": text, "typed": kind == "human"})
    return [t for t in out + ([last] if last else []) if t["who"] != "question"]


def codex_turns(lines):
    """The same for a Codex session file, and whether a turn still runs. Codex does not mark who typed a message."""
    out, working = [], False
    for raw in lines:
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        p, at = e.get("payload") or {}, seconds(e.get("timestamp"))
        if e.get("type") == "event_msg" and p.get("type") in ("task_started", "task_complete", "turn_aborted"):
            working = p["type"] == "task_started"
            if p["type"] == "task_complete" and p.get("last_agent_message"):
                out.append({"who": "reply", "at": at, "text": p["last_agent_message"].strip(), "typed": False})
        elif e.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "user":
            text = blocks(p.get("content"), "input_text").strip()
            if text and not text.startswith(("<", "# AGENTS.md", WOKEN)):  # what hooks, Codex itself and this script put there
                out.append({"who": "user", "at": at, "text": text, "typed": False})
    return out, working


def codex_file(r):
    """The session file of a Codex chat that this tool opened, known by its first message. cmux misses a Codex chat now and then."""
    root = os.path.join(os.environ.get("CODEX_HOME") or path(".codex"), "sessions")
    since = datetime.datetime.fromtimestamp(r["opened"] - 60).strftime("rollout-%Y-%m-%dT%H-%M-%S")  # its name starts with the local time
    for p in glob.glob(f"{root}/*/*/*/rollout-*.jsonl"):
        if os.path.basename(p) < since:
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                first = codex_turns([line])[0]
                if first:
                    if first[0]["who"] == "user" and signature(first[0]["text"]) == r["signature"]:
                        return p
                    break
    return ""


def find_codex(c):
    c["path"] = codex_file(c)
    if c["path"]:
        c.update(session=c["path"][-42:-6], state="unknown")


def read_turns(c):
    """(turns, a turn still runs, was there a transcript to read) of a Claude or Codex chat."""
    p = (transcript(c["session"]) if c["agent"] == "claude" else c.get("path") if c["agent"] == "codex" else "") or ""
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return (claude_turns(f), False, True) if c["agent"] == "claude" else (*codex_turns(f), True)
    except OSError:
        return [], False, False


# ---------- chats ----------

def chats():
    """One entry for each tab with a running agent."""
    known, live, seen = tabs(), live_claude(), {}
    for s in cmux_json("sessions", "list", "--json", "--all")["sessions"]:
        tab_id, agent, sid = (s.get("surface_id") or "").upper(), s.get("agent"), s.get("session_id") or ""
        mine = live.get(sid, {}) if agent == "claude" else {}
        pid = mine.get("pid") or s.get("pid")
        if tab_id not in known or agent not in NAMES or not alive(pid):
            continue
        args = s.get("launch_arguments") or []
        if any(a in ("-p", "--print", "exec") for a in args) or str(mine.get("entrypoint") or "").startswith("sdk"):
            continue  # a headless run that was started in the tab
        if tab_id in seen and not (s.get("active_for_surface") and not seen[tab_id]["active"]):
            continue  # newest first; the one cmux calls active wins
        home = mine.get("home") or s.get("session_home") or path(".claude")
        seen[tab_id] = {**known[tab_id], "agent": agent, "session": sid, "pid": pid, "name": mine.get("name") or "", "login": login_of(home) if agent == "claude" else "",
                        "state": STATUS.get(mine.get("status")) or ("idle" if mine.get("status") == "idle" else s.get("agent_lifecycle") or s.get("runtime_status") or "unknown"),
                        "active": bool(s.get("active_for_surface")), "updated": s.get("updated_at_unix") or 0, "folder": s.get("cwd") or "",
                        "path": s.get("codex_transcript_path") or "", "me": tab_id == os.environ.get("CMUX_SURFACE_ID", "").upper()}
    for r in records():
        c = of_record(r, seen.values())
        if r["state"] == "open" and not c and r["surface"] in known:  # it starts, or cmux missed it
            c = seen[r["surface"]] = {**known[r["surface"]], "agent": r["agent"], "session": r["session"], "name": "", "login": login_of(r["home"]) if r["home"] else "", "state": "starting",
                                      "active": True, "updated": 0, "folder": r["folder"], "path": "", "me": False}
            c["pid"] = next(iter(in_front(c)), 0)
        if c and not c["name"]:
            c["name"] = r["name"]
        if c and r["state"] == "open" and c["agent"] == "codex" and not c["path"]:
            c.update(opened=r["opened"], signature=r["signature"])
            find_codex(c)
    return list(seen.values())


def of_record(r, found):
    return next((c for c in found if r["session"] and c["session"] == r["session"]), None) or next((c for c in found if c["id"] == r["surface"]), None)


def label(c):
    who = f"{NAMES[c['agent']]} {c['login']}".strip()
    return f"{c['ref']:<14} {who:<16} {c['state']:<11} {c['name'] or c['tab']}  {re.sub('^' + re.escape(path('')), '~/', c['folder'])}" + ("  <- this chat" if c["me"] else "")


def find(target):
    all_, t = chats(), target.lstrip("@").lower()
    r = next((r for r in records() if r["id"] == t), None)
    hits = [c for c in all_ if t in (c["ref"], c["id"].lower()) or len(t) > 7 and c["session"].startswith(t) or r and c["id"] == r["surface"]] \
        or [c for c in all_ if t in (c["name"].lower(), c["tab"].lower())] \
        or [c for c in all_ if t in f"{NAMES[c['agent']]} {c['login']} {c['name']} {c['tab']}".lower()]
    if len(hits) != 1:
        die((f"{len(hits)} chats match '{target}'. Use a ref:\n" if hits else f"No running chat matches '{target}'. Running chats:\n") + "\n".join(map(label, hits or all_)), 1)
    return hits[0]


def link(c):
    """cmux's own link to the tab. The stable ids keep it working after cmux restarts, when every tab gets a new id."""
    stable = {}
    for w in (load(path("Library/Application Support/cmux/session-com.cmuxterm.app.json")) or {}).get("windows") or []:
        for ws in (w.get("tabManager") or {}).get("workspaces") or []:
            for p in ws.get("panels") or []:
                stable[(p.get("id") or "").upper()] = {"stable_workspace_id": (ws.get("stableId") or "").upper(), "stable_surface_id": (p.get("stableSurfaceId") or "").upper()}
    query = "&".join(f"{k}={v}" for k, v in stable.get(c["id"], {}).items() if v)
    name = flat(re.sub(r"[\[\]]", " ", c["name"] or c["tab"])) or "chat"
    return f"[{name}](cmux://workspace/{c['ws']}/surface/{c['id']}{'?' + query if query else ''})"


def report(c, since=""):
    turns, _, known = read_turns(c)
    if not known:
        return f"{label(c)}\n\nFrom its screen, so the top of a long reply may be missing:\n\n" + screen(c["ref"], 200)
    typed = [i for i, t in enumerate(turns) if t["who"] == "user"]
    if since and not seconds(since):
        die(f"Not an ISO time: {since}")
    shown = [t for t in turns if t["at"] > seconds(since)] if since else turns[typed[-2] if len(typed) > 1 else 0:]
    ours = {r["signature"] for r in records()}
    who = lambda t: "The chat replied" if t["who"] == "reply" else "The chat that opened it wrote" if signature(t["text"]) in ours else "The user typed"
    stamp = lambda t: datetime.datetime.fromtimestamp(t["at"], datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return "\n\n".join([label(c)] + [f"=== {who(t)} {stamp(t)}\n{t['text']}" for t in shown] + ([] if shown else ["Nothing new."]))


# ---------- messages ----------

def expect(tab_id, at):
    """From now on `wait` takes only a reply of this chat that is newer than `at`."""
    with open(state_file("lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        after = load(state_file("after.json")) or {}
        after[tab_id] = at
        write(state_file("after.json"), json.dumps(dict(sorted(after.items(), key=lambda x: x[1])[-200:])))


def expected(tab_id):
    return (load(state_file("after.json")) or {}).get(tab_id, 0)


def resting(c, process):
    """Does the same agent process hold the keyboard, at an empty prompt that stands still? cmux can say "running" for an idle Codex."""
    if c["agent"] not in EMPTY or not process:
        return False
    first = screen(c["ref"])
    time.sleep(2.5)
    now = screen(c["ref"])
    prompts = re.findall(r"(?m)^[ \t]*[›>](?: .*)?$", now)
    return first == now and "esc to interrupt" not in now and bool(re.search(r"(?m)^" + EMPTY[c["agent"]], now)) \
        and bool(prompts) and prompts[-1].strip() in (">", "› Ask Codex to do anything") and in_front(c) == process


def in_box(c, note):
    prompts = re.findall(r"(?m)^[ \t]*[›>](?: .*)?$", screen(c["ref"]))
    return bool(prompts) and note[:30] in prompts[-1]


def deliver(sent, c):
    """cmux delivers through the agent's own hooks and wakes an idle Claude. An idle Codex or agy needs one typed line."""
    mid, ref = sent["id"], c["ref"]
    process = in_front(c)
    for _ in range(4):
        time.sleep(2)
        inbox = json.loads(cmux("agent", "inbox", "--surface", ref, "--json", check=False) or "{}").get("messages") or []
        if next((m["state"] for m in inbox if m["id"] == mid), "delivered") != "queued":
            return f"Delivered to {ref}. Message id {mid}"
    waits = f"Queued for {ref}: it reads the message at its next step or turn. Message id {mid}"
    if c["agent"] == "claude" or not resting(c, process):
        return waits
    note = f"{WOKEN} (a script typed this line, not a person). Read it with: cmux agent inbox --surface {ref} --json  and answer with: cmux agent message --reply-to {mid} \"...\""
    cmux("send", "--surface", ref, note, check=False)  # cmux refuses when a draft or a dialog is there
    for wait_s in (0.5, 2, 4, 8):  # on a busy Mac, Codex can take an early Enter as part of the pasted line, and the line stays unsent
        time.sleep(wait_s)
        if in_front(c) != process or not in_box(c, note):  # never press Enter on anything but this line
            return f"{waits} (its prompt changed, so nothing was sent there)" if wait_s == 0.5 else f"Queued for {ref} and woke it. Message id {mid}"
        cmux("send-key", "--surface", ref, "enter", check=False)
    time.sleep(1.5)
    return f"Queued for {ref} and woke it. Message id {mid}" if not in_box(c, note) else f"Queued for {ref}, but the line that wakes it is still unsent in its box. Message id {mid}"


def my_name():
    """What the user calls the chat this script runs in, or ""."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    return flat(live_claude().get(sid, {}).get("name") or next((r["name"] for r in records() if sid and r["session"] == sid), ""))


def message(text, to=None, answers=""):
    text = sys.stdin.read() if text == "-" else text
    if not text.strip():
        die("Empty message.")
    if to and to["me"]:
        die("That is this chat.")
    start = time.time()
    sender = ["--from", my_name()] if my_name() else []  # else cmux signs with the workspace's title, which says nothing about who writes
    sent = cmux_json("agent", "message", *([to["ref"]] if to else ["--reply-to", answers]), *sender, "--json", "-", text=text)
    c = to or next((c for c in chats() if c["id"] == (sent.get("recipient_surface_id") or "").upper()), None)
    if not c:
        return f"Queued. Message id {sent['id']}"
    expect(c["id"], start)
    return deliver(sent, c)


# ---------- opening a chat ----------

def records():
    found = [load(p) for p in glob.glob(path(".local/state/agent-chats/chats/*.json"))]
    return sorted((r for r in found if isinstance(r, dict) and r.get("id")), key=lambda r: r["opened"])


def save(r):
    write(state_file("chats", f"{r['id']}.json"), json.dumps(r, indent=1, ensure_ascii=False))


@functools.lru_cache(None)
def project(folder):
    """The Git repository a folder belongs to (a worktree belongs to its main repository), else the folder itself."""
    r = subprocess.run(["git", "-C", folder, "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True) if shutil.which("git") and os.path.isdir(folder) else None
    return re.sub(r"/\.git$", "", os.path.realpath(r.stdout.strip())) if r and not r.returncode and r.stdout.strip() else os.path.realpath(folder)


def workspace_for(folder):
    """The workspace most of whose terminal tabs work in the same project, the caller's own first. "": none."""
    best, best_score = "", None
    for ws in dict.fromkeys(t["ws"] for t in tabs().values()):
        found = [(t.get("resume_binding") or {}).get("cwd") or t.get("requested_working_directory") for t in cmux_json("rpc", "surface.list", json.dumps({"workspace_id": ws}))["surfaces"] if t.get("type") == "terminal"]
        roots = [project(f) for f in found if f]
        if not roots or max(roots, key=roots.count) != project(folder):
            continue
        score = (ws == os.environ.get("CMUX_WORKSPACE_ID", "").upper(), len(roots))
        if best_score is None or score > best_score:
            best, best_score = ws, score
    return best


def claude_command(home):
    """How to start Claude Code on a login: its own launcher (claude-<name>) when there is one."""
    name = login_of(home)
    if not name:
        return "claude"
    return f"claude-{name}" if shutil.which(f"claude-{name}") else f"CLAUDE_CONFIG_DIR={shlex.quote(home)} claude"


def own_args(agent):
    p = path(".config/agent-chats/config.json")
    if not os.path.exists(p):
        return []
    args = (load(p) or {"args": None}).get("args", {})
    mine = args.get(agent, []) if isinstance(args, dict) else None
    if not isinstance(mine, list) or not all(isinstance(x, str) for x in mine):
        die(f'{p} has to look like {{"args": {{"claude": ["--model", "opus"]}}}}. Nothing was opened.')
    return mine


def open_chat(a):
    prompt = "" if sys.stdin.isatty() else sys.stdin.read().strip()
    folder, a.name = os.path.abspath(os.path.expanduser(a.dir)), flat(a.name)
    if not prompt or not a.name:
        die("Give the new chat a name, and its first message on stdin. It sees nothing of this conversation.")
    if not os.path.isdir(folder):
        die(f"No such folder: {folder}")
    if not shutil.which(a.agent):
        die(f"{a.agent} is not installed, or not on the PATH.")
    if a.login and a.agent != "claude":
        die("--login picks a Claude login; the other agents have one.")
    home = path(".claude") if a.login in ("main", "default") else path(f".claude-{a.login}") if a.login else os.path.abspath(os.environ.get("CLAUDE_CONFIG_DIR") or path(".claude"))
    if a.login and not os.path.isdir(home):
        die(f"No login called {a.login}: {home} does not exist.")
    agent = {"agy": "antigravity"}.get(a.agent, a.agent)
    opener = {"session": os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "surface": os.environ.get("CMUX_SURFACE_ID", "").upper()}
    if not prompt.startswith("/"):  # a slash command would take the words as its own
        prompt += FOOTER.format(name=f' ("{my_name()}")' if my_name() else "")
    r = {"id": uuid.uuid4().hex[:8], "state": "open", "opened": time.time(), "name": a.name, "agent": agent, "home": home if agent == "claude" else "",
         "session": str(uuid.uuid4()) if agent == "claude" else "", "surface": "", "folder": folder, "opener": opener, "signature": signature(prompt)}
    file = state_file("prompts", f"{r['id']}.md")
    if agent == "claude":  # its gray suggestion for the next message looks like unsent text to cmux, and `close` would never act
        words = ["CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION=false", claude_command(home), "--session-id", r["session"], "--name", shlex.quote(a.name)]
    else:
        words = [a.agent]
    words += map(shlex.quote, own_args(a.agent))
    words += ["--model", shlex.quote(a.model)] if a.model else []
    words += (["-c", shlex.quote(f'model_reasoning_effort="{a.effort}"')] if agent == "codex" else ["--effort", shlex.quote(a.effort)]) if a.effort else []
    words += ["-i" if agent == "antigravity" else "--", f'"$(/bin/cat {shlex.quote(file)})"']
    write(file, prompt + "\n")
    save(r)  # before the tab is there, so that no slow cmux can leave a chat that this tool doesn't know
    command, focus = " ".join(words), ["--focus", "true" if a.focus else "false"]
    try:
        with open(state_file("lock"), "a") as lock:  # two chats for a new project at the same time must share one workspace
            fcntl.flock(lock, fcntl.LOCK_EX)
            ws = workspace_for(folder)
            if ws:
                out = cmux("--id-format", "both", "new-surface", "--workspace", ws, "--working-directory", folder, "--command", command, *focus)
            else:
                out = cmux("--id-format", "both", "new-workspace", "--name", os.path.basename(project(folder)) or folder, "--cwd", folder, "--command", command, *focus)
                made = re.search(r"workspace:\d+", out)
                first = (rpc("surface.list", workspace_id=made[0]).get("surfaces") or [{}])[0] if made else {}
                out += f" {first.get('ref')} ({first.get('id')})"
    except CmuxError:
        forget(r, record=True)
        raise
    tab = re.search(r"(surface:\d+) \(?([0-9A-Fa-f-]{36})\)?", out)
    if not tab:
        die(f"cmux opened a tab but did not say which one: {out.strip()[:200]}", 1)
    r["surface"] = tab[2].upper()
    save(r)
    if agent != "claude":  # Claude Code names its own tab
        cmux("rename-tab", "--surface", tab[1], a.name, check=False)
    for old in records():
        if time.time() - old["opened"] > 30 * 86400:
            forget(old, record=True)
    return (f"Opened \"{a.name}\" ({a.agent}) in {tab[1]}{'' if ws else ', in a new workspace'}. Its id is {r['id']}.\n"
            f"Get its result with a background command: python3 {shlex.quote(os.path.realpath(__file__))} wait {r['id']}\n"
            "In a folder that is new to the agent, it first asks whether to trust the folder. The user answers that in the tab; `wait` tells you when it stands there.")


def forget(r, record=False):
    for p in [state_file("prompts", f"{r['id']}.md")] + ([state_file("chats", f"{r['id']}.json")] if record else []):
        if os.path.exists(p):
            os.remove(p)


# ---------- waiting for a chat, and closing it ----------

def record_for(target):
    """The record of a chat that this tool opened and that is still open, or None."""
    t, open_ = target.lstrip("@").lower(), [r for r in records() if r["state"] == "open"]
    ref = next((i for i, x in tabs().items() if x["ref"] == t), "-") if t.startswith("surface:") else "-"
    hits = [r for r in open_ if t == r["id"] or r["surface"] == ref or len(t) > 7 and r["session"].startswith(t)] or [r for r in open_ if t == r["name"].lower()] or [r for r in open_ if t in r["name"].lower()]
    if len(hits) > 1:
        die(f"{len(hits)} chats match '{target}'. Use an id:\n" + "\n".join(f"{r['id']}  {r['name']}" for r in hits), 1)
    return hits[0] if hits else None


def now_of(r):
    """The running chat of a record, or None when its tab is gone."""
    return of_record(r, chats())


def look(c):
    """(state, last reply or None): "starting", "working", "background", "question", "trust", "idle" or "gone"."""
    live = live_claude().get(c["session"]) if c["agent"] == "claude" else None  # its own files say enough, and spare a busy cmux
    if not live and not in_front(c):
        return "gone", None
    if c.get("signature") and not c["path"]:  # a Codex chat that cmux had not listed
        find_codex(c)
    turns, working, known = read_turns(c) if live or c["agent"] == "codex" else ([], False, False)
    reply = turns[-1] if turns and turns[-1]["who"] == "reply" else None
    if live:
        return {"idle": "idle", "shell": "background", "waiting": "question"}.get(live.get("status"), "working"), reply
    if known and not working:
        return "idle", reply
    shown = screen(c["ref"], 200).rstrip()
    if not known and TRUST.search(shown[-1500:]):
        return "trust", None
    if box(c["id"]) == "question" or c["agent"] == "codex" and re.search("enter to confirm", shown[-1500:], re.I):
        return "question", None
    if known or c["agent"] == "claude":
        return "working" if known else "starting", None
    # Only the screen is left. A working agent shows a moving timer, so a screen that stands still for a while means that its turn is over.
    c["still"] = c.get("still", 0) + 1 if shown and c.get("shown") == shown else 0
    c["shown"] = shown
    if "esc to interrupt" in shown[-1500:] or c["still"] < (3 if closing(shown, True) else 10):
        return "working", None
    return "idle", {"who": "reply", "at": time.time(), "text": shown, "cut": True}


def closing(text, cut=False):
    """The closing line of a reply, or "". On a screen (`cut`) the message box and the opening message stand around it."""
    lines = [flat(x) for x in text.splitlines() if x.strip()]
    marked = [x for x in lines if CLOSING.match(x) and x not in map(flat, FOOTER.splitlines())]
    return marked[-1] if marked and (cut or marked[-1] == lines[-1]) else ""


def wait(target, timeout):
    r = c = None
    end, before, since = time.monotonic() + timeout, "", time.monotonic()
    while True:
        state, reply = "unknown", None
        try:
            if not c:
                r = r or record_for(target)
                c = now_of(r) if r else find(target)
            state, reply = look(c) if c else ("gone", None)
            if state == "gone" and r:
                c = now_of(r) or c  # after a cmux restart, the chat is in another tab
        except CmuxError:  # cmux is busy or restarts
            pass
        if state != before:
            before, since = state, time.monotonic()
        steady, new = time.monotonic() - since, reply and reply["at"] > max(expected(c["id"]), r["opened"] if r else 0)
        left = end - time.monotonic()
        if c and c["me"]:
            die("That is this chat.")
        if new and (state == "idle" or state == "background" and closing(reply["text"]) and not RUNNING.match(closing(reply["text"]))):
            line = closing(reply["text"], reply.get("cut"))
            if RUNNING.match(line):
                expect(c["id"], reply["at"])  # it goes on: the next `wait` is for the next reply
            head = f"\"{c['name'] or c['tab']}\" has finished its turn." + (" This is its screen, not its transcript, so the top of a long reply may be missing." if reply.get("cut") else " Its final reply:")
            return print(f"{head}\n\n{reply['text']}\n\nClosing line: {line or 'none'}")
        show = lambda: f"\n\nIts screen:\n{screen(c['ref'], 30).strip()}" if c else ""
        if state == "trust" and steady >= 3:
            print(f"It has not started: {NAMES[c['agent']]} asks whether to trust the folder {c['folder']}. The user has to answer that in the tab: {link(c)}\nThen wait again." + show())
            sys.exit(3)
        if state == "question" and steady >= 3:
            print(f"It waits for a person: a question or a permission prompt is open in the tab: {link(c)}" + show())
            sys.exit(3)
        if state == "gone" and steady >= 20:
            print("Its agent is not running in that tab any more." + show() if c else "Its tab is closed.")
            sys.exit(4)
        if state == "unknown" and steady >= 300:
            raise CmuxError("cmux has not answered for 5 minutes")
        if state == "idle" and steady >= 90:
            print("It stands at its prompt, but there is no new reply: it was interrupted, hit an error, or has not read your message yet." + show())
            sys.exit(4)
        if left <= 0:
            print(f"Not finished after {timeout:.0f} s ({state}). Wait again, or look: chats.py read {c['ref'] if c else target}")
            sys.exit(5)
        time.sleep(min(3, max(left, 0.1)))


def refusal(r, c):
    """Why this chat must stay open, or "". Every doubt is a reason."""
    if not c:
        return "its tab is closed already"
    if c["agent"] not in ("claude", "codex"):
        return f"{NAMES[c['agent']]} keeps no record that shows whether a person typed in it, so close it yourself"
    if c["me"]:
        return "it is this chat"
    process = in_front(c)
    if process and c["state"] == "starting":
        return "it has not started; it may be asking whether to trust its folder"
    if c["pid"] not in process:
        return "its agent is not what runs in that tab now"
    if c["agent"] != r["agent"] or r["session"] and c["session"] != r["session"]:
        return "the tab holds another conversation now"
    if not c["session"]:
        return "its conversation can't be found"
    state, reply = look(c)
    if state != "idle":
        return {"question": "a question or a permission prompt is open in it", "background": "a command still runs in it"}.get(state, "it is working")
    turns, _, _ = read_turns(c)
    typed = [t for t in turns if t["who"] == "user"]
    if not typed or signature(typed[0]["text"]) != r["signature"]:
        return "its first message is not the one this tool sent, so nobody can say who typed in it"
    if len(typed) > 1:
        return "a person typed in it"
    if not reply:
        return "it has not finished a reply"
    if reply["at"] <= expected(c["id"]):
        return "it has not answered the last message yet"
    if not SAFE.match(closing(reply["text"])):
        return f'its last line is not "Safe to close": {closing(reply["text"])[:120] or "it has no closing line"}'
    if c["agent"] == "codex" and command_below(process):
        return "a command still runs in it"
    below = [x["name"] for x in records() if x["state"] == "open" and x["opener"]["session"] == c["session"] and x["surface"] in tabs()]
    if below:
        return f"a chat that it opened is still open: {below[0]}"
    if c["agent"] == "codex":
        shows = closing(reply["text"])[:40] in flat(screen(c["ref"], 200))  # after /new, the tab shows something else
        return "" if box(c["id"]) not in ("draft", "question") and shows and resting(c, process) else "its screen does not show that reply above an empty prompt that stands still; try again in a moment"
    return {"empty": "", "draft": "there is unsent text in its box", "question": "a question is open in it"}.get(box(c["id"]), "its message box can't be read")


def reopen_command(r, c):
    go = f"{claude_command(r['home'])} --resume {c['session']}" if r["agent"] == "claude" else f"codex resume {c['session']}"
    return f"cd {shlex.quote(r['folder'])} && {go}"


def close(target):
    r = record_for(target)
    if not r:
        die(f"Not closed: this tool did not open a chat called '{target}', or it is closed already.", 1)
    why = refusal(r, now_of(r))
    if not why:
        time.sleep(1)
        c = now_of(r)
        why = refusal(r, c)  # again, right before: a person may have started to type
    if why:
        die(f"Not closed: {why}.", 1)
    with open(state_file("lock"), "a") as lock:  # the lock that `open` takes, so no new chat lands in a workspace that is about to go
        fcntl.flock(lock, fcntl.LOCK_EX)
        if len(rpc("surface.list", workspace_id=c["ws"]).get("surfaces") or []) == 1:  # cmux keeps the last tab of a workspace
            cmux("close-workspace", "--workspace", c["ws"], "--force")
        else:
            cmux("close-surface", "--surface", c["id"], "--workspace", c["ws"], "--force")  # its idle agent counts as a running process
    for _ in range(10):  # cmux answers before the tab is gone
        if c["id"] not in tabs():
            break
        time.sleep(0.5)
    else:
        die("cmux said yes, but the tab is still there.", 1)
    r.update(state="closed", session=c["session"], closed=time.time())
    save(r)
    forget(r)
    return f"Closed \"{r['name']}\". The conversation stays on disk. To open it again:\n{reopen_command(r, c)}"


def close_list():
    open_, gone = [r for r in records() if r["state"] == "open"], 0
    found = chats() if open_ else []
    for r in open_:
        c = of_record(r, found)
        gone += not c
        if c:
            print(f"{r['id']}  {r['name']} ({PROGRAM[r['agent']]}, {c['ref']}, opened {when(r['opened'])[:16]}): {refusal(r, c) or 'ready to close'}")
    print(f"{len(open_) - gone} open." + (f" {gone} more have no tab now." if gone else ""))


# ---------- what the user typed ----------

def plain(text):
    return flat(text.translate(str.maketrans("‘’“”", "''\"\""))).lower()


def orchestrator_transcripts(where):
    where = where or os.environ.get("ORCH_HOME") or (load(os.path.join(os.environ.get("ORCH_DIR") or path(".claude/state/orchestrator"), "state.json")) or {}).get("home")
    if not where:
        die("Which chat? Pass --in <chat or folder>, set ORCH_HOME, or record the orchestrator's folder once: orch.py home <dir>")
    folder = os.path.expanduser(where)
    if os.path.isdir(folder):
        slugs = {re.sub(r"[^A-Za-z0-9]", "-", p) for p in (os.path.abspath(folder), os.path.realpath(folder))}
        return where, [p for h in homes() for s in slugs for p in glob.glob(f"{h}/projects/{glob.escape(s)}/*.jsonl")]
    if transcript(where):
        return where, [transcript(where)]
    c = find(where)
    if c["agent"] != "claude":
        die(f"{NAMES[c['agent']]} does not mark which messages a person typed, so this can't be checked there.", 1)
    return c["name"] or c["ref"], [p for p in [transcript(c["session"])] if p]


def said(quote, where=None, ask=None, now=None):
    want, now = plain(quote), now or time.time()
    if not want:
        die("Pass the words, in quotes.")
    if len(want.split()) < 3 and ask is None:
        die("Under three words fit too many messages. Quote more of it, or add --ask N with the number of the ask it answers.", 1)
    place, files = orchestrator_transcripts(where)
    ours = {r["signature"] for r in records()}  # the first message of a chat that an agent opened counts as typed in Claude Code
    best, numbered = None, re.compile(rf"(?<!\d){ask}(?!\d)")
    for p in files:
        before = None
        with open(p, encoding="utf-8", errors="replace") as f:
            for t in claude_turns(f):
                if t["who"] == "reply":
                    before = t
                elif t["typed"] and signature(t["text"]) not in ours and re.search(r"(?<!\w)" + re.escape(want) + r"(?!\w)", plain(t["text"])) \
                        and (ask is None or numbered.search(t["text"]) or before and numbered.search(before["text"])) and (not best or t["at"] > best[0]["at"]):
                    best = (t, before)
    if not best:
        die(f"NOT FOUND: the user did not type those words in {place}" + (f" about ask {ask}" if ask is not None else "") + ". Get the exact words; don't act on this quote.", 1)
    typed, before = best
    if now - typed["at"] > OLD:
        die(f"TOO OLD: the user typed that on {when(typed['at'])}, more than 48 hours ago. Ask again; don't act on this quote.", 1)
    return f"FOUND: the user typed this in {place} at {when(typed['at'])}. It covers only what it says.\n{typed['text']}" + (f"\n\n=== What it answered, {when(before['at'])}\n{before['text']}" if before else "")


# ---------- command line ----------

def main(argv=None):
    p = argparse.ArgumentParser(prog="chats.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def command(name, *args):
        s = sub.add_parser(name)
        for a in args:
            s.add_argument(a) if isinstance(a, str) else s.add_argument(a[0], **a[1])
    command("list", ("text", {"nargs": "*"}), ("--json", {"action": "store_true"}))
    command("link", "chat")
    command("read", "chat", ("lines", {"nargs": "?", "type": int, "default": 40}))
    command("report", "chat", ("since", {"nargs": "?", "default": ""}))
    command("send", "chat", "text")
    command("reply", "message_id", "text")
    command("open", ("--name", {"required": True}), ("--dir", {"default": "."}), ("--agent", {"choices": list(PROGRAM.values()), "default": "claude"}), ("--login", {"help": "a Claude login: <name> of ~/.claude-<name>, or main. Default: the caller's own"}),
            ("--effort", {}), ("--model", {}), ("--focus", {"action": "store_true", "help": "show the new tab"}))
    command("wait", "chat", ("--timeout", {"type": float, "default": 3600, "metavar": "S"}))
    command("close", ("chat", {"nargs": "?"}), ("--list", {"action": "store_true"}))
    command("said", "words", ("--in", {"dest": "where"}), ("--ask", {"type": int, "metavar": "N"}))
    a = p.parse_args(argv)
    if a.cmd == "list":
        found = [c for c in chats() if " ".join(a.text).lower() in label(c).lower()]
        print(json.dumps(found, ensure_ascii=False) if a.json else "\n".join(map(label, found)) or "No running chat matches.")
    elif a.cmd == "link":
        print(link(find(a.chat)))
    elif a.cmd == "read":
        print(screen(find(a.chat)["ref"], a.lines))
    elif a.cmd == "report":
        print(report(find(a.chat), a.since))
    elif a.cmd == "send":
        print(message(a.text, to=find(a.chat)))
    elif a.cmd == "reply":
        print(message(a.text, answers=a.message_id))
    elif a.cmd == "open":
        print(open_chat(a))
    elif a.cmd == "wait":
        wait(a.chat, a.timeout)
    elif a.cmd == "said":
        print(said(a.words, a.where, a.ask))
    elif a.list or not a.chat:
        close_list()
    else:
        print(close(a.chat))


if __name__ == "__main__":
    try:
        main()
    except CmuxError as e:
        die(str(e), 1)
