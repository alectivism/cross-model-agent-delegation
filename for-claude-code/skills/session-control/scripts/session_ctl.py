#!/usr/bin/env python3
"""Let Claude run slash commands in its own Claude Code session, through cmux (macOS).

Claude can't call slash commands. cmux (https://github.com/manaflow-ai/cmux)
can type into the session's pane once the turn has ended. Commands:

  ctx                                   print the context size in k tokens (from the transcript)
  mcp enable|disable "<server name>"    type /mcp enable|disable <name>
  compact [--min-k N] [--focus TEXT] [--then "/command"] [--expire S] [--force]
                                        type /compact [TEXT] if the context is at least N k
  switch <account> [--compact auto|before|after|no] [--continue TEXT | --continue-stdin] ...
                                        move this conversation to another login: /exit, then
                                        claude-<account> --resume <id> ("main" is plain claude)

Run compact and switch with --detach before the command: the script must survive
/exit, and it should not wake Claude when it ends. `<command> --help` lists every
option. Log: ~/.claude/state/session-ctl.log

It types only when the Claude process it was started from is still running, is in
front in its pane, and shows an idle prompt that nobody is typing in. It looks
again before each keystroke. When it can't be sure, it stops and says so in the log.
"""
import argparse
import base64
import collections
import fcntl
import glob
import json
import os
import re
import shlex
import subprocess
import sys
import time

LOG = os.path.expanduser(os.environ.get("SESSION_CTL_LOG", "~/.claude/state/session-ctl.log"))
STATE = os.path.dirname(LOG)
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
ACCOUNT = re.compile(r"^[A-Za-z0-9_-]+$")
BUSY = re.compile(r"esc to interrupt|… \(\d+[ms]|Compacting conversation")
BORDER = re.compile(r"\s*[─━]{10,}\s*")
TOP = re.compile(r"\s*(?:[─━]{3}.*|\S.*)[─━]\s*")  # the line above the prompt can carry the session's name, up to its whole width
SCROLLED = re.compile(r"[─━]{3} ↑ \d+ more ")   # or this, when the text is longer than the box
PLACEHOLDER = re.compile(r'Try "[^"\n]*"|Send a message to try again')  # Claude Code's own grey hints, which cmux 0.65.2 takes for typed text
SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "nu", "pwsh", "tcsh"}
SHELL_PROMPT = re.compile(r"[%$#>❯➜»λ]\s*$")
COOLDOWN = 45 * 60   # keeps one pane from being compacted over and over
MAX_FOCUS = 1300     # characters typed at the prompt; anything longer belongs in a file
PIECE = 400          # typed at once: Claude Code can take a longer burst for a paste, and a pasted /compact doesn't run
MAX_ARG = 100_000    # bytes of a first message passed as an argument; macOS caps all arguments together at 1 MB
Process = collections.namedtuple("Process", "parent stat tty started name")


class Stop(RuntimeError):
    """Not sure it is safe to type, or the step did not work. Nothing more is typed."""


def log(msg):
    os.makedirs(STATE, exist_ok=True)
    line = f"{time.strftime('%F %T')} [{os.getpid()}] {msg}"
    with open(LOG, "a") as f:
        f.write(line + "\n")
    print(line, flush=True)


def run(*cmd, timeout=30):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def cmux(*args):
    return run("cmux", *args)


# ---- processes and sessions ----------------------------------------------------

def processes():
    """{pid: Process}. A '+' in stat means the process is in front in its terminal."""
    table = {}
    for line in run("ps", "-axo", "pid=,ppid=,stat=,tty=,lstart=,comm=").stdout.splitlines():
        f = line.split(None, 9)
        if len(f) == 10:
            table[int(f[0])] = Process(int(f[1]), f[2], f[3], " ".join(f[4:9]), os.path.basename(f[9].strip()).lstrip("-"))
    return table


def is_claude(pid, table):
    return pid in table and bool(re.fullmatch(r"claude|\d+\.\d+\.\d+", table[pid].name))


def nearest_claude(table, pid=None):
    """The closest Claude process above this one, or None."""
    pid = pid or os.getpid()
    for _ in range(40):
        pid = table[pid].parent if pid in table else 0
        if pid <= 1:
            return None
        if is_claude(pid, table):
            return pid
    return None


