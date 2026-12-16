"""Persistence, concurrency and ownership checks with no network or data downloads."""

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from test_engine import fixture

from mealweek.engine import MEALS, Session
from mealweek.menu_store import MenuStore, StoreError


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.catalog, _ = fixture()
        recipes = self.catalog["recipes"]
        for meal, prefix in zip(MEALS, "bld", strict=True):
            recipes[prefix + "0"] = recipes.pop(meal)
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "menu.db"
        self.store = MenuStore(self.path, self.catalog)
        self.token = self.store.create(0)
        self.original = self.store.read(self.token)
        self.draft = self.prepare(1)
        self.args = (self.token, self.draft["preview_id"], 1, "op")

    def prepare(self, day, meal="breakfast"):
        command = {"action": "edit", "day": day, "meal": meal, "taste": "sweet"}
        return Session(self.original, self.catalog).prepare(command)

    def test_expired_or_different_catalog_session_is_not_readable(self):
        other = MenuStore(self.path, {**self.catalog, "revision": 2})
        with self.assertRaisesRegex(StoreError, "unknown_session"):
            other.read(self.token)
        with patch("mealweek.menu_store.time.time", return_value=100):
            expiring = self.store.create(0)
            self.store.stage(expiring, self.draft)
        with patch("mealweek.menu_store.time.time", return_value=3700):
            with self.assertRaisesRegex(StoreError, "unknown_session"):
                self.store.confirm(expiring, *self.args[1:])
            self.store.create(0)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0], 0)
            self.assertNotIn((self.token,), db.execute("SELECT sid FROM sessions").fetchall())

    def test_foreign_draft_and_tampered_shopping_are_rejected(self):
        self.store.stage(self.token, self.draft)
        other = self.store.create(0)
        with self.assertRaisesRegex(StoreError, "unknown_preview"):
            self.store.confirm(other, *self.args[1:])
        with self.assertRaisesRegex(StoreError, "invalid_preview"):
            self.store.stage(other, {**self.draft, "shopping": {}})
        self.assertEqual(self.store.read(other), self.original)

    def test_only_selected_draft_is_applied_and_old_results_cannot_overwrite(self):
        self.store.stage(self.token, self.draft)
        other = self.prepare(2)
        self.store.stage(self.token, other)
        self.assertEqual(self.store.read(self.token), self.original)
        saved = self.store.confirm(*self.args)
        self.assertEqual(saved, {"status": "saved", "version": 2})
        restarted = MenuStore(self.path, self.catalog)
        self.assertEqual(restarted.confirm(*self.args), saved)
        with self.assertRaisesRegex(StoreError, "operation_conflict"):
            restarted.confirm(self.token, other["preview_id"], 1, "op")
        with self.assertRaisesRegex(StoreError, "conflict"):
            restarted.confirm(self.token, other["preview_id"], 1, "another")
        with self.assertRaisesRegex(StoreError, "conflict"):
            restarted.stage(self.token, other)
        state = restarted.read(self.token)
        self.assertEqual(state["plan"], self.draft["plan"])
        self.assertEqual(state["shopping"], self.draft["shopping"])
        self.assertEqual(state["version"], 2)

    def test_recent_drafts_are_bounded_and_repeated_staging_is_safe(self):
        for day in range(1, 8):
            self.store.stage(self.token, self.prepare(day))
        for day in (1, 2):
            latest = self.prepare(day, "lunch")
            self.store.stage(self.token, latest)
        with self.assertRaisesRegex(StoreError, "unknown_preview"):
            self.store.confirm(*self.args)
        for _ in range(10):
            self.store.stage(self.token, latest)
        self.store.confirm(self.token, latest["preview_id"], 1, "op")

    def test_parallel_retries_commit_only_once(self):
        self.store.stage(self.token, self.draft)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.store.confirm(*self.args), range(8)))
        self.assertEqual(results, [{"status": "saved", "version": 2}] * 8)
        self.assertEqual(self.store.read(self.token)["version"], 2)

    def test_receipt_failure_rolls_back_state_and_preserves_pending_draft(self):
        self.store.stage(self.token, self.draft)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                "CREATE TRIGGER fail BEFORE INSERT ON receipts "
                "BEGIN SELECT RAISE(ABORT, 'receipt unavailable'); END"
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "receipt unavailable"):
                self.store.confirm(*self.args)
            db.execute("DROP TRIGGER fail")
        self.assertEqual(self.store.read(self.token), self.original)
        self.assertEqual(self.store.confirm(*self.args)["version"], 2)
