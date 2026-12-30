#!/usr/bin/env python3
"""How much of each plan is left, in one line, without a model call.

  quota.py line               one line from the caches; starts a background refresh when they are old
  quota.py json               the same reading in full
  quota.py refresh [codex|agy] ask the CLIs now and print the line
  quota.py state <codex|agy|claude>
                              one word and the reason, such as "TIGHT (7d 81% used, resets in 3d4h)";
                              refreshes that reading first when it is old. codex-run.sh's gate uses it

  QUOTA claude 5h 42%/2h10m 7d 30%/4d2h H=0.96 OPEN | codex 7d 81%/3d4h H=0.42 TIGHT | agy 5h 2% 7d 5%/4d H=1.50 OPEN | prefer=claude

Percentages are used, and the time after the slash is until the reset. H is a pace: the share of the quota left
divided by the share of the window left. 1.0 runs out exactly at the reset, below 1 runs out before it.
  CLOSED  under 3% left, or under 10% left and running out before the reset
  TIGHT   under 25% left, or H under 0.7
  OPEN    anything else
prefer=<claude|codex|agy|either> says where work that could go anywhere should go. A family must be clearly ahead
(1.25 times the other's H) to be preferred, and agy only when the others are CLOSED. use=<login> means your other Claude login has room and this one doesn't.

Where the numbers come from. Nothing here reads a login token or sends a prompt:
  claude  the file the claude-accounts skill's statusline step writes; no segment without it
  codex   `codex app-server`, method account/rateLimits/read
  agy     `agy usage --json`
A CLI that is not installed, or has never answered, has no segment.

`line` never waits for a CLI, so it is safe as a UserPromptSubmit hook. The caches are in
$XDG_CACHE_HOME/cross-model-delegation (~/.cache by default).
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HOME = os.path.expanduser("~")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), "cross-model-delegation")
ACCOUNTS = os.environ.get("CLAUDE_ACCOUNTS_CACHE") or os.path.join(HOME, ".claude", "claude-accounts-usage.json")
TTL = {"codex": 600, "agy": 900}      # seconds before a reading is worth refreshing
STALE, GONE = 6 * 3600, 7 * 86400     # an older reading steers nothing; after a week it isn't shown either
LOCK_MAX = 180                        # a refresh takes seconds, so an older lock is a dead one
WINDOW = {"5h": 5 * 3600, "7d": 7 * 86400}
CAP, FLOOR = 3.0, 0.02
HARD_CLOSED, CLOSED, TIGHT, TIGHT_H, AHEAD = 3, 10, 25, 0.7, 1.25


# ---------- small helpers ----------

def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(name, data):
    os.makedirs(CACHE, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=CACHE, prefix=".quota.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, cache_file(name))  # a reader never sees half a file


def cache_file(name):
    return os.path.join(CACHE, f"quota-{name}.json")


def number(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def epoch(v):
    if number(v) is not None:
        return int(v / 1000) if v > 1e12 else int(v)
    try:
        return int(datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def dur(sec):
    sec = max(int(sec), 0)
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    return f"{d}d{h}h" if d else f"{h}h{m:02d}m" if h else f"{m}m"


# ---------- scoring ----------

def bucket(name, used, resets_at, now, window=None):
    """One scored window, or None when the reading is unusable."""
    used, resets_at = number(used), epoch(resets_at) if resets_at else None
    if used is None:
        return None
    if resets_at and resets_at <= now:  # the window ended since the reading: nothing is known to be used
        used, resets_at = 0.0, None
    used = round(min(max(used, 0.0), 100.0), 1)
    left = resets_at - now if resets_at else None
    window = window or WINDOW.get(name, WINDOW["7d"])
    share = max(min(left / window, 1.0), FLOOR) if left is not None else 1.0
    pace = CAP if left is None and used == 0 else min((100 - used) / 100 / share, CAP)
    return {"name": name, "used": used, "remaining": round(100 - used, 1), "H": pace, "left_s": left, "resets_at": resets_at}


def score(buckets):
    """(H, state) of the tightest window, because that is the one that stops work."""
    live = [b for b in buckets if b]
    if not live:
        return None, "UNKNOWN"
    pace = min(b["H"] for b in live)
    if any(b["remaining"] < HARD_CLOSED or (b["remaining"] < CLOSED and b["H"] < 1) for b in live):
        return pace, "CLOSED"
    return pace, "TIGHT" if pace < TIGHT_H or any(b["remaining"] < TIGHT for b in live) else "OPEN"


def segment(label, buckets, observed_at, now):
    buckets = [b for b in buckets if b]
    pace, state = score(buckets)
    return {"label": label, "buckets": buckets, "H": pace, "state": state, "age_s": max(int(now - (observed_at or now)), 0),
            "stale": bool(observed_at and now - observed_at > STALE)}


def fresh(seg):
    return seg if seg and seg["age_s"] < GONE else None


def usable(seg):
    return seg if seg and seg["H"] is not None and not seg["stale"] else None


def prefer(claude, codex, agy):
    """An unread family is never assumed to have room, and never loses work to one that merely has a reading."""
    claude, codex, agy = usable(claude), usable(codex), usable(agy)
    known = [s for s in (claude, codex) if s]
    if known and all(s["state"] == "CLOSED" for s in known) and agy and agy["state"] == "OPEN":
        return "agy"
    if len(known) < 2:
        return "claude" if codex and codex["state"] != "OPEN" else "either"
    if "CLOSED" in (claude["state"], codex["state"]):
        return "either" if claude["state"] == codex["state"] else "codex" if claude["state"] == "CLOSED" else "claude"
    if codex["H"] >= claude["H"] * AHEAD:
        return "codex"
    return "claude" if claude["H"] >= codex["H"] * AHEAD else "either"


# ---------- readings ----------

def claude_logins(now):
    """[(segment, is_this_session)] from the claude-accounts cache, main login first."""
    data, out = load(ACCOUNTS), []
    here = os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude"))
    for key in ("main", "alt"):
        e = data.get(key)
        raw = e.get("buckets") if isinstance(e, dict) else None
        if not isinstance(raw, dict):
            continue
        folder = str(e.get("dir") or "")
        label = os.environ.get(f"CLAUDE_{key.upper()}_LABEL") or ("claude" if key == "main" else os.path.basename(folder).replace(".claude-", "", 1) or "alt")
        weeks = raw.get("7d_all") if isinstance(raw.get("7d_all"), list) else [raw.get("7d")]
        windows = [("5h", raw.get("5h"))] + [("7d", w) for w in weeks]
        scored = [bucket(n, w.get("used"), w.get("resets_at"), now) for n, w in windows if isinstance(w, dict)]
        week = max((b for b in scored if b and b["name"] == "7d"), key=lambda b: b["used"], default=None)
        kept = [b for b in scored if b and b["name"] == "5h"] + [week]
        seg = fresh(segment(label, kept, number(e.get("observed_at")), now)) if any(kept) else None
        if seg:
            out.append((seg, os.path.realpath(folder) == here))
    if len(out) == 1:
        out = [(out[0][0], True)]
    return out


def parse_codex(result):
    """account/rateLimits/read -> windows. A plan can have a 5-hour window, a weekly one, or both."""
    limits = result.get("rateLimits") if isinstance(result, dict) else None
    windows = []
    for key in ("primary", "secondary"):
        w = limits.get(key) if isinstance(limits, dict) else None
        if isinstance(w, dict) and number(w.get("usedPercent")) is not None:
            minutes = number(w.get("windowDurationMins")) or 10080
            windows.append({"name": "5h" if minutes <= 720 else "7d", "used": w["usedPercent"], "resets_at": w.get("resetsAt"), "window": minutes * 60})
    if not windows:
        raise ValueError("Codex reported no rate limits")
    return {"windows": windows, "limit_reached": bool(limits.get("rateLimitReachedType") or limits.get("spendControlReached"))}


def parse_agy(doc):
    groups = (((doc.get("command") or {}).get("data") or {}).get("groups") or []) if isinstance(doc, dict) else []
    windows = []
    for g in groups:
        for b in (g.get("buckets") or []) if isinstance(g, dict) and g.get("name") == "Gemini Models" else []:
            name = {"5h": "5h", "weekly": "7d"}.get(b.get("window"))
            if name:  # the report leaves out a remaining share of zero
                windows.append({"name": name, "used": round(100 * (1 - (number(b.get("remaining_fraction")) or 0.0)), 1), "resets_at": b.get("reset_time")})
    if not windows:
        raise ValueError("agy reported no Gemini Models quota")
    return {"windows": sorted(windows, key=lambda w: w["name"])}


def clean_env():
    """No API key: these readings belong to the subscription login."""
    return {k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_TOKEN"))}


def ask_codex():
    server = subprocess.Popen(["codex", "app-server"], env=clean_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    timer = threading.Timer(20, server.kill)  # a server that never answers must not hang the refresh
    timer.start()
    try:
        for m in ({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "quota", "title": "quota", "version": "1"}}},
                  {"method": "initialized", "params": {}}, {"id": 2, "method": "account/rateLimits/read", "params": {}}):
            server.stdin.write(json.dumps({"jsonrpc": "2.0", **m}) + "\n")
        server.stdin.flush()
        for line in server.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get("id") == 2:
                return parse_codex(msg.get("result"))
        raise ValueError("codex app-server gave no answer")
    finally:
        timer.cancel()
        server.kill()
        server.communicate()


def ask_agy():
    with tempfile.TemporaryDirectory(prefix="agy-usage-") as tmp:
        for name in ("open", "xdg-open"):  # a lapsed login must not open a browser tab from a hook
            with open(os.path.join(tmp, name), "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(os.path.join(tmp, name), 0o755)
        env = {**clean_env(), "AGY_CLI_DISABLE_AUTO_UPDATE": "true", "BROWSER": os.path.join(tmp, "open"), "PATH": tmp + os.pathsep + os.environ.get("PATH", "")}
        r = subprocess.run(["agy", "usage", "--json"], cwd=tmp, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return parse_agy(json.loads(r.stdout[r.stdout.index("{"):]))


ASK = {"codex": ask_codex, "agy": ask_agy}


def refresh(names):
    """Ask each installed CLI. A failure keeps the last good reading and is retried after its TTL, not on every prompt."""
    for name in names:
        if not shutil.which(name):
            continue
        lock = cache_file(name) + ".lock"
        try:
            os.makedirs(CACHE, exist_ok=True)
            if os.path.isdir(lock) and time.time() - os.path.getmtime(lock) > LOCK_MAX:
                os.rmdir(lock)
            os.mkdir(lock)
        except OSError:
            continue  # another refresh is running, or the cache folder can't be written
        try:
            data = {k: v for k, v in load(cache_file(name)).items() if k != "error"}
            try:
                data = {**ASK[name](), "observed_at": int(time.time())}
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                data["error"] = str(e)[:200]
            save(name, {**data, "checked_at": int(time.time())})
        finally:
            os.rmdir(lock)


def old(name, now):
    return bool(shutil.which(name)) and now - (number(load(cache_file(name)).get("checked_at")) or 0) > TTL[name]


def refresh_later(now):
    names = [n for n in ASK if old(n, now)]
    if names:
        try:
            subprocess.Popen([sys.executable, os.path.realpath(__file__), "refresh", "--quiet", *names], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass


def reading(now):
    out = {"ts": now, "claude": None, "other_claude": None}
    for seg, mine in claude_logins(now):
        out["claude" if mine and not out["claude"] else "other_claude"] = seg
    for name in ASK:
        data = load(cache_file(name))
        rows = [w for w in data.get("windows") or [] if isinstance(w, dict)] if isinstance(data.get("windows"), list) else []
        out[name] = fresh(segment(name, [bucket(w.get("name"), w.get("used"), w.get("resets_at"), now, number(w.get("window"))) for w in rows],
                                  number(data.get("observed_at")), now)) if rows else None
        if out[name] and data.get("limit_reached"):  # the vendor's own "you are out" beats any arithmetic
            out[name].update(H=0.0, state="CLOSED")
        if data.get("error"):
            out[f"{name}_error"] = data["error"]
    out["prefer"] = prefer(out["claude"], out["codex"], out["agy"])
    mine, other = out["claude"], usable(out["other_claude"])
    out["use"] = other["label"] if other and mine and other["state"] == "OPEN" and mine["state"] in ("TIGHT", "CLOSED") else None
    return out


# ---------- output ----------

def describe(b):
    return f"{b['name']} {b['used']:g}%" + (f"/{dur(b['left_s'])}" if b["left_s"] else "")


def one_line(r):
    parts = [" ".join([s["label"], *map(describe, s["buckets"]), f"H={s['H']:.2f}", s["state"]] + (["STALE"] if s["stale"] else []))
             for s in (r["claude"], r["other_claude"], r["codex"], r["agy"]) if s and s["H"] is not None]
    return "QUOTA " + " | ".join(parts + [f"prefer={r['prefer']}"] + ([f"use={r['use']}"] if r["use"] else [])) if parts else ""


def main(argv):
    cmd = argv[0] if argv else "line"
    now = int(time.time())
    if cmd == "refresh":
        names = [a for a in argv[1:] if a in ASK]
        refresh(names or list(ASK))
        if "--quiet" in argv:
            return 0
        now = int(time.time())
    if cmd == "state" and len(argv) == 2 and argv[1] in ("codex", "agy", "claude"):
        if argv[1] in ASK and old(argv[1], now):
            refresh([argv[1]])
        seg = reading(int(time.time()))[argv[1]]
        if not seg or seg["stale"] or seg["H"] is None:
            print("UNKNOWN (no recent reading)")
        else:
            tight = min(seg["buckets"], key=lambda b: (b["H"], b["remaining"]))
            print(f"{seg['state']} ({tight['name']} {tight['used']:g}% used" + (f", resets in {dur(tight['left_s'])}" if tight["left_s"] else "") + ")")
        return 0
    if cmd not in ("line", "json", "refresh"):
        print(__doc__)
        return 0 if cmd in ("-h", "--help", "help") else 2
    if cmd != "refresh":
        refresh_later(now)
    r = reading(now)
    text = json.dumps(r, indent=2) if cmd == "json" else one_line(r)
    if text:
        print(text)
    elif sys.stdout.isatty():
        print("No readings yet. A refresh has started: try again in a few seconds.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
