#!/usr/bin/env python3
"""orch.py: what one coordinating chat has to remember, on disk (asks, holds, workers, peers, a log).

One JSON file holds the live state. The log is one JSONL file per month, and pruned records move to an archive file.
Every write takes a file lock and replaces the state file in one step, so a worker and the orchestrator can write at once.

Store: $ORCH_DIR or ~/.claude/state/orchestrator/
  state.json             asks, workers, peers, holds
  log-YYYY-MM.jsonl      one line per event
  archive-YYYY-MM.jsonl  closed records that `prune` moved out

Ask numbers never change and are never used twice, so the user's "yes 7" always means ask 7.
Run `orch.py <command> -h` for a command's options. macOS and Linux, Python 3.9+, nothing to install.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(os.path.realpath(__file__))
FOCUS_MAX = 1300
SHORT_MAX = 80
WORKER_STALE_H, ASK_STALE_H, ANSWERED_STALE_H = 6, 72, 24


# ---------- time and files ----------

def now() -> datetime:
    fixed = os.environ.get("ORCH_NOW")  # for tests
    return datetime.fromisoformat(fixed) if fixed else datetime.now().astimezone()


def iso() -> str:
    return now().isoformat(timespec="minutes")


def parse_ts(s: str | None) -> datetime | None:
    try:
        dt = datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=now().tzinfo)


def age_h(ts: str | None) -> float:
    dt = parse_ts(ts)
    return (now() - dt).total_seconds() / 3600 if dt else 0


def store_dir() -> Path:
    d = Path(os.environ.get("ORCH_DIR") or Path.home() / ".claude/state/orchestrator")
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def month_file(kind: str) -> Path:
    return store_dir() / f"{kind}-{now():%Y-%m}.jsonl"


def load() -> dict:
    st = {"version": 1, "next_ask": 1, "home": "", "areas": [], "asks": [], "workers": [], "peers": [], "holds": []}
    p = store_dir() / "state.json"
    if p.exists():
        try:
            st.update(json.loads(p.read_text(encoding="utf-8")))
        except ValueError as e:
            die(f"{p} is not valid JSON ({e}). Nothing was changed. Repair it, or move it away to start empty.")
    return st


@contextlib.contextmanager
def locked():
    """The state under an exclusive lock, saved on a normal exit."""
    d = store_dir()
    with open(d / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        st = load()
        yield st
        tmp = d / f".state-{os.getpid()}.json"
        tmp.write_text(json.dumps(st, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, d / "state.json")


def append(path: Path, rows: list[dict]) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def append_log(kind: str, text: str, ref: str = "") -> None:
    append(month_file("log"), [{"ts": iso(), "kind": kind, "text": text, **({"ref": ref} if ref else {})}])


def read_log(n: int) -> list[dict]:
    lines: list[str] = []
    for f in sorted(store_dir().glob("log-*.jsonl"))[-2:]:
        lines += f.read_text(encoding="utf-8").splitlines()
    out = []
    for ln in lines[-n:] if n > 0 else []:
        with contextlib.suppress(ValueError):
            out.append(json.loads(ln))
    return out


# ---------- helpers ----------

def die(msg: str) -> None:
    print(f"orch: {msg}", file=sys.stderr)
    sys.exit(2)


def shorten(text: str, n: int = SHORT_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def find(items: list[dict], key: str, val: str) -> dict | None:
    return next((i for i in items if i.get(key) == val), None)


def need(items: list[dict], key: str, val: str, what: str) -> dict:
    hit = find(items, key, val)
    if not hit:
        die(f"no {what} {val}")
    return hit


def flagged(item: dict) -> str:
    return f"  [!{item['flag']}]" if item.get("flag") else ""


def with_status(items: list[dict], *statuses: str) -> list[dict]:
    return [i for i in items if i.get("status") in statuses]


def areas(st: dict) -> list[str]:
    """`top` first, then the user's own areas in the order they were first used, `fyi` last."""
    return ["top"] + [a for a in st["areas"] if a not in ("top", "fyi")] + ["fyi"]


# ---------- asks ----------

