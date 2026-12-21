import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"


class ReleaseTests(unittest.TestCase):
    def test_main_gate_and_concurrency_groups(self):
        for workflow in ("release", "release-guards"):
            with self.subTest(workflow=workflow):
                source = (WORKFLOWS / (workflow + ".yml")).read_text()
                self.assertRegex(source, r"(?m)^  group: " + workflow + "$")
                self.assertIn("  release:\n    if: github.ref == 'refs/heads/main'\n", source)

    @unittest.skipUnless(shutil.which("jq"), "release workflow requires jq")
    def test_release_checks_optional_codex_manifest_version(self):
        source = (WORKFLOWS / "release.yml").read_text()
        self.assertIn("      - guards/.codex-plugin/plugin.json\n", source)
        step = source.split("name: Check that marketplace and plugin versions agree", 1)[1]
        script = re.sub(r"(?m)^ {10}", "", step.split("run: |\n", 1)[1].split("\n\n", 1)[0])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marketplace = root / ".claude-plugin/marketplace.json"
            marketplace.parent.mkdir()
            marketplace.write_text(
                '{"plugins":[{"name":"agent-guards","version":"1.2.3","source":"guards"}]}'
            )
            claude = root / "guards/.claude-plugin/plugin.json"
            claude.parent.mkdir(parents=True)
            claude.write_text('{"version":"1.2.3"}')
            codex = root / "guards/.codex-plugin/plugin.json"
            codex.parent.mkdir()
            for version in (None, "1.2.3", "1.2.2"):
                with self.subTest(version=version):
                    if version is not None:
                        codex.write_text(f'{{"version":"{version}"}}')
                    result = subprocess.run(["bash", "-c", script], cwd=root, text=True,
                                            capture_output=True, check=False)
                    self.assertEqual(result.returncode, int(version == "1.2.2"), result.stderr)
                    if version == "1.2.2":
                        self.assertIn("1.2.2 in guards/.codex-plugin/plugin.json", result.stdout)

    def set_up_publish(self):
        source = (WORKFLOWS / "release-guards.yml").read_text()
        step = source.split("name: Publish the guards release", 1)[1]
        script = re.sub(r"(?m)^ {10}", "", step.split("run: |\n", 1)[1])
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = temp.name
        self.root = Path(directory) / "repo"
        self.root.mkdir()
        self.asset = Path(directory) / "guards-SHA256SUMS"
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        VERSION="1.2.3", RUNNER_TEMP=directory)
        # Execute the workflow locally with stubbed GitHub responses.
        self.script = """gh() {
            case "$1" in
                api)
                    case "$RELEASE_STATE" in
                        missing) echo 'gh: Not Found (HTTP 404)' >&2; return 1 ;;
                        error) echo 'gh: Server Error (HTTP 500)' >&2; return 1 ;;
                        no-asset) echo false ;;
                        ready) echo true ;;
                        *) return 2 ;;
                    esac ;;
                release)
                    printf '%s\n' "$*" ;;
                *) return 2 ;;
            esac
        }
        if ! command -v sha256sum >/dev/null; then
            # xargs launches the checksum utility as a separate process.
            checksum=(shasum -a 256)
        else
            checksum=(sha256sum)
        fi
        """ + script.replace("xargs -0 sha256sum", 'xargs -0 "${checksum[@]}"')
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture.invalid")
        self.guard_files = {
            "guards/scripts/guard.py": "fixture\n",
            "guards/hooks/hooks.json": "{}\n",
            "guards/install/agy.py": "installer\n",
        }
        for path, body in self.guard_files.items():
            self.commit(path, body)
        for kind in (".claude-plugin", ".codex-plugin"):
            self.commit(f"guards/{kind}/plugin.json", '{"version":"1.2.3"}')
        self.commit(".claude-plugin/marketplace.json",
                    '{"plugins":[{"name":"agent-guards","version":"1.2.3"}]}')

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env,
                                       text=True).strip()

    def commit(self, path, content):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
        self.git("add", path)
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture", "commit", "-qm", "fixture")

    def publish(self, state="ready"):
        env = dict(self.env, RELEASE_STATE=state,
                   GITHUB_SHA=self.git("rev-parse", "HEAD"))
        return subprocess.run(["bash", "-c", self.script], cwd=self.root, env=env,
                              text=True, capture_output=True, check=False)

    def assert_checksums(self):
        expected = [
            f"{hashlib.sha256(content.encode()).hexdigest()}  {path}"
            for path, content in sorted(self.guard_files.items())
        ]
        self.assertEqual(self.asset.read_text().splitlines(), expected)

    def test_guards_publish_gate(self):
        self.set_up_publish()
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("release create guards-v1.2.3", result.stdout)
        self.assertIn(f"--target {self.git('rev-parse', 'HEAD')}", result.stdout)
        self.assert_checksums()
        self.git("tag", "guards-v1.2.3")
        self.asset.unlink()
        self.commit("guards/notes.md", "docs\n")
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("::notice::", result.stdout)
        self.assertNotIn("release create", result.stdout)
        self.assertNotIn("release upload", result.stdout)
        self.assertFalse(self.asset.exists())
        gate_paths = [*self.guard_files, "guards/.claude-plugin/plugin.json",
                      "guards/.codex-plugin/plugin.json"]
        for path in gate_paths:
            with self.subTest(path=path):
                self.commit(path, "changed\n")
                result = self.publish()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("Bump the version", result.stdout)
        self.assertEqual(self.publish().returncode, 1)
        self.commit("guards/tests/fixture.py", "updated test\n")
        result = self.publish()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Bump the version", result.stdout)

    def test_recovers_tagged_release_or_asset(self):
        self.set_up_publish()
        self.git("tag", "-a", "guards-v1.2.3", "-m", "fixture", "--no-sign")
        self.commit("guards/notes.md", "docs\n")
        for state, action in (("missing", "create"), ("no-asset", "upload")):
            with self.subTest(state=state):
                result = self.publish(state)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"release {action} guards-v1.2.3 {self.asset}", result.stdout)
                self.assertEqual("--verify-tag" in result.stdout, action == "create")
                self.assertIn("::notice::", result.stdout)
                self.assert_checksums()
        self.commit("guards/install/agy.py", "new installer\n")
        self.commit("guards/notes.md", "updated docs\n")
        for state, action in (("missing", "create"), ("no-asset", "upload")):
            with self.subTest(drift=True, state=state):
                result = self.publish(state)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(f"release {action}", result.stdout)
                self.assertIn("Bump the version", result.stdout)
                self.assert_checksums()

    def test_recovery_requires_matching_tagged_version(self):
        self.set_up_publish()
        self.commit("guards/.codex-plugin/plugin.json", '{"version":"1.2.2"}')
        self.git("tag", "guards-v1.2.3")
        self.commit("guards/.codex-plugin/plugin.json", '{"version":"1.2.3"}')
        for state in ("missing", "no-asset"):
            with self.subTest(state=state):
                result = self.publish(state=state)
                self.assertEqual(result.returncode, 1)
                self.assertIn("declares 1.2.2, expected 1.2.3", result.stdout)
                self.assertFalse(self.asset.exists())

    def test_lookup_failure_does_not_publish(self):
        self.set_up_publish()
        self.git("tag", "guards-v1.2.3")
        result = self.publish(state="error")
        self.assertEqual(result.returncode, 1)
        self.assertIn("HTTP 500", result.stderr)
        self.assertFalse(self.asset.exists())
