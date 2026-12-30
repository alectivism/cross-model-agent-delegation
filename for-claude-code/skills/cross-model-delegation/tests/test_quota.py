"""Offline tests for quota.py: scoring, routing, bad input, and that `line` never waits. No network, no real CLI."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "quota.py")
spec = importlib.util.spec_from_file_location("quota", SCRIPT)
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)

NOW = 1_800_000_000
DAY = 86400


def seg(used, left_days, label="x", age=0):
    return q.segment(label, [q.bucket("7d", used, NOW + left_days * DAY, NOW)], NOW - age, NOW)


class Scoring(unittest.TestCase):
    def state(self, *buckets):
        return q.score([q.bucket(n, u, NOW + left, NOW) for n, u, left in buckets])

    def test_even_burn_is_one(self):
        h, state = self.state(("7d", 50, 3.5 * DAY))
        self.assertAlmostEqual(h, 1.0)
        self.assertEqual(state, "OPEN")

    def test_burning_too_fast_is_tight(self):
        self.assertEqual(self.state(("7d", 60, 6 * DAY))[1], "TIGHT")

    def test_little_left_is_tight_even_near_the_reset(self):
        self.assertEqual(self.state(("7d", 91, 0.3 * DAY))[1], "TIGHT")  # 9% left, but it outlasts the window

    def test_little_left_and_a_long_wait_is_closed(self):
        self.assertEqual(self.state(("7d", 91, 3 * DAY))[1], "CLOSED")

    def test_under_three_percent_is_closed(self):
        self.assertEqual(self.state(("7d", 97.5, 0.01 * DAY))[1], "CLOSED")

    def test_tightest_window_decides(self):
        h, state = self.state(("5h", 80, 4 * 3600), ("7d", 5, 6 * DAY))
        self.assertEqual(state, "TIGHT")
        self.assertAlmostEqual(h, 0.25)

    def test_a_window_that_ended_counts_as_empty(self):
        b = q.bucket("5h", 99, NOW - 60, NOW)
        self.assertEqual((b["used"], b["H"], b["left_s"]), (0.0, 3.0, None))

    def test_a_reset_past_the_window_length_does_not_lower_the_pace(self):
        self.assertAlmostEqual(q.bucket("7d", 0, NOW + 9 * DAY, NOW)["H"], 1.0)

    def test_nothing_known(self):
        self.assertEqual(q.score([None]), (None, "UNKNOWN"))


class Prefer(unittest.TestCase):
    def test_needs_a_clear_lead(self):
        self.assertEqual(q.prefer(seg(50, 3.5), seg(45, 3.5), None), "either")
        self.assertEqual(q.prefer(seg(50, 3.5), seg(10, 3.5), None), "codex")
        self.assertEqual(q.prefer(seg(10, 3.5), seg(50, 3.5), None), "claude")

    def test_closed_loses(self):
        self.assertEqual(q.prefer(seg(99, 3), seg(80, 3), None), "codex")
        self.assertEqual(q.prefer(seg(80, 3), seg(99, 3), None), "claude")

    def test_agy_only_when_both_are_closed(self):
        self.assertEqual(q.prefer(seg(99, 3), seg(99, 3), seg(5, 5)), "agy")
        self.assertEqual(q.prefer(seg(99, 3), seg(99, 3), seg(99, 5)), "either")
        self.assertEqual(q.prefer(seg(50, 3.5), seg(50, 3.5), seg(0, 5)), "either")

    def test_an_unread_family_does_not_push_work_to_the_other(self):
        self.assertEqual(q.prefer(None, seg(5, 5), None), "either")
        self.assertEqual(q.prefer(None, seg(95, 5), None), "claude")
        self.assertEqual(q.prefer(None, None, seg(5, 5)), "either")

    def test_stale_readings_steer_nothing(self):
        self.assertEqual(q.prefer(seg(50, 3.5), seg(10, 3.5, age=7 * 3600), None), "either")


class Parsing(unittest.TestCase):
    def test_codex_weekly_only(self):
        got = q.parse_codex({"rateLimits": {"primary": {"usedPercent": 4, "windowDurationMins": 10080, "resetsAt": NOW}}})
        self.assertEqual([w["name"] for w in got["windows"]], ["7d"])
        self.assertFalse(got["limit_reached"])

    def test_codex_two_windows_and_a_hit_limit(self):
        got = q.parse_codex({"rateLimits": {"primary": {"usedPercent": 100, "windowDurationMins": 300, "resetsAt": NOW},
                                            "secondary": {"usedPercent": 20, "windowDurationMins": 10080, "resetsAt": NOW},
                                            "rateLimitReachedType": "primary"}})
        self.assertEqual([w["name"] for w in got["windows"]], ["5h", "7d"])
        self.assertTrue(got["limit_reached"])

    def test_codex_malformed(self):
        for bad in (None, {}, [], {"rateLimits": None}, {"rateLimits": {"primary": {"usedPercent": "4"}}}, {"rateLimits": {"primary": 3}}):
            with self.assertRaises(ValueError):
                q.parse_codex(bad)

    def test_agy(self):
        doc = {"command": {"data": {"groups": [
            {"name": "Gemini Models", "buckets": [{"window": "weekly", "remaining_fraction": 0.95, "reset_time": "2027-01-15T08:00:00Z"},
                                                  {"window": "5h", "reset_time": "2027-01-15T08:00:00Z"}, {"window": "monthly"}]},
            {"name": "Claude and GPT models", "buckets": [{"window": "5h", "remaining_fraction": 1}]}]}}}
        got = q.parse_agy(doc)["windows"]
        self.assertEqual([(w["name"], w["used"]) for w in got], [("5h", 100.0), ("7d", 5.0)])

    def test_agy_malformed(self):
        for bad in (None, [], {}, {"command": None}, {"command": {"data": {"groups": [None, {"name": "Gemini Models", "buckets": None}]}}}):
            with self.assertRaises(ValueError):
                q.parse_agy(bad)

    def test_epoch_forms(self):
        self.assertEqual(q.epoch(NOW * 1000), NOW)
        self.assertEqual(q.epoch("2027-01-15T08:00:00Z"), NOW)
        self.assertIsNone(q.epoch("soon"))


class Whole(unittest.TestCase):
    """The script as a hook would run it, with fake CLIs on PATH."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        self.env = {"HOME": self.home, "PATH": self.bin + ":/usr/bin:/bin", "XDG_CACHE_HOME": os.path.join(self.home, "cache")}

    def cli(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(body)
        os.chmod(path, 0o755)

    def run_it(self, *args, **env):
        return subprocess.run([sys.executable, SCRIPT, *args], env={**self.env, **env}, capture_output=True, text=True, timeout=60)

    def cache(self, name, data):
        os.makedirs(os.path.join(self.home, "cache/cross-model-delegation"), exist_ok=True)
        with open(os.path.join(self.home, "cache/cross-model-delegation", f"quota-{name}.json"), "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def test_nothing_installed_prints_nothing(self):
        r = self.run_it("line")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_broken_caches_print_nothing(self):
        for junk in ("", "[]", "{not json", '{"windows": 3}', '{"windows": [null, {"name": "7d"}]}'):
            self.cache("codex", junk)
            r = self.run_it("line")
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), junk)

    def test_line_does_not_wait_for_a_slow_cli(self):
        self.cli("agy", "#!/bin/sh\nsleep 5\n")
        t0 = time.time()
        r = self.run_it("line")
        self.assertEqual(r.returncode, 0)
        self.assertLess(time.time() - t0, 3)

    def test_refresh_reads_both_clis_and_a_later_failure_keeps_the_reading(self):
        reset = int(time.time()) + 3 * DAY
        self.cli("codex", f"""#!{sys.executable}
import json, os, sys
assert "SOME_API_KEY" not in os.environ
for line in sys.stdin:
    m = json.loads(line)
    if m.get("id") == 2:
        print("not json"); print(json.dumps({{"id": 2, "result": {{"rateLimits": {{"primary": {{"usedPercent": 81, "windowDurationMins": 10080, "resetsAt": {reset}}}}}}}}}), flush=True)
""")
        report = {"command": {"data": {"groups": [{"name": "Gemini Models", "buckets": [{"window": "weekly", "remaining_fraction": 0.9}]}]}}}
        self.cli("agy", f"#!/bin/sh\necho 'a notice'; echo '{json.dumps(report)}'\n")
        out = self.run_it("refresh", SOME_API_KEY="x").stdout
        self.assertIn("codex 7d 81%/", out)
        self.assertIn("TIGHT", out)
        self.assertIn("agy 7d 10% ", out)
        self.assertIn("prefer=claude", out)
        self.assertTrue(self.run_it("state", "codex").stdout.startswith("TIGHT (7d 81% used, resets in "))
        self.cli("codex", "#!/bin/sh\nexit 1\n")
        self.assertIn("codex 7d 81%/", self.run_it("refresh", "codex").stdout)
        self.assertIn("codex_error", json.loads(self.run_it("json").stdout))

    def test_claude_logins_and_use(self):
        now = int(time.time())
        os.makedirs(os.path.join(self.home, ".claude"))
        with open(os.path.join(self.home, ".claude", "claude-accounts-usage.json"), "w") as f:
            json.dump({"main": {"observed_at": now, "dir": os.path.join(self.home, ".claude"), "buckets": {
                           "5h": {"used": 95, "resets_at": now + 4 * 3600}, "7d_all": [{"used": 10, "resets_at": now + 5 * DAY}, {"used": 30, "resets_at": now + 5 * DAY}]}},
                       "alt": {"observed_at": now, "dir": os.path.join(self.home, ".claude-side"), "buckets": {"5h": {"used": 0, "resets_at": None}}}}, f)
        out = self.run_it("line").stdout
        self.assertIn("claude 5h 95%/", out)
        self.assertIn("7d 30%/", out)
        self.assertIn("CLOSED | side 5h 0% H=3.00 OPEN", out)
        self.assertIn("use=side", out)
        flipped = self.run_it("line", CLAUDE_CONFIG_DIR=os.path.join(self.home, ".claude-side")).stdout
        self.assertTrue(flipped.startswith("QUOTA side "))
        self.assertNotIn("use=", flipped)

    def test_a_dead_lock_is_cleared(self):
        self.cli("agy", "#!/bin/sh\nexit 1\n")
        lock = os.path.join(self.home, "cache/cross-model-delegation/quota-agy.json.lock")
        os.makedirs(lock)
        self.run_it("refresh", "agy")
        self.assertTrue(os.path.isdir(lock))  # a young lock is somebody else's refresh
        os.utime(lock, (1, 1))
        self.run_it("refresh", "agy")
        self.assertFalse(os.path.isdir(lock))


if __name__ == "__main__":
    unittest.main()