def cmd_ask(a) -> None:
    if a.action == "list":
        for r in load()["asks"]:
            if a.all or r["status"] in ("open", "answered"):
                print(f"#{r['id']} [{r['status']}/{r['area']}] {r['short']}")
        return
    if a.action == "show":
        print(json.dumps(need(load()["asks"], "id", a.ref, "ask"), indent=1, ensure_ascii=False))
        return
    if a.action == "add":
        text = a.full or " ".join([a.ref or "", *a.rest]).strip()
        area = " ".join(a.area.lower().split())
        if not text or not area:
            die('ask add needs --text "..." and an --area that is not empty')
        with locked() as st:
            aid = str(st["next_ask"])
            st["next_ask"] += 1
            if area not in st["areas"]:
                st["areas"].append(area)
            short = shorten(a.short or text)
            st["asks"].append({"id": aid, "short": short, "ask": text, "options": [o.strip() for o in (a.options or "").split("|") if o.strip()],
                               "rec": a.rec or "", "reply": a.reply or "", "area": area, "status": "open", "created": iso(), "answer": "", "note": a.note or ""})
        append_log("ask", f"added #{aid}: {short}", aid)
        print(aid)
        return

    text = " ".join(a.rest)
    if a.action in ("answer", "note") and not text:
        die(f"ask {a.action} needs the text")
    with locked() as st:
        r = need(st["asks"], "id", a.ref, "ask")
        if a.action == "answer":
            r.update(status="answered", answered_at=iso(), answer=" | ".join(x for x in (r["answer"], text) if x))
            r.pop("closed_at", None)
        elif a.action == "note":
            r["note"] = text
        else:
            r.update(status="done" if a.action == "done" else "dropped", closed_at=iso())
            r["note"] = text or r["note"]
        r.pop("flag", None)
    append_log("ask", f"{a.action} #{a.ref}" + (f": {text}" if text else ""), a.ref)
    print(f"#{a.ref} {r['status']}")


# ---------- workers, peers, holds ----------

def cmd_worker(a) -> None:
    with locked() as st:
        w = find(st["workers"], "id", a.ref)
        if a.action == "add":
            verb = "updated" if w else "launched"
            if not w:
                w = {"id": a.ref, "launched": iso()}
                st["workers"].append(w)
            w.update({k: v for k in ("task", "out", "login", "next", "pr", "ask") if (v := getattr(a, k))})
            if not w.get("task"):
                die("worker add needs the task")
            w["status"] = "running"
            msg = f"{verb} {a.ref}: {shorten(w['task'], 100)}"
        else:
            w = need(st["workers"], "id", a.ref, "worker")
            w.update(status="done" if a.action == "done" else "failed", closed_at=iso())
            if a.task:
                w["result"] = a.task
            msg = f"{w['status']} {a.ref}" + (f": {a.task}" if a.task else "")
        w.pop("flag", None)
    append_log("worker", msg, a.ref)
    print(msg)


def cmd_peer(a) -> None:
    with locked() as st:
        p = find(st["peers"], "chat", a.chat)
        if a.action == "drop":
            need(st["peers"], "chat", a.chat, "peer").update(status="gone", closed_at=iso())
            msg = f"peer {a.chat} gone"
        else:
            if not p:
                p = {"chat": a.chat}
                st["peers"].append(p)
            p.update({k: v for k in ("name", "login", "folder", "owns") if (v := getattr(a, k))})
            if a.reported:  # how far the user has been told about this chat; `chats.py report` takes it as `since`
                t = now() if a.reported == "now" else parse_ts(a.reported)
                if not t:
                    die(f"--reported takes now or an ISO time, not {a.reported}")
                p["reported"] = t.isoformat(timespec="seconds")
            p.update(status="live", updated=iso())
            p.pop("flag", None)
            msg = f"peer {a.chat} = {p.get('name', '?')} ({p.get('owns', '')})"
    append_log("peer", msg, a.chat)
    print(msg)


