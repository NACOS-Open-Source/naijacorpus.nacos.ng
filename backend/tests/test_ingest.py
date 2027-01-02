import json

import pytest

from naijacorpus.core.ingest import arrange, import_dataset, parse, prepare
from naijacorpus.store import MemoryStore


def test_parse_formats_and_bad_lines():
    rows, bad = parse("a.jsonl", b'\xef\xbb\xbf{"Text":"one two","doc_id":7,"sentence_index":"3"}\nnope\n\n'
                                 b'[1]\n{"x":1}\n{"text":5}\n{"text":"a \\ud800"}\n{"text":"\xff b"}\n'
                                 b'{"text":"u\xe2\x80\xa8v"}\n')
    assert rows[0] == {"line": 1, "text": "one two", "doc_id": "7", "sentence_index": 3}
    assert [r["line"] for r in rows] == [1, 9]
    assert [r["line"] for r in bad] == [2, 3, 4, 5, 6, 7, 8]

    rows, bad = parse("a.CSV", b'id,english,text\n1,no,"multi\nline"\n2,x,"stray\n3,y,fine here\n4,z,cut,off\n5\n')
    assert [r["text"] for r in rows] == ["multi\nline", "fine here"]
    assert [r["line"] for r in bad] == [4, 6, 7]

    assert parse("a.tsv", b'sentence\n"quoted here\nnext one\n')[0][0]["text"] == '"quoted here'
    assert [r["text"] for r in parse("a.txt", b"x y\r\nz w\r\n")[0]] == ["x y", "z w"]
    assert parse("a.csv", b"") == ([], [])


@pytest.mark.parametrize("name,data", [("a.pdf", b"x"), ("a.csv", b"foo,bar\n1,2\n"), ("a.jsonl", b'{"foo":1}\n')])
def test_parse_refuses(name, data):
    with pytest.raises(ValueError):
        parse(name, data)


def test_prepare_accounts_for_everything():
    long = "This part is fine. " + " ".join(["w"] * 41) + ". Also fine here."
    texts = ["Hello there", "hello  THERE", "solo", "  ", "mail me a@b.com now", long]
    sentences, bad, duplicates = prepare([{"line": i, "text": t} for i, t in enumerate(texts)])
    assert [s["text"] for s in sentences] == ["Hello there", "This part is fine.", "Also fine here."]
    assert duplicates == 1
    assert [r["line"] for r in bad] == [2, 3, 4, 5]


@pytest.mark.parametrize("n", range(13))
def test_arrange_loses_nothing(n):
    items = [{"words": 2 + i * 7 % 11, "i": i} for i in range(n)]
    assert sorted(s["i"] for s in arrange(items)) == list(range(n))


def test_arrange_mixes_lengths():
    items = [{"words": w} for w in [2] * 3 + [10] * 3 + [30] * 3]
    out = arrange(items)
    for k in range(0, 9, 3):
        assert [s["words"] for s in out[k:k + 3]] == [2, 10, 30]


def test_import_is_restartable_and_reports_remaining():
    data = "".join(json.dumps({"text": f"sentence number {i}"}) + "\n" for i in range(250)).encode() + b"bad\n"

    class Crash(MemoryStore):
        calls = 0

        def upsert_many(self, table, rows):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError
            super().upsert_many(table, rows)

    store = Crash()
    with pytest.raises(RuntimeError):
        import_dataset(store, "d", "d.jsonl", data, now=1, limit=230)
    result = import_dataset(store, "d", "d.jsonl", data, now=2, limit=230)
    assert (result["status"], result["sentences_n"], result["sets_n"], result["remaining"]) == ("ready", 230, 77, 20)
    assert (result["rejected_n"], result["created_at"]) == (1, 1)
    assert len(store.t["sentences"]) == 230
    assert store.get_file("archive", f"rejected-{result['id']}.jsonl")
    writes = store.writes
    assert import_dataset(store, "d", "d.jsonl", data, now=3, limit=230)["remaining"] == 20
    assert store.writes == writes
    rest = import_dataset(store, "d", "d.jsonl", data, now=3, offset=230)
    assert (rest["sentences_n"], rest["remaining"]) == (20, 0)
    assert len(store.t["sentences"]) == 250


def test_same_name_with_new_content_is_a_new_dataset():
    store = MemoryStore()
    a = import_dataset(store, "d", "d.txt", b"The goat is big.", 1)
    assert import_dataset(store, "other", "d.txt", b"The goat is big.", 2)["id"] == a["id"]
    b = import_dataset(store, "d", "d.txt", b"The goat is small.", 3)
    assert b["id"] != a["id"] and len(store.t["sentences"]) == 2