def below(root, table):
    """Every process started by `root`, directly or not."""
    kids = collections.defaultdict(list)
    for pid, p in table.items():
        kids[p.parent].append(pid)
    found, todo = set(), [root]
    while todo:
        for pid in kids[todo.pop()]:
            if pid not in found:
                found.add(pid)
                todo.append(pid)
    return found


def config_dirs():
    """Every Claude config folder: ~/.claude, ~/.claude-<name>, $CLAUDE_CONFIG_DIR."""
    dirs = {os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), *glob.glob(os.path.expanduser("~/.claude*"))}
    return sorted(d for d in dirs if os.path.isdir(os.path.join(d, "projects")))


def record(pid):
    """Claude Code's own note about a running process: sessionId, status. It follows /resume and /clear."""
    for d in config_dirs():
        try:
            with open(os.path.join(d, "sessions", f"{pid}.json")) as f:
                r = json.load(f)
            if isinstance(r, dict) and re.fullmatch(UUID, str(r.get("sessionId"))):
                return r
        except (OSError, ValueError):
            pass
    return {}


def session_id(pid):
    """(id, exact). exact=False is a guess: the newest transcript for this folder, which another chat may own."""
    if pid:
        found = record(pid).get("sessionId")
        m = re.search(rf"--(?:session-id|resume)[ =]({UUID})", run("ps", "-o", "command=", "-p", str(pid)).stdout)
        if found or m:
            return found or m.group(1), True
    t = newest_transcript(os.environ.get("CMUX_AGENT_LAUNCH_CWD") or os.getcwd())
    return (os.path.basename(t)[:-6] if t else None), False


def transcripts(session):
    """The session's transcript, once per file: logins can share one folder through links."""
    return sorted({os.path.realpath(f) for d in config_dirs() for f in glob.glob(os.path.join(d, "projects", "*", f"{session}.jsonl"))})


def transcript_for(session):
    return next(iter(transcripts(session)), None)


def newest_transcript(cwd):
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(cwd))
    files = [f for d in config_dirs() for f in glob.glob(os.path.join(d, "projects", slug, "*.jsonl"))]
    return max(files, key=os.path.getmtime) if files else None


