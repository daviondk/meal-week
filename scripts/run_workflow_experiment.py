"""Freeze, run and replay a matched baseline/tool-agent experiment."""

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.engine import Session, digest  # noqa: E402
from mealweek.llm import MODEL  # noqa: E402
from mealweek.scoring import evaluate, mcnemar  # noqa: E402
from mealweek.workflow import AGENT_POLICY, BASELINE_POLICY, run_workflow  # noqa: E402
from mealweek.workflow_data import build_cases  # noqa: E402
from scripts.analyze_hw3 import describe  # noqa: E402
from scripts.run_hw3 import PacedClient, load_inputs  # noqa: E402

DEST = ROOT / "reports/hw3/workflow"
METHODS = ["baseline_v3", "agent_v3"]


def snapshot(catalog, cases):
    return {
        "model": MODEL,
        "max_calls": 6,
        "temperature": 0,
        "max_tokens": 1200,
        "catalog_sha256": digest(catalog),
        "cases_sha256": digest(cases),
        "prompts": {"baseline_v3": BASELINE_POLICY, "agent_v3": AGENT_POLICY},
        "sources": {
            str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / "mealweek").glob("*.py"))
        },
    }


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def report(name):
    folder = DEST / "runs" / name
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    rows = [
        json.loads(s)
        for s in (folder / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    catalog, _, _ = load_inputs()
    cases = build_cases(catalog, config["split"])
    by_id = {c["id"]: c for c in cases}
    if config["cases_sha256"] != digest(cases) or config["catalog_sha256"] != digest(catalog):
        raise ValueError("Data changed")
    if len(rows) != len(cases) * 2 or len({(r["id"], r["method"]) for r in rows}) != len(rows):
        raise ValueError("Incomplete or duplicated records")
    for r in rows:
        if evaluate(by_id[r["id"]], r["prediction"], catalog) != r["score"]:
            raise ValueError("Replay mismatch")
    pairs = {key: {r["method"]: r for r in rows if r["id"] == key} for key in by_id}
    if any(
        p["agent_v3"]["prediction"]["input_sha256"]
        != p["baseline_v3"]["prediction"]["input_sha256"]
        for p in pairs.values()
    ):
        raise ValueError("Methods received different facts")
    table = Counter(
        (p["baseline_v3"]["score"]["passed"], p["agent_v3"]["score"]["passed"])
        for p in pairs.values()
    )
    agent_only, baseline_only = table[(False, True)], table[(True, False)]
    result = {
        "run": name,
        "split": config["split"],
        "n": len(cases),
        "methods": {m: describe([r for r in rows if r["method"] == m]) for m in METHODS},
        "paired": {
            "agent_only": agent_only,
            "baseline_only": baseline_only,
            "both_pass": table[(True, True)],
            "both_fail": table[(False, False)],
            "difference": (agent_only - baseline_only) / len(cases),
            "mcnemar_exact_p": mcnemar(agent_only, baseline_only),
        },
        "tools": dict(
            Counter(
                t["tool"]
                for r in rows
                if r["method"] == "agent_v3"
                for t in r["prediction"]["trace"]
            )
        ),
        "feedback": [],
    }
    for method in METHODS:
        result["methods"][method]["categories"] = {
            category: {
                "n": sum(r["method"] == method and r["category"] == category for r in rows),
                "passed": sum(
                    r["score"]["passed"]
                    for r in rows
                    if r["method"] == method and r["category"] == category
                ),
            }
            for category in sorted({r["category"] for r in rows})
        }
    for r in rows:
        if r["method"] != "agent_v3":
            continue
        attempts = [t for t in r["prediction"]["trace"] if t["tool"] == "prepare"]
        if attempts:
            first = attempts[0]["observation"]
            command = first.get("command")
            out = (
                Session(by_id[r["id"]]["public"]["state"], catalog).prepare(command)
                if command
                else None
            )
            initial = {
                "command": command,
                "outcome": out,
                "finished": out is not None,
                "error": None,
                "state_unchanged": True,
            }
            initial_score = evaluate(by_id[r["id"]], initial, catalog)["passed"]
            result["feedback"].append(
                {
                    "id": r["id"],
                    "prepares": len(attempts),
                    "first_prepare_passed": initial_score,
                    "final_passed": r["score"]["passed"],
                }
            )
    save(folder / "metrics.json", result)
    if config["split"] == "test":
        frozen = json.loads((DEST / "frozen_config.json").read_text(encoding="utf-8"))
        if any(config[k] != v for k, v in frozen.items()):
            raise ValueError("Run differs from frozen configuration")
        save(DEST / "metrics.json", result)
        lines = [
            "# Поэпизодные результаты",
            "",
            "| Запрос | Метод | Успех | Поля | Ошибка | Действия |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for r in rows:
            actions = " → ".join(
                t["tool"] + ":" + t["observation"].get("status", "data")
                for t in r["prediction"]["trace"]
            )
            lines.append(
                f"| {r['id']} | {r['method']} | {int(r['score']['passed'])} | "
                f"{', '.join(r['score']['field_errors']) or '—'} | "
                f"{r['prediction']['error'] or '—'} | {actions} |"
            )
        (DEST / "cases.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(9, 4), layout="constrained")
        for i, method in enumerate(METHODS):
            stats = result["methods"][method]
            value = stats["passed"] / stats["n"]
            lo, hi = stats["primary_wilson_95"]
            axes[0].errorbar(i, value, yerr=[[value - lo], [hi - value]], fmt="o", capsize=6)
            axes[1].scatter(
                [i] * stats["n"],
                [r["prediction"]["seconds"] for r in rows if r["method"] == method],
                alpha=0.5,
            )
        for axis in axes:
            axis.set_xticks([0, 1], ["Improved baseline", "Tool agent"])
        axes[0].set(ylim=(0, 1.05), ylabel="Strict success", title="30 authored cases; 95% Wilson")
        axes[1].set(ylabel="Episode wall time, seconds", title="Includes shared API pacing")
        fig.savefig(DEST / "evaluation.png", dpi=150)
        plt.close(fig)
    print(json.dumps(result, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--run-id")
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--report")
    args = parser.parse_args()
    if args.report:
        report(args.report)
        return
    catalog, _, _ = load_inputs()
    cases = build_cases(catalog, args.split)
    config = snapshot(catalog, cases)
    DEST.mkdir(parents=True, exist_ok=True)
    if args.freeze:
        if args.split != "test" or (DEST / "frozen_config.json").exists():
            parser.error("Freeze test exactly once before its API run")
        save(DEST / "frozen_config.json", config)
        print("Frozen", len(cases), "cases", config["cases_sha256"])
        return
    if not args.run_id or Path(args.run_id).name != args.run_id:
        parser.error("Supply a simple new run ID")
    folder = DEST / "runs" / args.run_id
    if folder.exists():
        parser.error("Use a new run ID; all previous attempts are immutable")
    if args.split == "test":
        frozen = json.loads((DEST / "frozen_config.json").read_text(encoding="utf-8"))
        if frozen != config:
            parser.error("Source, data or settings differ from frozen test")
    jobs = []
    rng = random.Random(2026120603)
    for case in cases:
        methods = list(METHODS)
        rng.shuffle(methods)
        jobs.extend((case, m) for m in methods)
    config.update(
        split=args.split,
        schedule=[[c["id"], m] for c, m in jobs],
        methods=METHODS,
        interval_seconds=3.1,
        jobs=3,
    )
    client = PacedClient(model=MODEL)
    folder.mkdir(parents=True)
    save(folder / "config.json", config)

    def infer(job):
        c, method = job
        pred = run_workflow(c["public"], catalog, client, method)
        return {
            "id": c["id"],
            "family": c["family"],
            "primary": True,
            "category": c["category"],
            "method": method,
            "prediction": pred,
            "score": evaluate(c, pred, catalog),
        }

    with (
        ThreadPoolExecutor(max_workers=3) as pool,
        (folder / "predictions.jsonl").open("w", encoding="utf-8") as file,
    ):
        for i, row in enumerate(pool.map(infer, jobs), 1):
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            file.flush()
            print(
                f"{args.run_id} {i}/{len(jobs)} {row['id']} {row['method']} "
                f"passed={row['score']['passed']} error={row['prediction']['error']}",
                flush=True,
            )
    report(args.run_id)


if __name__ == "__main__":
    main()
