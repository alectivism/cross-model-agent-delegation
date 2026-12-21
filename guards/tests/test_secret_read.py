import importlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
secret = importlib.import_module("secret_output_guard")
big_read = importlib.import_module("big_read_guard")


class GuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        environment = patch.dict(os.environ, {
            "HOME": temp.name,
            "AGENT_GUARDS_CONFIG": str(self.root / "settings.json"),
        })
        environment.start()
        self.addCleanup(environment.stop)

    def bash(self, command):
        return secret.evaluate("Bash", {"command": command}, str(self.root), "claude")

    def assert_commands(self, commands, wanted):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.bash(command)[0], wanted)


class SecretTests(GuardTests):
    def test_wrapped_commands(self):
        work = self.root / "work"
        work.mkdir()
        (work / "alias.txt").symlink_to("../.env")
        self.assert_commands([
            "env NO_COLOR=1 rg KEY .env", "env -C work cat alias.txt",
            "env --chdir=work cat alias.txt", "sudo -D work cat alias.txt",
            "env -u TZ ps aux", "env -iv --unset=TZ op read reference",
            "env -C work EXTRA=value", "timeout 5 cat .env",
            "timeout --signal TERM --kill-after=2 5 nice -n 5 cat .env",
            "nice --adjustment=5 env -u TZ cat .env",
        ], "deny")
        self.assert_commands([
            "env -C work cat standard.txt", "cat alias.txt", "cat alias.txt < standard.txt",
            "env --help", "timeout 5 nice -n 2 printenv PATH",
            "sudo -D work cat < alias.txt",
        ], "none")

    def test_environment(self):
        self.assert_commands([
            "env", "env -u UNUSED", "env EXTRA=yes", "printenv", "export -p",
            "declare -x", "set", "printenv SERVICE_TOKEN",
            'echo "${SERVICE_TOKEN}"', 'printf "%s" "$DB_PASSWORD"',
            "env | grep -i token", "env | echo 'text | wc'",
            "env | echo wc", "env # | wc", "env | cut -d= -f10",
        ], "deny")
        self.assert_commands([
            "env | cut -d= -f1", "env | grep NAME | cut -f 1 -d '='",
            "env | sed 's/=.*//'", "env | awk -F= '{print $1}'",
            "env | wc -l", "env X=1 ls", "printenv PATH",
            "echo '$SERVICE_TOKEN'", "set -x", "echo '${SERVICE_TOKEN}'",
        ], "none")

    def test_secret_variable_components(self):
        for names, decision in (
            ("GIT_AUTHOR_NAME SSH_AUTH_SOCK KEYBOARD MONKEY PASSENGER_COUNT", "none"),
            ("OPENAI_API_KEY GITHUB_TOKEN DB_PASSWORD DEMO_PASS AWS_SECRET_ACCESS_KEY "
             "NPM_AUTH_TOKEN KEYCHAIN_PASSWORD", "deny"),
        ):
            for name in names.split():
                self.assert_commands([f"printenv {name}", f'echo "${name}"'], decision)

    def test_environment_declarations(self):
        self.assert_commands([
            "declare -x NAME=value", "export NAME=value", "typeset -x N=v",
            "declare -x OPENAI_API_KEY=fixture",
        ], "none")
        self.assert_commands(["declare -x", "declare -p", "export -p", "typeset -x", "declare -xp"], "deny")

    def test_dump_output_routes(self):
        self.assert_commands([
            "env 2>&1", "env >&2", "env 1>&2 | wc -l",
            "env 3>&1 >out.txt 1>&3", "env 2>&1 >/dev/stderr",
            "if env; then true; fi", "while env; do break; done",
            "{ env; }", "(env)", "sudo env", "command env", "time env",
            "time (env >&2) >out.txt",
            "sudo -u root command -- time env", "bash -c 'env >&2' | wc -l",
        ], "deny")
        self.assert_commands([
            "env >out.txt", "env &>out.txt", "env >out.txt 2>&1",
            "env >out.txt | wc -l", "env 2>&1 | wc -l", "env |& wc -l",
            "env 2>out.txt >&2", "env >&-", "env | cat >out.txt",
            "(env) >out.txt", "{ env; } >out.txt", "time (env) >out.txt",
            "if true; then env; fi >out.txt",
            "while true; do env; break; done >out.txt",
            "command -v env", "time printenv PATH",
        ], "none")

    def test_tee_terminal_targets(self):
        for destination in ("/dev/stderr", "/dev/tty", "/dev/stdout", "/dev/fd/2"):
            self.assert_commands([
                f"env | tee {destination} | wc -l",
                f"cat prod.env | tee {destination} | cut -d= -f1",
                f"env | tee {destination} >/dev/null",
            ], "deny")
        self.assert_commands([
            "env | tee file | wc -l",
            "env | cut -d= -f1 | tee /dev/stderr | wc -l",
            "cat sample.env | tee /dev/tty | wc -l",
            "env | (tee file | wc -l) | wc -c",
        ], "none")
        self.assert_commands(["env | (tee /dev/stderr | wc -l) | wc -c"], "deny")

    def test_substitution_values_and_filenames(self):
        self.assert_commands([
            'echo "$(printenv SERVICE_TOKEN)"',
            "echo `printenv SERVICE_TOKEN`",
            """printf '%s' "$(printenv SERVICE_TOKEN)" """,
            'cat "$(find . -name .env)"',
            "head `echo prod.env`",
            'cat "$(echo "$(echo web.env)")"',
        ], "deny")
        self.assert_commands([
            "VALUE=$(printenv SERVICE_TOKEN)", "VALUE=`printenv SERVICE_TOKEN`",
            "VALUE=$(printenv SERVICE_TOKEN) true",
            'echo "$(printenv PATH)"', 'cat "$(echo sample.env)"',
            'cat "$(find . -name standard.txt)"',
        ], "none")

    def test_windows_environment_and_file_commands(self):
        self.assert_commands([
            r"Get-Content .\prod.env", r"gc C:\folder\.env",
            r'type "C:\Example Folder\web.env"', r"type ..\web.env",
            "cmd /c set", 'cmd.exe //c "set"', 'CMD.EXE "/C" "SET"',
            'PowerShell -Command "Get-ChildItem Env:"', "powershell.exe -c gci Env:",
            "pwsh -Command 'dir Env:'", "pwsh.exe -c 'ls -Path Env:'",
            "pwsh -c 'ls Env:' | cut -d= -f1",
            'pwsh -c "Write-Output $env:SERVICE_TOKEN"',
            r'PowerShell -Command "echo \$env:SERVICE_TOKEN"',
        ], "deny")
        self.assert_commands([
            r"Get-Content .\example.env", r"gc C:\folder\standard.txt",
            r"type .\sample.env", "cmd /c dir", 'cmd.exe //c "set ITEM=value"',
            'PowerShell -Command "Get-ChildItem ."', "pwsh -c 'ls EnvFile.txt'",
            "pwsh -c 'ls Env:' | wc -l",
            'pwsh -c "Write-Output $env:PATH"', r'pwsh -c "echo \$env:PATH"',
        ], "none")

    def test_files_and_redirects(self):
        printers = (
            "cat head tail less more bat nl base64 xxd od hexdump strings sort uniq "
            "diff type Get-Content gc cut"
        ).split()
        self.assert_commands([f"{printer} .env.local" for printer in printers], "deny")
        self.assert_commands([
            "/bin/cat .env", "sort <'secret file.pem'", "custom < config.p12",
            "cat prod.env web.env",
            "cat package.pfx", "cat server.key",
            "cat id_rsa id_dsa id_ecdsa id_ed25519", "cat .netrc _netrc",
            "cat .npmrc .pypirc .git-credentials", "cat ~/.aws/credentials",
            "cat credentials-dev.json", "cat service-account-key.json",
            "cat serviceaccount.json", "cat ~/.codex/config.toml",
            "cat claude_desktop_config.json", "cat ~/.claude.json", "cat .mcp.json",
        ], "deny")
        self.assert_commands([
            "cat .env.example .env.sample .env.template .env.dist",
            "cat example.env sample.env template.env dist.env",
            "wc < .env", "cat id_ed25519.pub", "cut -d= -f1 .env", "cat .env | cut -d= -f1",
            "echo secret > .env", "cat standard.txt > .env",
            "echo 'hello | cat .env'",
        ], "none")

    def test_printer_expressions_and_file_operands(self):
        self.assert_commands([
            'rg "process.env" src', 'rg "obj.key" src', "rg -F .env README.md",
            "grep -F .npmrc .gitignore", "grep -- .env standard.txt",
            "grep -e .env standard.txt", "rg --regexp=.env standard.txt",
            "sed .env standard.txt", "awk .env standard.txt", "jq .env standard.txt",
            "jq --arg name .env . standard.txt", "jq -n --args '$ARGS.positional' .env",
            "jq -n --jsonargs '$ARGS.positional' '\".env\"'", 'rg "$(echo .env)" src',
        ], "none")
        self.assert_commands([
            "grep -e KEY .env", "grep -f pats.txt .env", "grep --file=pats.txt -- .env",
            "grep -nFeKEY .env", "grep -- KEY .env", "rg KEY .env", "rg --files .env",
            "rg -e KEY .env", "rg --regexp=KEY .env", "sed -e p .env", "sed -nfpats.txt .env",
            "awk -F : '{print $0}' .env", "awk -f pats.txt .env", "jq -r . .env",
            "jq -f filter.jq .env", "jq --rawfile data .env . standard.txt",
            "jq . .env --args other",
            "grep -f .env standard.txt", 'rg KEY "$(echo .env)"',
        ], "deny")

    def test_read_and_grep(self):
        cases = [
            ("Read", {"file_path": ".env"}, "deny"),
            ("Read", {"file_path": "prod.env"}, "deny"),
            ("Read", {"file_path": "sample.env"}, "none"),
            ("Read", {"file_path": ".env.example"}, "none"),
            ("Read", {"file_path": "~/.codex/config.toml"}, "deny"),
            ("Grep", {"path": ".git-credentials"}, "deny"),
            ("Grep", {"glob": ".env*"}, "deny"),
            ("Grep", {"path": "web.env"}, "deny"),
            ("Grep", {"glob": "**/*.env"}, "deny"),
            ("Grep", {"path": "example.env"}, "none"),
            ("Grep", {"glob": "**/*.pem"}, "deny"),
            ("Grep", {"glob": ".env.example"}, "none"),
            ("Grep", {"glob": "*.py"}, "none"),
        ]
        for tool, payload, wanted in cases:
            with self.subTest(tool=tool, payload=payload):
                self.assertEqual(secret.evaluate(tool, payload, str(self.root), "claude")[0], wanted)

    def test_assignment_sources_and_opaque_files(self):
        self.assert_commands([
            "cat id_ed25519 | cut -d= -f1",
            "cut -d= -f1 private.pem",
            "cat private.p12 | sed 's/=.*//'",
            "cat private.pfx | awk -F= '{print $1}'",
            "cat credentials.json | cut -d= -f1",
            "cat .netrc | cut -d= -f1",
            "cut -d= -f1 < ~/.aws/credentials",
            "cat .env id_ed25519 | cut -d= -f1",
            "cat id_ed25519 >&2 | wc -l",
            "sed 's/=.*//' private.pem",
            "awk -F= '{print $1}' .env FS=:",
            """awk -F "=" '{print $2}' prod.env""",
        ], "deny")
        self.assert_commands([
            "cut -d= -f1 <.env", "cat .env | sed 's/=.*//'",
            "sed 's/=.*//' .env", "awk -F= '{print $1}' .env",
            "cat id_ed25519 | wc -l", "wc -c <private.p12",
            """awk -F'=' '{print $1}' prod.env""",
            """awk -F "=" '{print $1}' prod.env""",
        ], "none")
        with patch.dict(secret.SETTINGS, redactor_command="complete-redactor"):
            self.assert_commands(["cat id_ed25519 | complete-redactor"], "none")

    def test_nested_commands_controls_and_redirects(self):
        self.assert_commands([
            'echo "$(cat .env)"',
            'bash -c "cat .env"',
            "eval 'cat .env'",
            "echo `cat .env`",
            'echo "$(echo "$(cat .env)")"',
            "if true; then cat .env; fi",
            "for d in a b; do cat .env; done",
            "cat<.env 2>/dev/null",
            "cat 0<.env",
            "cat 2>&1 .env",
            "VAR=$(cat .env >&2)",
        ], "deny")
        self.assert_commands([
            "VAR=$(op read reference)", "VAR=$(cat .env)", "VAR=`cat .env`",
            "echo '$(cat .env)'", r"echo \`cat .env\`",
            "bash -c 'echo safe'", "cat normal.txt 2>.env",
            "cat <<'DOC'\ncat .env\nDOC", "cat .env&>/dev/null",
        ], "none")

    def test_nonprinting_file_commands_and_assignments(self):
        self.assert_commands([
            "grep -q KEY .env", "rg -Iq KEY .env", "grep -c KEY .env",
            "grep -l KEY .env", "rg --quiet KEY .env", "rg --count KEY .env",
            "rg --files-with-matches KEY .env", "grep --silent KEY .env",
            "sed -i 's/PORT=3000/PORT=3001/' .env",
            "sed -i '' 's/old/.env/' README.md", "sed -i.bak 's/old/new/' .env",
            "sed -i '' '1d' .env", "jq -e '.mcpServers.x' .mcp.json >/dev/null",
            "sed -i '' '/^TEMP=/d; s/old/new/g' .env",
            "env | grep -q KEY",
        ], "none")
        self.assert_commands([
            "grep -e -q .env", "rg --regexp=--count .env",
            "sed -i 's/old/new/p' .env", "sed -i '' '1p' .env",
            "sed -i -e 's/old/new/p' .env", "sed -i 's/old/new/;p' .env",
            "sed -i '' '/^TEMP=/d; s/old/new/w /dev/stdout' .env",
            "sed --debug -i 's/old/new/' .env",
            "jq . .mcp.json > output.txt", "jq . .mcp.json >/dev/null >/dev/stdout",
        ], "deny")
        for declaration in ("export", "declare", "typeset", "local", "readonly"):
            self.assert_commands([f'{declaration} TOKEN="$(op read reference)"'], "none")
            self.assert_commands([f'{declaration} TOKEN="$(op read reference >&2)"'], "deny")

    def test_search_globs_and_path_specific_configs(self):
        self.assert_commands([
            'rg -g "*.json" version', 'rg --glob="**/*.toml" version',
            "rg -g '*' version", "cat project/config.toml",
        ], "none")
        self.assert_commands([
            "rg -g '.env*' version", "rg --iglob '**/*.pem' version",
            "rg -gid_rsa* version", "rg -g 'credentials*.json' version",
        ], "deny")
        for glob in ("*.json", "*", "**/*.toml"):
            with self.subTest(glob=glob):
                self.assertEqual(secret.evaluate("Grep", {"glob": glob}, str(self.root), "claude")[0], "none")
        with patch.dict(secret.SETTINGS, config_files=["project/settings.toml", "bare.toml"]):
            self.assert_commands(["cat project/settings.toml", "cat other/bare.toml"], "deny")
            self.assert_commands(["cat other/project/settings.toml", "cat settings.toml"], "none")

    def test_config_paths_and_structured_printers(self):
        for tool in ("Read", "Grep"):
            field = "file_path" if tool == "Read" else "path"
            for name in (".codex/config.toml", ".claude.json", ".mcp.json", "claude_desktop_config.json"):
                for folder in ("", "project/", "/some/folder/"):
                    path = folder + name
                    with self.subTest(tool=tool, path=path):
                        self.assertEqual(secret.evaluate(tool, {field: path}, str(self.root), "claude")[0], "deny")
                        self.assert_commands([f"jq . {path}", f"yq eval . {path}", f"yq {path}"], "deny")
            self.assertEqual(secret.evaluate(tool, {field: "project/config.toml"}, str(self.root), "claude")[0], "none")
        self.assert_commands(["jq . project/config.toml", "yq . project/config.toml"], "none")

    def test_symlink_targets(self):
        links = self.root / "links"
        links.mkdir()
        (links / "alias.txt").symlink_to("../.env")
        (links / "chain.txt").symlink_to("alias.txt")
        (links / ".env.example").symlink_to("../project/.codex/config.toml")
        (links / "safe.txt").symlink_to("../sample.env")
        (links / ".env").symlink_to("../private.pem")
        for path, decision in (
            ("links/alias.txt", "deny"), ("links/chain.txt", "deny"),
            ("links/.env.example", "deny"), ("links/safe.txt", "none"),
            ("links/.env", "deny"),
        ):
            for tool, field in (("Read", "file_path"), ("Grep", "path")):
                with self.subTest(tool=tool, path=path):
                    self.assertEqual(secret.evaluate(tool, {field: path}, str(self.root), "claude")[0], decision)
            self.assert_commands([f"cat {path}", f"rg KEY {path}", f"cat < {path}"], decision)
        self.assert_commands(["cut -d= -f1 links/.env"], "deny")
        self.assert_commands(["cut -d= -f1 links/alias.txt", "rg -F links/alias.txt src"], "none")

    def test_manager_process_and_vercel(self):
        self.assert_commands([
            "op read reference", "op item get example --reveal",
            "op environment read example", "op environment secret example --reveal",
            "security find-generic-password -s scratch -w",
            "pgrep -fl pattern", "pgrep -fa pattern", "ps aux", "ps -ef",
            "ps -o args", "ps -o command", "ps e", "ps -E", "ps auxe", "ps auxww",
            "vercel project protection",
        ], "deny")
        self.assert_commands([
            'TOKEN="$(op read reference)"', "TOKEN=$(op item get example --reveal)",
            "TOKEN=$(op environment read example)", "TOKEN=$(op environment secret example --reveal)",
            "op environment secret example", "op environment list",
            "op item get example", "security find-generic-password -s scratch",
            "pgrep -f pattern", "ps -axo pid,ppid,%cpu,%mem,comm",
        ], "none")
        self.assertIn("ps -axo pid,ppid,%cpu,%mem,comm", self.bash("ps aux")[1])
        with patch.dict(secret.SETTINGS, block_process_listings=False):
            self.assert_commands(["ps aux", "ps -ef", "ps auxww", "ps -o comm"], "none")
            self.assert_commands(["ps e", "ps auxe", "ps -E"], "deny")

    def test_ps_format_operands(self):
        safe_formats = [
            "ps -axo user", "ps -axo etime", "ps -axo state", "ps -eo pid,comm",
            "ps -Ao user", "ps axo time", "ps -ef -o pid,comm", "ps --format=user",
        ]
        self.assert_commands(safe_formats, "none")
        self.assert_commands([
            "ps -axo pid,command", "ps -axo pid,args", "ps -axo command",
            "ps -axo args", "ps -eopid,args", "ps -Ao cmd", "ps axo args",
            "ps --format=pid,command", "ps -o comm -o args",
        ], "deny")
        with patch.dict(secret.SETTINGS, block_process_listings=False):
            self.assert_commands(safe_formats + ["ps -axo args"], "none")
            self.assert_commands(["ps e -o user", "ps -E -axo etime", "ps axeo user"], "deny")

    def test_redactor_and_override(self):
        with patch.dict(secret.SETTINGS, redactor_command="complete-redactor"):
            self.assert_commands(["cat .env | /bin/complete-redactor"], "none")
            self.assert_commands([
                "cat .env | echo complete-redactor",
                "cat .env | complete-redactor-extra",
                "cat .env # | complete-redactor",
                "cat .env; complete-redactor",
                'cat .env | echo "test | complete-redactor"',
            ], "deny")
        self.assert_commands(["ALLOW_SECRET_OUTPUT=1 /bin/cat .env"], "none")
        self.assertIn("ALLOW_SECRET_OUTPUT=1", self.bash("cat .env")[1])
        with patch.dict(secret.SETTINGS, mention_override=False):
            self.assertNotIn("ALLOW_SECRET_OUTPUT=1", self.bash("cat .env")[1])
            self.assert_commands(["ALLOW_SECRET_OUTPUT=1 cat .env"], "none")
        with patch.dict(secret.SETTINGS, allow_inline_override=False):
            decision, reason = self.bash("ALLOW_SECRET_OUTPUT=1 cat .env")
            self.assertEqual(decision, "deny")
            self.assertNotIn("ALLOW_SECRET_OUTPUT", reason)
            self.assert_commands(["ALLOW_SECRET_OUTPUT=1 cat sample.env"], "none")


