"""AppwriteStore, main.py, setup and deploy, with no network: the real SDK talks to a fake Appwrite on localhost."""

import io
import json
import re
import subprocess
import sys
import tarfile
import threading
import types
from email import message_from_bytes
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import create_autospec
from urllib.parse import parse_qsl, unquote, urlsplit

import pytest
from appwrite.client import Client
from appwrite.exception import AppwriteException

from naijacorpus import main
from naijacorpus.adapters.appwrite import AppwriteStore
from naijacorpus.schema import TABLES
from naijacorpus.store import Exists, MemoryStore

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "infra"), str(ROOT / "scripts")]
import deploy  # noqa: E402
import setup  # noqa: E402

OPS = {"equal": lambda a, v: a in v, "notEqual": lambda a, v: a is not None and a != v[0],  # SQL NULL rules
       "lessThan": lambda a, v: a is not None and a < v[0], "lessThanEqual": lambda a, v: a is not None and a <= v[0],
       "greaterThan": lambda a, v: a is not None and a > v[0], "greaterThanEqual": lambda a, v: a is not None and a >= v[0],
       "isNull": lambda a, v: a is None, "isNotNull": lambda a, v: a is not None}


def match(row, q):
    if q["method"] == "or":
        return any(match(row, x) for x in q["values"])
    return OPS[q["method"]](row.get(q["attribute"]), q.get("values"))


def query(items, queries):
    """Filter, order and page like Appwrite. None means the cursor row is gone."""
    rows = [r for r in items if all(match(r, q) for q in queries
                                    if q["method"] not in ("limit", "cursorAfter", "orderAsc", "orderDesc"))]
    orders = [q for q in queries if q["method"].startswith("order")]
    for q in reversed(orders):
        rows.sort(key=lambda r: r[q["attribute"]], reverse=q["method"] == "orderDesc")
    for q in queries:
        if q["method"] == "cursorAfter":
            cursor = next((r for r in items if r["$id"] == q["values"][0]), None)
            if cursor is None:
                return None

            if not orders:  # default: creation order
                ids_ = [r["$id"] for r in items]
                rows = [r for r in rows if ids_.index(r["$id"]) > ids_.index(cursor["$id"])]
                continue

            def after(r):
                for o in orders:
                    a, b = r[o["attribute"]], cursor[o["attribute"]]
                    if a != b:
                        return (a > b) == (o["method"] == "orderAsc")
                return False

            rows = [r for r in rows if after(r)]
    limit = next((q["values"][0] for q in queries if q["method"] == "limit"), 25)
    return rows[:limit]


