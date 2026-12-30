#!/usr/bin/env python3
"""Start, wait for and list delegated runs (Codex, Gemini, Grok, another Claude login). No model calls.

  delegated-jobs.py start [--label TEXT] [--prompt-file FILE] <wrapper> [wrapper arguments...]
      Starts the wrapper on its own, so it outlives whoever started it, and prints JOB=<id>, OUT=<file> and the
      command that waits for it. With --prompt-file the file's text is the wrapper's last argument, the prompt.
  delegated-jobs.py wait <id> [--max SECONDS]
      Waits up to SECONDS (default 540, inside the Bash tool's 10-minute limit). Still running: STATUS=running and what
      it is doing. Finished: STATUS=done or failed, the answer between two markers, then SESSION= and EXIT=.
  delegated-jobs.py list [--json] [--recent MINUTES]
      Jobs started here that are running or ended in the last 2 hours, and any wrapper somebody runs by hand right now.
  delegated-jobs.py watch [--every SECONDS] [--recent MINUTES]
      The same list in a terminal, refreshed. Keys: 1-9 open that job's answer, q quits.
  delegated-jobs.py open <id>
      Opens that job's answer in your text editor.

Wrappers: codex-run.sh, agy-run.sh, grok-run.sh (in this folder), alt-run.sh (skill claude-accounts) and claude-run.sh
(skill delegate-to-claude). Each job keeps a folder in ~/.claude/delegated-jobs, readable only by you: the class and the
first words of the prompt, the answer (out.md), what the wrapper printed, and its exit code. Nothing deletes them; remove old ones whenever you like.
"""
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
HOME = os.path.expanduser("~")
JOBS = os.environ.get("DELEGATED_JOBS_DIR") or os.path.join(HOME, ".claude", "delegated-jobs")
WRAPPERS = {  # file: (family, display name, class comes first, the skill that holds it when it isn't this one)
    "codex-run.sh": ("codex", "Codex", True, ""), "agy-run.sh": ("agy", "Gemini", False, ""), "grok-run.sh": ("grok", "Grok", False, ""),
    "alt-run.sh": ("alt", "Claude (other login)", False, "claude-accounts"), "claude-run.sh": ("claude", "Claude", True, "delegate-to-claude"),
}
CLASSES = {"commit", "implement", "explore", "ingest", "review", "hardest", "prose", "task", "fast", "image", "research"}
VALUE_FLAGS = {"-o", "-C", "--add-dir", "--apps", "--budget", "--effort", "--img", "--login", "--max-turns", "--mcp", "--mode", "--model",
               "--name", "--resume", "--schema", "--timeout", "--verbosity"}


# ---------- small helpers ----------

def short(text, n=90):
    text = " ".join((text or "").split())
    return text[: n - 1] + "…" if len(text) > n else text


def fmt(sec):
    sec = max(0, int(sec))
    return f"{sec}s" if sec < 60 else f"{sec // 60}m" if sec < 3600 else f"{sec // 3600}h{sec % 3600 // 60:02d}m"


def tail(path, size=20_000):
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - size))
            return f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return []


def option(argv, name, default):
    if name not in argv:
        return default
    try:
        return float(argv[argv.index(name) + 1])
    except (IndexError, ValueError):
        sys.exit(f"delegated-jobs: {name} needs a number")


def processes():
    """{pid: (parent, seconds running, command line)}"""
    out, last = {}, None
    try:
        text = subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,command="], capture_output=True, text=True, errors="ignore", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return out
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+([\d:-]+)\s+(.*)", line)
        if m:
            parts = [int(x) for x in re.split(r"[-:]", m[3])]
            last = int(m[1])
            out[last] = (int(m[2]), sum(n * u for n, u in zip(reversed(parts), (1, 60, 3600, 86400))), m[4])
        elif last:  # a prompt with line breaks goes on in the next line of ps
            out[last] = (*out[last][:2], out[last][2] + "\n" + line)
    return out


