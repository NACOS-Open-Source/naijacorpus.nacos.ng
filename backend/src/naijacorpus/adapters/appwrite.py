"""AppwriteStore: the Store protocol on Appwrite TablesDB and Storage."""

import time
import uuid

import requests
from appwrite.client import Client
from appwrite.exception import AppwriteException
from appwrite.input_file import InputFile
from appwrite.query import Query
from appwrite.services.storage import Storage
from appwrite.services.tables_db import TablesDB

from ..schema import TABLES
from ..store import Exists, MemoryStore

DATABASE_ID = "naijacorpus_v2"
PAGE = 1000
BATCH = 100
MAX_IN = 100  # Appwrite caps the values (and the length) of one query
BACKOFF = (0.5, 1.0, 2.0)

_RANGE = {"<": Query.less_than, "<=": Query.less_than_equal, ">": Query.greater_than, ">=": Query.greater_than_equal}


def _columns(table):
    return {name: required for name, _, required in TABLES[table]["columns"]}  # KeyError: unknown table


def _queries(table, where):
    """Appwrite query strings for a Store filter, or None if nothing can match."""
    columns, out = _columns(table), []
    for column, op, value in where:
        if column == "id":
            attr, nullable = "$id", False
        else:
            attr, nullable = column, not columns[column]
        if op == "=":
            out.append(Query.is_null(attr) if value is None else Query.equal(attr, value))
        elif op == "!=" and value is None:
            out.append(Query.is_not_null(attr))
        elif op == "!=":
            query = Query.not_equal(attr, value)
            # SQL drops NULLs from "!=", MemoryStore keeps them.
            out.append(Query.or_queries([query, Query.is_null(attr)]) if nullable else query)
        elif op == "in":
            values = list(dict.fromkeys(value))
            if not values:
                return None
            if len(values) > MAX_IN or None in values:
                raise ValueError(f"'in' takes 1 to {MAX_IN} non-null values")
            out.append(Query.equal(attr, values))
        else:
            out.append(_RANGE[op](attr, value))
    return out


def _complete(file):
    return file.chunksuploaded >= file.chunkstotal


def _row(row):
    return {**row.data, "id": row.id}


