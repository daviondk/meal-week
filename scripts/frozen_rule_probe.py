"""Evaluate the unchanged homework rule on a separately prepared diagnostic set."""

import ast
import hashlib
import json
from pathlib import Path

from mealweek_eda import choose_variant

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "datasets/edits/frozen_rule_probe.json"
MANIFEST = ROOT / "datasets/edits/frozen_rule_manifest.json"


def rule_hash():
    source = (ROOT / "scripts/mealweek_eda.py").read_text(encoding="utf-8")
    function = next(
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == "choose_variant"
    )
    # Hash normalized source; AST serialization differs between Python versions.
    return hashlib.sha256(ast.get_source_segment(source, function).encode()).hexdigest()


def main():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if rule_hash() != manifest["rule_source_sha256"]:
        raise ValueError("The frozen rule changed; record a new experiment instead of overwriting")
    fixture = json.loads(INPUT.read_text(encoding="utf-8"))
    data = json.dumps(fixture, sort_keys=True, ensure_ascii=False).encode()
    if hashlib.sha256(data).hexdigest() != manifest["cases_sha256"]:
        raise ValueError("The prepared probe changed; do not overwrite the original measurement")
    outcomes = []
    for case in fixture["cases"]:
        values = {"id": case["id"], "family": case["family"], "gold": case["gold"]}
        for key, ranked in (("minimum_change", False), ("preferences_first", True)):
            answer = choose_variant(case["form"], fixture["recipes"], rank_preferences=ranked)
            values[key] = {"answer": answer, "passed": answer in case["gold"]}
        outcomes.append(values)
    output = {
        "measurement_date": "2026-12-06",
        "manifest": manifest,
        "cases": len(outcomes),
        "families": len({r["family"] for r in outcomes}),
        "input_type": "manually_structured_form_not_natural_language",
        "successes": {
            key: sum(r[key]["passed"] for r in outcomes)
            for key in ("minimum_change", "preferences_first")
        },
        "results": outcomes,
    }
    (ROOT / "reports/eda/frozen_rule_results.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in output.items() if k != "results"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