def find(wrapper):
    """The wrapper beside this script, in a skill installed beside this one, or in the skill's usual homes."""
    skill = WRAPPERS[wrapper][3]
    spots = [os.path.join(HERE, wrapper)] if not skill else [
        os.path.join(HERE, "..", "..", skill, "scripts", wrapper),
        *(os.path.join(HOME, d, "skills", skill, "scripts", wrapper) for d in (".claude", ".codex", ".agents")),
        *sorted((p for d in (".claude", ".codex") for p in glob.glob(os.path.join(HOME, d, "plugins/cache/*/*/*/skills", skill, "scripts", wrapper))),
                key=os.path.getmtime, reverse=True)]
    hit = next((p for p in spots if os.path.isfile(p)), None)
    return os.path.realpath(hit) if hit else sys.exit(f"delegated-jobs: {wrapper} is not installed. It comes with the skill {skill or 'cross-model-delegation'}.")


def describe(job):
    end = job.get("ended") or time.time()
    bits = [WRAPPERS[job["wrapper"]][1], job.get("cls"), job.get("model"), fmt(end - job["started"]) + (" elapsed" if job["status"] == "running" else "")]
    return " · ".join(b for b in bits if b)


# ---------- start and wait ----------

def parse(args):
    """(class, options, prompt) from a wrapper's arguments. The last one is always the prompt."""
    opts, cls, i = {}, "", 0
    while i < len(args) - 1:
        if args[i] in VALUE_FLAGS and i + 1 < len(args) - 1:
            opts[args[i]] = args[i + 1]
            i += 1
        elif not cls and args[i] in CLASSES:
            cls = args[i]
        i += 1
    return cls, opts, args[-1] if args else ""


def start(argv):
    given = {}
    while argv and argv[0] in ("--label", "--prompt-file"):
        if len(argv) < 2:
            sys.exit(f"delegated-jobs: {argv[0]} needs a value")
        given[argv[0]], argv = argv[1], argv[2:]
    wrapper = os.path.basename(argv[0]) if argv else ""
    if wrapper not in WRAPPERS:
        sys.exit(f"delegated-jobs: start needs one of {', '.join(WRAPPERS)}" + (f", not {wrapper}" if wrapper else ""))
    family, _, class_first, _ = WRAPPERS[wrapper]
    script, args = find(wrapper), argv[1:]
    if "--prompt-file" in given:
        try:
            with open(os.path.expanduser(given["--prompt-file"]), encoding="utf-8") as f:
                args += (["--"] if family == "codex" else []) + [f.read()]
        except (OSError, UnicodeDecodeError) as e:
            sys.exit(f"delegated-jobs: can't read the prompt file: {e}")
    cls, opts, prompt = parse(args)
    if not prompt.strip():
        sys.exit("delegated-jobs: the prompt is empty")
    os.umask(0o077)
    job = f"{time.strftime('%Y%m%d-%H%M%S')}-{family}-{os.getpid()}"
    folder = os.path.join(JOBS, job)
    os.makedirs(folder)
    out = os.path.abspath(os.path.expanduser(opts.get("-o") or os.path.join(folder, "out.md")))
    if "-o" not in opts:
        args = args[:1] + ["-o", out] + args[1:] if class_first else ["-o", out] + args
    meta = {"id": job, "wrapper": wrapper, "family": family, "cls": cls, "model": opts.get("--model", ""), "label": short(given.get("--label") or prompt, 120),
            "dir": opts.get("-C", ""), "cwd": os.getcwd(), "out": out, "started": time.time()}
    # sh writes the exit code when the wrapper ends. The job id is its $0, so `ps` can tell this process from a later one with the same number.
    with open(os.path.join(folder, "stdout.log"), "w") as stdout, open(os.path.join(folder, "stderr.log"), "w") as stderr:
        try:
            p = subprocess.Popen(["/bin/sh", "-c", '"$@"; echo $? > "$JOBDIR/exit.tmp" && mv "$JOBDIR/exit.tmp" "$JOBDIR/exit"', job, script, *args],
                                 stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, start_new_session=True, env={**os.environ, "JOBDIR": folder})
        except OSError as e:
            shutil.rmtree(folder, ignore_errors=True)
            sys.exit(f"delegated-jobs: could not start {wrapper}: {e.strerror}. If the prompt is very long, put it in a file and tell the run to read that file.")
    with open(os.path.join(folder, "meta.json"), "w") as f:
        json.dump({**meta, "pid": p.pid}, f)
    print(f"JOB={job}\nDESCRIPTION={describe({**meta, 'status': 'running'})}\nOUT={out}\nNEXT: {os.path.join(HERE, 'delegated-jobs.py')} wait {job}")