def cmd_hold(a) -> None:
    with locked() as st:
        if a.action == "add":
            hid = f"h{max([int(h['id'][1:]) for h in st['holds']], default=0) + 1}"
            st["holds"].append({"id": hid, "text": a.text, "added": iso()})
            msg = f"hold {hid}: {a.text}"
        else:
            h = need(st["holds"], "id", a.text, "hold")
            st["holds"].remove(h)
            msg = f"hold {a.text} lifted: {h['text']}"
    append_log("hold", msg)
    print(msg)


def cmd_log(a) -> None:
    if a.text:
        append_log(a.kind, " ".join(a.text), a.ref or "")
        return
    for ln in read_log(a.n):
        print(f"{ln['ts'][5:16]} {ln['kind']}: {ln['text']}")


def cmd_home(a) -> None:
    """The folder the orchestrator chat works in: agent-chats looks there for what the user typed."""
    if a.dir:
        d = os.path.realpath(os.path.expanduser(a.dir))
        if not os.path.isdir(d):
            die(f"no such folder: {a.dir}")
        with locked() as st:
            st["home"] = d
        append_log("home", d)
    print(load()["home"] or "No folder recorded. Run: orch.py home <dir>")


# ---------- views ----------

def ask_line(r: dict) -> str:
    bits = [f"#{r['id']} {r['short']}"]
    if r["reply"]:
        bits.append(f'reply "{r["reply"]}"')
    if r["rec"] and r["rec"] != r["reply"]:
        bits.append(f"rec: {shorten(r['rec'], 40)}")
    return " | ".join(bits) + flagged(r)


def build_brief(st: dict, log_n: int = 4) -> str:
    out = [f"ORCH BRIEF {iso()[:16]} (full text of an ask: orch.py ask show N)"]
    if st["holds"]:
        out += ["HOLDS:"] + [f"  {h['id']} {h['text']}" for h in st["holds"]]
    opened = with_status(st["asks"], "open")
    main, fyi = [r for r in opened if r["area"] != "fyi"], [r for r in opened if r["area"] == "fyi"]
    if main:
        out.append(f'OPEN ASKS ({len(main)}; "yes N" from the user means ask N):')
        for area in areas(st):
            group = [r for r in main if r["area"] == area]
            if group:
                out += [f" {area}:"] + [f"  {ask_line(r)}" for r in group]
    if fyi:
        out.append("FYI, the default applies unless the user objects: " + ", ".join(f"#{r['id']}" for r in fyi))
    answered = with_status(st["asks"], "answered")
    if answered:
        out.append(f"ANSWERED, ACTION OWED ({len(answered)}):")
        out += [f"  #{r['id']} {shorten(r['short'], 45)} -> {shorten(r['answer'], 60)}{flagged(r)}" for r in answered]
    running = with_status(st["workers"], "running")
    if running:
        out.append(f"WORKERS ({len(running)}):")
        for w in running:
            bits = [f"  {w['id']}: {shorten(w['task'], 50)}" + (f" (#{w['ask']})" if w.get("ask") else "")]
            bits += [f"out {w['out']}"] if w.get("out") else []
            bits += [f"next: {shorten(w['next'], 40)}"] if w.get("next") else []
            out.append(" | ".join(bits) + flagged(w))
    peers = with_status(st["peers"], "live")
    if peers:
        out.append(f"PEERS ({len(peers)}):")
        for p in peers:
            told = f"reported to {p['reported'][:16]}" if p.get("reported") else "never reported"
            login = f" [{p['login']}]" if p.get("login") else ""
            out.append(f"  {p['chat']} {p.get('name', '')}{login}: {shorten(p.get('owns', ''), 50)} | {told}{flagged(p)}")
    recent = read_log(log_n)
    if recent:
        out += ["RECENT:"] + [f"  {ln['ts'][11:16]} {shorten(ln['text'], 90)}" for ln in recent]
    return "\n".join(out)


def cmd_brief(a) -> None:
    text = build_brief(load(), a.log)
    print(text)
    if a.size:
        print(f"[{len(text)} chars, ~{len(text) // 4} tokens]", file=sys.stderr)


