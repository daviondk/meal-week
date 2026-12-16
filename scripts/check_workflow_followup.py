"""Replay the three real workflows and the preselected hybrid without an API key."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.engine import digest  # noqa: E402
from mealweek.hybrid import route, run_hybrid  # noqa: E402
from mealweek.llm import MODEL  # noqa: E402
from mealweek.scoring import evaluate, mcnemar  # noqa: E402
from mealweek.workflow import run_workflow  # noqa: E402
from mealweek.workflow_data import build_cases, unchanged_choices  # noqa: E402
from mealweek.workflow_holdout import build_holdout  # noqa: E402
from scripts.run_hw3 import load_inputs  # noqa: E402

FOLDER = ROOT / "reports/hw3/workflow/followup"
METHODS = ("baseline_v3", "agent_v3", "agent_v4")


class RecordedClient:
    def __init__(self, row, spec):
        self.calls = iter(row["calls"])
        self.prompt = spec["method_prompts"][row["method"]]

    def complete(self, messages, tools):
        if messages[0]["content"] != self.prompt:
            raise ValueError("Prompt changed")
        # Regenerate any error annotation in the tool loop.
        return {k: v for k, v in next(self.calls).items() if k != "protocol_error"}


def replay(case, catalog, row, spec, *, hybrid=False):
    client = RecordedClient(row, spec)
    if hybrid:
        selected, pred = run_hybrid(case["public"], catalog, client)
        if selected != row["method"]:
            raise ValueError("Hybrid used the wrong branch")
    else:
        pred = run_workflow(case["public"], catalog, client, row["method"], spec["max_calls"])
    score = evaluate(case, pred, catalog)
    result = {k: v for k, v in pred.items() if k not in ("calls", "seconds")}
    if (
        pred["calls"] != row["calls"]
        or digest(result) != row["prediction_sha256"]
        or score != row["score"]
        or not pred["state_unchanged"]
    ):
        raise ValueError(f"Replay differs for {case['id']} / {row['method']}")
    return {
        "id": case["id"],
        "category": case["category"],
        "passed": score["passed"],
        "calls": len(pred["calls"]),
        "exhausted": pred["error"] == "call_budget_exhausted",
        "retried": any(c.get("protocol_error") for c in pred["calls"]),
        "changed": case["category"] == "conditional"
        and score["passed"]
        and pred["outcome"]["plan"] != case["public"]["state"]["plan"],
    }


def summarize(rows):
    return {
        "successes": [r["id"] for r in rows if r["passed"]],
        "by_category": {
            cat: sum(r["passed"] for r in rows if r["category"] == cat)
            for cat in ("week", "edit", "response", "conditional")
        },
        "calls": sum(r["calls"] for r in rows),
        "exhausted": sum(r["exhausted"] for r in rows),
        "retries": [r["id"] for r in rows if r["retried"]],
        "changed_choices": sum(r["changed"] for r in rows),
    }


def main():
    spec = json.loads((FOLDER / "protocol.json").read_text(encoding="utf-8"))
    catalog, _, _ = load_inputs()
    groups = {"old": build_cases(catalog, "test"), "holdout": build_holdout(catalog)}
    for name, data in {"catalog": catalog, **groups}.items():
        if digest(data) != spec[name + "_hash"]:
            raise ValueError(f"Changed input: {name}")
    cases = groups["old"] + groups["holdout"]
    routes = {c["id"]: route(c["public"]["text"]) for c in cases}
    if routes != spec["input_route"] or spec["model"] != MODEL or spec["max_calls"] != 6:
        raise ValueError("Routes or settings changed")
    rows = {}
    generations = set()
    cost = 0
    with (FOLDER / "predictions.jsonl").open(encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            key = row["id"], row["method"]
            if key in rows or row["started"] < spec["fixed_at"]:
                raise ValueError(f"Duplicate or premature episode: {key}")
            for call in row["calls"]:
                response = call["response"]
                if response["id"] in generations or response["model"] != MODEL:
                    raise ValueError(f"Duplicate or unexpected generation: {key}")
                generations.add(response["id"])
                cost += response["usage"]["cost"]
            rows[key] = row
    expected = {(c["id"], m) for c in cases for m in METHODS}
    schedule = [tuple(job) for jobs in spec["stages"].values() for job in jobs]
    if set(rows) != expected or list(rows) != schedule:
        raise ValueError("Incomplete or unexpected run")

    print(f"{len(rows)} episodes, {len(generations)} model calls, USD {cost}")
    for group, items in groups.items():
        print(group, len(items), "unchanged reference choices", unchanged_choices(items))
        results = {m: [] for m in (*METHODS, "hybrid")}
        for case in items:
            key = case["id"]
            if len({rows[key, m]["input_sha256"] for m in METHODS}) != 1:
                raise ValueError(f"Different inputs: {key}")
            for m in METHODS:
                results[m].append(replay(case, catalog, rows[key, m], spec))
            chosen = rows[key, routes[key]]
            results["hybrid"].append(replay(case, catalog, chosen, spec, hybrid=True))
        successes = {}
        for method, records in results.items():
            summary = summarize(records)
            successes[method] = set(summary["successes"])
            print(method, len(successes[method]), summary)
        for left, right in (
            ("agent_v4", "agent_v3"),
            ("hybrid", "baseline_v3"),
            ("hybrid", "agent_v4"),
        ):
            wins = successes[left] - successes[right]
            losses = successes[right] - successes[left]
            print(left, "vs", right, sorted(wins), sorted(losses), mcnemar(len(wins), len(losses)))


if __name__ == "__main__":
    main()
