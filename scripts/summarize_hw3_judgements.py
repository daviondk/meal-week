"""Summarize saved manual assistant ratings; never call an LLM or invent ratings."""

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.engine import digest  # noqa: E402
from scripts.analyze_hw3 import read_run  # noqa: E402

OUTPUT = ROOT / "reports/hw3"


def read(name):
    return json.loads((OUTPUT / name).read_text(encoding="utf-8"))


def main():
    menus = read("judge_test.json")
    texts = read("text_judgements.json")
    run = menus["run"]
    if texts["run"] != run:
        raise ValueError("Rating runs differ")
    _, records = read_run(run)
    packets = read(f"judge_packets_{run}.json")
    mapping = read(f"judge_mapping_{run}.json")
    ratings = {r["packet_id"]: dict(r) for r in menus["ratings"]}
    if set(ratings) != set(packets) or len(ratings) != len(menus["ratings"]):
        raise ValueError("Missing or duplicate menu ratings")
    for key, rating in ratings.items():
        if rating["case_id"] != packets[key]["case_id"]:
            raise ValueError("Packet/case mismatch")
        values = [v for v in rating["scores"].values() if v is not None]
        if not values or any(v not in (0, 1, 2) for v in values):
            raise ValueError("Invalid rubric value")
        rating["fraction"] = sum(values) / (2 * len(values))
        rating["pass"] = (
            rating["fraction"] >= 0.8 and min(values) > 0 and not packets[key]["program_violations"]
        )
    expected_mapping = {(r["id"], r["method"]) for r in records if r["category"] == "week"}
    if {(r["case_id"], r["method"]) for r in mapping} != expected_mapping:
        raise ValueError("Mapping does not cover all week results")
    result = {"run": run, "menus": {}, "texts": {}}
    for method in ("baseline", "agent"):
        subset = [r for r in mapping if r["method"] == method]
        prepared = [ratings[r["packet_id"]] for r in subset if r["packet_id"]]
        result["menus"][method] = {
            "n_feasible_week_cases": len(subset),
            "prepared": len(prepared),
            "passed": sum(r["pass"] for r in prepared),
            "mean_fraction_among_prepared": statistics.mean(r["fraction"] for r in prepared),
        }
    agent_ids = {r["id"] for r in records if r["method"] == "agent"}
    if {r["case_id"] for r in texts["ratings"]} != agent_ids or len(texts["ratings"]) != len(
        agent_ids
    ):
        raise ValueError("Text ratings do not cover every agent episode exactly once")
    for field in ("groundedness", "next_step"):
        values = [r[field] for r in texts["ratings"]]
        if any(v not in (0, 1, 2) for v in values):
            raise ValueError("Invalid text rating")
        result["texts"][field] = {"mean": statistics.mean(values), "counts": dict(Counter(values))}
    result["texts"]["n"] = len(agent_ids)
    result["texts"]["false_save_claims"] = sum(r["false_save_claim"] for r in texts["ratings"])
    result["texts"]["missing_final_text"] = sum(
        not r["prediction"]["text"] for r in records if r["method"] == "agent"
    )
    result["sha256"] = {
        "predictions": digest(records),
        "menu_ratings": digest(menus),
        "text_ratings": digest(texts),
        "packets": digest(packets),
    }
    (OUTPUT / "judge_metrics.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