def load(job, procs=None):
    """The job as it stands now, or None when there is no such job."""
    folder = os.path.join(JOBS, job)
    try:
        with open(os.path.join(folder, "meta.json")) as f:
            meta = json.load(f)
        if meta["wrapper"] not in WRAPPERS:
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None

    def code():
        text = "".join(tail(os.path.join(folder, "exit"))).strip()
        return int(text) if text.lstrip("-").isdigit() else None
    exit_code = code()
    if exit_code is None and job not in (processes() if procs is None else procs).get(meta["pid"], (0, 0, ""))[2]:
        exit_code = code()  # it may have ended between the two looks
        exit_code = -1 if exit_code is None else exit_code  # killed before it could write one
    err = tail(os.path.join(folder, "stderr.log"))
    for line in tail(os.path.join(folder, "stderr.log"), 200_000):
        m = re.match(r"[a-z]+-run: (?:class|login)=.*?\bmodel=(\S+)(?:.*?\beffort=(\S+))?", line)
        if m:  # the wrapper says what it resolved the class to
            meta["model"] = " ".join(x for x in m.groups() if x and x != "default")
            break
    meta["status"] = "running" if exit_code is None else "failed" if exit_code else "done"
    meta["progress"] = next((short(x) for x in reversed(err) if x.strip()), "working") if exit_code is None else ""
    if exit_code is not None:
        meta["exit"] = exit_code
        ended = [p for p in (os.path.join(folder, "exit"), os.path.join(folder, "stderr.log")) if os.path.exists(p)]
        meta["ended"] = os.path.getmtime(ended[0]) if ended else meta["started"]
    return meta


def wait(argv):
    if not argv:
        sys.exit("usage: delegated-jobs.py wait <id> [--max SECONDS]")
    job, stop = argv[0], time.time() + option(argv, "--max", 540)
    while True:
        meta = load(job) if re.fullmatch(r"[\w-]+", job) else None
        if not meta:
            sys.exit(f"delegated-jobs: no job {job}")
        if meta["status"] != "running" or time.time() >= stop:
            break
        time.sleep(min(2, max(0.1, stop - time.time())))
    if meta["status"] == "running":
        print(f"STATUS=running\nDESCRIPTION={describe(meta)}\nPROGRESS={meta['progress']}\nNEXT: run the same command again: {os.path.join(HERE, 'delegated-jobs.py')} wait {job}")
        return
    folder, out = os.path.join(JOBS, job), meta["out"]
    size = os.path.getsize(out) if os.path.exists(out) else -1
    print(f"STATUS={meta['status']} EXIT={meta['exit']}\nDESCRIPTION={describe(meta)}\n----- OUT {out} ({max(size, 0)} bytes) -----")
    if size > 60_000:
        print(f"[too long to print here: Read {out}]")
    elif size > 0:
        with open(out, encoding="utf-8", errors="replace") as f:
            print(f.read().rstrip("\n"))
    else:
        print("[no answer was written]")
    print("----- END OUT -----")
    for line in tail(os.path.join(folder, "stdout.log")):
        if line.startswith(("SESSION=", "ACCOUNTS ", "QUOTA ")):
            print(line)
    if meta["status"] == "failed":
        print("The wrapper's last lines:")
        for line in tail(os.path.join(folder, "stderr.log"))[-8:]:
            print("  " + line)
    print(f"EXIT={meta['exit']}")


# ---------- list and watch ----------

BY_HAND = re.compile(r"^(?:\S*/)?(?:bash|sh|zsh)\s+(?:\S*/)?(" + "|".join(map(re.escape, WRAPPERS)) + r")(?:\s+(.*))?$", re.S)


def started_here(pid, procs, ours):
    while pid in procs and pid > 1:
        if pid in ours:
            return True
        pid = procs[pid][0]
    return False