def context_k(transcript):
    """Context of the last main-thread turn: input + cache read + cache creation tokens. Right after a compaction,
    what is left of the conversation (the system prompt and tools come on top)."""
    if not transcript:
        return None
    with open(transcript, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 400_000))
        lines = f.read().decode("utf-8", "ignore").splitlines()
    for line in reversed(lines):
        if '"usage"' not in line and '"compact_boundary"' not in line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("subtype") == "compact_boundary":
            return ((rec.get("compactMetadata") or {}).get("postTokens") or 0) / 1000
        if rec.get("isSidechain") or rec.get("type") != "assistant":
            continue
        u = (rec.get("message") or {}).get("usage") or {}
        return sum(u.get(k, 0) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")) / 1000
    return None


def times_received(session, text):
    """How many of the user's messages in this session are exactly `text`."""
    n = 0
    for path in transcripts(session):
        with open(path, errors="replace") as f:
            for line in f:
                if '"user"' not in line:
                    continue
                try:
                    content = (json.loads(line).get("message") or {}).get("content")
                except (ValueError, AttributeError):
                    continue
                if isinstance(content, list):
                    content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
                n += isinstance(content, str) and content.strip() == text.strip()
    return n


def still_running(session, pid):
    """What /exit would end: background shells of this session, and subagents that wrote something in the last 2 minutes."""
    table = processes()
    mine, up = below(os.getpid(), table), os.getpid()
    while up > 1 and up in table:  # this script, the shell that called it, and what they started
        mine.add(up)
        up = table[up].parent
    scope = below(pid, table) - mine
    found = []
    if scope:
        r = run("lsof", "-F", "pn", "-a", "-d", "0-9", "-p", ",".join(map(str, sorted(scope))), timeout=15)
        if r.returncode == 127:
            raise Stop(f"could not check for background tasks: {r.stderr}")
        # Every background task writes to <temp folder>/claude-<user>/<project>/<session>/tasks/<id>.output. The session in
        # that path can be an older one: a conversation copied to another account gets a new id.
        for block in re.split(r"^p", r.stdout, flags=re.M)[1:]:
            task = re.search(r"^n.*/claude-[^/\n]*/[^/\n]+/[^/\n]+/tasks/([^/\n]+)\.output$", block, re.M)
            if task and not is_claude(int(block.split()[0]), table):
                found.append(f"background task {task[1]}")
        found = sorted(set(found))
    for path in transcripts(session):
        agents = [f for f in glob.glob(os.path.join(path[:-6], "subagents", "*.jsonl")) if time.time() - os.path.getmtime(f) < 120]
        found += [f"subagent {os.path.basename(f)[:-6]}" for f in agents]
    return found


# ---- the pane ------------------------------------------------------------------

def prompt_text(screen):
    """The text in Claude's prompt box, or None when no box is in view (a dialog, a shell, another program).
    It can be a grey suggestion rather than something typed: the plain text of a screen doesn't show which, but cmux knows."""
    lines = (screen or "").rstrip().splitlines()
    for top in range(len(lines) - 2, -1, -1):
        if TOP.fullmatch(lines[top]) and (lines[top + 1].lstrip().startswith("❯") or SCROLLED.search(lines[top])):
            bottom = next((i for i in range(top + 2, len(lines)) if BORDER.fullmatch(lines[i])), None)
            if bottom is None:
                return None
            return "\n".join(lines[top + 1:bottom]).replace("\xa0", " ").strip().lstrip("❯").strip()
    return None


def squash(text):
    return re.sub(r"\s+", "", text or "")


def holds(screen, text):
    """True when the prompt box holds exactly this text, or its end when it is too long for the box."""
    shown, text = squash(prompt_text(screen)), squash(text)
    if any(SCROLLED.search(line) for line in (screen or "").splitlines()):
        return len(shown) > 100 and text.endswith(shown)
    hint = shown[len(text):]  # Claude Code shows a command's arguments in grey: /compact [instructions]
    return shown.startswith(text) and bool(re.fullmatch(r"(?:[\[<].*)?", hint))


def one_line(text):
    """One line that `cmux send` types as written: it would turn a typed \\n, \\r or \\t into a key press."""
    return re.sub(r"\\(?=[nrt])", r"\\ ", " ".join((text or "").split()))


class Pane:
    """One cmux pane, and the one Claude process in it that this script may type to."""

    def __init__(self, surface, pid, session):
        self.surface, self.session = surface, session
        self.follow(pid)

    def follow(self, pid):
        p = processes().get(pid)
        self.pid, self.started = pid, p.started if p else None

    def screen(self):
        r = cmux("read-screen", "--surface", self.surface)  # the visible part only: old prompts in the scrollback don't count
        return r.stdout if r.returncode == 0 else None

    def alive(self):
        p = processes().get(self.pid)
        return bool(p and p.started == self.started)

    def ready(self):
        """Our Claude is alive, in front, and idle at its prompt."""
        p = processes().get(self.pid)
        if not p or p.started != self.started:
            raise Stop("the Claude process this was meant for has ended")
        note = record(self.pid)
        if self.session and note.get("sessionId", self.session) != self.session:
            raise Stop("another conversation is open in this pane now")
        if "+" not in p.stat or note.get("status") == "busy":
            return False
        screen = self.screen()
        return bool(screen) and not BUSY.search("\n".join(screen.rstrip().splitlines()[-15:])) and prompt_text(screen) is not None

    def wait_ready(self, timeout, every=3):
        """True once it was ready twice in a row."""
        end, seen = time.time() + timeout, 0
        while True:
            seen = seen + 1 if self.ready() else 0
            if seen == 2:
                return True
            if time.time() + every > end:
                return False
            time.sleep(every)

    def type_line(self, text, timeout=600):
        """Type one line at the prompt, check that the box holds exactly that line, press Enter.
        cmux refuses to type over text someone is typing or into a dialog; a grey suggestion doesn't count (tested on 0.65.2)."""
        end = time.time() + timeout
        while True:
            if not self.wait_ready(end - time.time()):
                raise Stop(f"no idle prompt within {timeout:.0f}s; nothing was typed")
            sent = cmux("send", "--surface", self.surface, "--", text[:PIECE])
            if sent.returncode and self.ready() and PLACEHOLDER.fullmatch(prompt_text(self.screen()) or ""):
                sent = cmux("send", "--force", "--surface", self.surface, "--", text[:PIECE])
            if sent.returncode == 0:
                break
            if time.time() + 5 > end:
                raise Stop(f"nothing was typed: {sent.stderr.strip() or sent.stdout.strip()}")
            time.sleep(5)
        self.expect(text[:PIECE])
        for end in range(2 * PIECE, len(text) + PIECE, PIECE):  # --force: the text cmux now sees in the box is ours
            r = cmux("send", "--force", "--surface", self.surface, "--", text[end - PIECE:end])
            if r.returncode:
                raise Stop(f"typed only part of '{text[:40]}': {r.stderr.strip()}")
            self.expect(text[:end])
        r = cmux("send-key", "--surface", self.surface, "enter")
        if r.returncode:
            raise Stop(f"typed '{text[:40]}' but cmux did not press Enter: {r.stderr.strip()}")

    def expect(self, text):
        """Stop unless our Claude is still in front and its prompt box holds exactly what was typed so far."""
        for _ in range(20):
            time.sleep(0.3)
            p = processes().get(self.pid)
            if p and p.started == self.started and "+" in p.stat and holds(self.screen(), text):
                return
        raise Stop(f"the prompt box does not show exactly '{text[:40]}', so Enter was not pressed. Look at the prompt box")

    def type_at_shell(self, shell, command):
        """Run a command in the shell that Claude was started from, now that Claude has ended."""
        before, r = None, None
        for _ in range(30):
            time.sleep(0.5)
            p = processes().get(shell)
            if not p or "+" not in p.stat:
                before = None
                continue
            r = cmux("send", "--surface", self.surface, "--", command + "\\n")
            if r.returncode == 0:
                return
            # Claude's last frame, with "❯ /exit" in its box, can stay on the screen, and cmux takes it for text someone is
            # typing. The shell is in front, so an empty shell prompt that doesn't change is proof enough to send anyway.
            last = ((self.screen() or "").rstrip().splitlines() or [""])[-1]
            if last == before and SHELL_PROMPT.search(last) and "/exit" not in last:
                r = cmux("send", "--force", "--surface", self.surface, "--", command + "\\n")
                if r.returncode == 0:
                    return
            before = last
        raise Stop(f"the shell did not take the command ({r.stderr.strip() if r else 'it is not in front'}). To go on, run: {command}")


# ---- compact -------------------------------------------------------------------

def compactions(transcript):
    if not transcript:
        return 0
    with open(transcript, errors="replace") as f:
        return sum('"compact_boundary"' in line for line in f)


def compact(p, focus, min_k=0, expire=300, force=False):
    # A scheduled compaction belongs to the turn that scheduled it. When the pane isn't idle soon after, the
    # conversation moved on, and compacting it later would come as a surprise.
    end = time.time() + expire
    if not p.wait_ready(expire):
        log(f"compact skipped: no idle prompt within {expire:.0f}s of asking")
        return False
    transcript = transcript_for(p.session)
    k = context_k(transcript)
    if k is not None and k < min_k:
        log(f"compact skipped: context {k:.0f}k < {min_k:.0f}k")
        return False
    stamp = os.path.join(STATE, "last-compact-" + re.sub(r"[^\w-]", "_", p.surface))
    age = time.time() - os.path.getmtime(stamp) if os.path.exists(stamp) else COOLDOWN
    if age < COOLDOWN and not force:
        log(f"compact skipped: this pane was compacted {age / 60:.0f} min ago (once per {COOLDOWN // 60} min; --force overrides)")
        return False
    with open(stamp, "w"):  # before typing, so a second request can't slip in while this one runs
        pass
    log(f"compacting (context {'?' if k is None else f'{k:.0f}'}k)")
    before, quiet = compactions(transcript), 0
    try:
        p.type_line(one_line(f"/compact {focus}"), timeout=max(15, end - time.time()))
        end = time.time() + 900
        while compactions(transcript) <= before:
            time.sleep(3)
            quiet = quiet + 1 if p.ready() else 0
            if quiet == 5:
                raise Stop("Claude Code is idle again but did not compact; the screen says why")
            if time.time() > end:
                raise Stop("/compact did not finish within 15 minutes")
    except Stop:
        os.remove(stamp)
        raise
    log("compacted")
    return True


# ---- switch --------------------------------------------------------------------

def launch_flags(argv=None):
    """Flags the session was started with, without resume, continue, the session id and the opening message.
    Source: cmux's record of the command line ($CMUX_AGENT_LAUNCH_ARGV_B64)."""
    if argv is None:
        try:
            argv = [a for a in base64.b64decode(os.environ.get("CMUX_AGENT_LAUNCH_ARGV_B64", "")).decode().split("\0") if a][1:]
        except ValueError:
            return []
    switches, lists = flag_kinds() if any(not a.startswith("-") for a in argv) else (set(), set())
    out, i = [], 0
    while i < len(argv):
        a, value = argv[i], i + 1 < len(argv) and not argv[i + 1].startswith("-")
        i += 1
        if a == "--":  # only the opening message follows, and it is in the chat already
            break
        if a in ("--resume", "-r", "--session-id"):
            i += value
        elif a.startswith("-") and a not in ("--continue", "-c") and not a.startswith(("--resume=", "--session-id=")):
            out.append(a)
            while a not in switches and "=" not in a and i < len(argv) and not argv[i].startswith("-"):
                out.append(argv[i])
                i += 1
                if a not in lists:
                    break
    return out


def flag_kinds():
    """(flags without a value, flags with a list of values), read from `claude --help`. A bare word after a flag
    without a value is the opening message, which must not be sent again."""
    switches, lists = set(), set()
    for names, value in re.findall(r"^  (-[-\w, ]*?)(?: ([<\[]\S*))?(?:  |$)", run("claude", "--help").stdout, re.M):
        if not value or value.rstrip(">]").endswith("..."):
            (lists if value else switches).update(re.split(r"[, ]+", names.strip()))
    if not switches:
        raise Stop("`claude --help` did not answer, so this session's launch flags can't be read; pass --flags")
    return switches, lists


def launcher(account):
    return "claude" if account in ("main", "default") else f"claude-{account}"


def compact_mode(requested, k, min_k, closed):
    if requested != "auto":
        return requested
    if k is not None and k < min_k:
        return "no"
    return "after" if closed else "before"


def save_message(text):
    """Keep the message on disk before the chat closes. It is removed once the new session has it."""
    folder = os.path.join(STATE, "switch-messages")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.md")
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    return path


def pointer(path):
    return f"My message is in {path} . Read the whole file and answer it as if I had typed it here."


def resume(p, shell, command, session, has_message):
    """Start the other login in this pane and wait until the conversation is open there."""
    log(f"launching: {command}")
    p.type_at_shell(shell, command)
    p.pid, asked, end = None, False, time.time() + 120
    while time.time() < end:
        time.sleep(1)
        table = processes()
        if not p.pid:
            new = [pid for pid in below(shell, table) if is_claude(pid, table) and "+" in table[pid].stat]
            if new:
                p.follow(min(new))
            continue
        if not p.alive():
            break
        p.session = record(p.pid).get("sessionId") or session  # a copy for the other account gets a new id
        screen = p.screen() or ""
        if re.search(r"(?i)another account|copy this session to", screen) and prompt_text(screen) is None:
            if not asked:
                log("Claude Code asks whether this conversation may continue on the other account. The user answers that; waiting up to 15 minutes")
                asked, end = True, time.time() + 900
        elif has_message and (record(p.pid).get("status") == "busy" or BUSY.search(screen)):
            return
        elif p.ready():
            return
    tail = " ".join((p.screen() or "").split()[-40:])
    raise Stop(f"the conversation did not open on the other login. Screen: {tail} . To try by hand: {command}")


def switch(p, a, shell, flags):
    k = context_k(transcript_for(p.session))
    mode = compact_mode(a.compact, k, a.min_k, a.work_closed)
    log(f"switch to {a.to}: session {p.session}, context {'?' if k is None else f'{k:.0f}'}k, compact={mode}")
    if mode == "before":
        compact(p, a.focus, expire=1200, force=True)
    if not p.wait_ready(1200):
        raise Stop("no idle prompt within 20 minutes; nothing was typed")
    running = [] if a.allow_live_tasks else still_running(p.session, p.pid)
    if running:
        raise Stop(f"still running in this session: {', '.join(running)}. /exit would end that")
    session, message = p.session, save_message(a.cont) if a.cont.strip() else ""
    command = shlex.join([launcher(a.to), "--resume", session, *flags])
    # As an argument the message arrives exactly as written, whatever its length and line breaks. But it is sent the
    # moment the chat opens, so not when something has to happen first.
    as_argument = message and mode != "after" and not a.verify
    if as_argument:
        fits = os.path.getsize(message) <= MAX_ARG
        command += f' -- "$(cat {shlex.quote(message)})"' if fits else " -- " + shlex.quote(pointer(message))
    received = times_received(session, a.cont) if message else 0
    p.type_line("/exit", timeout=60)
    for _ in range(240):
        if not p.alive():
            break
        time.sleep(0.25)
    else:
        raise Stop(f"Claude is still running 60s after /exit: the conversation is still on the old login. The screen says why. The message is kept in {message}" if message
                   else "Claude is still running 60s after /exit: the conversation is still on the old login. The screen says why")
    resume(p, shell, command, session, bool(as_argument))
    log(f"the conversation is open again as {launcher(a.to)}")
    if a.verify:
        if not re.search(a.verify, p.screen() or ""):
            raise Stop("--verify did not match the screen; nothing else was sent" + (f". The message is kept in {message}" if message else ""))
        log("--verify matched")
    if mode == "after":
        compact(p, a.focus, expire=300, force=True)
    if not message:
        return
    if not as_argument:
        plain = a.cont.strip() if len(a.cont.strip()) <= MAX_FOCUS and one_line(a.cont) == a.cont.strip() else ""
        p.type_line(plain or pointer(message))
        log("sent the message" if plain else f"sent the message as a pointer to {message}")
        if plain:
            os.remove(message)
        return
    if not fits:
        log(f"sent the message as a pointer to {message}")
        return
    for _ in range(60):
        if times_received(p.session, a.cont) > (received if p.session else 0):
            log("the new session has the message, exactly as written")
            os.remove(message)
            return
        time.sleep(0.5)
    log(f"can't confirm that the message arrived; it is kept in {message}")


# ---- command line --------------------------------------------------------------

def detach():
    if os.fork():
        print(f"detached; log: {LOG}", flush=True)
        os._exit(0)
    os.setsid()
    if os.fork():
        os._exit(0)
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)


