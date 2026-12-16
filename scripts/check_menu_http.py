"""Measure isolated menu reads and idempotent confirmations against local replay."""

import argparse
import asyncio
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.load_hw4 import local_url, percentile  # noqa: E402


async def run(client):
    ready = (await client.get("/readyz")).raise_for_status().json()
    if ready["provider"] != "replay" or ready["method"] != "agent_v4":
        raise ValueError("Use the local replay service with agent_v4")
    examples = (await client.get("/v1/examples")).raise_for_status().json()
    example = next(e for e in examples if e["id"] == "T01")
    times = {"menu": [], "confirm": [], "retry": []}
    barrier = asyncio.Barrier(2)

    async def worker():
        for i in range(-2, 20):
            session = await client.post("/v1/sessions", json={"variant": example["variant"]})
            headers = {"Authorization": "Bearer " + session.raise_for_status().json()["token"]}
            draft = await client.post("/v1/infer", json={"text": example["text"]}, headers=headers)
            result = draft.raise_for_status().json()["outcome"]
            data = {
                "preview_id": result["preview_id"],
                "version": result["base_version"],
                "operation_id": str(uuid4()),
                "user_confirmed": True,
            }
            for step in times:
                await barrier.wait()
                start = time.perf_counter()
                if step == "menu":
                    reply = await client.get("/v1/menu", headers=headers)
                else:
                    reply = await client.post("/v1/confirm", json=data, headers=headers)
                ms = (time.perf_counter() - start) * 1000
                body = reply.raise_for_status().json()
                if step == "menu" and body["version"] != 1:
                    raise ValueError("Unexpected change before confirmation")
                if step != "menu" and body != {"status": "saved", "version": 2}:
                    raise ValueError("Expected exactly one write")
                if i >= 0:
                    times[step].append({"ms": ms})
            saved = (await client.get("/v1/menu", headers=headers)).raise_for_status().json()
            if saved["version"] != 2 or any(saved[k] != result[k] for k in ("plan", "shopping")):
                raise ValueError("Saved menu or purchases differ from the preview")

    async with asyncio.TaskGroup() as group:
        for _ in range(2):
            group.create_task(worker())
    for name, rows in times.items():
        print(
            f"{name}: n={len(rows)}, p50={percentile(rows, 50):.3f}, "
            f"p95={percentile(rows, 95):.3f} ms"
        )


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", type=local_url, default="http://127.0.0.1:8000")
    async with httpx.AsyncClient(base_url=parser.parse_args().url, trust_env=False) as client:
        await run(client)


if __name__ == "__main__":
    asyncio.run(main())
