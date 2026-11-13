#!/usr/bin/env python3
"""Let Claude run slash commands in its own Claude Code session, through cmux.

Claude can't call slash commands. cmux (https://github.com/manaflow-ai/cmux)
can type into the session's pane once the turn has ended. Subcommands:

  ctx                                   print context size in k tokens (from the transcript)
  mcp enable|disable "<server name>"    type /mcp enable|disable <name>
  compact [--min-k N] [--focus TEXT]    type /compact [TEXT] if context >= N k
  switch <account> [--compact auto|before|after|no] [--min-k N] [--work-closed]
         [--continue TEXT] [--verify REGEX] [--flags "..."]
        move this conversation to another login: /exit, then
        claude-<account> --resume <id> (account "main" relaunches plain `claude`)

Run compact and switch with --detach: the script must survive /exit, and it
should not wake Claude when it ends. Log: ~/.claude/state/session-ctl.log
"""
import argparse, base64, glob, json, os, re, shlex, subprocess, sys, time

LOG = os.path.expanduser(os.environ.get("SESSION_CTL_LOG", "~/.claude/state/session-ctl.log"))
BUSY = re.compile(r"esc to interrupt|… \(\d+[ms]|Compacting conversation")
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
ACCOUNT = re.compile(r"^[A-Za-z0-9_-]+$")


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    line = f"{time.strftime('%F %T')} [{os.getpid()}] {msg}"
    with open(LOG, "a") as f:
        f.write(line + "\n")
    print(line, flush=True)


def cmux(*args, check=False):
    r = subprocess.run(["cmux", *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"cmux {' '.join(args[:2])} failed: {r.stderr.strip() or r.stdout.strip()}")
    return r


# ---- session discovery -------------------------------------------------------

def find_claude_pid():
    """The claude process this script runs under: $CMUX_CLAUDE_PID, else walk up the parents."""
    env = os.environ.get("CMUX_CLAUDE_PID")
    if env and env.isdigit():
        return int(env)
    pid = os.getppid()
    for _ in range(12):
        out = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True).stdout.split(None, 1)
        if len(out) < 2:
            return None
        if os.path.basename(out[1].strip()) == "claude":
            return pid
        pid = int(out[0])
        if pid <= 1:
            return None
    return None


def project_dirs():
    """Every Claude config dir's projects/ folder (~/.claude, ~/.claude-<name>, $CLAUDE_CONFIG_DIR)."""
    roots = {os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")}
    roots.update(glob.glob(os.path.expanduser("~/.claude*")))
    return [os.path.join(r, "projects") for r in roots if os.path.isdir(os.path.join(r, "projects"))]


def transcript_for(session):
    for d in project_dirs():
        hits = glob.glob(os.path.join(d, "*", f"{session}.jsonl"))
        if hits:
            return hits[0]
    return None


def newest_transcript(cwd):
    """Fallback when the process args carry no session id: newest transcript for this cwd."""
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(cwd))
    files = [f for d in project_dirs() for f in glob.glob(os.path.join(d, slug, "*.jsonl"))]
    return max(files, key=os.path.getmtime) if files else None


def session_id(pid):
    """(id, exact). exact=False means a guess: the newest transcript for this
    directory, which may belong to another session open in the same folder."""
    if pid:
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
        m = re.search(rf"--(?:session-id|resume)[ =]({UUID})", cmd)
        if m:
            return m.group(1), True
    t = newest_transcript(os.environ.get("CMUX_AGENT_LAUNCH_CWD") or os.getcwd())
    return (os.path.basename(t)[:-6] if t else None), False