def build_focus(st: dict) -> str:
    opened = [r for r in with_status(st["asks"], "open") if r["area"] != "fyi"]
    parts = [
        f"State lives in orch.py. First action after compacting: run `python3 {HERE} brief`, and reread nothing else to rebuild it.",
        "Keep every fact the user stated this session about what they did or changed, and any ask they answered since the last orch.py write.",
    ]
    for label, items in (("Top asks", [f"#{r['id']} {shorten(r['short'], 45)}" for r in opened if r["area"] == "top"]),
                         ("Open asks", [r["id"] for r in opened]),
                         ("Answered, action owed", ["#" + r["id"] for r in with_status(st["asks"], "answered")]),
                         ("Workers", [w["id"] for w in with_status(st["workers"], "running")]),
                         ("Peers", [f"{p.get('name') or '?'}@{p['chat']}" for p in with_status(st["peers"], "live")])):
        if items:
            parts.append(f"{label}: {', '.join(items)}.")
    text = " ".join(parts)
    return text if len(text) <= FOCUS_MAX else text[: FOCUS_MAX - 1].rstrip() + "…"


def cmd_focus(a) -> None:
    print(build_focus(load()))


def cmd_render(a) -> None:
    """Every open ask in full, for the user to read."""
    st = load()
    titles = {"top": "Top", "fyi": "FYI (the default applies unless you object)"}
    lines = [f"# What's waiting on you ({now():%b %d, %H:%M})", "", 'Reply with the words in quotes, or "yes N" to take the recommendation on item N.', ""]
    for area in areas(st):
        group = [r for r in with_status(st["asks"], "open") if r["area"] == area]
        if not group:
            continue
        lines.append(f"## {titles.get(area) or area[:1].upper() + area[1:]}")
        for r in group:
            line = f"{r['id']}. {r['ask']}"
            if r["options"]:
                line += " Options: " + "; ".join(r["options"]) + "."
            if r["rec"] and "recommend" not in r["ask"].lower():
                line += f" Recommended: {r['rec']}."
            if r["reply"] and f'"{r["reply"]}"' not in r["ask"]:
                line += f' Reply "{r["reply"]}".'
            lines.append(line)
        lines.append("")
    if len(lines) == 4:
        lines = ["Nothing is waiting on you."]
    text = "\n".join(lines).rstrip() + "\n"
    if a.out:
        Path(a.out).expanduser().write_text(text, encoding="utf-8")
        print(a.out)
    else:
        print(text, end="")


# ---------- reconcile and prune ----------

def live_chats() -> tuple[list[dict] | None, str]:
    """(chats open in cmux now, or None; why not). From the agent-chats skill that sits beside this one."""
    script = Path(os.environ.get("ORCH_CHATS") or HERE.parents[2] / "agent-chats/scripts/chats.py")
    if not script.exists():
        return None, "the agent-chats skill is not installed beside this one"
    try:
        r = subprocess.run([sys.executable, str(script), "list", "--json"], capture_output=True, text=True, timeout=150)
        return (json.loads(r.stdout), "") if r.returncode == 0 else (None, shorten(r.stderr or "chats.py list failed", 120))
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return None, f"chats.py list failed ({type(e).__name__})"


def pr_state(pr: str) -> str | None:
    """merged, closed or open. pr: a URL or owner/repo#N. None when gh can't say."""
    m = re.fullmatch(r"([\w.-]+/[\w.-]+)#(\d+)", pr)
    try:
        r = subprocess.run(["gh", "pr", "view", *([m[2], "-R", m[1]] if m else [pr]), "--json", "state"], capture_output=True, text=True, timeout=30)
        return json.loads(r.stdout)["state"].lower() if r.returncode == 0 else None
    except (subprocess.SubprocessError, OSError, ValueError, KeyError):
        return None