class BigReadTests(GuardTests):
    def read(self, path, harness="claude", **fields):
        return big_read.evaluate("Read", dict(fields, file_path=path), str(self.root), harness)

    def test_scoping_threshold_and_special_formats(self):
        files = {
            "large.txt": b"a" * 65537,
            "threshold.txt": b"a" * 65536,
            "binary": b"\x00" * 65537,
            "wide.txt": ("text\n" * 7000).encode("utf-16"),
            "wider.txt": ("text\n" * 4000).encode("utf-32"),
            ".env": b"a" * 65537,
        }
        files.update({f"large.{ext}": b"a" * 65537 for ext in (
            "pdf", "ipynb", "nb", "png", "jpg", "jpeg", "gif", "webp", "heic",
            "tiff", "bmp", "svg", "docx", "xlsx", "pptx", "doc", "xls", "ppt",
            "pages", "numbers", "key", "rtf", "zip", "gz", "tar", "7z", "dmg",
        )})
        for name, content in files.items():
            (self.root / name).write_bytes(content)
            with self.subTest(name=name):
                expected = "deny" if name in ("large.txt", "wide.txt", "wider.txt") else "none"
                self.assertEqual(self.read(name)[0], expected)

        self.assertEqual(self.read("large.txt", offset=0)[0], "none")
        self.assertEqual(self.read("large.txt", limit=100)[0], "none")
        self.assertEqual(self.read("large.txt", harness="codex")[0], "none")
        self.assertEqual(self.read("missing.txt")[0], "none")
        with patch.dict(big_read.SETTINGS, summarizer_agent="summary-helper"):
            decision, reason = self.read("large.txt")
            self.assertEqual(decision, "deny")
            for option in ("offset and limit", "Grep", "summary-helper"):
                self.assertIn(option, reason)
        self.assertEqual(self.read("large.txt")[0], "deny")

    def test_retry_is_scoped_to_resolved_path_and_session(self):
        (self.root / "large.txt").write_bytes(b"a" * 20)
        (self.root / "other.txt").write_bytes(b"a" * 20)
        with patch.dict(big_read.SETTINGS, max_bytes=10, retry_window_seconds=10,
                        state_dir=str(self.root / "state")):
            self.assertEqual(self.read("large.txt", session_id="first")[0], "deny")
            self.assertEqual(self.read("other.txt", session_id="first")[0], "deny")
            self.assertEqual(self.read("./large.txt", session_id="second")[0], "deny")
            self.assertEqual(self.read("./large.txt", session_id="first")[0], "none")
            self.assertEqual(self.read("large.txt", session_id="first")[0], "deny")
            with patch.object(big_read.time, "time", return_value=10**12):
                self.assertEqual(self.read("large.txt", session_id="first")[0], "deny")

    def test_marker_format_expiry_and_unwritable_state(self):
        (self.root / "large.txt").write_bytes(b"a" * 20)
        script_dir = self.root / "scripts"
        markers = script_dir / "state" / "big-read"
        with patch.object(big_read, "__file__", str(script_dir / "big_read_guard.py")), \
                patch.dict(big_read.SETTINGS, max_bytes=10, retry_window_seconds=10, state_dir=""):
            self.assertEqual(self.read("large.txt", session_id="first")[0], "deny")
            (expired,) = markers.iterdir()
            self.assertRegex(expired.name, r"^[a-f0-9]{64}$")
            self.assertEqual(expired.stat().st_size, 0)
            self.assertEqual(expired.stat().st_mode & 0o077, 0)
            os.utime(expired, (1, 1))
            untouched = markers / "other-file"
            untouched.touch()
            self.assertEqual(self.read("large.txt", session_id="second")[0], "deny")
            self.assertFalse(expired.exists())
            self.assertTrue(untouched.exists())
            self.assertEqual(self.read("large.txt", session_id="second")[0], "none")
        blocked = self.root / "state-is-a-file"
        blocked.touch()
        with patch.dict(big_read.SETTINGS, max_bytes=10, retry_window_seconds=10,
                        state_dir=str(blocked)):
            self.assertEqual(self.read("large.txt")[0], "none")
