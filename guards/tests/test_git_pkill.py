import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


def load_guard(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / (name + "_guard.py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


push = load_guard("git_push")
attribution = load_guard("git_attribution")
pkill = load_guard("pkill")


class GuardCases(unittest.TestCase):
    def check_cases(self, guard, cwd, cases):
        for command, decision in cases:
            with self.subTest(command=command):
                observed, reason = guard.evaluate("Bash", {"command": command}, cwd, "claude")
                self.assertEqual(observed, decision, reason)


class GitGuardTests(GuardCases):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "working tree"
        self.repo.mkdir()
        home = self.root / "home"
        home.mkdir()
        environment = patch.dict(os.environ, {
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": str(home),
            "AGENT_GUARDS_CONFIG": str(home / "settings.json"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
        }, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/topic")
        self.email = "repo-user" + "@" + "example.test"
        self.global_email = "global-user" + "@" + "example.test"
        self.git("config", "user.name", "Repo User")
        self.git("config", "user.email", self.email)
        self.git("config", "--global", "user.name", "Global User")
        self.git("config", "--global", "user.email", self.global_email)

    def git(self, *args):
        subprocess.run(
            ["git", "-C", str(self.repo), *args],
            check=True, capture_output=True, text=True,
        )

    def test_push_refspecs(self):
        self.check_cases(push, str(self.repo), [
            ("git push origin main", "deny"),
            ("git push origin 'main'", "deny"),
            ("git push origin topic main", "deny"),
            ("git push -o 'some option' origin +main", "deny"),
            ("git push --repo=origin main", "deny"),
            ("git push origin HEAD:main", "none"),
            ("git push origin topic", "none"),
            ("git push origin refs/heads/topic", "none"),
            ("git push origin HEAD", "none"),
            ("git push origin", "none"),
            ("git push", "none"),
            ("git push origin --delete main", "none"),
            ("echo 'git push origin main'", "none"),
            ("echo $(git push origin main)", "deny"),
            ("echo '|' git push origin main", "none"),
            ("echo '<<DOC'\ngit push origin main", "deny"),
            ("cat <<'DOC'\ntext; git push origin main\nDOC", "none"),
            ("printf '%s' 'quoted | pipe'\ngit push origin main", "deny"),
            ("env FOO=1 command git -c color.ui=never push origin main", "deny"),
        ])
        self.check_cases(push, str(self.root), [
            ("git -C 'working tree' push origin main", "deny"),
            ("git -C 'working tree' -C . push origin topic", "none"),
            ("git push origin main", "none"),
        ])

    def test_push_directory_changes_and_tags(self):
        sibling = self.root / "sibling"
        self.repo.rename(sibling)
        self.repo = sibling
        self.git("commit", "--allow-empty", "-qm", "fixture")
        self.git("tag", "v1.2.3")
        self.git("tag", "ambiguous")
        self.git("branch", "ambiguous")
        self.check_cases(push, str(self.root), [
            ("cd sibling && git push origin main", "deny"),
            ("cd sibling; git push origin main", "deny"),
            ("cd sibling && git push origin topic", "none"),
            ("cd missing; git push origin main", "none"),
            ("echo cd sibling; git push origin main", "none"),
        ])
        self.check_cases(push, str(sibling), [
            ("git push origin tag v1.2.3", "none"),
            ("git push origin refs/tags/v1.2.3", "none"),
            ("git push origin v1.2.3", "none"),
            ("git push origin --tags", "none"),
            ("git push origin ambiguous", "deny"),
            ("git push origin tag v1.2.3 main", "deny"),
        ])

    def test_push_after_branch_changes(self):
        self.git("commit", "--allow-empty", "-qm", "fixture")
        self.git("branch", "main")
        self.check_cases(push, str(self.repo), [
            ("git checkout -b feat/x && git commit -am init && git push -u origin feat/x", "none"),
            ("git checkout -B main; git push origin main", "none"),
            ("git switch main && git merge feat/x && git push origin main", "none"),
            ("git switch -c feat/x\ngit push origin refs/heads/feat/x", "none"),
            ("git switch --force-create=main && git push origin main", "none"),
            ("git checkout main && git push origin topic", "deny"),
            ("git checkout -- main; git push origin main", "deny"),
            ("git checkout main some-file; git push origin main", "deny"),
            ("git switch -c main; git push origin main", "deny"),
            ("git switch missing; git push origin missing", "deny"),
            ("git switch main || git push origin main", "deny"),
        ])
        self.check_cases(push, str(self.root), [
            ("git -C 'working tree' switch main && cd 'working tree' && git push origin main", "none"),
            ("git -C 'working tree' switch main; git -C 'working tree'/.. -C 'working tree' push origin topic", "deny"),
        ])

    def test_attribution_messages(self):
        self.assertFalse(attribution.SETTINGS["default_enabled"])
        cases = [
            ("git commit -m 'Discussing Claude and ChatGPT'", "none"),
            ("git commit -m 'Document the `Co-Authored-By: Claude` marker'", "none"),
            ("git commit -m 'Document ``Generated with Codex``'", "none"),
            ("echo 'git commit -m Generated with Codex'", "none"),
            ("git commit -m 'Claude-Session: abc'", "deny"),
            ("git tag -a v1 -m 'Generated with Claude Code'", "deny"),
            ("gh pr create --body 'Generated with Codex'", "deny"),
            ("gh release edit v1 --notes 'Generated with Gemini'", "deny"),
            ("gh release create v1 --notes 'Generated with Antigravity'", "deny"),
            ("git commit -F - <<'DOC'\nCo-Authored-By: Claude\nDOC", "deny"),
            ("""git commit -m "$(cat <<'DOC'
Fix "don't close ) here"
Co-Authored-By: Claude
DOC
)" """, "deny"),
            ("cat <<'DOC'\ngit commit -m 'Generated with Codex'\nDOC", "none"),
            ("git commit -m 'reply to noreply'@'anthropic.com'", "deny"),
        ]
        cases.append(("gh pr create -b 'credit codex" + "@" + "openai.com'", "deny"))
        for name in ("Claude", "Anthropic", "Codex", "OpenAI", "ChatGPT", "GPT", "Gemini", "Antigravity"):
            cases.append(("git commit -m 'Co-Authored-By: " + name + "'", "deny"))
        self.check_cases(attribution, str(self.repo), cases)

    def test_attribution_identity(self):
        self.check_cases(attribution, str(self.repo), [
            (f"git commit --author='Repo User <{self.email}>' -m fix", "none"),
            (f"git commit --author 'Wrong User <{self.email}>' -m fix", "deny"),
            (f"git commit --author='Repo User <{self.global_email}>' -m fix", "deny"),
            (f"git -c user.email={self.email} commit -m fix", "none"),
            (f"git -c user.email={self.global_email} commit -m fix", "deny"),
            ("git -c 'user.name=Repo User' commit -m fix", "none"),
            ("git -c 'user.name=Wrong User' commit -m fix", "deny"),
            (f"GIT_AUTHOR_EMAIL={self.email} git commit -m fix", "none"),
            (f"env GIT_COMMITTER_EMAIL={self.global_email} git commit -m fix", "deny"),
            ("GIT_AUTHOR_NAME='Repo User' git commit -m fix", "none"),
            ("GIT_COMMITTER_NAME='Wrong User' git commit -m fix", "deny"),
            ("GIT_AUTHOR_EMAIL=alternate git status", "none"),
        ])
        self.check_cases(attribution, str(self.root), [
            (f"git -C 'working tree' -c user.email={self.email} commit -m fix", "none"),
            (f"git -C 'working tree' -c user.email={self.global_email} commit -m fix", "deny"),
            (f"git -c user.email={self.global_email} commit -m fix", "none"),
        ])


class ProcessGuardTests(GuardCases):
    def test_process_kill_cases(self):
        self.check_cases(pkill, ".", [
            ("pkill worker", "deny"),
            ("killall worker", "deny"),
            ("pkill -P 123", "none"),
            ("pkill -P123", "none"),
            ("pkill -P", "deny"),
            ("pkill worker -P 123", "deny"),
            ("pkill -P '$parent'", "deny"),
            ("kill 123", "none"),
            ("kill -1", "deny"),
            ("kill -TERM -1", "deny"),
            ("kill -1 123", "none"),
            ("bash -c 'sudo pkill worker'", "deny"),
            ("sh -c 'kill $(pgrep worker)'", "deny"),
            ("zsh -c 'pkill -P 123'", "none"),
            ("bash <<'SH'\nkillall worker\nSH", "deny"),
            ("cat <<'DOC'\nkillall worker\nDOC", "none"),
            ("""echo "$(cat <<'DOC'
kill $(pgrep worker)
DOC
)" """, "none"),
            ("python -c 'import os; os.system(\"pkill worker\")'", "deny"),
            ("python3 -c 'import subprocess; subprocess.run([\"killall\", \"worker\"])'", "deny"),
            ("python3 -c 'import subprocess; subprocess.run([\"pkill\", \"-P\", \"123\"])'", "none"),
            ("kill $(pgrep worker)", "deny"),
            ("p=$(pgrep worker); kill \"$p\"", "deny"),
            ("for p in $(pgrep worker); do kill $p; done", "deny"),
            ("pgrep worker | xargs kill", "deny"),
            ("pgrep worker | while read p; do kill $p; done", "deny"),
            ("kill $(lsof -ti:5000)", "deny"),
            ("kill $(lsof -tnP -iTCP:5000 -sTCP:LISTEN)", "none"),
            ("lsof -tnP -iTCP:5000 -sTCP:LISTEN | xargs kill", "none"),
            ("PKILL_GUARD_OK=1 pkill worker", "none"),
            ("pkill worker # PKILL_GUARD_OK=1", "deny"),
        ])

    def test_wrappers_and_non_signaling_kill(self):
        self.check_cases(pkill, ".", [
            ("sudo -u x pkill worker", "deny"),
            ("nice -n 5 killall worker", "deny"),
            ("timeout 5 pkill worker", "deny"),
            ("env A=b pkill worker", "deny"),
            ("sudo -u x nice -n 5 timeout -s TERM 5 env A=b pkill worker", "deny"),
            ("kill -0 $(pgrep -n worker)", "none"),
            ("kill -l $(pgrep -n worker)", "none"),
            ("sudo -u x kill -s 0 $(pgrep -n worker)", "none"),
            ("p=$(pgrep worker); kill -l $p", "none"),
            ("pgrep worker | xargs kill -0", "none"),
            ("nice -n 5 pkill -P 123", "none"),
            ("kill -TERM $(pgrep -n worker)", "deny"),
        ])

    SELF_WAITS = [
        "while pgrep -f 'some text'; do sleep 5; done",
        'while pgrep -f "run.py go" >/dev/null; do sleep 5; done; tail -3 run.log',
        'while pgrep -qf "label a_1"; do sleep 5; done',
        "while pgrep -f run2.py >/dev/null\ndo\n  sleep 4\ndone",
        'until ! pgrep -f "gh pr checks 76" >/dev/null; do sleep 15; done; tail -6 out',
        'until [ -s out.md ] || ! pgrep -f "report.sh -C /x" >/dev/null; do sleep 15; done',
        'while [ -n "$(pgrep -f job.py)" ]; do sleep 5; done',
        "while pgrep -u maya -f job.py; do sleep 5; done",
        'PAT=job.py; while pgrep -f "$PAT"; do sleep 5; done',
        "while ps aux | grep job.py >/dev/null; do sleep 5; done",
        'while ps -ax -o command | grep -q "job.py run"; do sleep 5; done',
        "bash -c 'while pgrep -f job.py; do sleep 5; done'",
        "nohup zsh -c 'until ! pgrep -f job.py; do sleep 5; done' &",
        "bash <<'E'\nwhile pgrep -f job.py; do sleep 5; done\nE",
    ]
    ENDLESS = [
        "while true; do curl -s localhost:3000; sleep 5; done",
        "while :; do date\nsleep 1\ndone",
        "until false; do sleep 60; done",
        "while [ 1 ]; do git fetch; sleep 30; done; echo never",
        "bash -c 'while true; do sleep 5; done'",
    ]
    WAITS_THAT_END = [
        "while pgrep -f '[j]ob.py' >/dev/null; do sleep 5; done",
        'while ps aux | grep "[j]ob.py" >/dev/null; do sleep 5; done',
        "while ps aux | grep job.py | grep -v grep >/dev/null; do sleep 5; done",
        "while pgrep -x node >/dev/null; do sleep 5; done",
        "while pgrep vite; do sleep 1; done",
        "while pgrep -P 4242 -f job.py; do sleep 5; done",
        "while kill -0 4242 2>/dev/null; do sleep 5; done; pgrep -f job.py",
        "while ps -p 4242 -o command= | grep -q job.py; do sleep 5; done",
        "end=$((SECONDS+540)); until [ $SECONDS -ge $end ] || ! pgrep -f job.py >/dev/null; do sleep 5; done",
        "i=0; while [ $i -lt 60 ] && pgrep -f job.py; do i=$((i+1)); sleep 5; done",
        "i=0; while pgrep -f job.py; do i=$((i+1)); [ $i -gt 60 ] && break; sleep 5; done",
        "i=0; while pgrep -f job.py; do for f in a b; do cat $f; done; i=$((i+1)); [ $i -gt 60 ] && break; sleep 5; done",
        "timeout 600 bash -c 'while pgrep -f job.py; do sleep 5; done'",
        'W=/tmp/x; while pgrep -f "$UNKNOWN"; do sleep 5; done',
        "pgrep -f job.py | while read p; do ps -o comm= -p $p; done",
        'git commit -m "guard: block while pgrep -f x; do sleep 1; done loops"',
        "cat > n.md <<'E'\nwhile pgrep -f x; do sleep 1; done\nwhile true; do sleep 1; done\nE",
        "while true; do curl -sf localhost:3000 && break; sleep 5; done",
        "while true; do for f in a b; do cat $f; done; [ -s out ] && exit 0; sleep 5; done",
        "timeout 60 bash -c 'while true; do sleep 5; done'",
        "while true; do date; sleep 1; done | head -5",
        "while true; do date; sleep 60; done > log 2>&1 &",
        "(while true; do date; sleep 60; done) & echo started",
        "until [ -f done.txt ]; do sleep 5; done",
        "until curl -sf localhost:3000; do sleep 1; done",
        "while read -r line; do echo $line; sleep 1; done < file",
        "# while true; do sleep 1; done\necho hi",
    ]

    def test_wait_loops_are_off_by_default(self):
        self.check_cases(pkill, ".", [(command, "none") for command in self.SELF_WAITS + self.ENDLESS])

    def test_wait_loops(self):
        with patch.dict(pkill.SETTINGS, block_wait_loops=True):
            self.check_cases(pkill, ".", [(command, "deny") for command in self.SELF_WAITS + self.ENDLESS])
            self.check_cases(pkill, ".", [(command, "none") for command in self.WAITS_THAT_END])
            self.check_cases(pkill, ".", [("pkill worker", "deny"), ("kill 123", "none")])
            for command in self.SELF_WAITS:
                _, reason = pkill.evaluate("Bash", {"command": command}, ".", "claude")
                self.assertIn("kill -0 <pid>", reason)
                self.assertNotIn("Stop only a PID", reason)
            for command in self.ENDLESS:
                with self.subTest(command=command):
                    background = {"command": command, "run_in_background": True}
                    self.assertEqual(pkill.evaluate("Bash", background, ".", "claude")[0], "none")
                    self.assertEqual(pkill.evaluate("Bash", {"command": command}, ".", "codex")[0], "none")
            both = "pkill worker; while true; do sleep 1; done"
            _, reason = pkill.evaluate("Bash", {"command": both}, ".", "claude")
            self.assertIn("Stop only a PID", reason)
            self.assertIn("Add a limit", reason)

    def test_explanations_do_not_echo_input(self):
        _, reason = pkill.evaluate("Bash", {"command": "pkill private-pattern"}, ".", "claude")
        self.assertIn("PKILL_GUARD_OK=1", reason)
        self.assertNotIn("private-pattern", reason)
        with patch.dict(pkill.SETTINGS, {"mention_override": False}):
            _, reason = pkill.evaluate("Bash", {"command": "pkill worker"}, ".", "claude")
        self.assertNotIn("PKILL_GUARD_OK=1", reason)
        with patch.dict(pkill.SETTINGS, allow_inline_override=False):
            decision, reason = pkill.evaluate(
                "Bash", {"command": "PKILL_GUARD_OK=1 pkill worker"}, ".", "claude"
            )
            self.assertEqual(decision, "deny")
            self.assertNotIn("PKILL_GUARD_OK", reason)
            self.assertEqual(pkill.evaluate(
                "Bash", {"command": "PKILL_GUARD_OK=1 pkill -P 123"}, ".", "claude"
            )[0], "none")
