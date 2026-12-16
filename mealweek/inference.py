"""MealWeek serving adapters. Each episode has its own budget and recording cursor."""

import hashlib
import json
import math
import os
import time
from pathlib import Path

import httpx

from mealweek.data import OUT, initial_state
from mealweek.engine import digest
from mealweek.hybrid import route
from mealweek.llm import MODEL
from mealweek.workflow import agent_policy, run_workflow
from mealweek.workflow_data import build_cases
from mealweek.workflow_holdout import build_holdout

RECORDS = Path(__file__).resolve().parents[1] / "reports/hw3/workflow/followup"
LOCAL_MODEL = "Qwen3-4B-Q4_K_M"
MAX_CALLS = 6


def read_catalog():
    try:
        catalog = json.loads((OUT / "catalog.json").read_text(encoding="utf-8"))
        manifest = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise RuntimeError("Run uv run --locked python scripts/run_hw3.py --prepare") from e
    if digest(catalog) != manifest["catalog_sha256"]:
        raise ValueError("Catalog checksum mismatch")
    return catalog


def examples(catalog):
    # Reuse the public fixtures for the demo only. Never pass labels to the runner.
    profiles = [initial_state(catalog, i) for i in range(3)]
    cases = build_cases(catalog, "test") + build_holdout(catalog)
    return [
        {
            "id": c["id"],
            "category": c["category"],
            "text": c["public"]["text"],
            "variant": profiles.index(c["public"]["state"]),
        }
        for c in cases
        if c["id"] in {"T01", "T08", "T09", "T23", "T29", "H07", "H11", "H14"}
    ]


class Failure(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class Provider:
    """Preload recordings or use an explicitly configured model. Never switch silently."""

    def __init__(self, mode, catalog, *, local_port=18081):
        self.mode = mode
        self.model = LOCAL_MODEL if mode == "local" else MODEL
        self.http = None
        if mode == "replay":
            spec = json.loads((RECORDS / "protocol.json").read_text(encoding="utf-8"))
            if spec["catalog_hash"] != digest(catalog):
                raise ValueError("Replay requires the HW3 catalog")
            self.prompts = spec["method_prompts"]
            self.records = {}
            with (RECORDS / "predictions.jsonl").open(encoding="utf-8") as f:
                for line in f:
                    row = json.loads(line)
                    self.records[row["method"], row["input_sha256"]] = row["calls"]
            return
        if mode == "local":
            base = f"http://127.0.0.1:{local_port}"
            self.url = base + "/v1/chat/completions"
            self.health = base + "/health"
            headers = {}
        elif mode == "openrouter":
            key = os.getenv("OPENROUTER_API_KEY")
            if not key:
                raise ValueError("Set OPENROUTER_API_KEY for openrouter mode")
            self.url = "https://openrouter.ai/api/v1/chat/completions"
            headers = {"Authorization": f"Bearer {key}"}
        else:
            raise ValueError("Unknown provider")
        self.http = httpx.Client(headers=headers, trust_env=False)

    def close(self):
        if self.http:
            self.http.close()

    def ready(self):
        if self.mode != "local":
            return True
        try:
            return self.http.get(self.health, timeout=1).is_success
        except httpx.HTTPError:
            return False

    def complete(self, messages, tools, method, step, remaining):
        if self.mode == "replay":
            fingerprint = hashlib.sha256(messages[1]["content"].encode()).hexdigest()
            calls = self.records.get((method, fingerprint))
            if not calls:
                raise Failure(422, "Для повтора выберите готовый пример с исходным меню.")
            if messages[0]["content"] != self.prompts[method] or step >= len(calls):
                raise Failure(502, "Запись несовместима с текущей версией.")
            return calls[step]["response"]

        payload = dict(
            model=self.model, messages=messages, tools=tools, temperature=0, max_tokens=1200
        )
        if self.mode == "local":
            payload.update(
                parallel_tool_calls=False, chat_template_kwargs={"enable_thinking": False}
            )
        else:
            payload["reasoning"] = {"enabled": False}
        if len(tools) == 1:
            payload["tool_choice"] = {"type": "function", "function": {"name": "prepare"}}
        try:
            response = self.http.post(self.url, json=payload, timeout=remaining)
            if response.status_code in {429, 503}:
                raise Failure(503, "Модель перегружена. Повторите запрос позже.")
            response.raise_for_status()
            value = response.json()
            if not isinstance(value, dict) or not isinstance(value.get("choices"), list):
                raise ValueError("Unexpected response")
            usage = value.get("usage", {})
            if not isinstance(usage, dict):
                raise ValueError("Unexpected usage")
            for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cost"):
                item = usage.get(key)
                if item is not None and (
                    type(item) not in (int, float) or not 0 <= item < math.inf
                ):
                    raise ValueError("Invalid usage counter")
            return value
        except httpx.TimeoutException as e:
            raise Failure(504, "Истекло время ожидания модели.") from e
        except (httpx.HTTPError, ValueError) as e:
            raise Failure(502, "Нет корректного ответа модели.") from e


class Episode:
    """The worker cannot persist changes, even if it finishes after the HTTP deadline."""

    def __init__(self, provider, method, deadline):
        self.provider = provider
        self.method = method
        self.deadline = deadline
        self.calls = 0
        self.llm_seconds = 0.0

    def complete(self, messages, tools):
        start = time.perf_counter()
        remaining = self.deadline - start
        if remaining <= 0:
            raise Failure(504, "Истекло время обработки запроса.")
        step = self.calls
        self.calls += 1
        try:
            response = self.provider.complete(messages, tools, self.branch, step, remaining)
        finally:
            elapsed = time.perf_counter() - start
            if self.provider.mode != "replay":
                self.llm_seconds += elapsed
        return {"response": response, "seconds": elapsed}

    def run(self, text, state, catalog):
        self.branch = route(text) if self.method == "hybrid" else self.method
        public = {"text": text, "state": state}
        pred = run_workflow(public, catalog, self, self.branch, MAX_CALLS)
        if pred["error"] == "call_budget_exhausted":
            raise Failure(502, "Агент не завершил задачу за шесть вызовов.")
        if pred["error"] or not pred["finished"] or not pred["state_unchanged"]:
            raise Failure(502, "Не удалось получить проверенный результат.")
        return {k: pred[k] for k in ("outcome", "text", "command", "usage")}


def version_info(provider, catalog, method, limit, timeout):
    return {
        "provider": provider.mode,
        "model": provider.model,
        "method": method,
        "limit": limit,
        "timeout_seconds": timeout,
        "max_calls": MAX_CALLS,
        "catalog_sha256": digest(catalog),
        "agent_prompt_sha256": digest(agent_policy(MAX_CALLS, with_inspect=False)),
    }
