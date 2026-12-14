"""Cross-process DeepSeek allowance. Integers are millionths of a yuan.

Reserve before sending and settle against reported token counts. We count all
inputs as peak uncached tokens; the actual provider bill can be lower. Neither
credentials nor subtitle text are stored in the ledger.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

DEFAULT_LIMIT = 2_000_000
MAX_CENTS = 1_000_000
INPUT_RATE, OUTPUT_RATE = 2, 8


class BudgetError(Exception):
    pass


def estimate(prompt_tokens: int, completion_tokens: int):
    return INPUT_RATE * prompt_tokens + OUTPUT_RATE * completion_tokens


def reservation(payload: dict):
    # UTF-8 byte length plus ample space for the two chat-template wrappers.
    raw = json.dumps(payload["messages"], ensure_ascii=False).encode("utf8")
    return estimate(len(raw) + 512, payload["max_tokens"])


class Budget:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def transaction(self, *, read_only=False):
        try:
            if not read_only:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            new_file = not read_only and not self.path.exists()
            file = self.path.resolve().as_uri() + "?mode=ro" if read_only else self.path
            with closing(sqlite3.connect(file, timeout=2, uri=read_only)) as db, db:
                db.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
                if new_file and db.execute("PRAGMA schema_version").fetchone()[0] == 0:
                    db.execute(
                        "CREATE TABLE totals (id INTEGER PRIMARY KEY, "
                        "spent INTEGER NOT NULL, held INTEGER NOT NULL, cap INTEGER NOT NULL)"
                    )
                    db.execute("INSERT INTO totals VALUES(1, 0, 0, ?)", (DEFAULT_LIMIT,))
                row = db.execute("SELECT spent, held, cap FROM totals WHERE id=1").fetchone()
                if (
                    not row
                    or any(type(value) is not int or value < 0 for value in row)
                    or row[2] > MAX_CENTS * 10_000
                ):
                    raise BudgetError("ledger")
                yield db, row
        except (OSError, sqlite3.Error, OverflowError):
            raise BudgetError("ledger") from None

    def status(self):
        if not self.path.exists():
            return {"spent": 0, "held": 0, "cap": DEFAULT_LIMIT}
        with self.transaction(read_only=True) as (_, row):
            return dict(zip(("spent", "held", "cap"), row, strict=True))

    def set_limit(self, cents):
        if type(cents) is not int or not 0 <= cents <= MAX_CENTS:
            raise BudgetError("limit")
        with self.transaction() as (db, _):
            db.execute("UPDATE totals SET cap=? WHERE id=1", (cents * 10_000,))

    def reserve(self, amount):
        if type(amount) is not int or amount <= 0:
            raise BudgetError("ledger")
        with self.transaction() as (db, _):
            count = db.execute(
                "UPDATE totals SET held=held+? WHERE id=1 AND spent+held+?<=cap",
                (amount, amount),
            ).rowcount
        if not count:
            raise BudgetError("budget")

    def settle(self, reserved, actual):
        if type(reserved) is not int or reserved <= 0 or type(actual) is not int or actual < 0:
            raise BudgetError("ledger")
        with self.transaction() as (db, _):
            count = db.execute(
                "UPDATE totals SET held=held-?, spent=spent+? WHERE id=1 AND held>=?",
                (reserved, actual, reserved),
            ).rowcount
            if not count:
                raise BudgetError("ledger")