def gather(st: dict, use_gh: bool = True, use_peers: bool = True) -> tuple[dict, list[dict] | None, list[str]]:
    """What the world says, looked up before the lock is taken, so a slow gh or cmux blocks nobody: ({pr: state}, chats, what was skipped)."""
    prs = {w["pr"] for w in with_status(st["workers"], "running") if w.get("pr")} if use_gh else set()
    skipped, states, chats = [], {}, None
    if prs and not shutil.which("gh"):
        skipped.append(f"skipped {len(prs)} pull request(s): install gh (https://cli.github.com) to check them")
    elif prs:
        states = {pr: pr_state(pr) for pr in prs}
        skipped += [f"skipped {pr}: gh could not read it" for pr, state in states.items() if not state]
    if use_peers and with_status(st["peers"], "live"):
        chats, why = live_chats()
        if chats is None:
            skipped.append(f"skipped the peer chats: {why}")
    return states, chats, skipped


def reconcile(st: dict, states: dict, chats: list[dict] | None) -> list[str]:
    """Flag what looks finished, gone or forgotten. Never deletes or closes anything."""
    flags: list[str] = []

    def flag(item: dict, why: str, label: str) -> None:
        item["flag"] = why
        flags.append(f"{label}: {why}")

    def chat(key: str) -> dict | None:
        return next((c for c in chats or [] if key in (c.get("ref"), c.get("id"), c.get("session"), c.get("name"))), None)

    for item in st["workers"] + st["peers"] + st["asks"]:
        item.pop("flag", None)
    for w in with_status(st["workers"], "running"):
        label, out = f"worker {w['id']}", Path(os.path.expanduser(w.get("out") or ""))
        if w.get("out") and out.is_file() and out.stat().st_mtime >= parse_ts(w["launched"]).timestamp():
            flag(w, "output written; read it, then worker done", label)
        elif states.get(w.get("pr")) in ("merged", "closed"):
            flag(w, f"pull request {states[w['pr']]}", label)
        elif age_h(w["launched"]) > WORKER_STALE_H:
            flag(w, f"no output after {age_h(w['launched']):.0f}h", label)
    for p in with_status(st["peers"], "live") if chats is not None else []:
        label, c = " ".join(f"peer {p['chat']} {p.get('name', '')}".split()), chat(p["chat"])
        if not c:
            flag(p, "not among the open chats (closed?)", label)
        elif c.get("state") == "needsInput":
            flag(p, "needs input", label)
    for r in st["asks"]:
        label = f"ask #{r['id']}"
        if r["status"] == "answered":
            on_it = [w for w in st["workers"] if w.get("ask") == r["id"]]
            if on_it and not with_status(on_it, "running"):
                flag(r, "its workers finished; mark it done or follow up", label)
            elif not on_it and age_h(r["answered_at"]) > ANSWERED_STALE_H:
                flag(r, f"answered {age_h(r['answered_at']):.0f}h ago, and no worker is on it", label)
        elif r["status"] == "open" and age_h(r["created"]) > ASK_STALE_H:
            flag(r, f"open {age_h(r['created']) / 24:.0f}d; still true?", label)
    return flags


def cmd_reconcile(a) -> None:
    states, chats, skipped = gather(load(), not a.no_gh, not a.no_peers)
    with locked() as st:
        flags = reconcile(st, states, chats)
    append_log("reconcile", f"{len(flags)} flags")
    print("\n".join(flags or ["reconcile: nothing stale"]))
    print("\n".join(skipped), end="\n" if skipped else "")


def cmd_prune(a) -> None:
    cutoff, moved = now() - timedelta(days=a.days), []
    with locked() as st:
        for kind, key in (("ask", "asks"), ("worker", "workers"), ("peer", "peers")):
            old = [i for i in st[key] if i["status"] in ("done", "dropped", "failed", "gone") and (parse_ts(i.get("closed_at")) or now()) < cutoff]
            moved += [{"kind": kind, "archived": iso(), **i} for i in old]
            st[key] = [i for i in st[key] if i not in old]
        if moved:  # to the archive first, so that nothing is lost if the state can't be saved
            append(month_file("archive"), moved)
    append_log("prune", f"archived {len(moved)} records")
    print(f"archived {len(moved)} records to {month_file('archive')}")


