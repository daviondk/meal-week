"""Replay stored predictions, select on validation only, and summarize the held-out test."""

import argparse
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.engine import digest  # noqa: E402
from mealweek.scoring import evaluate, mcnemar, wilson  # noqa: E402
from scripts.run_hw3 import load_inputs  # noqa: E402

OUTPUT = ROOT / "reports/hw3"


def read_run(name):
    folder = OUTPUT / "runs" / name
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    records = [
        json.loads(s)
        for s in (folder / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    expected = {(c, m) for c, m in config["schedule"]}
    actual = {(r["id"], r["method"]) for r in records}
    if expected != actual or len(actual) != len(records):
        raise ValueError(f"Incomplete or duplicated run: {name}")
    return config, records


def describe(records):
    primary = [r for r in records if r["primary"]]
    durations = sorted(r["prediction"]["seconds"] for r in records)
    successes = sum(r["score"]["passed"] for r in primary)
    return {
        "n": len(records),
        "passed": sum(r["score"]["passed"] for r in records),
        "fields_ok": sum(r["score"]["fields_ok"] for r in records),
        "effect_ok": sum(
            r["score"]["status_ok"]
            and not r["score"]["violations"]
            and r["prediction"]["finished"]
            and not r["prediction"]["error"]
            for r in records
        ),
        "primary_n": len(primary),
        "primary_passed": successes,
        "primary_wilson_95": wilson(successes, len(primary)),
        "violating_previews": sum(bool(r["score"]["violations"]) for r in records),
        "errors": dict(
            Counter(r["prediction"]["error"] for r in records if r["prediction"]["error"])
        ),
        "median_seconds": statistics.median(durations),
        "p95_seconds": durations[math.ceil(0.95 * len(durations)) - 1],
        "mean_calls": statistics.mean(len(r["prediction"]["calls"]) for r in records),
        "api_seconds_median": statistics.median(
            sum(c["seconds"] for c in r["prediction"]["calls"]) for r in records
        ),
        "usage": {
            k: sum(r["prediction"]["usage"][k] for r in records)
            for k in ("prompt_tokens", "completion_tokens", "total_tokens", "cost")
        },
        "categories": {
            category: {
                "n": sum(r["category"] == category for r in records),
                "passed": sum(r["score"]["passed"] for r in records if r["category"] == category),
            }
            for category in ("week", "edit", "response")
        },
    }


def replay(names):
    catalog, cases, manifest = load_inputs()
    by_id = {c["id"]: c for c in cases}
    checked = 0
    for name in names:
        config, records = read_run(name)
        if config["manifest"] != manifest:
            raise ValueError(
                f"Dataset mismatch for {name}; use its source commit for historical runs"
            )
        for r in records:
            score = evaluate(by_id[r["id"]], r["prediction"], catalog)
            if score != r["score"]:
                raise ValueError(f"Score changed: {name} {r['id']} {r['method']}")
            checked += 1
    return checked


def select(names):
    destination = OUTPUT / "selection.json"
    if destination.exists():
        raise ValueError("Selection is already frozen; do not overwrite it after viewing test")
    candidates = []
    reference = None
    for name in names:
        config, records = read_run(name)
        if config["split"] != "val":
            raise ValueError("Selection only permits validation runs")
        signature = {k: config[k] for k in ("model", "manifest", "sources", "prompts")}
        signature["agent_cases"] = sorted(r["id"] for r in records if r["method"] == "agent")
        if reference is not None and signature != reference:
            raise ValueError("Validation candidates differ in data, model, prompts or code")
        reference = signature
        stats = describe([r for r in records if r["method"] == "agent"])
        candidates.append(
            {
                "run": name,
                "max_calls": config["max_calls"],
                "stats": stats,
                "predictions_sha256": digest(records),
            }
        )
    best = min(
        candidates,
        key=lambda x: (
            x["stats"]["violating_previews"],
            -x["stats"]["passed"],
            x["stats"]["mean_calls"],
            x["max_calls"],
        ),
    )
    value = {
        "rule": "fewest violations, most successes, fewest calls, smaller cap",
        "selected_run": best["run"],
        "max_calls": best["max_calls"],
        "candidates": candidates,
    }
    destination.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return value


def report(name):
    config, records = read_run(name)
    if config["split"] != "test":
        raise ValueError("Final report requires a test run")
    selection = json.loads((OUTPUT / "selection.json").read_text(encoding="utf-8"))
    if config["max_calls"] != selection["max_calls"]:
        raise ValueError("Test configuration differs from validation selection")
    result = {
        "run": name,
        "model": config["model"],
        "dataset": config["manifest"],
        "methods": {
            m: describe([r for r in records if r["method"] == m]) for m in ("baseline", "agent")
        },
    }
    pairs = {}
    for r in records:
        if r["primary"]:
            pairs.setdefault(r["id"], {})[r["method"]] = r["score"]["passed"]
    table = Counter((p["baseline"], p["agent"]) for p in pairs.values())
    b, c = table[(False, True)], table[(True, False)]
    result["paired_primary"] = {
        "n": len(pairs),
        "both_pass": table[(True, True)],
        "agent_only": b,
        "baseline_only": c,
        "both_fail": table[(False, False)],
        "difference_agent_minus_baseline": (b - c) / len(pairs),
        "mcnemar_exact_two_sided_p": mcnemar(b, c),
    }
    (OUTPUT / "metrics.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# Результаты отдельных тестовых запросов",
        "",
        "| Запрос | Метод | Успех | Ошибки полей | Нарушения | API/формат |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in records:
        score = r["score"]
        lines.append(
            f"| {r['id']} | {r['method']} | {int(score['passed'])} | "
            f"{', '.join(score['field_errors']) or '—'} | "
            f"{', '.join(score['violations']) or '—'} | {r['prediction']['error'] or '—'} |"
        )
    (OUTPUT / "test_cases.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(10, 4), layout="constrained")
    for index, method in enumerate(("baseline", "agent")):
        stats = result["methods"][method]
        p = stats["primary_passed"] / stats["primary_n"]
        lo, hi = stats["primary_wilson_95"]
        axes[0].errorbar(index, p, yerr=[[p - lo], [hi - p]], fmt="o", capsize=6)
        rows = [r for r in records if r["method"] == method]
        axes[1].scatter([index] * len(rows), [r["prediction"]["seconds"] for r in rows], alpha=0.5)
    axes[0].set(
        xticks=[0, 1],
        xticklabels=["Baseline", "Agent"],
        ylim=(-0.05, 1.05),
        ylabel="Primary success rate (10 families)",
        title="95% Wilson intervals",
    )
    axes[1].set(
        xticks=[0, 1],
        xticklabels=["Baseline", "Agent"],
        ylabel="Episode wall time, seconds",
        title="All 30 requests; includes pacing",
    )
    fig.savefig(OUTPUT / "evaluation.png", dpi=150)
    plt.close(fig)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", nargs="+")
    parser.add_argument("--select", nargs="+")
    parser.add_argument("--report")
    args = parser.parse_args()
    if args.replay:
        print("Replayed:", replay(args.replay))
    if args.select:
        print(json.dumps(select(args.select), ensure_ascii=False))
    if args.report:
        print(json.dumps(report(args.report), ensure_ascii=False))


if __name__ == "__main__":
    main()
