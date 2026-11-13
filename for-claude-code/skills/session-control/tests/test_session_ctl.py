"""Offline tests for session_ctl.py: no cmux, no claude process, no network."""
import json, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import session_ctl as s  # noqa: E402


def usage_line(inp, read, create, sidechain=False):
    return json.dumps({"type": "assistant", "isSidechain": sidechain,
                       "message": {"usage": {"input_tokens": inp, "cache_read_input_tokens": read,
                                             "cache_creation_input_tokens": create}}})


class ContextTests(unittest.TestCase):
    def test_last_main_thread_turn_wins(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write(usage_line(1000, 100_000, 0) + "\n")
            f.write(usage_line(2000, 200_000, 50_000) + "\n")
            f.write(usage_line(5, 5, 5, sidechain=True) + "\n")
        self.assertAlmostEqual(s.context_k(f.name), 252.0)
        os.unlink(f.name)

    def test_missing_or_empty(self):
        self.assertIsNone(s.context_k(None))
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write('{"type":"user"}\n')
        self.assertIsNone(s.context_k(f.name))
        os.unlink(f.name)


class FlagTests(unittest.TestCase):
    def test_strips_resume_continue_session(self):
        argv = ["--chrome", "--resume", "abc", "--model", "opus", "-c", "--session-id=x", "-r", "y"]
        self.assertEqual(s.launch_flags(argv), ["--chrome", "--model", "opus"])

    def test_bare_resume_keeps_next_flag(self):
        self.assertEqual(s.launch_flags(["--resume", "--model", "opus"]), ["--model", "opus"])
        self.assertEqual(s.launch_flags(["--chrome", "-r"]), ["--chrome"])

    def test_env_decoding(self):
        import base64
        raw = base64.b64encode("\0".join(["claude", "--chrome", "--resume", "id"]).encode()).decode()
        with mock.patch.dict(os.environ, {"CMUX_AGENT_LAUNCH_ARGV_B64": raw}):
            self.assertEqual(s.launch_flags(), ["--chrome"])

    def test_launcher(self):
        self.assertEqual(s.launcher("main"), "claude")
        self.assertEqual(s.launcher("personal"), "claude-personal")


class CompactModeTests(unittest.TestCase):
    def test_auto(self):
        self.assertEqual(s.compact_mode("auto", 150, 200, False), "no")
        self.assertEqual(s.compact_mode("auto", 300, 200, False), "before")
        self.assertEqual(s.compact_mode("auto", 300, 200, True), "after")
        self.assertEqual(s.compact_mode("auto", None, 200, False), "before")

    def test_forced(self):
        self.assertEqual(s.compact_mode("no", 900, 200, False), "no")


class PaneTests(unittest.TestCase):
    def test_unreadable_pane_is_busy(self):
        fail = mock.Mock(returncode=1, stdout="")
        with mock.patch.object(s, "cmux", return_value=fail):
            self.assertTrue(s.Pane("surface", 1, None).busy())

    def test_idle_prompt(self):
        ok = mock.Mock(returncode=0, stdout="> \n  ? for shortcuts")
        with mock.patch.object(s, "cmux", return_value=ok):
            self.assertFalse(s.Pane("surface", 1, None).busy())


class DiscoveryTests(unittest.TestCase):
    def test_newest_transcript_for_cwd(self):
        with tempfile.TemporaryDirectory() as home:
            cwd = os.path.join(home, "work", "repo.x")
            os.makedirs(cwd)
            slug = s.re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(cwd))
            pdir = os.path.join(home, ".claude", "projects", slug)
            os.makedirs(pdir)
            old, new = (os.path.join(pdir, n + ".jsonl") for n in ("old", "new"))
            for i, p in enumerate((old, new)):
                open(p, "w").close()
                os.utime(p, (1000 + i, 1000 + i))
            with mock.patch.dict(os.environ, {"HOME": home, "CLAUDE_CONFIG_DIR": ""}):
                self.assertEqual(s.newest_transcript(cwd), new)
                self.assertEqual(s.transcript_for("old"), old)


if __name__ == "__main__":
    unittest.main()
