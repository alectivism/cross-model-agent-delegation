from concurrent.futures import ThreadPoolExecutor
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest

from models import catalog


DATE = "2026-12-20"
URL = "https://example.com/source"
STUB = {"id": "gemini-test", "provider": "google", "first_seen": DATE, "status": "candidate"}
SCORE = {
    "benchmark": "Test benchmark", "version": "1", "date": DATE, "effort": None,
    "score": 75, "score_unit": "%", "cost_per_task": 1.25, "cost_unit": "USD per test",
    "harness": "Test harness", "source_url": URL,
}
MODEL = {
    "id": "gpt-6.2-sol", "provider": "openai", "name": "GPT-6.2 Sol", "family": "sol",
    "tier": "standard", "released": "2026-11-17", "first_seen": None, "status": "adopted",
    "access": ["api", "chatgpt-codex"], "kit_roles": ["codex-run.sh implement"],
    "price": {"input": 2, "output": 10, "currency": "USD", "per": "1M tokens",
              "notes": "", "source_url": URL, "checked": DATE},
    "efforts": ["low"], "context_tokens": 500000, "scores": [SCORE], "notes": "",
}
DATA = {"schema_version": 1, "updated": DATE, "models": [MODEL, STUB]}
README = """# Title

<!-- catalog:start -->
old prices
<!-- catalog:end -->

Hand-written paragraph.

<!-- catalog:scores:start -->
old scores
<!-- catalog:scores:end -->

Closing paragraph.
"""


class FormattingTests(unittest.TestCase):
    def test_money_preserves_precision(self):
        cases = [(0, "$0"), (4.0, "$4"), (1234567, "$1234567"), (0.01, "$0.01"),
                 (1.5, "$1.50"), (0.075, "$0.075"), (0.002, "$0.002"),
                 (2e-7, "$0.0000002")]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(catalog.money(value), expected)

    def test_model_token_matches_shell_default(self):
        self.assertEqual(catalog.MODEL_TOKEN.findall('MODEL="${MODEL:-grok-4.7}"'), ["grok-4.7"])

    def test_model_token_does_not_match_inside_longer_slugs(self):
        for slug in ("xgrok-4.7", "foo-grok-4.7", "foo.grok-4.7", "foo/grok-4.7"):
            with self.subTest(slug=slug):
                self.assertEqual(catalog.MODEL_TOKEN.findall(slug), [])


class ValidationTests(unittest.TestCase):
    def test_full_model_and_candidate_stub_are_valid(self):
        self.assertEqual(catalog.validate(DATA), [])

    def test_rejects_each_invalid_field(self):
        cases = [
            (("schema_version",), 2), (("updated",), "20261220"),
            (("models", 0, "id"), "invalid slug"), (("models", 0, "provider"), "unknown"),
            (("models", 0, "status"), "unknown"), (("models", 0, "released"), "2026-02-30"),
            (("models", 1, "first_seen"), "2026-1-2"), (("models", 0, "access"), ["unknown"]),
            (("models", 0, "kit_roles"), []), (("models", 0, "context_tokens"), True),
            (("models", 0, "price", "input"), float("nan")), (("models", 0, "price", "output"), -1),
            (("models", 0, "price", "currency"), "EUR"), (("models", 0, "price", "per"), "token"),
            (("models", 0, "price", "checked"), None), (("models", 0, "price", "source_url"), "file:///example"),
            (("models", 0, "scores", 0, "source_url"), ""), (("models", 0, "scores", 0, "date"), None),
            (("models", 0, "scores", 0, "score_unit"), ""), (("models", 0, "scores", 0, "cost_unit"), None),
        ]
        for path, value in cases:
            with self.subTest(path=path):
                invalid = copy.deepcopy(DATA)
                container = invalid
                for component in path[:-1]:
                    container = container[component]
                container[path[-1]] = value
                self.assertTrue(any(str(path[-1]) in error for error in catalog.validate(invalid)))

    def test_rejects_duplicate_ids_and_incomplete_non_candidates(self):
        duplicated = DATA | {"models": [MODEL, MODEL]}
        self.assertIn("duplicates", catalog.validate(duplicated)[0])
        incomplete = DATA | {"models": [STUB | {"status": "trial"}]}
        self.assertIn("name is required", catalog.validate(incomplete)[0])

    def test_price_and_score_sources_and_dates_are_required(self):
        for field, parent in (("source_url", "price"), ("checked", "price"),
                              ("source_url", "scores"), ("date", "scores"), ("score_unit", "scores")):
            with self.subTest(field=field, parent=parent):
                invalid = copy.deepcopy(DATA)
                target = invalid["models"][0][parent]
                if parent == "scores":
                    target = target[0]
                del target[field]
                self.assertTrue(any(f"{field} is required" in error for error in catalog.validate(invalid)))

    def test_score_without_cost_can_omit_cost_unit(self):
        data = copy.deepcopy(DATA)
        result = data["models"][0]["scores"][0]
        result["cost_per_task"] = None
        del result["cost_unit"]
        self.assertEqual(catalog.validate(data), [])


class CommandTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.catalog_path = self.root / "models" / "catalog.json"
        self.catalog_path.parent.mkdir()
        self.catalog_path.write_text(json.dumps(DATA), encoding="utf-8")
        self.readme = self.root / "README.md"
        self.readme.write_text(README, encoding="utf-8")

    def call(self, *args, expected=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            status = catalog.main(args, root=self.root)
        self.assertEqual(status, expected, output.getvalue())
        return output.getvalue()

    def test_validate_and_argparse_exit_codes(self):
        self.assertIn("2 public models", self.call("validate"))
        self.catalog_path.write_text("{}", encoding="utf-8")
        self.call("validate", expected=1)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            catalog.main(["add-candidate", "--id", "gemini-test"], root=self.root)
        self.assertEqual(raised.exception.code, 2)

    def test_render_check_and_idempotence(self):
        self.call("render", "--check", expected=1)
        self.assertEqual(self.readme.read_text(encoding="utf-8"), README)
        self.call("render")
        rendered = self.readme.read_bytes()
        self.assertIn(b"Hand-written paragraph.", rendered)
        self.assertIn(b"Generated from models/catalog.json on 2026-12-20.", rendered)
        self.call("render")
        self.call("render", "--check")
        self.assertEqual(self.readme.read_bytes(), rendered)

    def test_render_groups_scores_by_benchmark_and_version(self):
        model = MODEL | {"scores": [SCORE, SCORE | {"version": "2", "cost_unit": "USD per solved task"},
                                   SCORE | {"benchmark": "Other benchmark", "cost_unit": "USD per query"}]}
        groups = catalog.render_catalog(DATA | {"models": [model]})["scores"].split("\n### ")
        self.assertEqual(len(groups), 4)
        for group, heading, unit in zip(groups[1:], ["Other benchmark 1", "Test benchmark 1", "Test benchmark 2"],
                                        ["$1.25 per query", "$1.25 per test", "$1.25 per solved task"]):
            self.assertTrue(group.startswith(heading))
            self.assertIn(unit, group)
            self.assertEqual(group.count("GPT-6.2 Sol"), 1)

    def test_render_leaves_retired_models_out_of_both_tables(self):
        retired = MODEL | {"id": "gpt-6.1-sol", "name": "GPT-6.1 Sol", "status": "retired", "kit_roles": []}
        tables = catalog.render_catalog(DATA | {"models": [MODEL, retired]})
        for name, body in tables.items():
            with self.subTest(table=name):
                self.assertIn("gpt-6.2-sol", body)
                self.assertNotIn("gpt-6.1-sol", body)

    def test_render_rejects_missing_duplicate_and_overlapping_markers(self):
        for original in (README.replace("<!-- catalog:end -->", ""),
                         README + "<!-- catalog:scores:end -->",
                         README.replace("<!-- catalog:end -->", "").replace("old scores", "<!-- catalog:end -->")):
            with self.subTest(original=original), self.assertRaises(ValueError):
                catalog.render_readme(original, DATA)

    def test_add_candidate_normalizes_agy_and_is_idempotent(self):
        args = ("add-candidate", "--provider", "google", "--first-seen", DATE)
        for variant, normalized in [("gemini-helium-low", "gemini-helium"),
                                    ("gemini-4-neon-medium", "gemini-4-neon")]:
            with self.subTest(variant=variant):
                self.assertIn(f"Added candidate {normalized}", self.call(*args, "--id", variant))
                after = self.catalog_path.read_bytes()
                self.assertEqual(json.loads(after)["models"][-1],
                                 STUB | {"id": normalized})
                self.assertIn("already in catalog", self.call(*args, "--id", normalized))
                self.assertEqual(self.catalog_path.read_bytes(), after)

    def test_concurrent_candidate_additions_preserve_both_rows(self):
        with contextlib.redirect_stdout(io.StringIO()), ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(catalog.add_candidate, self.catalog_path, slug, "google", DATE)
                     for slug in ("gemini-candidate-a", "gemini-candidate-b")]
            for call in calls:
                call.result()
        rows = catalog.load_catalog(self.catalog_path)["models"]
        self.assertEqual({row["id"] for row in rows[-2:]},
                         {"gemini-candidate-a", "gemini-candidate-b"})

    def test_overlay_merges_without_leaking_into_any_output(self):
        overlay = self.root / "local.json"
        local = DATA | {"updated": "2026-12-21", "models": [
            {"id": MODEL["id"], "name": "PRIVATE-NAME", "evals": [{"result": "PRIVATE-EVAL"}]},
            STUB | {"id": "gemini-private-candidate"},
        ]}
        overlay.write_text(json.dumps(local), encoding="utf-8")
        merged = catalog.merge_local(DATA, local)
        self.assertEqual(merged["models"][0]["name"], "PRIVATE-NAME")
        self.assertEqual(len(merged["models"]), 3)
        self.assertEqual(MODEL["name"], "GPT-6.2 Sol")
        public = self.catalog_path.read_bytes()
        original_overlay = overlay.read_bytes()
        output = self.call("validate", "--local", str(overlay))
        output += self.call("render", "--local", str(overlay))
        output += self.call("render", "--check", "--local", str(overlay))
        self.assertEqual(self.catalog_path.read_bytes(), public)
        self.assertEqual(overlay.read_bytes(), original_overlay)
        self.assertEqual(self.readme.read_text(encoding="utf-8"), catalog.render_readme(README, DATA))
        self.assertNotIn("PRIVATE", output)
        self.assertNotIn("gemini-private-candidate", output)

    def test_overlay_rejects_duplicate_ids_and_public_evals(self):
        overlay = DATA | {"models": [STUB, STUB]}
        with self.assertRaisesRegex(ValueError, "duplicates"):
            catalog.merge_local(DATA, overlay)
        self.assertIn("evals is unknown", catalog.validate(DATA | {"models": [STUB | {"evals": []}]})[0])

    def test_pin_reports_missing_retired_and_outdated_agent_models(self):
        old_id = "gpt-6.1-sol"
        older = MODEL | {"id": old_id, "status": "retired", "kit_roles": []}
        adopted = MODEL | {"id": "gpt-6.10-sol"}
        data = DATA | {"models": [MODEL, adopted, older, STUB]}
        self.catalog_path.write_text(json.dumps(data), encoding="utf-8")
        agents = self.root / "for-codex" / "agents"
        agents.mkdir(parents=True)
        (agents / "standard.toml").write_text('# codex-tier: standard\nmodel = "gpt-6.2-sol"\n', encoding="utf-8")
        scripts = self.root / "for-claude-code"
        scripts.mkdir()
        (scripts / "test.sh").write_text(f"{old_id}\ngpt-99.1-sol.\ngemini-test-high\nclaude-run.sh\n",
                                         encoding="utf-8")
        report = self.call("check-pins")
        self.assertIn("gpt-99.1-sol is missing", report)
        self.assertIn(f"{old_id} is retired", report)
        self.assertIn("expected gpt-6.10-sol", report)
        self.assertNotIn("gemini-test", report)
        self.assertNotIn("claude-run", report)
        self.assertIn("3 finding(s)", report)
        self.assertEqual(report, self.call("check-pins", "--strict", expected=1))


if __name__ == "__main__":
    unittest.main()