# ---------- command line ----------

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="orch.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("ask", help="add, answer, done, drop, note, show or list the questions for the user")
    sp.add_argument("action", choices=["add", "answer", "done", "drop", "note", "show", "list"])
    sp.add_argument("ref", nargs="?", help="ask number (not for add and list)")
    sp.add_argument("rest", nargs="*", help="the user's words, the evidence, the reason or the note")
    sp.add_argument("--text", dest="full", help="add: the whole ask in plain words")
    sp.add_argument("--short", help=f"add: one line for the brief, up to {SHORT_MAX} characters")
    sp.add_argument("--options", help='add: "a|b|c"')
    sp.add_argument("--rec", help="add: your recommendation")
    sp.add_argument("--reply", help="add: the exact words the user replies with")
    sp.add_argument("--area", default="top", help="add: top (needed soon), fyi (a default applies unless the user objects), or any word of your own")
    sp.add_argument("--note", help="add: extra context")
    sp.add_argument("--all", action="store_true", help="list: closed ones too")
    sp.set_defaults(fn=cmd_ask)

    sp = sub.add_parser("worker", help="add, done or fail a worker (add on a known id updates it)")
    sp.add_argument("action", choices=["add", "done", "fail"])
    sp.add_argument("ref", help="agent id, task id or any name")
    sp.add_argument("task", nargs="?", help="add: the task; done and fail: the result")
    sp.add_argument("--out", help="the report file it writes; reconcile watches it")
    sp.add_argument("--ask", help="the ask it carries out")
    sp.add_argument("--pr", help="a pull request: URL or owner/repo#N")
    sp.add_argument("--next", help="what you do once it has finished")
    sp.add_argument("--login", help="the account or agent it runs on")
    sp.set_defaults(fn=cmd_worker)

    sp = sub.add_parser("peer", help="set or drop another chat you coordinate with")
    sp.add_argument("action", choices=["set", "drop"])
    sp.add_argument("chat", help="its cmux ref (surface:N), session id or exact name")
    sp.add_argument("--name")
    sp.add_argument("--login")
    sp.add_argument("--folder")
    sp.add_argument("--owns", help="what it is responsible for")
    sp.add_argument("--reported", help="now, or the ISO time of its last reply that you told the user about")
    sp.set_defaults(fn=cmd_peer)

    sp = sub.add_parser("hold", help="a standing rule from the user: add <text>, or drop <hN>")
    sp.add_argument("action", choices=["add", "drop"])
    sp.add_argument("text")
    sp.set_defaults(fn=cmd_hold)

    sp = sub.add_parser("log", help="append a line; without text, show the last ones")
    sp.add_argument("text", nargs="*")
    sp.add_argument("--kind", default="note")
    sp.add_argument("--ref")
    sp.add_argument("-n", type=int, default=20)
    sp.set_defaults(fn=cmd_log)

    sp = sub.add_parser("home", help="record or show the folder the orchestrator chat works in")
    sp.add_argument("dir", nargs="?")
    sp.set_defaults(fn=cmd_home)

    sp = sub.add_parser("brief", help="everything needed to go on after a compaction, in about 2k tokens")
    sp.add_argument("--log", type=int, default=4, help="how many log lines to show")
    sp.add_argument("--size", action="store_true", help="print the size to stderr")
    sp.set_defaults(fn=cmd_brief)

    sp = sub.add_parser("focus", help=f"text for /compact, at most {FOCUS_MAX} characters")
    sp.set_defaults(fn=cmd_focus)

    sp = sub.add_parser("render", help="every open ask in full, for the user")
    sp.add_argument("--out", help="write it to this file")
    sp.set_defaults(fn=cmd_render)

    sp = sub.add_parser("reconcile", help="flag finished workers, merged pull requests, closed chats and old asks; deletes nothing")
    sp.add_argument("--no-gh", action="store_true")
    sp.add_argument("--no-peers", action="store_true")
    sp.set_defaults(fn=cmd_reconcile)

    sp = sub.add_parser("prune", help="move records closed more than N days ago to the archive")
    sp.add_argument("--days", type=float, default=3)
    sp.set_defaults(fn=cmd_prune)

    a = ap.parse_args(argv)
    if a.cmd == "ask" and a.action not in ("add", "list") and not a.ref:
        die(f"ask {a.action} needs an ask number")
    a.fn(a)


if __name__ == "__main__":
    main()
