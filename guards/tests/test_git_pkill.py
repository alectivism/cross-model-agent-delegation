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
