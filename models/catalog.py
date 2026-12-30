"""Validate model facts, generate README tables, and report stale pins."""

import argparse
from collections import defaultdict
from datetime import date
from decimal import Decimal
import fcntl
import json
import math
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = ("anthropic", "openai", "google", "xai", "other")
STATUSES = ("candidate", "trial", "adopted", "retired")
ACCESS = ("api", "claude-subscription", "chatgpt-codex", "google-ai-agy", "supergrok")
SLUG = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
EFFORT = re.compile(r"-(?:minimal|low|medium|high|xhigh|max|ultra)$")
MODEL_TOKEN = re.compile(
    r"(?<![\w/])(?<!\w\.)(?:(?<!-)|(?<=:-))"
    r"(?:claude|gpt|gemini|grok)-[a-z0-9]+(?:[-.][a-z0-9]+)*"
)
NON_MODEL = re.compile(
    r"^(?:claude-(?:accounts|alt|code|guard|personal|run)|"
    r"gemini-(?:agy|models)|grok-(?:guard|models|run))(?:$|[-.])"
)
CODEX_VERSION = re.compile(r"^gpt-(\d+(?:\.\d+)*)-")
SECTIONS = {
    "catalog": ("<!-- catalog:start -->", "<!-- catalog:end -->"),
    "scores": ("<!-- catalog:scores:start -->", "<!-- catalog:scores:end -->"),
}


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def iso_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def source_url(value):
    if not nonempty(value) or any(char.isspace() for char in value):
        return False
    try:
        parsed = urlsplit(value)
        return parsed.scheme in ("http", "https") and bool(parsed.hostname)
    except ValueError:
        return False


def number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def nonnegative(value):
    return number(value) and value >= 0


def nullable(predicate):
    return lambda value: value is None or predicate(value)


def one_of(values):
    return lambda value: value in values


def string_list(value):
    return isinstance(value, list) and all(map(nonempty, value))


def model_id(value):
    return isinstance(value, str) and bool(SLUG.fullmatch(value))


BASE_FIELDS = {
    "id": model_id, "provider": one_of(PROVIDERS), "first_seen": nullable(iso_date),
    "status": one_of(STATUSES),
}
MODEL_FIELDS = {
    "name": nonempty, "family": nonempty, "tier": nonempty, "released": nullable(iso_date),
    "access": lambda value: isinstance(value, list) and all(item in ACCESS for item in value),
    "kit_roles": string_list, "price": nullable(lambda value: isinstance(value, dict)),
    "efforts": nullable(string_list),
    "context_tokens": nullable(lambda value: type(value) is int and value > 0),
    "scores": lambda value: isinstance(value, list), "notes": lambda value: isinstance(value, str),
}
PRICE_FIELDS = {
    "input": nonnegative, "output": nonnegative, "currency": one_of(("USD",)),
    "per": one_of(("1M tokens",)), "notes": lambda value: isinstance(value, str),
    "source_url": source_url, "checked": iso_date,
}
SCORE_FIELDS = {
    "benchmark": nonempty, "version": nonempty, "date": iso_date, "effort": nullable(nonempty),
    "score": nonnegative, "score_unit": nonempty, "cost_per_task": nullable(nonnegative),
    "cost_unit": nullable(nonempty), "harness": nullable(nonempty), "source_url": source_url,
}
FULL_MODEL_FIELDS = BASE_FIELDS | MODEL_FIELDS
REQUIRED_SCORE_FIELDS = SCORE_FIELDS.keys() - {"cost_unit"}
CATALOG_FIELDS = {
    "schema_version": lambda value: type(value) is int and value == 1,
    "updated": iso_date, "models": lambda value: isinstance(value, list),
}


def check_fields(value, fields, required, path, errors):
    if not isinstance(value, dict):
        errors.append(f"{path} must be an object")
        return False
    for key in sorted(value.keys() - fields.keys()):
        errors.append(f"{path}.{key} is unknown")
    for key, predicate in fields.items():
        if key not in value:
            if key in required:
                errors.append(f"{path}.{key} is required")
        elif not predicate(value[key]):
            errors.append(f"{path}.{key} is invalid")
    return True


def validate(data, *, local=False):
    errors = []
    if not check_fields(data, CATALOG_FIELDS, CATALOG_FIELDS, "catalog", errors):
        return errors
    fields = FULL_MODEL_FIELDS.copy()
    if local:
        fields["evals"] = lambda value: isinstance(value, list)
    seen = set()
    rows = data.get("models")
    for index, row in enumerate(rows if isinstance(rows, list) else []):
        path = f"models[{index}]"
        is_candidate = isinstance(row, dict) and row.get("status") == "candidate"
        required = BASE_FIELDS if is_candidate else FULL_MODEL_FIELDS
        if not check_fields(row, fields, required, path, errors):
            continue
        slug = row.get("id")
        if model_id(slug):
            if slug in seen:
                errors.append(f"{path}.id duplicates {slug}")
            seen.add(slug)
        if row.get("status") == "adopted" and not row.get("kit_roles"):
            errors.append(f"{path}.kit_roles must be non-empty for adopted models")
        price = row.get("price")
        if isinstance(price, dict):
            check_fields(price, PRICE_FIELDS, PRICE_FIELDS, f"{path}.price", errors)
        scores = row.get("scores")
        for score_index, entry in enumerate(scores if isinstance(scores, list) else []):
            score_path = f"{path}.scores[{score_index}]"
            if check_fields(entry, SCORE_FIELDS, REQUIRED_SCORE_FIELDS, score_path, errors):
                if entry.get("cost_per_task") is not None and not nonempty(entry.get("cost_unit")):
                    errors.append(f"{score_path}.cost_unit is required when cost_per_task is set")
    return errors


