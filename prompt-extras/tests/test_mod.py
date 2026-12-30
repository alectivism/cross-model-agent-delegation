"""Claude Code's own checks of this plugin: `claude plugin validate`, and `claude plugin test` for extras.test.tsx.
Both work offline. They need Claude Code 2.1.287 or newer and are skipped where it is not installed."""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


def claude(*args):
    r = subprocess.run(["claude", "plugin", *args, str(ROOT)], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


@unittest.skipUnless(shutil.which("claude"), "Claude Code is not installed")
class Mod(unittest.TestCase):
    def test_validate(self):
        code, out = claude("validate")
        self.assertEqual(code, 0, out)
        self.assertNotIn("error TS", out)

    def test_module(self):
        code, out = claude("test")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, re.compile(r"^ *[1-9]\d* pass$", re.M))


if __name__ == "__main__":
    unittest.main()