def context_k(transcript):
    """Context of the last main-thread turn: input + cache read + cache creation tokens."""
    if not transcript:
        return None
    with open(transcript, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 400_000))
        lines = f.read().decode("utf-8", "ignore").splitlines()
    for line in reversed(lines):
        if '"usage"' not in line or '"assistant"' not in line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("isSidechain"):
            continue
        u = (rec.get("message") or {}).get("usage") or {}
        return sum(u.get(k, 0) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")) / 1000
    return None


def launch_flags(argv=None):
    """Flags the session was started with, minus resume/continue/session-id.
    Source: cmux's record of the original command line ($CMUX_AGENT_LAUNCH_ARGV_B64)."""
    if argv is None:
        raw = os.environ.get("CMUX_AGENT_LAUNCH_ARGV_B64", "")
        try:
            argv = [a for a in base64.b64decode(raw).decode().split("\0") if a][1:]
        except Exception:
            return []
    out, skip = [], False
    for i, a in enumerate(argv):
        if skip:
            skip = False
            continue
        if a == "--session-id":
            skip = True
            continue
        if a in ("--resume", "-r"):  # the value is optional: skip it only if one follows
            skip = i + 1 < len(argv) and not argv[i + 1].startswith("-")
            continue
        if a in ("--continue", "-c") or a.startswith(("--resume=", "--session-id=")):
            continue
        out.append(a)
    return out


def launcher(account):
    return "claude" if account in ("main", "default") else f"claude-{account}"


# ---- the pane ------------------------------------------------------------------

class Pane:
    def __init__(self, surface, pid, transcript):
        self.surface, self.pid, self.transcript = surface, pid, transcript

    def screen(self, lines=20):
        r = cmux("read-screen", "--surface", self.surface, "--lines", str(lines))
        return r.stdout if r.returncode == 0 else None

    def busy(self):
        s = self.screen(15)
        return s is None or bool(BUSY.search(s))  # an unreadable pane is never "idle"

    def ctx_k(self):
        return context_k(self.transcript)

    def wait_idle(self, timeout=1200, need=2, every=3):
        idle, end = 0, time.time() + timeout
        while time.time() < end:
            idle = 0 if self.busy() else idle + 1
            if idle >= need:
                return True
            time.sleep(every)
        return False

    def type_cmd(self, text, tries=40):
        """Type at the idle prompt. cmux refuses while the prompt holds the
        user's typed text or a dialog is open, so wait and retry, never overwrite."""
        for _ in range(tries):
            if not self.wait_idle():
                raise RuntimeError("timed out waiting for an idle prompt")
            if cmux("send", "--surface", self.surface, text).returncode == 0:
                cmux("send-key", "--surface", self.surface, "enter", check=True)
                return
            time.sleep(15)
        raise RuntimeError("prompt stayed busy with typed text; nothing sent")

    def run_and_wait(self, text, settle=6, timeout=900):
        self.type_cmd(text)
        t0 = time.time()
        while time.time() - t0 < 30 and not self.busy():
            time.sleep(1)
        time.sleep(settle)
        if not self.wait_idle(timeout=timeout):
            raise RuntimeError(f"'{text[:20]}' did not finish within {timeout}s")

    def alive(self):
        return bool(self.pid) and subprocess.run(["kill", "-0", str(self.pid)], capture_output=True).returncode == 0


# ---- commands ------------------------------------------------------------------

def compact(p, min_k, focus):
    k = p.ctx_k()
    if k is not None and k < min_k:
        log(f"compact skipped: context {k:.0f}k < {min_k:.0f}k")
        return False
    log(f"compacting (context {'?' if k is None else f'{k:.0f}'}k)")
    p.run_and_wait("/compact" + (f" {focus}" if focus else ""))
    log("/compact finished (the prompt is idle again)")
    return True


def compact_mode(requested, k, min_k, closed):
    if requested != "auto":
        return requested
    if k is not None and k < min_k:
        return "no"
    return "after" if closed else "before"


def switch(p, a, session):
    k = p.ctx_k()
    mode = compact_mode(a.compact, k, a.min_k, a.work_closed)
    log(f"switch to {a.to}: session {session}, context {k}k, compact={mode}")
    if mode == "before":
        compact(p, 0, a.focus)
    p.type_cmd("/exit")
    for _ in range(60):
        if not p.alive():
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"claude pid {p.pid} still running 60s after /exit")
    time.sleep(2)
    flags = shlex.split(a.flags) if a.flags is not None else launch_flags()
    cmd = shlex.join([launcher(a.to), "--resume", session, *flags])
    log(f"launching: {cmd}")
    cmux("send", "--surface", p.surface, cmd + "\n", check=True)
    time.sleep(10)
    p.pid = None
    if not p.wait_idle(timeout=300):
        raise RuntimeError("resumed session never reached an idle prompt")
    tail = p.screen(40) or ""
    if re.search(r"command not found|No conversation found", tail):
        raise RuntimeError("resume failed: " + " ".join(tail.split()[-30:]))
    if a.verify:
        if not re.search(a.verify, tail):
            raise RuntimeError(f"resumed, but --verify did NOT match; skipped compact/continue")
        log(f"resumed on {a.to}: --verify matched")
    else:
        log(f"resumed on {a.to} (no --verify pattern; run /status to confirm the account)")
    if mode == "after":
        compact(p, 0, a.focus)
    if a.cont:
        p.type_cmd(a.cont)
        log("sent continue message")