def merge_local(public, overlay):
    """Apply per-ID field overrides in memory, allowing partial rows for existing IDs."""
    errors = []
    check_fields(overlay, CATALOG_FIELDS, CATALOG_FIELDS, "overlay", errors)
    if errors:
        raise ValueError("\n".join(errors))
    rows = {row["id"]: row for row in public["models"]}
    seen = set()
    for row in overlay["models"]:
        if not isinstance(row, dict) or not model_id(row.get("id")):
            raise ValueError("each overlay model must have a valid id")
        slug = row["id"]
        if slug in seen:
            raise ValueError(f"overlay id duplicates {slug}")
        seen.add(slug)
        rows[slug] = rows.get(slug, {}) | row
    merged = overlay | {"models": list(rows.values())}
    errors = validate(merged, local=True)
    if errors:
        raise ValueError("\n".join(errors))
    return merged


def cell(value):
    return str(value).replace("|", r"\|").replace("\n", " ").replace("\r", "")


def table(labels, rows):
    lines = [labels, ["---"] * len(labels), *rows]
    return "\n".join("| " + " | ".join(map(cell, line)) + " |" for line in lines)


def money(value):
    """Format dollars without rounding away fractional cents."""
    dollars, _, fraction = format(Decimal(str(value)), "f").partition(".")
    fraction = fraction.rstrip("0")
    if not fraction:
        return f"${dollars}"
    return f"${dollars}.{fraction.ljust(2, '0')}"


def render_catalog(data):
    """Tables for the README. Retired models stay in the catalog and out of the tables."""
    rows = []
    groups = defaultdict(list)
    for model in data["models"]:
        if model["status"] == "retired":
            continue
        slug = model["id"]
        name = model.get("name", slug)
        label = f"{name} (`{slug}`)" if name != slug else f"`{slug}`"
        price = model.get("price")
        rate = (f"[{money(price['input'])} / {money(price['output'])}]({price['source_url']}) "
                f"({price['checked']})" if price else "n/a")
        if price and price["notes"]:
            rate += f" · {price['notes']}"
        rows.append([model["provider"], label, model["status"], ", ".join(model.get("kit_roles", [])) or "n/a",
                     rate, model.get("released") or "n/a"])
        for score in model.get("scores", []):
            groups[score["benchmark"], score["version"]].append((label, score))

    generated = f"Generated from models/catalog.json on {data['updated']}."
    rates = table(["Provider", "Model", "Status", "Role in this kit", "API USD/1M tokens in / out", "Released"], rows)
    benchmarks = [generated]
    for (benchmark, version), entries in sorted(groups.items()):
        results = []
        for label, entry in entries:
            space = "" if entry["score_unit"] == "%" else " "
            score = f"{entry['score']:g}{space}{entry['score_unit']}"
            cost = "n/a"
            if entry["cost_per_task"] is not None:
                currency, _, basis = entry["cost_unit"].partition(" ")
                cost = (f"{money(entry['cost_per_task'])} {basis}" if currency == "USD"
                        else f"{entry['cost_per_task']:g} {entry['cost_unit']}")
            results.append([label, entry["effort"] or "n/a", score, cost, entry["harness"] or "n/a",
                            f"[{entry['date']}]({entry['source_url']})"])
        benchmarks.extend([f"### {benchmark} {version}",
                           table(["Model", "Effort", "Score", "Cost", "Harness", "Source date"], results)])
    return {"catalog": f"{generated}\n\n{rates}", "scores": "\n\n".join(benchmarks)}


def render_readme(original, data):
    for section, body in render_catalog(data).items():
        start, end = SECTIONS[section]
        if original.count(start) != 1 or original.count(end) != 1:
            raise ValueError(f"README must contain one pair of {section} markers")
        before, _, rest = original.partition(start)
        _, separator, after = rest.partition(end)
        if not separator or any(marker in rest.split(end, 1)[0] for pair in SECTIONS.values() for marker in pair):
            raise ValueError(f"README {section} markers are reversed or overlap")
        newline = "\r\n" if rest.startswith("\r\n") else "\n"
        original = before + start + newline + newline + body.replace("\n", newline) + newline + newline + end + after
    return original


def normalize_agy(slug):
    return EFFORT.sub("", slug) if slug.startswith("gemini-") else slug


