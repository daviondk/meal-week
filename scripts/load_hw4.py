"""Closed-loop HTTP benchmark of the local MealWeek preview endpoint."""

import argparse
import asyncio
import json
import math
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mealweek.scoring import evaluate  # noqa: E402
from mealweek.workflow_data import build_cases  # noqa: E402
from mealweek.workflow_holdout import build_holdout  # noqa: E402

CASES = ("T01", "T08", "T23", "H11")


def local_url(value):
    url = urlsplit(value)
    if (
        url.scheme != "http"
        or url.hostname not in {"127.0.0.1", "localhost", "::1"}
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise argparse.ArgumentTypeError("Use a local MealWeek origin, e.g. http://127.0.0.1:8000")
    return value.rstrip("/")


def valid(body):
    """Check the wire contract only. Intent and task quality need a separate evaluation."""
    outcome = body.get("outcome")
    if not isinstance(outcome, dict) or not isinstance(body.get("command"), dict):
        return False
    if not isinstance(body.get("text"), str) or not body["text"].strip():
        return False
    if outcome.get("status") == "preview":
        return (
            bool(outcome.get("preview_id"))
            and outcome.get("base_version") == 1
            and isinstance(outcome.get("plan"), list)
            and len(outcome["plan"]) == 21
            and isinstance(outcome.get("days"), list)
            and len(outcome["days"]) == 7
            and isinstance(outcome.get("shopping"), dict)
        )
    return outcome.get("status") in ("infeasible", "refuse", "clarify")


async def infer(client, example, auth):
    # Never include text, credentials, the generated menu or error bodies in the report.
    row = {"case": example["id"], "http": None, "outcome": None, "error": None}
    start = time.perf_counter()
    try:
        response = await client.post("/v1/infer", json={"text": example["text"]}, headers=auth)
    except httpx.HTTPError as error:
        row["error"] = type(error).__name__
        return row
    finally:
        row["ms"] = round((time.perf_counter() - start) * 1000, 3)
    row["http"] = response.status_code
    row["bytes_in"] = len(response.request.content)
    row["bytes_out"] = len(response.content)
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    for key in ("calls", "llm_ms", "elapsed_ms"):
        val = body.get(key)
        if type(val) in (float, int) and math.isfinite(val) and val >= 0:
            row[key] = val
    if response.status_code != 200:
        row["error"] = f"http_{response.status_code}"
    elif not valid(body):
        row["error"] = "invalid_response"
    else:
        row["outcome"] = body["outcome"]["status"]
        row.update(
            {k: body.get("usage", {}).get(k, 0) for k in ("prompt_tokens", "completion_tokens")}
        )
        row["_prediction"] = {"outcome": body["outcome"], "command": body["command"]}
    return row


def percentile(rows, p):
    """Nearest rank, including the slowest request in short runs."""
    if not rows:
        return None
    return sorted(r["ms"] for r in rows)[math.ceil(len(rows) * p / 100) - 1]


def summarize(rows, duration):
    good = [r for r in rows if not r["error"]]
    return {
        "n": len(rows),
        "ok": len(good),
        "passed": sum(r["passed"] for r in rows),
        "errors": len(rows) - len(good),
        "http_429": sum(r["http"] == 429 for r in rows),
        "errors_by_type": dict(Counter(r["error"] for r in rows if r["error"])),
        "outcomes": dict(Counter(r["outcome"] for r in good)),
        "duration_s": round(duration, 6),
        "rps": round(len(rows) / duration, 4),
        "ok_rps": round(len(good) / duration, 4),
        "p50_ms": percentile(rows, 50),
        "p95_ms": percentile(rows, 95),
        "p99_ms": percentile(rows, 99),
        "p95_ok_ms": percentile(good, 95),
        "calls": sum(r.get("calls", 0) for r in rows),
        "bytes_in": sum(r.get("bytes_in", 0) for r in rows),
        "bytes_out": sum(r.get("bytes_out", 0) for r in rows),
        "prompt_tokens_ok": sum(r.get("prompt_tokens", 0) for r in good),
        "completion_tokens_ok": sum(r.get("completion_tokens", 0) for r in good),
        "llm_ms": round(sum(r.get("llm_ms", 0) for r in rows), 3),
        "by_case": {
            case: {
                "n": len(group),
                "ok": sum(not r["error"] for r in group),
                "passed": sum(r["passed"] for r in group),
                "p95_ms": percentile(group, 95),
            }
            for case in CASES
            if (group := [r for r in rows if r["case"] == case])
        },
    }


async def level(client, examples, users, requests, warmup, cases, catalog):
    sessions = {}
    for i in range(users):
        for variant in sorted({examples[k]["variant"] for k in CASES}):
            resp = await client.post("/v1/sessions", json={"variant": variant})
            auth = {"Authorization": "Bearer " + resp.raise_for_status().json()["token"]}
            menu = (await client.get("/v1/menu", headers=auth)).raise_for_status().json()
            if menu["version"] != 1:
                raise ValueError("Unexpected initial menu version")
            sessions[i, variant] = auth, menu

    async def request(i, seq):
        example = examples[CASES[seq % len(CASES)]]
        auth, _ = sessions[i, example["variant"]]
        return {"seq": seq, "worker": i, **await infer(client, example, auth)}

    # Every worker gets a first request. The next free worker takes the next case.
    warm = [await request(j % users, j) for j in range(warmup)]
    jobs = iter(range(users, requests))
    barrier = asyncio.Barrier(users + 1)

    async def worker(i):
        await barrier.wait()
        rows = [await request(i, i)]
        for seq in jobs:
            rows.append(await request(i, seq))
        return rows

    tasks = [asyncio.create_task(worker(i)) for i in range(users)]
    await asyncio.sleep(0)
    timestamp = datetime.now(UTC).isoformat()
    start = time.perf_counter()
    await barrier.wait()
    batches = await asyncio.gather(*tasks)
    duration = time.perf_counter() - start
    for auth, before in sessions.values():
        after = (await client.get("/v1/menu", headers=auth)).raise_for_status().json()
        if before != after:
            raise ValueError("Menu changed without explicit confirmation")
    rows = sorted((r for batch in batches for r in batch), key=lambda r: r["seq"])
    # Score after the timed window and menu checks. Drop the transient predictions.
    for row in warm + rows:
        pred = row.pop("_prediction", None)
        row["passed"] = False
        if pred:
            pred.update(finished=True, error=None, state_unchanged=True)
            row["passed"] = evaluate(cases[row["case"]], pred, catalog)["passed"]
    return {
        "users": users,
        "started_utc": timestamp,
        "unchanged_menus": len(sessions),
        "warmup": warm,
        "summary": summarize(rows, duration),
        "rows": rows,
    }


async def benchmark(client, args):
    ready = (await client.get("/readyz")).raise_for_status().json()
    if ready.get("provider") not in ("local", "replay"):
        raise ValueError("Load testing is limited to local and replay providers")
    examples = (await client.get("/v1/examples")).raise_for_status().json()
    by_id = {e["id"]: e for e in examples}
    if not set(CASES) <= by_id.keys():
        raise ValueError("The fixed example basket is unavailable")
    catalog = (await client.get("/v1/catalog")).raise_for_status().json()
    cases = {c["id"]: c for c in build_cases(catalog, "test") + build_holdout(catalog)}
    if any(by_id[k]["text"] != cases[k]["public"]["text"] for k in CASES):
        raise ValueError("Example texts differ from the benchmark")
    runs = []
    for users in args.levels:
        result = await level(client, by_id, users, args.requests, args.warmup, cases, catalog)
        print(users, "clients", result["summary"], flush=True)
        runs.append(result)
    return {"ready": ready, "cases": CASES, "levels": runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", type=local_url, default="http://127.0.0.1:8000")
    parser.add_argument("--levels", type=int, nargs="+", default=[1, 2, 4])
    parser.add_argument("--requests", type=int, default=24, help="Measured requests per level")
    parser.add_argument("--warmup", type=int, default=4, help="Extra requests before each level")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.requests <= 0 or args.requests % len(CASES) or args.warmup < 0:
        parser.error("--requests must be a positive multiple of four and --warmup nonnegative")
    if min(args.levels) < 1 or max(args.levels) > args.requests:
        parser.error("Each level must be between 1 and --requests")
    if args.output.exists():
        parser.error("Use a new --output path to preserve the previous run")
    args.output.parent.mkdir(exist_ok=True, parents=True)

    async def run():
        limits = httpx.Limits(max_connections=max(args.levels))
        async with httpx.AsyncClient(
            base_url=args.url, trust_env=False, timeout=130, limits=limits
        ) as client:
            return await benchmark(client, args)

    report = asyncio.run(run())
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
