"""Prepare anonymous menu packets for the separately documented assistant rubric."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.engine import digest  # noqa: E402
from scripts.analyze_hw3 import read_run  # noqa: E402
from scripts.run_hw3 import load_inputs  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--primary-only", action="store_true")
    args = parser.parse_args()
    catalog, cases, _ = load_inputs()
    _, records = read_run(args.run)
    by_id = {c["id"]: c for c in cases}
    packets = {}
    mapping = []
    for r in records:
        if r["category"] != "week" or (args.primary_only and not r["primary"]):
            continue
        outcome = r["prediction"].get("outcome") or {}
        if outcome.get("status") != "preview":
            mapping.append({"case_id": r["id"], "method": r["method"], "packet_id": None})
            continue
        plan = outcome["plan"]
        used = {s["recipe_id"] for s in plan}
        packet = {
            "case_id": r["id"],
            "request": by_id[r["id"]]["public"]["text"],
            "profile": by_id[r["id"]]["public"]["state"]["profile"],
            "history": by_id[r["id"]]["public"]["state"]["history"],
            "plan": plan,
            "recipes": {k: catalog["recipes"][k] for k in sorted(used)},
            "program_violations": r["score"]["violations"],
            "family_counts": dict(
                Counter(catalog["recipes"][s["recipe_id"]]["family"] for s in plan)
            ),
        }
        key = digest(packet)[:16]
        packets[key] = packet
        mapping.append({"case_id": r["id"], "method": r["method"], "packet_id": key})
    output = ROOT / "reports/hw3"
    (output / f"judge_packets_{args.run}.json").write_text(
        json.dumps(packets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output / f"judge_mapping_{args.run}.json").write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"packets": len(packets), "mapped_outputs": len(mapping)}))


if __name__ == "__main__":
    main()
