"""HTTP contract tests. Real ASGI routing and SQLite, no provider credentials."""

import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from test_engine import fixture
from test_workflow import answer

from mealweek.api import create_app
from mealweek.engine import MEALS
from mealweek.inference import Provider, read_catalog

EDIT = {"action": "edit", "meal": "breakfast", "day": 2, "taste": "sweet"}


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.catalog, _ = fixture()
        recipes = self.catalog["recipes"]
        for meal, prefix in zip(MEALS, "bld", strict=True):
            recipes[prefix + "0"] = recipes.pop(meal)
        for key, ingredient in self.catalog["ingredients"].items():
            ingredient["name"] = key
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hits = []
        self.respond = self.success

    def success(self, request):
        body = json.loads(request.content)
        self.hits.append(body)
        self.assertNotIn("authorization", request.headers)
        tools = {t["function"]["name"] for t in body["tools"]}
        self.assertNotIn("confirm", tools)
        self.assertNotIn("inspect", tools)
        if body["messages"][-1]["role"] == "tool":
            return httpx.Response(200, json=answer("finish", {"result_id": "r1"})["response"])
        return httpx.Response(200, json=answer("prepare", EDIT)["response"])

    async def start(self, **kwargs):
        backend = Provider("local", self.catalog)
        backend.close()
        backend.http = self.enterContext(
            httpx.Client(transport=httpx.MockTransport(lambda req: self.respond(req)))
        )
        app = create_app(
            catalog=self.catalog, provider=backend, db=self.temp / "db.sqlite", **kwargs
        )
        self.web = await self.enterAsyncContext(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            )
        )
        self.auth = await self.session()

    async def session(self):
        r = await self.web.post("/v1/sessions", json={"variant": 0})
        self.assertEqual(r.status_code, 201)
        return {"Authorization": "Bearer " + r.json()["token"]}

    async def menu(self):
        return (await self.web.get("/v1/menu", headers=self.auth)).json()

    async def infer(self):
        return await self.web.post(
            "/v1/infer", json={"text": "Сделай завтрак второго дня слаще."}, headers=self.auth
        )

    async def test_preview_confirmation_and_retries(self):
        await self.start()
        before = await self.menu()
        res = await self.infer()
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual((body["branch"], body["calls"]), ("agent_v4", 2))
        self.assertEqual(await self.menu(), before)
        self.assertNotIn("trace", body)
        self.assertNotIn("token", body)
        self.assertNotIn(self.auth["Authorization"].split()[1], res.text)
        draft = body["outcome"]
        self.assertEqual(len(draft["days"]), 7)
        data = {
            "preview_id": draft["preview_id"],
            "version": 1,
            "operation_id": str(uuid4()),
            "user_confirmed": True,
        }
        for flag in (False, 1, "true"):
            r = await self.web.post(
                "/v1/confirm", json={**data, "user_confirmed": flag}, headers=self.auth
            )
            self.assertEqual(r.status_code, 422)
        other = await self.session()
        r = await self.web.post("/v1/confirm", json=data, headers=other)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(await self.menu(), before)
        for _ in range(2):
            r = await self.web.post("/v1/confirm", json=data, headers=self.auth)
            self.assertEqual(r.json(), {"version": 2, "status": "saved"})
        self.assertEqual((await self.menu())["shopping"], draft["shopping"])
        self.assertEqual((await self.menu())["plan"], draft["plan"])
        self.assertEqual(len(self.hits), 2)

    async def test_bad_requests_rejected_before_provider(self):
        await self.start()
        for auth, data, status in [
            ({}, {"text": "ok"}, 401),
            ({"Authorization": "Bearer wrong"}, {"text": "ok"}, 401),
            (self.auth, {"text": "  "}, 422),
            (self.auth, {"text": "x" * 1001}, 422),
            (self.auth, {"text": "x", "user_confirmed": True}, 422),
            (self.auth, {"text": "x", "profile": "private"}, 422),
            (self.auth, {"text": "x" * 16384}, 413),
        ]:
            r = await self.web.post("/v1/infer", json=data, headers=auth)
            self.assertEqual(r.status_code, status)
            self.assertNotIn("private", r.text)
        self.assertFalse(self.hits)

    async def test_upstream_errors_are_separate_from_business_outcomes(self):
        await self.start()
        for code, expected in [(429, 503), (503, 503), (500, 502), (200, 502)]:
            self.respond = lambda req, code=code: httpx.Response(code, text="internal")
            r = await self.infer()
            self.assertEqual(r.status_code, expected)
            self.assertNotIn("internal", r.text)
            self.assertEqual(r.json()["calls"], 1)
        self.assertEqual((await self.web.get("/readyz")).status_code, 200)
        self.respond = lambda req: httpx.Response(503)
        self.assertEqual((await self.web.get("/readyz")).status_code, 503)
        self.assertEqual((await self.web.get("/healthz")).status_code, 200)
        self.assertEqual((await self.menu())["version"], 1)

    async def test_invalid_tool_reply_cannot_save(self):
        await self.start()
        self.respond = lambda req: httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}]}
        )
        res = await self.infer()
        self.assertEqual((res.status_code, res.json()["calls"]), (502, 6))
        self.assertEqual((await self.menu())["version"], 1)

    async def test_malformed_usage_is_an_upstream_error(self):
        await self.start()
        self.respond = lambda req: httpx.Response(
            200, json={"choices": [], "usage": {"cost": "invalid"}}
        )
        self.assertEqual((await self.infer()).status_code, 502)
        self.assertEqual((await self.menu())["version"], 1)

    async def test_deadline_includes_storage_read(self):
        await self.start(timeout=0.15, limit=1)
        release = threading.Event()
        entered = threading.Event()

        def delayed_read(*args):
            entered.set()
            release.wait(5)
            return {}

        with patch("mealweek.api.MenuStore.read", delayed_read):
            try:
                task = asyncio.create_task(self.infer())
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                self.assertEqual((await asyncio.wait_for(task, 2)).status_code, 504)
                self.assertEqual((await self.infer()).status_code, 429)
            finally:
                release.set()
        self.assertFalse(self.hits)

    async def test_deadline_holds_permit_until_provider_returns(self):
        await self.start(timeout=0.25, limit=1)
        release = threading.Event()
        entered = threading.Event()

        def slow(request):
            entered.set()
            release.wait(5)
            return self.success(request)

        self.respond = slow
        try:
            task = asyncio.create_task(self.infer())
            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            self.assertEqual((await task).status_code, 504)
            busy = await self.infer()
            self.assertEqual(busy.status_code, 429)
            self.assertIn("retry-after", busy.headers)
            self.assertEqual((await self.web.get("/healthz")).status_code, 200)
        finally:
            release.set()
        for _ in range(100):
            if (await self.web.get("/metrics")).json()["in_flight"] == 0:
                break
            await asyncio.sleep(0.01)
        self.assertEqual((await self.menu())["version"], 1)
        self.assertEqual(len(self.hits), 1)
        self.respond = self.success
        self.assertEqual((await self.infer()).status_code, 200)

    async def test_hybrid_dispatches_ordinary_edit_to_one_shot(self):
        await self.start(method="hybrid")
        r = await self.infer()
        self.assertEqual((r.json()["branch"], r.json()["calls"]), ("baseline_v3", 1))
        self.assertEqual((await self.menu())["version"], 1)

    def test_bad_catalog_cannot_start(self):
        (self.temp / "catalog.json").write_text("{}", encoding="utf-8")
        (self.temp / "manifest.json").write_text('{"catalog_sha256":"bad"}', encoding="utf-8")
        with patch("mealweek.inference.OUT", self.temp), self.assertRaises(ValueError):
            read_catalog()
