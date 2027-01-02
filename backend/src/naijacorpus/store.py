"""The storage interface. Core code only ever talks to a Store, never to Appwrite."""

from __future__ import annotations

import threading
from typing import Any, Iterator, Protocol

Row = dict[str, Any]  # always has "id"
Where = list[tuple[str, str, Any]]  # (column, op, value); op is one of = != < <= > >= in


class Exists(Exception):
    """A row with this id is already there."""


class Store(Protocol):
    def get(self, table: str, id: str) -> Row | None: ...
    def create(self, table: str, id: str, data: Row) -> Row: ...  # raises Exists
    def upsert_many(self, table: str, rows: list[Row]) -> None: ...  # full rows, each with "id"
    def update(self, table: str, id: str, data: Row) -> Row: ...
    def increment(self, table: str, id: str, column: str, by: int = 1) -> Row: ...  # atomic
    def find(self, table: str, where: Where = [], order: list[str] = [], limit: int = 100,
             after: str | None = None) -> list[Row]: ...  # order: "col" or "-col"; after: row id to continue from
    def scan(self, table: str, where: Where = [], after: str | None = None,
             older_than: int | None = None) -> Iterator[Row]: ...  # every match, oldest first
    def put_file(self, bucket: str, name: str, data: bytes) -> None: ...  # replaces
    def get_file(self, bucket: str, name: str) -> bytes | None: ...
    def list_files(self, bucket: str) -> list[str]: ...


_OPS = {
    "=": lambda a, b: a == b, "!=": lambda a, b: a != b, "in": lambda a, b: a in b,
    "<": lambda a, b: a is not None and a < b, "<=": lambda a, b: a is not None and a <= b,
    ">": lambda a, b: a is not None and a > b, ">=": lambda a, b: a is not None and a >= b,
}


class MemoryStore:
    """In-memory Store for tests and simulations. Counts row reads and writes the way Appwrite bills them."""

    def __init__(self) -> None:
        self.t: dict[str, dict[str, Row]] = {}
        self.files: dict[tuple[str, str], bytes] = {}
        self.reads = self.writes = 0
        self._lock = threading.RLock()

    def _table(self, name: str) -> dict[str, Row]:
        from .schema import TABLES
        if name not in TABLES:
            raise KeyError(f"unknown table {name}")
        return self.t.setdefault(name, {})

    def _check(self, table: str, data: Row) -> None:
        from .schema import TABLES
        unknown = set(data) - {c[0] for c in TABLES[table]["columns"]} - {"id"}
        if unknown:
            raise KeyError(f"unknown columns in {table}: {unknown}")

    def _require(self, table: str, data: Row) -> None:
        from .schema import TABLES
        missing = [c for c, _, req in TABLES[table]["columns"] if req and data.get(c) is None]
        if missing:
            raise ValueError(f"missing columns in {table}: {missing}")

    def get(self, table, id):
        with self._lock:
            self.reads += 1
            row = self._table(table).get(id)
            return dict(row) if row else None

    def create(self, table, id, data):
        with self._lock:
            self._check(table, data)
            self._require(table, data)
            if len(id) > 36:
                raise ValueError("row id longer than 36 characters")
            t = self._table(table)
            if id in t:
                raise Exists(id)
            self.writes += 1
            t[id] = {**data, "id": id}
            return dict(t[id])

    def upsert_many(self, table, rows):
        with self._lock:
            for r in rows:
                self._check(table, r)
                self._require(table, r)
                self.writes += 1
                self._table(table)[r["id"]] = dict(r)

    def update(self, table, id, data):
        with self._lock:
            self._check(table, data)
            self.writes += 1
            row = self._table(table)[id]
            row.update(data)
            return dict(row)

    def increment(self, table, id, column, by=1):
        with self._lock:
            self.writes += 1
            row = self._table(table)[id]
            row[column] += by
            return dict(row)

    def _match(self, table, where):
        return [r for r in self._table(table).values() if all(_OPS[op](r.get(c), v) for c, op, v in where)]

    def find(self, table, where=[], order=[], limit=100, after=None):
        with self._lock:
            rows = self._match(table, where)
            for key in reversed(order):
                col = key.lstrip("-")
                rows.sort(key=lambda r: r[col], reverse=key.startswith("-"))
            if after is not None:
                ids = [r["id"] for r in rows]
                rows = rows[ids.index(after) + 1:] if after in ids else []
            rows = rows[:limit]
            self.reads += max(1, len(rows))
            return [dict(r) for r in rows]

    def scan(self, table, where=[], after=None, older_than=None):
        while True:
            page = self.find(table, where, [], 100, after)
            for r in page:
                if older_than is not None and r.get("created_at", 0) >= older_than:
                    return
                yield r
            if len(page) < 100:
                return
            after = page[-1]["id"]

    def put_file(self, bucket, name, data):
        self.files[bucket, name] = data

    def get_file(self, bucket, name):
        return self.files.get((bucket, name))

    def list_files(self, bucket):
        return sorted(n for b, n in self.files if b == bucket)
