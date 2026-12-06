"""Exploratory rerun with a larger budget; reuse the frozen baseline transparently."""

import argparse
import copy
import json
import random
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.scoring import evaluate, mcnemar  # noqa: E402
from mealweek.workflow import AGENT_POLICY, run_workflow  # noqa: E402
from mealweek.workflow_data import build_cases  # noqa: E402
from scripts.analyze_hw3 import describe  # noqa: E402
from scripts.run_hw3 import PacedClient, load_inputs  # noqa: E402
from scripts.run_workflow_experiment import DEST, save, snapshot  # noqa: E402


class BudgetClient:
    def __init__(self):
        self.client = PacedClient()

    def complete(self, messages, tools):
        messages = copy.deepcopy(messages)
        assert messages[0]["content"] == AGENT_POLICY
        messages[0]["content"] = AGENT_POLICY.replace("Максимум 6 шагов.", "Максимум 12 шагов.")
        return self.client.complete(messages, tools)


def summarize(folder, cases, catalog, original):
    rows = [
        json.loads(s)
        for s in (folder / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == len(cases) == len({r["id"] for r in rows})
    by_id = {c["id"]: c for c in cases}
    for r in rows:
        assert evaluate(by_id[r["id"]], r["prediction"], catalog) == r["score"]
    cohorts = {
        "baseline_v3": [r for r in original if r["method"] == "baseline_v3"],
        "agent_6": [r for r in original if r["method"] == "agent_v3"],
        "agent_12": rows,
    }
    result = {
        "exploratory": True,
        "baseline_reused": "../final/predictions.jsonl",
        "methods": {m: describe(rs) for m, rs in cohorts.items()},
        "paired": {},
    }
    blocked = sum(r["prediction"]["error"] == "http_429" for r in rows)
    result["comparison_valid"] = not blocked
    result["rate_limited_episodes"] = blocked
    if blocked:
        result["interpretation"] = (
            "API availability limited this run. Operational failures are retained; "
            "do not interpret pass rate or differences as model quality or budget effect."
        )
    for method, rs in cohorts.items():
        result["methods"][method]["categories"] = {
            cat: {
                "n": sum(r["category"] == cat for r in rs),
                "passed": sum(r["score"]["passed"] for r in rs if r["category"] == cat),
            }
            for cat in sorted({c["category"] for c in cases})
        }
    for control in ("agent_6", "baseline_v3"):
        if blocked:
            break
        indexed = {r["id"]: r for r in cohorts[control]}
        counts = Counter((indexed[r["id"]]["score"]["passed"], r["score"]["passed"]) for r in rows)
        better, worse = counts[(False, True)], counts[(True, False)]
        result["paired"][control] = {
            "agent12_only": better,
            "control_only": worse,
            "both_pass": counts[(True, True)],
            "both_fail": counts[(False, False)],
            "difference": (better - worse) / len(rows),
            "exploratory_mcnemar_p": mcnemar(better, worse),
        }
    result["tools"] = dict(Counter(t["tool"] for r in rows for t in r["prediction"]["trace"]))
    save(folder / "metrics.json", result)
    lines = [
        "# Дополнительный прогон с лимитом 12",
        "",
        "| Запрос | Успех | Поля | Ошибка | Действия |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in sorted(rows, key=lambda x: x["id"]):
        chain = " → ".join(
            t["tool"] + ":" + t["observation"].get("status", "data")
            for t in r["prediction"]["trace"]
        )
        lines.append(
            f"| {r['id']} | {int(r['score']['passed'])} | "
            f"{', '.join(r['score']['field_errors']) or '—'} | "
            f"{r['prediction']['error'] or '—'} | {chain} |"
        )
    (folder / "cases.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    fig, axis = plt.subplots(figsize=(7, 4), layout="constrained")
    if blocked:
        axis.bar(["No rate-limit error", "Rate limited"], [len(rows) - blocked, blocked])
        axis.set(ylabel="Episodes", title="Budget comparison unavailable: API quota exhausted")
        fig.savefig(folder / "evaluation.png", dpi=150)
        plt.close(fig)
        print(json.dumps(result, ensure_ascii=False))
        return
    for i, method in enumerate(cohorts):
        stats = result["methods"][method]
        p = stats["passed"] / stats["n"]
        lo, hi = stats["primary_wilson_95"]
        axis.errorbar(i, p, yerr=[[p - lo], [hi - p]], fmt="o", capsize=6)
    axis.set(
        xticks=range(3),
        xticklabels=["Baseline (reused)", "Agent: 6", "Agent: 12"],
        ylim=(0, 1.05),
        ylabel="Strict success",
        title="Exploratory budget check on viewed cases",
    )
    fig.savefig(folder / "evaluation.png", dpi=150)
    plt.close(fig)
    print(json.dumps(result, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="budget12")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if Path(args.run_id).name != args.run_id:
        parser.error("Run ID must be a simple directory name")
    folder = DEST / "runs" / args.run_id
    catalog, _, _ = load_inputs()
    cases = build_cases(catalog, "test")
    original = [
        json.loads(s)
        for s in (DEST / "runs/final/predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    if len(original) != 60:
        raise ValueError("Complete the original frozen comparison first")
    if args.report:
        summarize(folder, cases, catalog, original)
        return
    if folder.exists():
        raise ValueError("Budget run exists; do not overwrite or rerun selectively")
    config = snapshot(catalog, cases)
    config.update(
        max_calls=12,
        exploratory=True,
        reason="User requested a higher budget after observing budget failures; same viewed cases",
        effective_agent_policy=AGENT_POLICY.replace("Максимум 6 шагов.", "Максимум 12 шагов."),
    )
    config["prompts"]["agent_v3"] = config["effective_agent_policy"]
    rng = random.Random(2026120612)
    rng.shuffle(cases)
    config["schedule"] = [c["id"] for c in cases]
    folder.mkdir()
    save(folder / "config.json", config)
    client = BudgetClient()

    def infer(c):
        pred = run_workflow(c["public"], catalog, client, "agent_v3", max_calls=12)
        return {
            "id": c["id"],
            "family": c["family"],
            "primary": True,
            "category": c["category"],
            "method": "agent_12",
            "prediction": pred,
            "score": evaluate(c, pred, catalog),
        }

    with (
        ThreadPoolExecutor(max_workers=3) as pool,
        (folder / "predictions.jsonl").open("w", encoding="utf-8") as file,
    ):
        for i, row in enumerate(pool.map(infer, cases), 1):
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            file.flush()
            print(
                f"budget12 {i}/30 {row['id']} passed={row['score']['passed']} "
                f"calls={len(row['prediction']['calls'])} error={row['prediction']['error']}",
                flush=True,
            )
    summarize(folder, cases, catalog, original)


if __name__ == "__main__":
    main()