def codex_rank(row):
    match = CODEX_VERSION.match(row["id"])
    version = tuple(map(int, match[1].split("."))) if match else ()
    version += (0,) * max(0, 4 - len(version))
    return version, row["released"] or "", row["first_seen"] or "", row["id"]


def check_pins(root, data):
    rows = {row["id"]: row for row in data["models"]}
    tiers = {}
    for row in data["models"]:
        if row["provider"] == "openai" and row["status"] == "adopted":
            tier = row["tier"]
            if tier not in tiers or codex_rank(row) > codex_rank(tiers[tier]):
                tiers[tier] = row

    for directory in ("for-claude-code", "for-codex"):
        for path in sorted((root / directory).rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            if path.suffix not in (".sh", ".py", ".md", ".toml") and not path.stat().st_mode & 0o111:
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            relative = path.relative_to(root)
            reported = set()
            for line_number, line in enumerate(content.splitlines(), 1):
                for match in MODEL_TOKEN.finditer(line):
                    literal = match[0]
                    slug = normalize_agy(literal)
                    if slug not in rows and slug.startswith("claude-"):
                        slug = EFFORT.sub("", slug)
                    if literal in reported or (slug not in rows and NON_MODEL.match(literal)):
                        continue
                    if slug not in rows:
                        yield f"{relative}:{line_number}: {literal} is missing from the catalog"
                    elif rows[slug]["status"] == "retired":
                        yield f"{relative}:{line_number}: {literal} is retired"
                    reported.add(literal)

            if relative.parts[:2] == ("for-codex", "agents") and path.suffix == ".toml":
                tag = re.search(r"^# codex-tier:\s*([\w-]+)", content, re.MULTILINE)
                if tag:
                    pin = re.search(r"""^model[ \t]*=[ \t]*["']([^"']+)["']""", content, re.MULTILINE)
                    actual = pin[1] if pin else "(missing)"
                    expected = tiers.get(tag[1], {}).get("id")
                    if expected and actual != expected:
                        yield f"{relative}: {tag[1]} tier pins {actual}; expected {expected}"
                    elif not expected:
                        yield f"{relative}: {tag[1]} tier has no adopted OpenAI model"


def atomic_write(path, content):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
        temporary = Path(temp.name)
        try:
            temp.write(content)
            temp.close()
            temporary.chmod(path.stat().st_mode & 0o777)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path.name}: {error}") from error


def load_catalog(path):
    data = load_json(path)
    errors = validate(data)
    if errors:
        raise ValueError("\n".join(errors))
    return data


def add_candidate(path, slug, provider, first_seen):
    # The directory survives atomic replacement of the catalog file.
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        data = load_catalog(path)
        existing = next((row for row in data["models"] if row["id"] == slug), None)
        if existing:
            if existing["provider"] != provider:
                raise ValueError(f"{slug} already exists with provider {existing['provider']}")
            print(f"{slug} already in catalog.")
            return
        data["models"].append({"id": slug, "provider": provider,
                               "first_seen": first_seen, "status": "candidate"})
        data["updated"] = max(data["updated"], date.today().isoformat())
        atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        print(f"Added candidate {slug}.")
    finally:
        os.close(directory)


def main(argv=None, *, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate").add_argument("--local", type=Path)
    render = commands.add_parser("render")
    render.add_argument("--local", type=Path)
    render.add_argument("--check", action="store_true")
    commands.add_parser("check-pins").add_argument("--strict", action="store_true")
    add = commands.add_parser("add-candidate")
    add.add_argument("--id", required=True)
    add.add_argument("--provider", required=True, choices=PROVIDERS)
    add.add_argument("--first-seen", default=date.today().isoformat())
    args = parser.parse_args(argv)

    if args.command == "add-candidate":
        if not model_id(args.id):
            parser.error("--id must be a model slug")
        if not iso_date(args.first_seen):
            parser.error("--first-seen must be an ISO date (YYYY-MM-DD)")

    path = root / "models" / "catalog.json"
    try:
        if args.command == "add-candidate":
            add_candidate(path, normalize_agy(args.id), args.provider, args.first_seen)
            return 0
        data = load_catalog(path)
        if getattr(args, "local", None):
            merge_local(data, load_json(args.local))
        if args.command == "validate":
            print(f"Catalog valid ({len(data['models'])} public models).")
        elif args.command == "render":
            readme = root / "README.md"
            original = readme.read_bytes().decode("utf-8")
            rendered = render_readme(original, data)
            if rendered != original:
                if args.check:
                    raise ValueError("README catalog is out of date. Run python3 models/catalog.py render.")
                atomic_write(readme, rendered)
                print("Updated README catalog sections.")
            else:
                print("README catalog sections are up to date.")
        elif args.command == "check-pins":
            problems = list(check_pins(root, data))
            for problem in problems:
                print(problem)
            print(f"Pin check: {len(problems)} finding(s).")
            return int(args.strict and bool(problems))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
