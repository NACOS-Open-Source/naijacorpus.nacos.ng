import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from publish_hf import collect, read_file  # noqa: E402


def bucket(languages, **files):
    return {"stats.json": json.dumps({"languages": {k: {"translations": n} for k, n in languages.items()}}).encode(),
            "README.md": b"card", "leaderboard.json": b"[]"} | {f"translations-{k}.jsonl": v for k, v in files.items()}


def test_only_translations_and_card_are_published():
    # U+2028 inside a translation is not a line break.
    data = bucket({"yo": 2, "ha": 0}, yo='{"t": "a\u2028b"}\n{"t": "c"}\n'.encode(), ha=b"\n")
    assert set(collect(data.__getitem__)) == {"translations-yo.jsonl", "README.md"}


def test_empty_dataset_publishes_nothing():
    assert collect(bucket({}).__getitem__) == {}


def test_half_updated_bucket_is_refused():
    with pytest.raises(RuntimeError, match="try again"):
        collect(bucket({"yo": 2}, yo=b"{}\n").__getitem__)


def test_missing_file_is_refused():
    with pytest.raises(RuntimeError, match="missing"):
        read_file("x", fetch=lambda path, query=(): b'{"files": []}')