class AppwriteStore:
    def __init__(self, client: Client, database_id: str = DATABASE_ID, sleep=time.sleep):
        self.client, self.db, self.sleep = client, database_id, sleep
        self.tables, self.storage = TablesDB(client), Storage(client)

    def _retry(self, call, server_errors=True):
        """Retry 429, and 5xx when repeating the call cannot change the outcome."""
        for delay in (*BACKOFF, None):
            try:
                return call()
            except AppwriteException as e:
                if delay is None or not (e.code == 429 or (server_errors and (e.code or 0) >= 500)):
                    raise
                self.sleep(delay)

    # --- rows ---

    def get(self, table, id):
        _columns(table)
        try:
            return _row(self._retry(lambda: self.tables.get_row(self.db, table, id)))
        except AppwriteException as e:
            if e.type == "row_not_found":  # a missing table is also a 404 and must stay loud
                return None
            raise

    def create(self, table, id, data):
        data = {k: v for k, v in data.items() if k != "id"}
        maybe_saved = False

        def call():
            nonlocal maybe_saved
            try:
                return self.tables.create_row(self.db, table, id, data)
            except AppwriteException as e:
                maybe_saved = maybe_saved or (e.code or 0) >= 500
                raise

        try:
            return _row(self._retry(call))
        except AppwriteException as e:
            if e.code != 409:
                raise
            # An earlier 5xx may have saved our row. Limit: a concurrent writer sending identical data is
            # indistinguishable, and a lost connection (no status) is not retried, so the caller sees the error.
            if maybe_saved:
                old = self.get(table, id)
                if old and all(old.get(k) == v for k, v in data.items()):
                    return old
            raise Exists(id) from e

    def upsert_many(self, table, rows):
        columns = _columns(table)
        for r in rows:
            if unknown := set(r) - set(columns) - {"id"}:
                raise KeyError(f"unknown columns in {table}: {unknown}")
        # Every column is sent, so a row is replaced as a whole like in MemoryStore.
        payload = [{"$id": r["id"], **{c: r.get(c) for c in columns}} for r in rows]
        for i in range(0, len(payload), BATCH):
            self._retry(lambda: self.tables.upsert_rows(self.db, table, payload[i:i + BATCH]))

    def _change(self, id, call, server_errors=True):
        try:
            return _row(self._retry(call, server_errors))
        except AppwriteException as e:
            if e.type == "row_not_found":
                raise KeyError(id) from e
            raise

    def update(self, table, id, data):
        data = {k: v for k, v in data.items() if k != "id"}
        return self._change(id, lambda: self.tables.update_row(self.db, table, id, data))

    def increment(self, table, id, column, by=1):
        method = self.tables.increment_row_column if by >= 0 else self.tables.decrement_row_column
        # No retry on 5xx: it may already have counted, and counting twice would skip a set.
        return self._change(id, lambda: method(self.db, table, id, column, value=abs(by)), server_errors=False)

    def find(self, table, where=[], order=[], limit=100, after=None):
        filters = _queries(table, where)
        if filters is None:
            return []
        orders = [Query.order_desc(k[1:]) if k.startswith("-") else Query.order_asc(k) for k in order]
        orders.append(Query.order_asc("$sequence"))  # creation order breaks ties
        out = []
        while len(out) < limit:
            size = min(PAGE, limit - len(out))
            queries = [*filters, *orders, Query.limit(size)] + ([Query.cursor_after(after)] if after else [])
            try:
                page = self._retry(lambda: self.tables.list_rows(self.db, table, queries, total=False)).rows
            except AppwriteException as e:
                if e.type == "general_cursor_not_found":
                    break
                raise
            out += map(_row, page)
            if len(page) < size:
                break
            after = page[-1].id
        return out

    scan = MemoryStore.scan  # pages through find() by cursor; identical semantics on purpose

    # --- files ---

    def _files(self, bucket, name=None):
        base = [Query.equal("name", name)] if name else []
        after = []
        while True:
            queries = [*base, Query.limit(BATCH), *after]
            page = self._retry(lambda: self.storage.list_files(bucket, queries, total=False)).files
            yield from page
            if len(page) < BATCH:
                return
            after = [Query.cursor_after(page[-1].id)]

    def put_file(self, bucket, name, data):
        """Upload under a new id first and remove older copies afterwards, so a failure loses nothing."""
        new_id = uuid.uuid4().hex
        data = data or b"\n"  # Appwrite refuses empty files; get_file turns this back into b""
        try:
            self._retry(lambda: self.storage.create_file(bucket, new_id, InputFile.from_bytes(data, name)))
        except AppwriteException as e:
            if e.code != 409:  # 409: an earlier attempt of this upload landed
                raise
        files = list(self._files(bucket, name))
        mine = next((f for f in files if f.id == new_id), None)
        # A retried multi-chunk upload can return without error yet have a hole: never drop the old copy for it.
        if mine is None or not _complete(mine):
            raise AppwriteException(f"upload of {name} is incomplete; older copies were kept")
        for f in files:
            # Only strictly older ones, so two concurrent writers never delete each other's copy.
            if (f.createdat, f.id) < (mine.createdat, mine.id):
                try:
                    self._retry(lambda: self.storage.delete_file(bucket, f.id))
                except AppwriteException as e:
                    if e.code != 404:
                        raise

    def download(self, bucket, file_id) -> bytes:
        # Not Storage.get_file_download: the SDK JSON-decodes any application/json* response, .jsonl included.
        def call():
            r = requests.get(
                f"{self.client._endpoint}/storage/buckets/{bucket}/files/{file_id}/download",
                headers={**self.client.get_headers(), "x-appwrite-project": self.client.get_config("project")},
                allow_redirects=False, timeout=120)
            if r.status_code != 200:
                kind = None
                try:
                    kind = r.json().get("type")
                except ValueError:
                    pass
                raise AppwriteException(r.text, r.status_code, kind)
            return r.content

        return self._retry(call)

    def get_file(self, bucket, name):
        for last_try in (False, True):
            complete = [f for f in self._files(bucket, name) if _complete(f)]
            if not complete:
                return None
            newest = max(complete, key=lambda f: (f.createdat, f.id))
            try:
                data = self.download(bucket, newest.id)
                return b"" if data == b"\n" else data
            except AppwriteException as e:
                if last_try or e.code != 404:  # 404: replaced between list and download
                    raise

    def list_files(self, bucket):
        return sorted({f.name for f in self._files(bucket) if _complete(f)})