def collect(recent):
    now, procs = time.time(), processes()
    jobs = [j for j in (load(os.path.basename(d), procs) for d in glob.glob(os.path.join(JOBS, "*"))) if j]
    ours = {j["pid"] for j in jobs if j["status"] == "running"}
    jobs = [j for j in jobs if j["status"] == "running" or now - j["ended"] < recent * 60]
    for pid, (parent, seconds, command) in procs.items():
        m = BY_HAND.match(command)
        above = BY_HAND.match(procs.get(parent, (0, 0, ""))[2])
        if not m or (above and above[1] == m[1]) or started_here(pid, procs, ours):  # a wrapper's own subshell, or a job from `start`
            continue
        words = (m[2] or "").split(" ")
        i = 0
        while i < len(words) and (words[i].startswith("-") or words[i] in CLASSES):  # ps joins the arguments, so the prompt is what is left
            i += 2 if words[i] in VALUE_FLAGS else 1
        cls, opts, _ = parse(words[:i] + ["prompt"])
        jobs.append({"id": f"pid-{pid}", "wrapper": m[1], "family": WRAPPERS[m[1]][0], "cls": cls, "model": opts.get("--model", ""), "label": short(" ".join(words[i:]), 120),
                     "dir": opts.get("-C", ""), "out": opts.get("-o", ""), "started": now - seconds, "status": "running", "progress": "started by hand"})
    for j in jobs:
        j["title"] = describe(j)
    jobs.sort(key=lambda j: (j["status"] != "running", -(j.get("ended") or j["started"])))
    keep = ("id", "family", "cls", "model", "label", "out", "started", "ended", "status", "exit", "progress", "title", "dir", "cwd")
    return [{k: j[k] for k in keep if j.get(k) not in (None, "")} for j in jobs]


def render(jobs, width):
    running = sum(j["status"] == "running" for j in jobs)
    lines = [f"Delegated runs · {running} running · {len(jobs) - running} finished · {time.strftime('%H:%M:%S')}"]
    for i, j in enumerate(jobs, 1):
        lines.append(f"{i if i < 10 else ' '} {dict(running='●', done='✓', failed='✗')[j['status']]} {j['status']:<7} {j['title']}")
        for name, value in (("from", os.path.basename(j.get("cwd", ""))), ("task", j.get("label")), ("now", j.get("progress")), ("out", j.get("out"))):
            if value:
                lines.append(f"      {name + ':':<6}{value}")
    return [x if len(x) <= width else x[: width - 1] + "…" for x in lines + ([] if jobs else ["  nothing is running, and nothing finished lately"])]


def show(argv):
    jobs = collect(option(argv, "--recent", 120))
    print(json.dumps(jobs) if "--json" in argv else "\n".join(render(jobs, shutil.get_terminal_size((160, 40)).columns)))


def open_answer(argv):
    meta = load(argv[0]) if argv and re.fullmatch(r"[\w-]+", argv[0]) else None
    if not meta or not os.path.exists(meta["out"]):
        sys.exit("delegated-jobs: that job has no answer yet")
    try:
        subprocess.Popen(["open", "-t", meta["out"]] if sys.platform == "darwin" else ["xdg-open", meta["out"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        sys.exit(f"delegated-jobs: can't open {meta['out']}: {e.strerror}")
    print(f"opened {meta['out']}")


def watch(argv):
    import select
    import termios
    import tty
    every, recent = option(argv, "--every", 3), option(argv, "--recent", 120)
    if not sys.stdin.isatty():
        sys.exit("delegated-jobs: watch needs a terminal; use list")
    fd, note = sys.stdin.fileno(), ""
    before = termios.tcgetattr(fd)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        tty.setcbreak(fd)
        while True:
            jobs, (cols, rows) = collect(recent), shutil.get_terminal_size((100, 40))
            sys.stdout.write("\x1b[H\x1b[2J" + "\n".join(render(jobs, cols)[: rows - 3] + ["", (note + "  " if note else "") + "1-9 open the answer · q quit"]))
            sys.stdout.flush()
            note = ""
            if select.select([sys.stdin], [], [], every)[0]:
                key = sys.stdin.read(1)
                if key in "qQ":
                    break
                if key.isdigit() and 0 < int(key) <= len(jobs):
                    r = subprocess.run([sys.executable, os.path.realpath(__file__), "open", jobs[int(key) - 1]["id"]], capture_output=True, text=True)
                    note = (r.stdout or r.stderr).strip()
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, before)
        print()


if __name__ == "__main__":
    command = {"start": start, "wait": wait, "list": show, "watch": watch, "open": open_answer}.get(sys.argv[1] if len(sys.argv) > 1 else "list")
    if not command:
        print(__doc__)
        sys.exit(0 if sys.argv[1] in ("-h", "--help", "help") else 2)
    command(sys.argv[2:])
