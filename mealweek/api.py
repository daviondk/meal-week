"""Local inference API for synthetic profiles. Run with python -m mealweek.api."""

import argparse
import asyncio
import sqlite3
import time
from collections import Counter
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints

from mealweek.inference import Episode, Failure, Provider, examples, read_catalog, version_info
from mealweek.menu_store import MenuStore, StoreError

DB = Path(__file__).resolve().parents[1] / "data/hw4/mealweek.sqlite3"


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Start(Body):
    variant: StrictInt = Field(default=0, ge=0, le=2)


class Query(Body):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Confirmation(Body):
    preview_id: str = Field(pattern=r"^[a-f0-9]{16}$")
    version: StrictInt = Field(ge=1)
    operation_id: UUID
    user_confirmed: StrictBool


def access_token(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> str:
    if not credentials:
        raise HTTPException(401, "Нужен токен сессии.")
    return credentials.credentials


Token = Annotated[str, Depends(access_token)]


def create_app(
    *,
    mode="replay",
    method="agent_v4",
    db=DB,
    limit=4,
    timeout=120,
    local_port=18081,
    catalog=None,
    provider=None,
):
    if method not in {"agent_v4", "hybrid", "baseline_v3"} or not 1 <= limit <= 32:
        raise ValueError("Invalid method or concurrency limit")
    if not 0 < timeout <= 120:
        raise ValueError("Deadline must be positive and at most 120 s")
    catalog = read_catalog() if catalog is None else catalog
    store = MenuStore(db, catalog)
    backend = provider or Provider(mode, catalog, local_port=local_port)
    config = version_info(backend, catalog, method, limit, timeout)
    active = set()
    counts = Counter()

    @asynccontextmanager
    async def lifespan(app):
        yield
        if active:
            await asyncio.gather(*active, return_exceptions=True)
        backend.close()

    app = FastAPI(title="MealWeek", version="1.0", lifespan=lifespan)

    @app.middleware("http")
    async def limit_input(request: Request, call_next):
        if request.method == "POST":
            size = request.headers.get("content-length", "")
            if not size.isdecimal() or len(size) > 9:
                return JSONResponse({"detail": "Нужен Content-Length."}, status_code=411)
            if int(size) > 16384:
                return JSONResponse({"detail": "Слишком большой запрос."}, status_code=413)
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                return JSONResponse({"detail": "Нужен application/json."}, status_code=415)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return JSONResponse({"detail": "Проверьте поля и типы запроса."}, status_code=422)

    @app.exception_handler(StoreError)
    async def store_error(request, exc):
        if exc.code == "unknown_session":
            return JSONResponse({"detail": "Сессия не найдена или истекла."}, status_code=401)
        if exc.code == "invalid_preview":
            return JSONResponse({"detail": "Черновик не прошёл проверку."}, status_code=502)
        return JSONResponse(
            {"detail": "Проверьте версию меню, черновик и номер операции.", "code": exc.code},
            status_code=409,
        )

    @app.exception_handler(sqlite3.Error)
    async def storage_unavailable(request, exc):
        return JSONResponse({"detail": "Хранилище недоступно."}, status_code=503)

    @app.get("/", include_in_schema=False)
    def demo():
        return FileResponse(Path(__file__).with_name("demo.html"))

    @app.get("/healthz")
    async def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def readiness():
        if not backend.ready():
            raise HTTPException(503, "Модель недоступна.")
        return {"status": "ready", **config}

    @app.get("/metrics")
    async def metrics():
        return {"in_flight": len(active), "limit": limit, "inference": dict(counts)}

    @app.get("/v1/examples")
    @cache
    def samples():
        return examples(catalog)

    @app.get("/v1/catalog")
    def get_catalog():
        return catalog

    @app.post("/v1/sessions", status_code=201)
    def create_session(body: Start):
        return {"token": store.create(body.variant)}

    @app.get("/v1/menu")
    def menu(token: Token):
        return store.read(token)

    @app.post("/v1/confirm")
    def confirm(body: Confirmation, token: Token):
        if not body.user_confirmed:
            raise HTTPException(422, "Подтвердите выбранный черновик.")
        return store.confirm(token, body.preview_id, body.version, str(body.operation_id))

    def release(task):
        # A timed-out HTTP request must not free a worker still waiting for the model.
        active.discard(task)
        if not task.cancelled():
            task.exception()

    @app.post("/v1/infer")
    async def infer(body: Query, token: Token):
        started = time.perf_counter()
        episode = Episode(backend, method, started + timeout)
        if len(active) >= limit:
            counts["429"] += 1
            raise HTTPException(429, "Все исполнители заняты.", headers={"Retry-After": "2"})

        def process():
            # Include SQLite reads in the same time and concurrency budget as inference.
            state = store.read(token)
            if time.perf_counter() >= episode.deadline:
                raise Failure(504, "Истекло время чтения меню.")
            result = episode.run(body.text, state, catalog)
            if time.perf_counter() >= episode.deadline:
                raise Failure(504, "Истекло время обработки запроса.")
            if result["outcome"]["status"] == "preview":
                store.stage(token, result["outcome"])
            return result

        task = asyncio.create_task(asyncio.to_thread(process))
        active.add(task)
        task.add_done_callback(release)
        try:
            done, _ = await asyncio.wait({task}, timeout=episode.deadline - time.perf_counter())
            if not done or time.perf_counter() >= episode.deadline:
                raise Failure(504, "Истекло время обработки запроса.")
            result = task.result()
        except Failure as exc:
            counts[str(exc.status)] += 1
            return JSONResponse(
                {
                    "detail": exc.detail,
                    "calls": episode.calls,
                    "llm_ms": round(1000 * episode.llm_seconds, 2),
                },
                status_code=exc.status,
            )
        counts["200"] += 1
        counts[result["outcome"]["status"]] += 1
        return {
            **result,
            "branch": episode.branch,
            "calls": episode.calls,
            "llm_ms": round(1000 * episode.llm_seconds, 2),
            "elapsed_ms": round(1000 * (time.perf_counter() - started), 2),
            "provider": backend.mode,
        }

    return app


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["local", "openrouter", "replay"], default="replay")
    parser.add_argument(
        "--method", choices=["agent_v4", "hybrid", "baseline_v3"], default="agent_v4"
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--local-port", type=int, default=18081)
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--db", type=Path, default=DB)
    args = parser.parse_args()
    app = create_app(
        mode=args.provider,
        method=args.method,
        limit=args.limit,
        local_port=args.local_port,
        db=args.db,
        timeout=args.timeout,
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