class Fake(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.tables, self.files, self.log, self.faults, self.seq = {}, {}, [], [], 0
        self.chunks = 1  # report new uploads as this many chunks, only one of them received

    def next(self):
        self.seq += 1
        return self.seq

    def fail(self, method, pattern, status=500, apply=False, times=1):
        self.faults += [(method, pattern, status, apply)] * times


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, status, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def error(self, status, kind):
        self.reply(status, {"message": kind, "type": kind, "code": status})

    def do_ANY(self):
        s, url = self.server, urlsplit(self.path)
        path = unquote(url.path).removeprefix("/v1")
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        s.log.append((self.command, path))
        assert self.headers["x-appwrite-key"] == "k" and self.headers["x-appwrite-project"] == "p"
        fault = next((f for f in s.faults if f[0] == self.command and re.search(f[1], path)), None)
        if fault:
            s.faults.remove(fault)
            if not fault[3]:
                return self.error(fault[2], "general_server_error")
        status, body, *kind = self.route(path, dict(parse_qsl(url.query)), raw)
        if fault:
            return self.error(fault[2], "general_server_error")
        if status >= 400:
            return self.error(status, body)
        self.reply(status, body, *kind)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_ANY

    def route(self, path, params, raw):
        s, method = self.server, self.command
        queries = [json.loads(v) for k, v in params.items() if k.startswith("queries")]
        is_json = self.headers.get("Content-Type", "").startswith("application/json")
        body = json.loads(raw) if raw and is_json else {}
        if m := re.fullmatch(r"/tablesdb/naijacorpus_v2/tables/(\w+)/rows(?:/([^/]+)(?:/(\w+)/(increment|decrement))?)?", path):
            table, rid, column, how = m.groups()
            if table not in TABLES:
                return 404, "table_not_found"
            rows = s.tables.setdefault(table, {})

            def save(rid, data):
                seq = rows[rid]["$sequence"] if rid in rows else f"{s.next():09}"  # the SDK model wants a string
                rows[rid] = {**{c: None for c, _, _ in TABLES[table]["columns"]}, **rows.get(rid, {}), **data,
                             "$id": rid, "$sequence": seq}
                return rows[rid]

            if rid is None:
                if method == "GET":
                    found = query(list(rows.values()), queries)
                    if found is None:
                        return 400, "general_cursor_not_found"
                    return 200, {"total": 0, "rows": found}
                if method == "POST":
                    if body["rowId"] in rows:
                        return 409, "row_already_exists"
                    return 201, save(body["rowId"], body["data"])
                assert len(body["rows"]) <= 100
                out = [save(r.pop("$id"), r) for r in body["rows"]]
                return 200, {"total": len(out), "rows": out}
            if rid not in rows:
                return 404, "row_not_found"
            if how:
                assert body["value"] >= 0
                return 200, save(rid, {column: rows[rid][column] + body["value"] * (1 if how == "increment" else -1)})
            if method == "PATCH":
                return 200, save(rid, body["data"])
            return 200, rows[rid]
        m = re.fullmatch(r"/storage/buckets/(\w+)/files(?:/(\w+)(/download)?)?", path)
        bucket, fid, download = m.groups()
        files = s.files.setdefault(bucket, {})
        if method == "POST":
            msg = message_from_bytes(b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw,
                                     policy=HTTP)
            parts = {p.get_param("name", header="content-disposition"): p for p in msg.iter_parts()}
            new = parts["fileId"].get_payload(decode=True).decode()
            assert len(new) <= 36
            if new in files:
                return 409, "storage_file_already_exists"
            data = parts["file"].get_payload(decode=True) or b""
            if not data:
                return 400, "storage_file_empty"
            files[new] = ({"$id": new, "name": parts["file"].get_filename(), "$createdAt": f"{s.next():09}",
                           "chunksTotal": s.chunks, "chunksUploaded": 1}, data)
            return 201, files[new][0]
        if fid is None:
            found = query([f for f, _ in files.values()], queries)
            return 200, {"total": 0, "files": found}
        if fid not in files:
            return 404, "storage_file_not_found"
        if method == "DELETE":
            del files[fid]
            return 204, b"", "text/plain"
        assert download
        # What makes the SDK's own download unusable: JSON content types, .jsonl included.
        return 200, files[fid][1], "application/json"


@pytest.fixture
def fake():
    server = Fake()
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def remote(fake):
    client = Client().set_endpoint(f"http://127.0.0.1:{fake.server_port}/v1").set_project("p").set_key("k")
    return AppwriteStore(client, sleep=lambda _: None)


@pytest.fixture(params=["memory", "appwrite"])
def store(request):
    return MemoryStore() if request.param == "memory" else remote(request.getfixturevalue("fake"))


def lang(i, **extra):
    return {"name": f"n{i % 3}", "created_at": i, **extra}


def ids(rows):
    return [r["id"] for r in rows]


def test_rows(store):
    assert store.get("languages", "a") is None
    assert store.create("languages", "a", lang(1))["name"] == "n1"
    with pytest.raises(Exists):
        store.create("languages", "a", lang(2))
    assert store.update("languages", "a", {"name": "x"})["name"] == "x"
    with pytest.raises(KeyError):
        store.update("languages", "nope", {"name": "x"})
    assert store.increment("languages", "a", "created_at", 5)["created_at"] == 6
    assert store.increment("languages", "a", "created_at", -2)["created_at"] == 4
    store.upsert_many("languages", [{"id": "a", **lang(9)}, {"id": "b", **lang(10, parent_id="a")}])
    assert store.get("languages", "a")["name"] == "n0" and store.get("languages", "b")["parent_id"] == "a"
    with pytest.raises(KeyError):
        store.upsert_many("languages", [{"id": "c", "nmae": 1, **lang(1)}])
    with pytest.raises(KeyError):
        store.get("nope", "a")


def test_find_and_scan(store):
    store.upsert_many("languages", [{"id": f"l{i:03}", **lang(i, **({"parent_id": "p"} if i % 2 else {}))}
                                    for i in range(250)])
    every = [f"l{i:03}" for i in range(250)]
    assert ids(store.scan("languages")) == every
    assert ids(store.find("languages")) == every[:100]
    assert ids(store.find("languages", limit=2000)) == every
    assert ids(store.find("languages", [("id", "=", "l007")])) == ["l007"]
    assert ids(store.find("languages", [("id", "in", ["l009", "l003", "zz"])])) == ["l003", "l009"]
    assert store.find("languages", [("id", "in", [])]) == []
    for op, value, n in [("<", 10, 10), ("<=", 10, 11), (">", 240, 9), (">=", 240, 10), ("!=", 0, 249)]:
        assert len(store.find("languages", [("created_at", op, value)], limit=300)) == n, op
    assert len(store.find("languages", [("parent_id", "=", None)], limit=300)) == 125
    assert len(store.find("languages", [("parent_id", "!=", None)], limit=300)) == 125
    assert len(store.find("languages", [("parent_id", "!=", "p")], limit=300)) == 125  # NULLs are "not p"
    # Ties stay in creation order, across cursor pages too.
    expected = sorted(range(250), key=lambda i: (-(i % 3), i))
    order = ["-name", "created_at"]
    first = store.find("languages", [], order, 60)
    rest = store.find("languages", [], order, 300, after=first[-1]["id"])
    assert ids(first + rest) == [f"l{i:03}" for i in expected]
    assert ids(store.find("languages", [], ["-name"], 5)) == ["l002", "l005", "l008", "l011", "l014"]
    assert store.find("languages", after="gone") == []
    assert ids(store.scan("languages", older_than=130)) == every[:130]
    assert ids(store.scan("languages", [("name", "=", "n0")], after="l240")) == ["l243", "l246", "l249"]


def test_files(store):
    assert store.get_file("archive", "x.json") is None
    long_name = "checks-" + "a" * 32 + "-0.jsonl"
    payloads = {long_name: b'{"a":1}\n{"a":2}\n', "x.json": b'{ "b" : "\xe1\xbb\x8d" }', "empty.jsonl": b""}
    for name, data in payloads.items():
        store.put_file("archive", name, b"old")
        store.put_file("archive", name, data)
        assert store.get_file("archive", name) == data
    for i in range(110):
        store.put_file("archive", f"f{i:03}.json", b"1")
    assert store.list_files("archive") == sorted([*payloads, *(f"f{i:03}.json" for i in range(110))])
    assert store.list_files("dataset") == []


def test_put_file_keeps_the_old_copy_when_the_upload_fails(fake):
    store = remote(fake)
    store.put_file("archive", "a.json", b"1")
    fake.fail("POST", "files", times=4)
    with pytest.raises(AppwriteException):
        store.put_file("archive", "a.json", b"2")
    assert store.get_file("archive", "a.json") == b"1"
    fake.fail("POST", "files", apply=True)  # saved, reply lost: the retry sees 409
    store.put_file("archive", "a.json", b"3")
    assert store.get_file("archive", "a.json") == b"3" and len(fake.files["archive"]) == 1


def test_incomplete_upload_never_replaces_a_good_file(fake):
    store = remote(fake)
    store.put_file("archive", "a.json", b"1")
    fake.chunks = 2
    with pytest.raises(AppwriteException, match="incomplete"):
        store.put_file("archive", "a.json", b"2")
    assert store.list_files("archive") == ["a.json"]
    assert store.get_file("archive", "a.json") == b"1"


def test_retries(fake):
    store = remote(fake)
    fake.fail("POST", "rows", apply=True)
    assert store.create("languages", "a", lang(1))["id"] == "a"  # not misreported as Exists
    fake.fail("POST", "rows", apply=False)
    assert store.create("languages", "b", lang(1))["id"] == "b"
    fake.fail("POST", "rows")  # a 5xx, then a row that is genuinely someone else's
    with pytest.raises(Exists):
        store.create("languages", "a", lang(2))
    fake.fail("GET", "rows", status=429, times=2)
    assert store.get("languages", "a")["created_at"] == 1
    fake.fail("PATCH", "increment", status=429)
    assert store.increment("languages", "a", "created_at")["created_at"] == 2
    fake.fail("PATCH", "increment", apply=True)
    with pytest.raises(AppwriteException):
        store.increment("languages", "a", "created_at")
    assert store.get("languages", "a")["created_at"] == 3  # counted once
    fake.log.clear()
    fake.fail("GET", "rows", times=9)
    with pytest.raises(AppwriteException):
        store.get("languages", "a")
    assert len(fake.log) == 4


def context(body="", headers=None, **req):
    logs, errors = [], []
    return types.SimpleNamespace(
        req=types.SimpleNamespace(headers={"x-appwrite-key": "k", **(headers or {})}, method="GET", path="/next",
                                  query_string="", body_text=body, **req),
        res=types.SimpleNamespace(json=lambda obj, status=200, headers=None: (status, obj)),
        log=logs.append, error=errors.append, errors=errors)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("APPWRITE_FUNCTION_API_ENDPOINT", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("APPWRITE_FUNCTION_PROJECT_ID", "p")


def test_api_entrypoint(env, monkeypatch):
    seen = []

    def handle(store, user_id, email_verified, method, path, body, now, rng):
        seen.append((user_id, method, path, body))
        if path == "/boom":
            raise RuntimeError("secret detail")
        return 201, {"ok": True}

    monkeypatch.setitem(sys.modules, "naijacorpus.api", types.SimpleNamespace(handle=handle))
    monkeypatch.setattr("naijacorpus.api", sys.modules["naijacorpus.api"], raising=False)
    assert main.api(context(headers={"x-appwrite-user-id": ""}))[0] == 401 and not seen
    user = {"x-appwrite-user-id": "u1"}
    c = context(headers=user)
    c.req.query_string = "language=ig&mode=check"
    assert main.api(c) == (201, {"ok": True})
    assert seen[-1] == ("u1", "GET", "/next?language=ig&mode=check", {})
    main.api(context("not json", user))
    assert seen[-1][3] is None
    c = context(headers=user)
    c.req.path = "/boom"
    status, body = main.api(c)
    assert status == 500 and "secret" not in json.dumps(body) and "secret detail" in c.errors[0]


def test_ingest_loops_until_nothing_remains(env, monkeypatch):
    offsets = []

    def import_dataset(store, name, filename, data, now, offset=0):
        offsets.append((name, filename, data, offset))
        return {"remaining": 0 if offset else 7}

    monkeypatch.setitem(sys.modules, "naijacorpus.core.ingest", types.SimpleNamespace(import_dataset=import_dataset))
    monkeypatch.setattr("naijacorpus.core.ingest", sys.modules["naijacorpus.core.ingest"], raising=False)
    monkeypatch.setattr(AppwriteStore, "download", lambda self, bucket, fid: b"data")
    c = context(body_json={"$id": "f1", "name": "news.v2.csv", "bucketId": "uploads"})
    assert main.ingest(c)[0] == 200
    assert [o[3] for o in offsets] == [0, main.MAX_SENTENCES_PER_IMPORT] and offsets[0][:3] == ("news.v2", "news.v2.csv", b"data")


def test_ingest_real_import_through_the_adapter(env, fake, monkeypatch):
    store = remote(fake)
    monkeypatch.setattr(main, "_client", lambda context: store.client)
    monkeypatch.setattr(main, "AppwriteStore", lambda client: store)
    store.put_file("uploads", "news.txt", b"The market opens early.\nShe sells yams by the river.\nshort\n")
    (file_id,) = fake.files["uploads"]
    event = {"$id": file_id, "name": "news.txt", "bucketId": "uploads", "chunksTotal": 1, "chunksUploaded": 1}
    assert main.ingest(context(body_json={**event, "chunksTotal": 2}))[1] == {"skipped": "not a complete upload"}
    status, out = main.ingest(context(body_json=event))
    assert status == 200 and [(d["status"], d["remaining"], d["sentences_n"]) for d in out["datasets"]] == [("ready", 0, 2)]
    assert len(fake.tables["sentences"]) == 2
    assert [n for n in store.list_files("archive") if n.startswith("rejected-")]


def services(monkeypatch, **existing):
    from appwrite.services.functions import Functions
    from appwrite.services.storage import Storage
    from appwrite.services.tables_db import TablesDB

    # autospec: a wrong method name or argument fails here
    mocks = {c.__name__: create_autospec(c, instance=True) for c in (TablesDB, Storage, Functions)}
    for name, mock in mocks.items():
        monkeypatch.setattr(setup, name, lambda client, mock=mock: mock)
    tables, storage, functions = mocks["TablesDB"], mocks["Storage"], mocks["Functions"]
    made = {"db": {}, "table": {}, "bucket": dict(existing), "function": {}, "column": {}, "index": {}}

    def get(kind, key):
        if key not in made[kind]:
            raise AppwriteException("missing", 404)
        return made[kind][key]

    ns = types.SimpleNamespace
    tables.get.side_effect = lambda db: get("db", db)
    tables.create.side_effect = lambda db, name: made["db"].update({db: True})
    tables.get_table.side_effect = lambda db, t: get("table", t)
    tables.create_table.side_effect = lambda db, t, name, permissions, row_security: made["table"].update(
        {t: ns(permissions=permissions, rowsecurity=row_security)})
    for create in ("create_varchar_column", "create_text_column", "create_integer_column", "create_float_column",
                   "create_boolean_column"):
        def add(db, table, key, *a, array=False, create=create):
            required = a[1] if create == "create_varchar_column" else a[0]
            made["column"].setdefault(table, []).append(ns(key=key, required=required, array=array, status="available"))
        getattr(tables, create).side_effect = add
    tables.list_columns.side_effect = lambda db, t, q: ns(columns=list(made["column"].get(t, [])))
    tables.create_index.side_effect = lambda db, t, key, kind, cols: made["index"].setdefault(t, []).append(
        ns(key=key, columns=cols, status="available"))
    tables.list_indexes.side_effect = lambda db, t, q: ns(indexes=list(made["index"].get(t, [])))
    storage.get_bucket.side_effect = lambda b: get("bucket", b)
    storage.create_bucket.side_effect = lambda b, name, permissions, file_security, allowed_file_extensions: made[
        "bucket"].update({b: ns(name=name, permissions=permissions, filesecurity=file_security,
                                allowedfileextensions=allowed_file_extensions)})
    functions.get.side_effect = lambda f: get("function", f)
    functions.create.side_effect = lambda f, name, runtime, **kw: made["function"].update(
        {f: ns(name=name, runtime=runtime.value, execute=kw["execute"], events=kw["events"], interval=kw["interval"],
               timeout=kw["timeout"], scopes=[x.value for x in kw["scopes"]])})
    return tables, storage, functions, made


def test_setup(monkeypatch):
    tables, storage, functions, made = services(monkeypatch)
    setup.setup(None)
    assert tables.create_table.call_count == len(TABLES)
    assert all(c.kwargs == {"permissions": [], "row_security": False} for c in tables.create_table.call_args_list)
    assert tables.create_index.call_count == sum(len(t["indexes"]) for t in TABLES.values())
    public = {c.args[0] for c in storage.create_bucket.call_args_list if c.kwargs["permissions"]}
    assert public == {"dataset"}
    assert {c.args[0]: c.kwargs["execute"] for c in functions.create.call_args_list} == {"api": ["users"], "ingest": [], "score": []}


def test_setup_rerun_creates_nothing_and_resumes_a_half_built_table(monkeypatch):
    tables, storage, functions, made = services(monkeypatch)
    setup.setup(None)
    creates = [m for mock in (tables, storage, functions) for name in dir(mock) if name.startswith("create")
               for m in [getattr(mock, name)]]
    for m in creates:
        m.reset_mock()
    setup.setup(None)
    assert not [m for m in creates if m.called]
    lost_column, lost_index = made["column"]["claims"].pop(), made["index"]["claims"].pop()
    setup.setup(None)
    assert tables.create_index.call_count == 1 and sum(m.call_count for m in creates) == 2
    assert made["column"]["claims"][-1].key == lost_column.key and made["index"]["claims"][-1].key == lost_index.key


def test_setup_stops_on_a_foreign_bucket_before_creating_anything(monkeypatch):
    foreign = types.SimpleNamespace(name="old uploads", permissions=['read("any")'], filesecurity=False,
                                    allowedfileextensions=[])
    tables, storage, functions, _ = services(monkeypatch, uploads=foreign)
    with pytest.raises(SystemExit, match="STOP: bucket"):
        setup.setup(None)
    assert not tables.create_table.called and not storage.create_bucket.called and not functions.create.called


def test_dry_run_and_missing_project(monkeypatch, capsys):
    monkeypatch.setattr("socket.socket.connect", lambda *a: pytest.fail("network"))
    monkeypatch.delenv("APPWRITE_PROJECT_ID", raising=False)
    for module in (setup, deploy):
        with pytest.raises(SystemExit):
            module.main([])
    monkeypatch.setenv("APPWRITE_PROJECT_ID", "p")
    setup.main(["--dry-run"])
    deploy.main(["--dry-run"])
    out = capsys.readouterr().out
    assert "table translations" in out and "naijacorpus/main.py" in out
    with pytest.raises(SystemExit):
        setup.main(["--dryrun"])


@pytest.mark.parametrize("name", list(setup.FUNCTIONS))
def test_package_imports_in_the_runtime_layout(tmp_path, name):
    with tarfile.open(fileobj=io.BytesIO(deploy.package(name))) as tar:
        tar.extractall(tmp_path / "function", filter="data")
    code = ("import sys; sys.path.insert(0, '.'); sys.path = [p for p in sys.path if 'naijacorpus-backend/src' not in p]\n"
            "sys.meta_path = [f for f in sys.meta_path if 'Editable' not in repr(f)]\n"
            "import function.entry as e, naijacorpus\n"
            f"assert e.main.__name__ == {name!r}; print(naijacorpus.__file__)")
    run = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, check=True)
    assert run.stdout.startswith(str(tmp_path))
