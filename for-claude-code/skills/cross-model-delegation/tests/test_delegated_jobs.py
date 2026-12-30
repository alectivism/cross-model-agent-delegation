"""delegated-jobs.py with fake wrappers in a copy of the skill: start, wait, list, and the ways a job can end."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "delegated-jobs.py")
FAKE = r"""#!/usr/bin/env bash
# Answers with its own arguments. A prompt that names SLOW waits for the file "go" first; one that names FAIL fails.
name="$(basename "$0" .sh)"; args=("$@")
while [ $# -gt 1 ]; do [ "$1" = -o ] && out="$2"; shift; done
echo "$name: class=x model=gpt-9-sol effort=low" >&2
case "$1" in *SLOW*) echo "reading files" >&2; while [ ! -e "$HOME/go" ]; do sleep 0.1; done ;; esac
case "$1" in *FAIL*) echo "$name: no credit" >&2; exit 3 ;; esac
printf '%s\n' "${args[@]}" > "$out"
echo "SESSION=11111111-1111-1111-1111-111111111111"; echo "OUT=$out"
"""


class Jobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.skills = os.path.join(self.home, "kit/skills")
        self.script = self.install("cross-model-delegation", "codex-run.sh", "agy-run.sh", "grok-run.sh")
        self.env = {"HOME": self.home, "PATH": "/usr/bin:/bin"}

    def install(self, skill, *wrappers):
        folder = os.path.join(self.skills, skill, "scripts")
        os.makedirs(folder)
        for w in wrappers:
            with open(os.path.join(folder, w), "w") as f:
                f.write(FAKE)
            os.chmod(os.path.join(folder, w), 0o755)
        return shutil.copy(SCRIPT, folder)

    def run_it(self, *args, **more):
        return subprocess.run([sys.executable, self.script, *args], env=self.env, cwd=self.home, capture_output=True, text=True, timeout=60, **more)

    def start(self, *args):
        r = self.run_it("start", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return next(x[4:] for x in r.stdout.splitlines() if x.startswith("JOB="))

    def listed(self, job, *args):
        """This job in the list, which also shows wrappers anyone else runs on this machine."""
        return [j for j in json.loads(self.run_it("list", "--json", *args).stdout) if j["id"] == job]

    def brief(self, text):
        path = os.path.join(self.home, "brief.md")
        with open(path, "w") as f:
            f.write(text)
        return path

    def test_a_job_from_start_to_answer(self):
        text = "-- Review this.\nLine 'two' with $HOME and `ticks`.\n"
        out = self.run_it("wait", self.start("--prompt-file", self.brief(text), "codex-run.sh", "review", "-C", "/tmp")).stdout
        self.assertTrue(out.startswith("STATUS=done EXIT=0\n"), out)
        self.assertIn("review\n-o\n", out)  # the class stays first for Codex
        self.assertIn("-C\n/tmp\n--\n" + text.rstrip(), out)  # the prompt arrives as written, dashes and all
        self.assertIn("SESSION=11111111-1111-1111-1111-111111111111\n", out)
        self.assertIn("Codex · review · gpt-9-sol low", out)
        self.assertTrue(out.endswith("EXIT=0\n"))

    def test_options_first_wrappers(self):
        out = self.run_it("wait", self.start("agy-run.sh", "--model", "neon", "fast", "hello there")).stdout
        self.assertIn("\n--model\nneon\nfast\nhello there\n", out)
        self.assertIn("Gemini · fast", out)

    def test_still_running_then_done(self):
        job = self.start("--label", "Slow one", "grok-run.sh", "fast", "SLOW please")
        out = self.run_it("wait", job, "--max", "0.5").stdout
        self.assertIn("STATUS=running", out)
        self.assertIn("NEXT: run the same command again", out)
        [listed] = self.listed(job)
        self.assertEqual((listed["status"], listed["label"], listed["progress"]), ("running", "Slow one", "reading files"))
        open(os.path.join(self.home, "go"), "w").close()
        self.assertIn("STATUS=done", self.run_it("wait", job).stdout)
        self.assertEqual(self.listed(job)[0]["status"], "done")
        self.assertEqual(self.listed(job, "--recent", "0"), [])

    def test_failure_shows_the_last_lines(self):
        out = self.run_it("wait", self.start("codex-run.sh", "commit", "FAIL")).stdout
        self.assertIn("STATUS=failed EXIT=3", out)
        self.assertIn("[no answer was written]", out)
        self.assertIn("  codex-run: no credit", out)

    def test_a_killed_job_is_a_failed_job(self):
        job = self.start("codex-run.sh", "commit", "SLOW")
        with open(os.path.join(self.home, ".claude/delegated-jobs", job, "meta.json")) as f:
            os.killpg(json.load(f)["pid"], signal.SIGKILL)
        time.sleep(0.3)
        self.assertIn("STATUS=failed EXIT=-1", self.run_it("wait", job).stdout)

    def test_job_files_are_private(self):
        job = self.start("codex-run.sh", "commit", "x")
        self.run_it("wait", job)
        folder = os.path.join(self.home, ".claude/delegated-jobs", job)
        self.assertEqual(os.stat(folder).st_mode & 0o077, 0)
        self.assertEqual(os.stat(os.path.join(folder, "meta.json")).st_mode & 0o077, 0)

    def test_wrappers_from_other_skills(self):
        r = self.run_it("start", "alt-run.sh", "hello")
        self.assertEqual(r.returncode, 1)
        self.assertIn("comes with the skill claude-accounts", r.stderr)
        self.install("claude-accounts", "alt-run.sh")
        self.assertIn("STATUS=done", self.run_it("wait", self.start("alt-run.sh", "--name", "side", "hello")).stdout)
        os.makedirs(os.path.join(self.home, ".codex/skills"))
        os.rename(os.path.join(self.skills, "claude-accounts"), os.path.join(self.home, ".codex/skills/delegate-to-claude"))
        scripts = os.path.join(self.home, ".codex/skills/delegate-to-claude/scripts")
        os.rename(os.path.join(scripts, "alt-run.sh"), os.path.join(scripts, "claude-run.sh"))
        self.assertIn("STATUS=done", self.run_it("wait", self.start("claude-run.sh", "review", "hello")).stdout)

    def test_bad_calls_say_what_is_wrong(self):
        for args, message in ((["start"], "start needs one of"), (["start", "rm", "-rf", "x"], "not rm"), (["start", "codex-run.sh"], "prompt is empty"),
                              (["start", "--prompt-file", "/no/such", "codex-run.sh", "review"], "can't read the prompt file"), (["wait", "nope"], "no job nope"),
                              (["wait", "../../etc"], "no job"), (["open", "nope"], "no answer yet"), (["list", "--recent", "x"], "needs a number")):
            r = self.run_it(*args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn(message, r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_junk_in_the_jobs_folder_is_skipped(self):
        for name, text in (("a", "not json"), ("b", "[]"), ("c", '{"wrapper": "other.sh"}')):
            os.makedirs(os.path.join(self.home, ".claude/delegated-jobs", name))
            with open(os.path.join(self.home, ".claude/delegated-jobs", name, "meta.json"), "w") as f:
                f.write(text)
        r = self.run_it("list", "--json")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual([j for j in json.loads(r.stdout) if j["id"] in "abc"], [])

    def test_a_wrapper_started_by_hand_is_listed(self):
        p = subprocess.Popen(["bash", os.path.join(os.path.dirname(self.script), "grok-run.sh"), "-o", os.path.join(self.home, "o"), "review", "SLOW look at this"],
                             env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        time.sleep(0.5)
        [job] = self.listed(f"pid-{p.pid}")
        self.assertEqual((job["cls"], job["label"], job["status"]), ("review", "SLOW look at this", "running"))


if __name__ == "__main__":
    unittest.main()
