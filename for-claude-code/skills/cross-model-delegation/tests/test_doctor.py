"""doctor.sh with fake CLIs: it names what works, what is missing and what to do. No network."""
import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "doctor.sh")


class Doctor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.bin = os.path.join(self.home, ".local/bin")
        os.makedirs(self.bin)

    def cli(self, name, *cases):
        with open(os.path.join(self.bin, name), "w") as f:
            f.write("#!/bin/sh\n[ -z \"$XAI_API_KEY$OPENAI_API_KEY\" ] || { echo key; exit 1; }\ncase \"$*\" in\n" + "".join(f"  '{args}') {body} ;;\n" for args, body in cases) + "esac\n")
        os.chmod(os.path.join(self.bin, name), 0o755)

    def run_it(self):
        r = subprocess.run([SCRIPT], env={"HOME": self.home, "PATH": self.bin + ":/usr/bin:/bin", "XAI_API_KEY": "x", "OPENAI_API_KEY": "x"}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stderr, "")
        return r.returncode, " ".join(r.stdout.split())

    def test_nothing_installed(self):
        code, out = self.run_it()
        self.assertEqual(code, 1)
        for name in ("codex", "agy", "grok", "claude"):
            self.assertIn(f"MISSING {name} ", out)

    def test_signed_in(self):
        self.cli("agy", ("--version", "echo 1.6.6"), ("models", "printf 'gemini-4-neon-medium\\tNeon\\n'"))
        self.cli("grok", ("--version", "echo 'grok 2.0.31 (x)'"), ("models", "echo '  * grok-4.7 (default)'"))
        self.cli("claude", ("--version", "echo '2.1.200 (Claude Code)'"))
        self.cli("claude-side", ("auth status", "echo '{\"loggedIn\": true}'"))
        code, out = self.run_it()
        self.assertEqual(code, 0)
        self.assertIn("ok agy 1.6.6, signed in", out)
        self.assertIn("doesn't list gemini-4-carbon-high", out)
        self.assertIn("ok grok 2.0.31", out)
        self.assertIn("needs 2.1.287 or newer", out)
        self.assertIn("ok claude-side signed in", out)

    def test_signed_out(self):
        self.cli("codex", ("--version", "echo codex-cli 0.180.0"), ("login status", "echo Not logged in; exit 1"))
        self.cli("agy", ("--version", "echo 1.6.6"), ("models", "echo Please sign in; exit 1"))
        self.cli("claude", ("--version", "echo 2.1.300"))
        self.cli("claude-side", ("auth status", "echo '{\"loggedIn\": false}'; exit 1"))
        code, out = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("not signed in. Run: codex login", out)
        self.assertIn("Start agy once and sign in", out)
        self.assertIn("Run: claude-side auth login", out)

    def test_codex_with_an_api_key(self):
        self.cli("codex", ("--version", "echo codex-cli 0.180.0"), ("login status", "echo 'Logged in using an API key - sk-***'"))
        out = self.run_it()[1]
        self.assertIn("billed per token", out)
        self.assertNotIn("sk-", out)


if __name__ == "__main__":
    unittest.main()
