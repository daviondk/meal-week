"""Verify benchmark accounting without a server or a real model."""

import argparse
import json
import unittest

import httpx

from scripts.load_hw4 import CASES, benchmark, level, local_url


class LoadTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_local_origins_and_offline_or_self_hosted_backends(self):
        for url in ("https://example.com", "http://localhost@example.com", "http://127.0.0.1/x"):
            with self.assertRaises(argparse.ArgumentTypeError):
                local_url(url)

        def remote(request):
            self.assertEqual(request.url.path, "/readyz")
            return httpx.Response(200, json={"provider": "openrouter"})

        async with httpx.AsyncClient(
            base_url=local_url("http://127.0.0.1:8000"), transport=httpx.MockTransport(remote)
        ) as client:
            with self.assertRaises(ValueError):
                await benchmark(client, None)

    async def test_separate_http_semantic_and_warmup_results(self):
        examples = {k: {"id": k, "variant": 1, "text": "test-" + k} for k in CASES}
        command = {"action": "refuse", "reason": "locked"}
        cases = {
            k: {
                "public": {"state": {}},
                "gold": {"command": command, "status": "refuse", "reason": "locked"},
            }
            for k in CASES
        }

        def send(request):
            if request.url.path == "/v1/sessions":
                return httpx.Response(200, json={"token": "test-credential"})
            self.assertEqual(request.headers["Authorization"], "Bearer test-credential")
            if request.url.path == "/v1/menu":
                return httpx.Response(200, json={"version": 1})
            self.assertEqual(request.url.path, "/v1/infer")
            text = json.loads(request.content)["text"]
            if text == "test-T01":
                return httpx.Response(429, json={"detail": "test-secret"})
            if text == "test-T08":
                return httpx.Response(200, json={})
            return httpx.Response(
                200,
                json={
                    "command": command,
                    "text": "test-reply",
                    "outcome": {
                        "status": "refuse",
                        "reason": "locked" if text == "test-H11" else "x",
                    },
                    "calls": 2,
                    "llm_ms": 5,
                },
            )

        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.MockTransport(send)
        ) as client:
            run = await level(client, examples, 2, 8, 4, cases, {})
        self.assertNotIn("test-", json.dumps(run))
        self.assertEqual(len(run["warmup"]), 4)
        summary = run["summary"]
        self.assertEqual([summary[k] for k in ("n", "ok", "passed", "http_429")], [8, 4, 2, 2])
        self.assertEqual(summary["calls"], 8)
        self.assertEqual(summary["llm_ms"], 20)
        self.assertEqual(summary["p95_ms"], max(row["ms"] for row in run["rows"]))
        self.assertEqual(summary["p95_ok_ms"], max(r["ms"] for r in run["rows"] if not r["error"]))
        self.assertTrue(all(v["n"] == 2 for v in summary["by_case"].values()))
