"""SQLite persistence for isolated demo sessions. Only confirm can change the menu."""

import json
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from mealweek.data import initial_state
from mealweek.engine import Session, canonical, digest


class StoreError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class MenuStore:
    MAX_DRAFTS = 8

    def __init__(self, path: Path, catalog: dict, *, ttl_seconds=3600):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.catalog = catalog
        self.catalog_id = digest(catalog)
        self.ttl_seconds = ttl_seconds
        with self._connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS sessions (
                    sid TEXT PRIMARY KEY, catalog TEXT NOT NULL, expires REAL NOT NULL,
                    state TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS expiry ON sessions(expires);
                CREATE TABLE IF NOT EXISTS drafts (
                    sid TEXT REFERENCES sessions ON DELETE CASCADE,
                    preview TEXT NOT NULL, outcome TEXT NOT NULL, PRIMARY KEY(sid, preview)
                );
                CREATE TABLE IF NOT EXISTS receipts (
                    sid TEXT REFERENCES sessions ON DELETE CASCADE,
                    operation TEXT NOT NULL, preview TEXT NOT NULL, version INTEGER NOT NULL,
                    result TEXT NOT NULL, PRIMARY KEY(sid, operation)
                );
            """)

    @contextmanager
    def _connect(self, *, write=False):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                # Serialize the version check, menu replacement and idempotency receipt.
                db.execute("BEGIN IMMEDIATE")
            yield db

    def create(self, variant: int) -> str:
        token = secrets.token_urlsafe(32)
        state = canonical(initial_state(self.catalog, variant))
        with self._connect(write=True) as db:
            now = time.time()
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?)",
                (digest(token), self.catalog_id, now + self.ttl_seconds, state),
            )
        return token

    def _state(self, db, sid):
        row = db.execute(
            "SELECT state FROM sessions WHERE sid=? AND catalog=? AND expires>?",
            (sid, self.catalog_id, time.time()),
        ).fetchone()
        if not row:
            raise StoreError("unknown_session")
        return json.loads(row[0])

    def read(self, token: str) -> dict:
        with self._connect() as db:
            return self._state(db, digest(token))

    def stage(self, token: str, outcome: dict) -> None:
        # Rebuild the selected command, not necessarily the agent's last attempt.
        # Expensive work, including the model call, stays outside the write transaction.
        state = self.read(token)
        if outcome.get("status") != "preview":
            raise StoreError("invalid_preview")
        if outcome.get("base_version") != state["version"]:
            raise StoreError("conflict")
        expected = Session(state, self.catalog).prepare(outcome.get("command"))
        if canonical(outcome) != canonical(expected):
            raise StoreError("invalid_preview")
        sid = digest(token)
        with self._connect(write=True) as db:
            if self._state(db, sid)["version"] != state["version"]:
                raise StoreError("conflict")
            db.execute(
                "INSERT OR REPLACE INTO drafts VALUES (?, ?, ?)",
                (sid, expected["preview_id"], canonical(expected)),
            )
            db.execute(
                "DELETE FROM drafts WHERE rowid IN (SELECT rowid FROM drafts WHERE sid=? "
                "ORDER BY rowid DESC LIMIT -1 OFFSET ?)",
                (sid, self.MAX_DRAFTS),
            )

    def confirm(self, token: str, preview_id: str, version: int, operation_id: str) -> dict:
        """Only the HTTP confirmation handler may call this after explicit user consent."""
        sid = digest(token)
        with self._connect(write=True) as db:
            state = self._state(db, sid)
            saved = db.execute(
                "SELECT preview, version, result FROM receipts WHERE sid=? AND operation=?",
                (sid, operation_id),
            ).fetchone()
            if saved:
                if saved[:2] != (preview_id, version):
                    raise StoreError("operation_conflict")
                return json.loads(saved[2])
            if state["version"] != version:
                raise StoreError("conflict")
            draft = db.execute(
                "SELECT outcome FROM drafts WHERE sid=? AND preview=?", (sid, preview_id)
            ).fetchone()
            if not draft:
                raise StoreError("unknown_preview")
            session = Session(state, self.catalog)
            session.preview = json.loads(draft[0])
            result = session.confirm(preview_id, version, operation_id, user_confirmed=True)
            if result["status"] != "saved":
                raise StoreError(result["status"])
            db.execute("UPDATE sessions SET state=? WHERE sid=?", (canonical(session.state), sid))
            db.execute("DELETE FROM drafts WHERE sid=?", (sid,))
            db.execute(
                "INSERT INTO receipts VALUES (?, ?, ?, ?, ?)",
                (sid, operation_id, preview_id, version, canonical(result)),
            )
            return result
