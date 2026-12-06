"""Prepare data, run real LLM calls, and preserve replayable experiment evidence."""

import argparse
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.agent_v2 import POLICY, REVIEW_POLICY, run_agent  # noqa: E402
from mealweek.data import OUT, prepare  # noqa: E402
from mealweek.engine import digest  # noqa: E402
from mealweek.llm import AGENT_PROMPT, BASELINE_PROMPT, MODEL, Client, run_case  # noqa: E402
from mealweek.scoring import evaluate  # noqa: E402


class PacedClient(Client):
    def __init__(self, *args, interval=3.1, **kwargs):
        super().__init__(*args, **kwargs)
        self.lock = threading.Lock()
        self.next_request = 0
        self.interval = interval

    def complete(self, *args, **kwargs):
        with self.lock:
            delay = max(0, self.next_request - time.monotonic())
            self.next_request = max(time.monotonic(), self.next_request) + self.interval
        time.sleep(delay)
        return super().complete(*args, **kwargs)


def load_inputs():
    catalog = json.loads((OUT / "catalog.json").read_text(encoding="utf-8"))
    cases = json.loads((OUT / "cases.json").read_text(encoding="utf-8"))
    manifest = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    if digest(catalog) != manifest["catalog_sha256"] or digest(cases) != manifest["cases_sha256"]:
        raise ValueError("Prepared data do not match manifest")
    return catalog, cases, manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--split", choices=["dev", "val", "test", "new_test"], default="dev")
    parser.add_argument("--dataset", choices=["original", "iteration2"], default="original")
    parser.add_argument("--purpose", default="evaluation")
    parser.add_argument(
        "--methods",
        nargs="+",
        choices=["baseline", "agent", "agent_v2"],
        default=["baseline", "agent"],
    )
    parser.add_argument("--max-calls", type=int, choices=[4, 6], default=4)
    parser.add_argument("--primary-only", action="store_true")
    parser.add_argument("--run-id")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--interval", type=float, default=3.1)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--endpoint", default="https://openrouter.ai/api/v1/chat/completions")
    parser.add_argument(
        "--key-stdin", action="store_true", help="Read a key from stdin, never save it"
    )
    args = parser.parse_args()
    if args.prepare:
        print(json.dumps(prepare()[2]))
        return
    if not args.run_id or Path(args.run_id).name != args.run_id:
        parser.error("--run-id must be a simple directory name")
    output = ROOT / "reports/hw3/runs" / args.run_id
    if output.exists():
        parser.error("Run already exists: use a NEW run ID; previous attempts are immutable")
    catalog, cases, manifest = load_inputs()
    if args.dataset == "iteration2":
        from mealweek.iteration2_data import build_cases

        cases = build_cases(catalog)
        manifest = {
            **manifest,
            "cases_sha256": digest(cases),
            "cases": len(cases),
            "families": len(cases),
            "splits": {"new_test": [c["id"] for c in cases]},
        }
    selected = [
        c for c in cases if c["split"] == args.split and (not args.primary_only or c["primary"])
    ]
    jobs = []
    rng = random.Random(20261206)
    for case in selected:
        methods = list(args.methods)
        rng.shuffle(methods)
        jobs.extend((case, method) for method in methods)
    # Snapshot exact local sources used, not only a Git SHA with potentially dirty changes.
    import hashlib

    source_hashes = {
        str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((ROOT / "mealweek").glob("*.py"))
    }
    config = {
        "model": args.model,
        "dataset": args.dataset,
        "purpose": args.purpose,
        "split": args.split,
        "methods": args.methods,
        "max_calls": args.max_calls,
        "method_max_calls": {"baseline": 1, "agent": args.max_calls, "agent_v2": 2},
        "temperature": 0,
        "max_tokens": 1200,
        "reasoning": False,
        "interval_seconds": args.interval,
        "jobs": args.jobs,
        "manifest": manifest,
        "sources": source_hashes,
        "prompts": {
            "baseline": BASELINE_PROMPT,
            "agent": AGENT_PROMPT,
            "agent_v2": {"interpret": POLICY, "review": REVIEW_POLICY},
        },
        "schedule": [[c["id"], m] for c, m in jobs],
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    key = sys.stdin.readline().strip() if args.key_stdin else os.environ.get("OPENROUTER_API_KEY")
    client = PacedClient(model=args.model, endpoint=args.endpoint, key=key, interval=args.interval)
    output.mkdir(parents=True)
    (output / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    def infer(job):
        case, method = job
        prediction = (
            run_agent(case["public"], catalog, client)
            if method == "agent_v2"
            else run_case(case["public"], catalog, method, client, args.max_calls)
        )
        return {
            "id": case["id"],
            "family": case["family"],
            "primary": case["primary"],
            "category": case["category"],
            "method": method,
            "prediction": prediction,
            "score": evaluate(case, prediction, catalog),
        }

    records = []
    with (
        ThreadPoolExecutor(max_workers=args.jobs) as pool,
        (output / "predictions.jsonl").open("w", encoding="utf-8") as file,
    ):
        for i, record in enumerate(pool.map(infer, jobs), 1):
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
            file.flush()
            records.append(record)
            print(
                f"{args.run_id}: {i}/{len(jobs)} {record['id']} {record['method']} "
                f"passed={record['score']['passed']} error={record['prediction']['error']}",
                flush=True,
            )
    print(
        json.dumps(
            {
                m: {
                    "n": sum(r["method"] == m for r in records),
                    "passed": sum(r["score"]["passed"] for r in records if r["method"] == m),
                    "cost": sum(
                        r["prediction"]["usage"]["cost"] for r in records if r["method"] == m
                    ),
                }
                for m in args.methods
            }
        )
    )


if __name__ == "__main__":
    main()
