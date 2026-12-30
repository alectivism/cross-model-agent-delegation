# Model catalog

`catalog.json` is the one place this kit records model facts: slugs, list prices, release dates, independent benchmark scores with their cost per task, and which wrapper class uses which model. The README's price and benchmark tables are generated from it, without the models marked `retired`: that status means the kit no longer uses a model, not that its vendor withdrew it. The `first_seen` field dates the first record of the ID by this catalog or the model-watch job feeding it, distinct from the release date. It records; it doesn't route. The wrappers still pick models (the Codex tiers and Grok resolve to the newest release in their family on their own), and a model moves from `candidate` to `trial` or `adopted` only when someone edits the catalog after testing it.

| Command | What it does |
|---|---|
| `python3 models/catalog.py validate [--local PATH]` | Checks structure and required fields: unique slugs, known statuses, ISO dates, a source URL and date on every price and score, units on every score, kit roles on every adopted model |
| `python3 models/catalog.py render [--check] [--local PATH]` | Rewrites the README tables between the `catalog:` markers; `--check` exits 1 if they are out of date |
| `python3 models/catalog.py check-pins [--strict]` | Lists model slugs in the plugin folders that the catalog doesn't know or marks retired, and Codex agent files pinned below their tier's newest adopted model; `--strict` exits 1 on any finding |
| `python3 models/catalog.py add-candidate --id ID --provider P [--first-seen DATE]` | Adds a stub for a newly listed model, once; Antigravity's effort-suffixed IDs (`gemini-helium-low`) collapse to the base model |

Standard library only, Python 3.9 or newer. The `catalog` GitHub workflow runs `validate`, `render --check`, `check-pins` and the tests on every change to `models/` or the README.

**Private results stay private.** `--local PATH` merges an overlay file in the same format, for example your own eval results under an `evals` list per model, in memory only. It is never written into `catalog.json` or the README.

**Where the scores come from.** Terminal-Bench rows are read from the leaderboard on [vals.ai](https://www.vals.ai/benchmarks/terminal-bench-4-1), which runs each model at one setting and doesn't print the effort. Intelligence Index rows are read from each model's page on [artificialanalysis.ai](https://artificialanalysis.ai/models/claude-opus-5-6): the text gives the top effort level, and the chart data behind "Intelligence Index vs. Cost per Task" gives the others. Scores are rounded to whole points and costs to the cent, as the site shows them. A number that can't be found on a live page is removed.

**Units.** Each score carries its benchmark, version, score unit and cost unit. Cost per task is comparable only within one benchmark and version, because harnesses, task mixes and cost denominators differ, so the README gives each its own table.
