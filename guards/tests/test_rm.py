import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rm_guard.py"
SPEC = importlib.util.spec_from_file_location("rm_guard", SCRIPT)
GUARD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GUARD)


class RemovalTests(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.root = Path(space.name)
        self.home = self.root / "home"
        self.cwd = self.home / "work"
        self.cwd.mkdir(parents=True)
        (self.cwd / "build").mkdir()
        (self.cwd / "build" / "small").write_text("small", encoding="utf-8")
        config = self.root / "settings.json"
        config.write_text("{}", encoding="utf-8")
        environment = patch.dict(os.environ, {
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "AGENT_GUARDS_CONFIG": str(config),
        })
        environment.start()
        self.addCleanup(environment.stop)

    def check(self, cases, **settings):
        with patch.dict(GUARD.SETTINGS, settings):
            for command, decision in cases:
                with self.subTest(command=command):
                    actual, reason = GUARD.evaluate(
                        "Bash", {"command": command}, str(self.cwd), "claude"
                    )
                    self.assertEqual(actual, decision)
                    self.assertEqual(bool(reason), decision != "none")

    def test_protected_paths(self):
        self.check([
            ("rm -rf /", "deny"),
            ("rm -rf ~", "deny"),
            ("rm -rf \"$HOME/.ssh\"", "deny"),
            ("rm -rf ${HOME}/.ssh/keys", "deny"),
            ("rm -rf $USERPROFILE/.gnupg", "deny"),
            (r"rd /s %USERPROFILE%\.aws", "deny"),
            ("rmdir ~/.config", "deny"),
            ("rm -rf ~/.config/app", "ask"),
            ("unlink ~/.Library", "none"),
            ("rmdir ~/Library", "deny"),
            ("rm -rf ~/Library/Preferences/app", "deny"),
            ("rmdir ~/Desktop ~/Downloads ~/Documents", "deny"),
            ("rm ~/Desktop/file ~/Downloads/file ~/Documents/file", "none"),
            ("rm -rf repo/.git/objects", "deny"),
            ("trash ~/.aws/credentials", "ask"),
            ("trash ~; rm ~/.aws/credentials", "deny"),
        ])

    def test_symlinks_and_extra_paths(self):
        (self.home / ".ssh").mkdir()
        (self.cwd / "link").symlink_to(self.home / ".ssh", target_is_directory=True)
        (self.cwd / ".git").mkdir()
        self.check([("rm link", "deny"), ("rm -rf .", "deny")])
        self.check([("rm -rf build", "deny")], extra_protected=[str(self.cwd / "build")])
        self.check([("rm -rf $HOME/.ssh", "ask")], protected_action="ask")

    def test_cloud_root_and_child(self):
        for root in (
            "Library/CloudStorage",
            "Library/CloudStorage/Provider",
            "Library/Mobile Documents",
            "Library/Mobile Documents/com~apple~CloudDocs",
            "Dropbox",
            "Google Drive",
            "OneDrive - Business",
            "Box",
        ):
            with self.subTest(root=root):
                self.check([(f'rm -rf "$HOME/{root}"', "deny")])
        self.check([
            ('rm "$HOME/Library/CloudStorage/Provider/file"', "none"),
            ('rm "$HOME/Library/Mobile Documents/com~apple~CloudDocs/file"', "none"),
            ('rm "$HOME/Google Drive/file"', "none"),
        ])

    def test_recursive_and_unresolved(self):
        self.check([
            ("rm -rf ./*", "ask"),
            ("rm -rf .", "ask"),
            ("rm -rf build/?est", "ask"),
            ("rm -rf build/[ab]", "ask"),
            ("rm -rf build", "none"),
            ("rm -rf ../outside", "ask"),
            ("rm ./ordinary*", "none"),
            ("rm $TARGET", "none"),
            ("rm *.log", "none"),
            ("rm `pwd`", "none"),
            ("rm $(pwd)/item", "none"),
            ("trash $TARGET", "none"),
            ("trash *.log", "none"),
            ("trash $HOME/.ssh", "ask"),
            ("trash ~/.ssh", "ask"),
            ("rm -r $TARGET", "ask"),
            ("del /s %TARGET%", "ask"),
            ("del %TARGET%", "none"),
            ("rm -rf -- ./-literal", "none"),
        ])

    def test_wrappers_and_shell_separators(self):
        self.check([
            ("sudo -u root rm -rf $HOME/.ssh", "deny"),
            ("command nohup time env MODE=test rm -rf $HOME/.ssh", "deny"),
            ("env -C / rm -rf .ssh", "ask"),
            ("bash -c 'rm -rf $HOME/.ssh'", "deny"),
            ("zsh -lc 'rm -rf build'", "none"),
            ("""sh -c 'echo "left|right"; rm -rf $HOME/.ssh'""", "deny"),
            ("echo ready; true && false || rm -rf $HOME/.ssh", "deny"),
            ("printf '%s' '|' | rm -rf $HOME/.ssh", "deny"),
            ("echo ok # comment\nrm -rf $HOME/.ssh", "deny"),
            ("echo 'rm -rf $HOME/.ssh'", "none"),
            ("command -v rm", "none"),
        ])

    def test_compound_commands_and_substitutions(self):
        self.check([
            ("if true; then rm -rf sub/*; fi", "ask"),
            ("for d in a b; do rm -rf $d; done", "ask"),
            ("while false; do rm -rf .git; done", "deny"),
            ("case x in x) rm -rf .git;; esac", "deny"),
            ("case x in y) true;; esac; rm -rf .git", "deny"),
            ("if false; then :; elif true; then ! { (rm -rf .git); }; fi", "deny"),
            ('echo "$(rm -rf .git)"', "deny"),
            ("VAR=`rm -rf .git`", "deny"),
            ("eval 'rm -rf .git'", "deny"),
            ("for d in a b; do rm -rf build; done", "none"),
            ("echo '$(rm -rf .git)'", "none"),
            ("cat <<'DOC'\nrm -rf .git\nDOC", "none"),
        ])

    def test_redirection_operands(self):
        self.check([
            ("rm -rf .git>/dev/null", "deny"),
            ("rm -rf .git 2>/dev/null", "deny"),
            ("rm -rf .git 2>&1", "deny"),
            ("rm -rf .git&>/dev/null", "deny"),
            ("rm -rf build >> .git", "none"),
            ("rm build < .git", "none"),
            ("rm -rf build &>>.git", "none"),
            ("rm -rf '.git>log'", "none"),
        ])

    def test_find_and_xargs(self):
        self.check([
            ("find build -delete", "none"),
            ("find . -delete", "ask"),
            ("find $TARGET -delete", "ask"),
            (r"find build -exec rm $TARGET \;", "ask"),
            (r"find build -exec rm build/file \;", "none"),
            (r"find ~/.ssh -exec rm {} \;", "deny"),
            (r"find ~/.ssh -execdir rm {} +", "deny"),
            (r"find ~/.ssh -execdir rm file \;", "deny"),
            (r"find ~/.ssh -exec grep pattern {} \;", "none"),
            (r"find ~/.ssh -exec grep pattern {} \; -exec rm {} \;", "deny"),
            ("printf '%s' build | xargs -0 rm -rf", "ask"),
            ("printf '%s' build | xargs -0 rm", "none"),
            ("xargs -I {} rm ~/.ssh/{}", "deny"),
            ("xargs -n 2 grep rm", "none"),
        ])

    def test_git_clean_and_windows(self):
        self.check([
            ("git clean -fd", "ask"),
            ("git clean -x", "ask"),
            ("git clean -fX", "ask"),
            ("git -c core.bare=false clean -nfdx", "none"),
            ("git clean -fd build", "none"),
            ("Remove-Item -Recurse -Path ./*", "ask"),
            ("ri -Recurse $HOME/.gnupg", "deny"),
            ("rm -Recurse build", "none"),
            ("rd /s .", "ask"),
            ("rmdir /s build/..", "ask"),
            ("del /s ./*", "ask"),
            ("rd /s C:/", "deny"),
        ])

    def test_git_clean_with_repository_metadata(self):
        metadata = self.cwd / ".git"
        metadata.mkdir()
        cases = [
            ("git clean -fd", "ask"),
            ("git clean -fx", "ask"),
            ("git clean -fX", "ask"),
            ("git clean -f", "ask"),
            ("git clean -fd .", "ask"),
            ("git clean -f .", "ask"),
            ("git clean -fde build", "ask"),
            ("git clean -fd --exclude build", "ask"),
            ("git clean -fd build", "none"),
            ("git clean -nfd", "none"),
            ("rm -rf .", "deny"),
        ]
        self.check(cases)
        metadata.rmdir()
        metadata.write_text("gitdir: ../metadata\n", encoding="utf-8")
        self.check(cases)

    def test_single_file_deletes_in_protected_directories(self):
        (self.cwd / ".git" / "directory.lock").mkdir(parents=True)
        self.check([
            ("rm -f .git/index.lock", "none"),
            ("rm -f .git/HEAD", "ask"),
            ("rm -f .git/refs/topic.lock", "ask"),
            ("rmdir .git/directory.lock", "deny"),
            ("rm -rf .git/index.lock", "deny"),
            ("rm .git/index.lock .git/HEAD", "deny"),
            ("rm ~/Library/Caches/app/lock.tmp", "ask"),
            ("rm ~/Library/Logs/app.log", "ask"),
            ("rm -rf ~/Library/Caches/app", "deny"),
            ("rm ~/.ssh/config", "deny"),
            ("rm ~/.aws/credentials", "deny"),
            ("rm ~/.gnupg/config", "deny"),
        ])
        _, reason = GUARD.evaluate("Bash", {"command": "rm ~/.ssh/config"}, str(self.cwd), "claude")
        self.assertNotIn("Delete the specific files inside", reason)

    def test_cd_operands_and_subshell_scope(self):
        (self.cwd / "subdir").mkdir()
        (self.home / "other").mkdir()
        self.check([
            ("(cd ../other && make test) && rm -rf dist", "none"),
            ("(cd ../other && rm -rf dist)", "ask"),
            ("cd -- subdir && rm -rf build", "none"),
            ("cd -P subdir && rm -rf build", "none"),
            ("cd -L -- subdir && rm -rf build", "none"),
            ("cd -P && (cd work && make); rm -rf Documents", "deny"),
            ("cd subdir && (cd - && make); cd - && rm -rf build", "none"),
        ])
        self.check([("cd subdir && make && cd - && rm -rf build", "ask")], max_files=0)

    def test_windows_home_on_a_drive(self):
        with patch.dict(os.environ, {"USERPROFILE": r"C:\UserDirectory"}):
            self.check([
                (r"rd /s %USERPROFILE%\.ssh", "deny"),
                (r"rd /s C:\UserDirectory", "deny"),
                (r"rd /s D:\Other", "ask"),
            ])

    def test_size_and_time_limits(self):
        self.check([("rm -rf build", "ask")], max_files=0)
        self.check([("rm -rf build", "ask")], max_mb=0)
        self.check([("rm -rf build", "ask")], deadline_seconds=1e-15)
        self.check([("rm -rf build; rm $HOME/.ssh", "deny")], deadline_seconds=1e-15)