def hold(surface):
    """One compact or switch per pane at a time. The lock ends with this process, however it ends."""
    os.makedirs(STATE, exist_ok=True)
    f = open(os.path.join(STATE, "session-ctl-" + re.sub(r"[^\w-]", "_", surface) + ".lock"), "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise Stop("another compact or switch is already waiting or running in this pane")
    return f


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--surface", default="", help="cmux pane (default: the one this runs in)")
    ap.add_argument("--pid", type=int, default=0, help="Claude's process in that pane (default: the one this runs under)")
    ap.add_argument("--session", default="", help="session id (default: read from that process)")
    ap.add_argument("--detach", action="store_true", help="go on in the background and return at once")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ctx", help="print the context size in k tokens")
    m = sub.add_parser("mcp", help="turn an MCP server on or off in this session")
    m.add_argument("action", choices=["enable", "disable"])
    m.add_argument("name")
    c = sub.add_parser("compact", help="run /compact once this turn has ended")
    s = sub.add_parser("switch", help="move this conversation to another login")
    c.add_argument("--min-k", type=float, default=250, help="skip below this many k tokens (default 250)")
    c.add_argument("--then", default="", metavar="COMMAND", help='a slash command to run afterwards, for example "/effort high"')
    c.add_argument("--expire", type=float, default=300, metavar="S", help="give up when nothing could be typed within S seconds (default 300)")
    c.add_argument("--force", action="store_true", help="compact again although this pane was compacted less than 45 minutes ago")
    s.add_argument("to", metavar="account", help='for example personal, for the launcher claude-personal; "main" is plain claude')
    s.add_argument("--compact", choices=["auto", "before", "after", "no"], default="auto")
    s.add_argument("--min-k", type=float, default=200, help="with --compact auto: don't compact below this (default 200)")
    s.add_argument("--work-closed", action="store_true", help="this login has no usage left: compact after the switch")
    s.add_argument("--continue", dest="cont", default="", metavar="TEXT", help="first message after the switch, any length")
    s.add_argument("--continue-stdin", action="store_true", help="read that message from stdin")
    s.add_argument("--verify", default="", metavar="REGEX", help="the reopened screen must match this before anything else is sent")
    s.add_argument("--flags", default=None, help="flags for the reopened claude (default: this session's)")
    s.add_argument("--allow-live-tasks", action="store_true", help="switch although background tasks or subagents still run; it ends them")
    for x in (c, s):
        x.add_argument("--focus", default="", metavar="TEXT", help="what the compaction summary must keep")
    a = ap.parse_args()

    table = processes()
    own = nearest_claude(table)
    pid = a.pid or int(os.environ.get("CMUX_CLAUDE_PID") or 0) or own
    surface = a.surface or os.environ.get("CMUX_SURFACE_ID")
    session, exact = (a.session, True) if a.session else session_id(pid)
    if a.cmd == "ctx":
        k = context_k(transcript_for(session)) if session else None
        print("unknown" if k is None else f"{k:.0f}")
        return
    try:
        if not surface:
            raise Stop("not inside cmux ($CMUX_SURFACE_ID is unset): ask the user to type the command")
        # A Claude started by this chat inherits the pane's variables. It must not type into its parent's pane.
        if own != pid and not (own is None and a.pid and a.surface):
            raise Stop("this process does not belong to the chat in that pane")
        if pid not in table or table[pid].tty.startswith("?"):
            raise Stop("no running Claude with a terminal found; pass --pid and --surface")
        if not session or not exact or not re.fullmatch(UUID, session):
            raise Stop("can't tell which session this is; pass --session <id>")
        if len(one_line(getattr(a, "focus", ""))) > MAX_FOCUS:
            raise Stop(f"--focus is over {MAX_FOCUS} characters. Write the details to a file and name that file in a short focus")
        if a.cmd == "compact" and a.then and (not a.then.startswith("/") or one_line(a.then) != a.then):
            raise Stop("--then takes one slash command on one line")
        if a.cmd == "switch":
            if a.continue_stdin:
                a.cont = sys.stdin.read()
            shell = table[pid].parent
            if shell not in table or table[shell].name not in SHELLS or table[shell].tty != table[pid].tty:
                raise Stop("Claude was not started from a shell in this pane, so /exit would close the pane")
            if not ACCOUNT.match(a.to):
                raise Stop(f"bad account name: {a.to}")
            if run("sh", "-c", f"command -v {launcher(a.to)}").returncode:
                raise Stop(f"{launcher(a.to)} is not installed. The claude-accounts skill sets it up")
            flags = shlex.split(a.flags) if a.flags is not None else launch_flags()
            if any(re.search(r"[\n\r\t]|\\[nrt]", f) for f in flags):
                raise Stop("this session's launch flags hold a line break or tab, which can't be typed; pass --flags")
            running = [] if a.allow_live_tasks else still_running(session, pid)
            if running:
                raise Stop(f"still running in this session: {', '.join(running)}. /exit would end that: wait for it, or pass --allow-live-tasks")
        lock = None if a.cmd == "mcp" else hold(surface)
    except Stop as e:
        sys.exit(f"refused: {e}")

    if a.detach:
        detach()
    try:
        p = Pane(surface, pid, session)
        if a.cmd == "mcp":
            p.type_line(one_line(f"/mcp {a.action} {a.name}"), timeout=1200)
            time.sleep(6)
            log(f"/mcp {a.action} {a.name}: " + " ".join((p.screen() or "").split()[-40:]))
        elif a.cmd == "compact":
            if compact(p, a.focus, a.min_k, a.expire, a.force) and a.then:
                p.type_line(a.then, timeout=120)
                log(f"typed {a.then}")
        else:
            switch(p, a, shell, flags)
    except Stop as e:
        log(f"STOPPED {a.cmd}: {e}")
        sys.exit(1)
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    main()
