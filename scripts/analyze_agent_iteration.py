"""Replay and report the second experiment without overwriting the first report."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.engine import Session, digest  # noqa: E402
from mealweek.iteration2_data import build_cases  # noqa: E402
from mealweek.scoring import evaluate, mcnemar  # noqa: E402
from scripts.analyze_hw3 import describe, read_run  # noqa: E402
from scripts.run_hw3 import load_inputs  # noqa: E402


def analyze(name, report=False):
    config, rows = read_run(name)
    catalog, original, manifest = load_inputs()
    cases = build_cases(catalog) if config.get("dataset") == "iteration2" else original
    if config["manifest"]["catalog_sha256"] != manifest["catalog_sha256"]:
        raise ValueError("Catalog changed")
    if digest(cases) != config["manifest"]["cases_sha256"]:
        raise ValueError("Evaluation cases changed")
    by_id = {c["id"]: c for c in cases}
    for row in rows:
        if evaluate(by_id[row["id"]], row["prediction"], catalog) != row["score"]:
            raise ValueError(f"Score changed: {name} {row['id']} {row['method']}")
    methods = sorted({r["method"] for r in rows})
    result = {
        "run": name,
        "dataset": config.get("dataset", "original"),
        "purpose": config.get("purpose"),
        "replayed": len(rows),
        "methods": {m: describe([r for r in rows if r["method"] == m]) for m in methods},
        "source_predictions_sha256": digest(rows),
    }
    new_rows = [r for r in rows if r["method"] == "agent_v2"]
    if new_rows:
        first_passed, repaired, harmed = 0, [], []
        for row in new_rows:
            stage = row["prediction"]["interpretations"][0]
            command = stage["command"]
            outcome = (
                Session(by_id[row["id"]]["public"]["state"], catalog).prepare(command)
                if command
                else None
            )
            finished = not stage["error"] and outcome is not None and outcome["status"] != "invalid"
            first = {
                "command": command,
                "outcome": outcome,
                "finished": finished,
                "error": stage["error"],
                "state_unchanged": True,
            }
            passed = evaluate(by_id[row["id"]], first, catalog)["passed"]
            first_passed += passed
            if not passed and row["score"]["passed"]:
                repaired.append(row["id"])
            if passed and not row["score"]["passed"]:
                harmed.append(row["id"])
        result["review_ablation"] = {
            "n": len(new_rows),
            "first_stage_strict_passed": first_passed,
            "final_strict_passed": sum(r["score"]["passed"] for r in new_rows),
            "repaired": repaired,
            "harmed": harmed,
            "method": (
                "Replay actual first-stage commands through unchanged executor; no extra LLM calls"
            ),
        }
    if not report:
        return result
    if config.get("dataset") != "iteration2" or set(methods) != {"baseline", "agent", "agent_v2"}:
        raise ValueError("Final comparison requires all three methods on iteration2")
    frozen = json.loads(
        (ROOT / "reports/hw3/iteration2/frozen_config.json").read_text(encoding="utf-8")
    )
    for field in ("model", "sources", "prompts"):
        if config[field] != frozen[field]:
            raise ValueError("Run differs from frozen " + field)
    if config["manifest"]["cases_sha256"] != frozen["new_cases_sha256"]:
        raise ValueError("Run differs from frozen cases")
    if {(r["id"], r["method"]) for r in rows} != {
        (c["id"], method) for c in cases for method in methods
    }:
        raise ValueError("Final comparison is missing cases")
    pairs = {}
    for row in rows:
        pairs.setdefault(row["id"], {})[row["method"]] = row["score"]["passed"]
    result["paired"] = {}
    for control in ("agent", "baseline"):
        table = Counter((p[control], p["agent_v2"]) for p in pairs.values())
        better, worse = table[(False, True)], table[(True, False)]
        result["paired"][control] = {
            "n": len(pairs),
            "both_pass": table[(True, True)],
            "new_only": better,
            "control_only": worse,
            "both_fail": table[(False, False)],
            "difference_new_minus_control": (better - worse) / len(pairs),
            "mcnemar_exact_two_sided_p": mcnemar(better, worse),
        }
    destination = ROOT / "reports/hw3/iteration2"
    destination.mkdir(exist_ok=True)
    (destination / "metrics.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# Результаты нового набора",
        "",
        "| Запрос | Метод | Успех | Ошибки полей | Нарушения | Ошибка выполнения |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        score = r["score"]
        lines.append(
            f"| {r['id']} | {r['method']} | {int(score['passed'])} | "
            f"{', '.join(score['field_errors']) or '—'} | "
            f"{', '.join(score['violations']) or '—'} | {r['prediction']['error'] or '—'} |"
        )
    (destination / "cases.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(10, 4), layout="constrained")
    for index, method in enumerate(("baseline", "agent", "agent_v2")):
        stats = result["methods"][method]
        p = stats["passed"] / stats["n"]
        lo, hi = stats["primary_wilson_95"]
        axes[0].errorbar(index, p, yerr=[[p - lo], [hi - p]], fmt="o", capsize=6)
        axes[1].scatter(
            [index] * stats["n"],
            [r["prediction"]["seconds"] for r in rows if r["method"] == method],
            alpha=0.5,
        )
    labels = ["Baseline", "Agent v1", "Agent v2"]
    axes[0].set(
        xticks=range(3),
        xticklabels=labels,
        ylim=(-0.05, 1.05),
        ylabel="Strict success",
        title="30 new authored requests; 95% Wilson",
    )
    axes[1].set(
        xticks=range(3),
        xticklabels=labels,
        ylabel="Episode wall time, seconds",
        title="Includes shared API pacing",
    )
    fig.savefig(destination / "evaluation.png", dpi=150)
    plt.close(fig)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", nargs="+", required=True)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    for name in args.runs:
        print(json.dumps(analyze(name, args.report), ensure_ascii=False))


if __name__ == "__main__":
    main()