def detach():
    if os.fork():
        print(f"detached; log: {LOG}")
        sys.exit(0)
    os.setsid()
    if os.fork():
        os._exit(0)
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--surface", default=os.environ.get("CMUX_SURFACE_ID"))
    ap.add_argument("--pid", type=int, default=0, help="claude pid (default: $CMUX_CLAUDE_PID, else the parent claude)")
    ap.add_argument("--session", default=None, help="session id (default: from the process args, else newest transcript)")
    ap.add_argument("--detach", action="store_true", help="fork into a new session and return at once")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ctx")
    m = sub.add_parser("mcp"); m.add_argument("action", choices=["enable", "disable"]); m.add_argument("name")
    c = sub.add_parser("compact"); c.add_argument("--min-k", type=float, default=250); c.add_argument("--focus", default="")
    s = sub.add_parser("switch"); s.add_argument("to", help='account name, e.g. personal; "main" for plain claude')
    s.add_argument("--compact", choices=["auto", "before", "after", "no"], default="auto")
    s.add_argument("--min-k", type=float, default=200)
    s.add_argument("--work-closed", action="store_true", help="current login is out of quota: compact after the switch")
    s.add_argument("--focus", default="")
    s.add_argument("--continue", dest="cont", default="")
    s.add_argument("--verify", default="", help="regex the resumed screen must show (e.g. your statusline's account label)")
    s.add_argument("--flags", default=None, help="launch flags for the resumed claude (default: this session's)")
    a = ap.parse_args()

    pid = a.pid or find_claude_pid()
    session, exact = (a.session, True) if a.session else session_id(pid)
    transcript = transcript_for(session) if session else None
    if a.cmd == "ctx":
        print(context_k(transcript))
        return
    if not a.surface:
        sys.exit("not inside cmux ($CMUX_SURFACE_ID unset): ask the user to type the command")
    p = Pane(a.surface, pid, transcript)
    if a.detach:
        detach()
    try:
        if a.cmd == "mcp":
            p.type_cmd(f"/mcp {a.action} {a.name}")
            time.sleep(6)
            log(f"/mcp {a.action} {a.name}: " + " ".join(p.screen(30).split()[-40:]))
        elif a.cmd == "compact":
            compact(p, a.min_k, a.focus)
        elif a.cmd == "switch":
            if not session:
                raise RuntimeError("no session id: pass --session")
            if not exact:
                raise RuntimeError("session id is a guess (newest transcript here); pass --session <id>")
            if not ACCOUNT.match(a.to) or not re.fullmatch(UUID, session):
                raise RuntimeError("bad account name or session id")
            if not pid:
                raise RuntimeError("no claude pid: pass --pid")
            switch(p, a, session)
    except Exception as e:
        log(f"ERROR {a.cmd}: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
