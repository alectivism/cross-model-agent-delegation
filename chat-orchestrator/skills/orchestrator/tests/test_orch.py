"""python3 -m unittest discover -s chat-orchestrator/skills/orchestrator/tests   (a store in a temp folder, invented projects)"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "orch.py"
spec = importlib.util.spec_from_file_location("orch", SCRIPT)
ORCH = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ORCH)


class Store(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"ORCH_DIR": str(self.tmp / "store"), "ORCH_NOW": "2026-06-13T22:00:00+00:00", "ORCH_CHATS": str(self.tmp / "none.py")})
        env.start()
        self.addCleanup(env.stop)

    def orch(self, *args, code=0):
        out, err, got = io.StringIO(), io.StringIO(), 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                ORCH.main([str(a) for a in args])
            except SystemExit as e:
                got = e.code or 0
        self.assertEqual(got, code, err.getvalue())
        return out.getvalue() if not code else err.getvalue()

    def at(self, when):
        os.environ["ORCH_NOW"] = when

    def state(self):
        return json.loads((self.tmp / "store/state.json").read_text())

    def test_numbers_never_change_and_are_never_used_twice(self):
        self.assertEqual(self.orch("ask", "add", "--text", "Merge the header fix?", "--reply", "merge it").strip(), "1")
        self.assertEqual(self.orch("ask", "add", "Drop the old logo?").strip(), "2")
        self.orch("ask", "done", "1", "merged")
        self.at("2026-06-20T00:00:00+00:00")
        self.orch("prune")
        self.assertEqual(self.orch("ask", "add", "--text", "Third").strip(), "3")
        self.assertEqual([a["id"] for a in self.state()["asks"]], ["2", "3"])

    def test_brief_sections_and_partial_answers(self):
        self.orch("hold", "add", "Never publish without a yes")
        self.orch("ask", "add", "--text", "Which date for the launch, May 4 or May 11?", "--short", "Launch date", "--reply", "May 11", "--rec", "the later one")
        self.orch("ask", "add", "--text", "Merge the header fix", "--area", "acme-site")
        self.orch("ask", "add", "--text", "I'll archive the old drafts", "--area", "fyi")
        self.orch("ask", "answer", "2", "yes", "merge")
        self.orch("ask", "answer", "2", "and tag it")
        self.orch("worker", "add", "w1", "Update the docs", "--out", self.tmp / "r.md", "--ask", "1", "--next", "tell the user")
        self.orch("peer", "set", "surface:17", "--name", "Newsletter", "--owns", "the May issue")
        brief = self.orch("brief")
        self.assertIn("HOLDS:\n  h1 Never publish", brief)
        self.assertIn('  #1 Launch date | reply "May 11" | rec: the later one', brief)
        self.assertIn("FYI, the default applies unless the user objects: #3", brief)
        self.assertIn("ANSWERED, ACTION OWED (1):\n  #2 Merge the header fix -> yes merge | and tag it", brief)
        self.assertNotIn("#2", brief.split("ANSWERED")[0])
        self.assertIn("w1: Update the docs (#1)", brief)
        self.assertIn("surface:17 Newsletter: the May issue | never reported", brief)
        self.orch("worker", "done", "w1", "done")
        self.orch("hold", "drop", "h1")
        self.orch("peer", "set", "surface:17", "--reported", "2026-06-13T20:15:30+00:00")
        brief = self.orch("brief").split("RECENT")[0]
        self.assertNotIn("w1", brief)
        self.assertNotIn("HOLDS", brief)
        self.assertIn("reported to 2026-06-13T20:15", brief)
        self.orch("peer", "set", "surface:17", "--reported", "yesterday", code=2)

    def test_areas_are_free_text_in_the_order_first_used(self):
        for area in ("fyi", "newsletter", "acme-site", "newsletter", "top"):
            self.orch("ask", "add", "--text", f"about {area}", "--area", area)
        text = self.orch("render")
        self.assertEqual([x for x in text.splitlines() if x.startswith("## ")], ["## Top", "## Newsletter", "## Acme-site", "## FYI (the default applies unless you object)"])

    def test_render_holds_the_whole_ask(self):
        self.assertEqual(self.orch("render"), "Nothing is waiting on you.\n")
        self.orch("ask", "add", "--text", "Merge the header fix on acme-site.", "--reply", "merge it", "--rec", "merge", "--options", "merge|wait")
        self.orch("ask", "add", "--text", "Closed thing")
        self.orch("ask", "drop", "2", "moot")
        text = self.orch("render")
        self.assertIn('1. Merge the header fix on acme-site. Options: merge; wait. Recommended: merge. Reply "merge it".', text)
        self.assertNotIn("Closed thing", text)
        self.orch("render", "--out", self.tmp / "asks.md")
        self.assertEqual((self.tmp / "asks.md").read_text(), text)

    def test_worker_add_updates_a_known_id(self):
        self.orch("worker", "add", "w1", "Task one")
        self.orch("worker", "add", "w1", "--next", "push the branch", "--pr", "maya/acme-site#1")
        (w,) = self.state()["workers"]
        self.assertEqual((w["task"], w["next"], w["pr"]), ("Task one", "push the branch", "maya/acme-site#1"))
        self.orch("worker", "add", "w2", code=2)
        self.assertEqual(len(self.state()["workers"]), 1)

    def test_focus_stays_short_and_names_the_script(self):
        for i in range(60):
            self.orch("ask", "add", "--text", f"A long ask {i} " + "x" * 120)
        text = self.orch("focus").strip()
        self.assertLessEqual(len(text), ORCH.FOCUS_MAX)
        self.assertIn(f"python3 {SCRIPT} brief", text)

    def test_reconcile_flags_and_deletes_nothing(self):
        out = self.tmp / "report.md"
        self.at("2026-06-08T10:00:00+00:00")
        self.orch("ask", "add", "--text", "old ask")
        self.at("2026-06-13T08:00:00+00:00")
        self.orch("worker", "add", "silent", "says nothing")
        self.at("2026-06-13T21:30:00+00:00")
        self.orch("worker", "add", "fresh", "just started")
        self.orch("worker", "add", "wrote", "has output", "--out", out)
        self.orch("ask", "add", "--text", "answered ask")
        self.orch("ask", "answer", "2", "go")
        self.orch("worker", "add", "on-it", "do ask 2", "--ask", "2")
        self.orch("worker", "done", "on-it")
        out.write_text("report")
        os.utime(out, (1_900_000_000, 1_900_000_000))
        self.at("2026-06-13T22:00:00+00:00")
        text = self.orch("reconcile")
        self.assertEqual(text.splitlines(), ["worker silent: no output after 14h", "worker wrote: output written; read it, then worker done", "ask #1: open 6d; still true?",
                                             "ask #2: its workers finished; mark it done or follow up"])
        self.assertEqual((len(self.state()["workers"]), len(self.state()["asks"])), (4, 2))
        self.assertIn("[!output written", self.orch("brief"))
        self.orch("worker", "done", "wrote")
        self.assertNotIn("wrote", self.orch("reconcile"))

    def test_reconcile_asks_agent_chats_about_peers(self):
        fake = self.tmp / "chats.py"
        fake.write_text("import json; print(json.dumps([{'ref': 'surface:17', 'name': 'Newsletter', 'state': 'running'}, {'ref': 'surface:22', 'name': 'Photos', 'state': 'needsInput'}]))")
        os.environ["ORCH_CHATS"] = str(fake)
        for key, name in (("surface:17", "Newsletter"), ("Photos", ""), ("surface:99", "Gone")):
            self.orch("peer", "set", key, "--name", name)
        self.assertEqual(self.orch("reconcile").splitlines(), ["peer Photos: needs input", "peer surface:99 Gone: not among the open chats (closed?)"])
        self.assertEqual({p["status"] for p in self.state()["peers"]}, {"live"})

    def test_reconcile_says_what_it_skipped(self):
        self.orch("peer", "set", "surface:5", "--name", "Newsletter")
        self.orch("worker", "add", "w", "t", "--pr", "maya/acme-site#1")
        with mock.patch.object(ORCH.shutil, "which", return_value=None):
            text = self.orch("reconcile")
        self.assertIn("reconcile: nothing stale", text)
        self.assertIn("skipped 1 pull request(s): install gh", text)
        self.assertIn("skipped the peer chats: the agent-chats skill is not installed beside this one", text)
        self.assertNotIn("closed?", text)

    def test_reconcile_reads_pull_requests_through_gh(self):
        gh = self.tmp / "bin/gh"
        gh.parent.mkdir()
        gh.write_text('#!/bin/sh\n[ "$3" = 1 ] && [ "$5" = maya/acme-site ] && echo \'{"state": "MERGED"}\' && exit 0\nexit 1\n')
        gh.chmod(0o755)
        self.orch("worker", "add", "a", "t", "--pr", "maya/acme-site#1")
        self.orch("worker", "add", "b", "t", "--pr", "maya/acme-site#2")
        with mock.patch.dict(os.environ, {"PATH": f"{gh.parent}:/usr/bin:/bin"}):
            text = self.orch("reconcile")
        self.assertIn("worker a: pull request merged", text)
        self.assertIn("skipped maya/acme-site#2: gh could not read it", text)

    def test_prune_moves_only_old_closed_records(self):
        self.at("2026-06-01T10:00:00+00:00")
        self.orch("ask", "add", "--text", "old done")
        self.orch("ask", "done", "1")
        self.orch("worker", "add", "w", "t")
        self.orch("worker", "done", "w")
        self.at("2026-06-13T21:00:00+00:00")
        self.orch("ask", "add", "--text", "recent done")
        self.orch("ask", "done", "2")
        self.orch("ask", "add", "--text", "still open")
        self.at("2026-06-13T22:00:00+00:00")
        self.assertIn("archived 2", self.orch("prune"))
        self.assertEqual(([a["id"] for a in self.state()["asks"]], self.state()["workers"]), (["2", "3"], []))
        rows = [json.loads(x) for x in (self.tmp / "store/archive-2026-06.jsonl").read_text().splitlines()]
        self.assertEqual({r["kind"] for r in rows}, {"ask", "worker"})

    def test_log_starts_a_new_file_each_month(self):
        self.orch("log", "first")
        self.at("2026-07-02T09:00:00+00:00")
        self.orch("log", "second")
        self.assertEqual(sorted(p.name for p in (self.tmp / "store").glob("log-*")), ["log-2026-06.jsonl", "log-2026-07.jsonl"])
        self.assertIn("first", self.orch("log"))

    def test_home_is_recorded(self):
        self.assertIn("No folder recorded", self.orch("home"))
        self.orch("home", self.tmp)
        self.assertEqual(self.state()["home"], os.path.realpath(self.tmp))
        self.orch("home", self.tmp / "missing", code=2)

    def test_writes_at_the_same_time_lose_nothing(self):
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "ask", "add", "--text", f"ask {i}"], stdout=subprocess.PIPE, text=True) for i in range(12)]
        numbers = [p.communicate()[0].strip() for p in procs]
        self.assertEqual(sorted(map(int, numbers)), list(range(1, 13)))
        self.assertEqual(len(self.state()["asks"]), 12)

    def test_errors_change_nothing(self):
        self.orch("ask", "answer", "99", "x", code=2)
        self.orch("ask", "answer", code=2)
        self.orch("worker", "done", "nope", code=2)
        (self.tmp / "store/state.json").write_text("{broken")
        self.assertIn("not valid JSON", self.orch("ask", "add", "--text", "x", code=2))
        self.assertEqual((self.tmp / "store/state.json").read_text(), "{broken")

    def test_help_needs_no_home(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--help"], env={"HOME": "/no-such-home", "PATH": "/usr/bin:/bin"}, cwd="/", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""))


if __name__ == "__main__":
    unittest.main()
