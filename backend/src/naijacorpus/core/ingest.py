"""Turn an uploaded file into sentence rows arranged in sets."""

import csv
import hashlib
import itertools
import json
import re

from ..config import MAX_SENTENCES_PER_IMPORT, MAX_WORDS, MIN_WORDS, SET_SIZE
from ..store import Exists, Store
from .text import clean, has_private_data, make_id

TEXT_COLUMNS = ("source_text", "sentence", "text", "english", "en", "source")
BATCH = 100
_UNREADABLE = re.compile("[\ud800-\udfff\ufffd]")
_SENTENCE_END = re.compile(r"""(?:(?<=[.!?…])|(?<=[.!?…]["'”’)]))\s+""")


def _reject(line: int, reason: str, text: str) -> dict:
    return {"line": line, "reason": reason, "text": text}


def _row(line: int, text, extra: dict, rows: list, rejected: list) -> None:
    if not isinstance(text, str):
        rejected.append(_reject(line, "text is missing or not a string", json.dumps(text)))
    elif _UNREADABLE.search(text):
        rejected.append(_reject(line, "not valid UTF-8", text))
    else:
        row = {"line": line, "text": text}
        doc_id = extra.get("doc_id")
        if doc_id not in (None, ""):
            row["doc_id"] = _UNREADABLE.sub("?", str(doc_id))
        try:
            row["sentence_index"] = int(extra.get("sentence_index"))
        except (TypeError, ValueError, OverflowError):
            pass
        rows.append(row)


def _records(lines: list[str], **dialect):
    """(line number, cells or csv.Error). After a bad record, carry on from the next line."""
    first = 0
    while first < len(lines):
        reader = csv.reader((x + "\n" for x in itertools.islice(lines, first, None)), strict=True, **dialect)
        start = first
        try:
            for cells in reader:
                yield start + 1, cells
                start = first + reader.line_num
            return
        except csv.Error as e:
            yield start + 1, e
            first = start + 1


def parse(filename: str, data: bytes) -> tuple[list[dict], list[dict]]:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("jsonl", "csv", "tsv", "txt"):
        raise ValueError(f"Unsupported file type '{filename}'. Use .jsonl, .csv, .tsv or .txt.")
    # Split on newlines only: splitlines() would also break on U+2028 inside a JSON string.
    lines = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    no_column = f"No text column found. Name one of: {', '.join(TEXT_COLUMNS)}."
    rows, rejected = [], []

    if ext == "txt":
        for n, line in enumerate(lines, 1):
            _row(n, line, {}, rows, rejected)
    elif ext == "jsonl":
        objects = found = 0
        for n, line in enumerate(lines, 1):
            try:
                obj = json.loads(line)
            except (ValueError, RecursionError):
                rejected.append(_reject(n, "not valid JSON" if line.strip() else "blank line", line))
                continue
            if not isinstance(obj, dict):
                rejected.append(_reject(n, "not a JSON object", line))
                continue
            objects += 1
            obj = {k.strip().lower(): v for k, v in obj.items()}
            column = next((c for c in TEXT_COLUMNS if c in obj), None)
            if column is None:
                rejected.append(_reject(n, "no text field", line))
                continue
            found += 1
            _row(n, obj[column], obj, rows, rejected)
        if objects and not found:
            raise ValueError(no_column)
    elif lines:
        records = _records(lines, **({"delimiter": "\t", "quoting": csv.QUOTE_NONE} if ext == "tsv" else {}))
        _, header = next(records)
        names = [] if isinstance(header, csv.Error) else [h.strip().lower() for h in header]
        column = next((c for c in TEXT_COLUMNS if c in names), None)
        if column is None:
            raise ValueError(no_column)
        at = names.index(column)
        for n, cells in records:
            if isinstance(cells, csv.Error):
                rejected.append(_reject(n, f"broken row: {cells}", lines[n - 1]))
            elif not cells:
                rejected.append(_reject(n, "blank line", ""))
            elif len(cells) <= at or any(cells[len(names):]):
                # extra cells usually mean an unquoted comma that would silently cut the sentence
                rejected.append(_reject(n, "wrong number of columns", lines[n - 1]))
            else:
                _row(n, cells[at], dict(zip(names, cells)), rows, rejected)
    return rows, rejected


def prepare(rows: list[dict]) -> tuple[list[dict], list[dict], int]:
    sentences, rejected, duplicates, seen = [], [], 0, set()
    for row in rows:
        line, text = row.get("line", 0), clean(row["text"])
        if not text:
            rejected.append(_reject(line, "empty", row["text"]))
            continue
        if has_private_data(text):
            rejected.append(_reject(line, "contains a link, email or phone number", text))
            continue
        pieces = _SENTENCE_END.split(text) if len(text.split()) > MAX_WORDS else [text]
        for piece in pieces:
            words = len(piece.split())
            if not MIN_WORDS <= words <= MAX_WORDS:
                rejected.append(_reject(line, "too short" if words < MIN_WORDS else "too long", piece))
            elif piece.casefold() in seen:
                duplicates += 1
            else:
                seen.add(piece.casefold())
                extra = {k: row[k] for k in ("doc_id", "sentence_index") if k in row}
                sentences.append({"text": piece, "words": words, **extra})
    return sentences, rejected, duplicates


def arrange(sentences: list) -> list:
    n = len(sentences)
    by_length = sorted(range(n), key=lambda i: sentences[i]["words"])
    bands, start = [], 0
    for b in range(SET_SIZE):
        size = n // SET_SIZE + (b < n % SET_SIZE)
        band = sorted(by_length[start:start + size])
        start += size
        shift = size * b // SET_SIZE
        bands.append(band[shift:] + band[:shift])
    return [sentences[band[i]] for i in range(n // SET_SIZE + 1) for band in bands if i < len(band)]


def import_dataset(store: Store, name: str, filename: str, data: bytes, now: int,
                   offset: int = 0, limit: int = MAX_SENTENCES_PER_IMPORT) -> dict:
    rows, bad = parse(filename, data)
    sentences, unfit, duplicates = prepare(rows)
    rejected = sorted(bad + unfit, key=lambda r: r["line"])
    remaining = max(0, len(sentences) - offset - limit)
    chosen = arrange(sentences[offset:offset + limit])
    # Named by content: the same file twice is one dataset, a changed file is a new one.
    dataset_id = make_id("ds", hashlib.sha256(data).hexdigest(), offset)
    counts = {"sentences_n": len(chosen), "sets_n": -(-len(chosen) // SET_SIZE),
              "rejected_n": len(rejected), "duplicates_n": duplicates}
    try:
        dataset = store.create("datasets", dataset_id, {
            "name": name, "source_lang": "en", "status": "importing", "created_at": now, **counts})
    except Exists:
        dataset = store.get("datasets", dataset_id)
    if dataset["status"] != "importing":
        return {**dataset, "remaining": remaining}

    new = [{"id": make_id("s", dataset_id, s["text"].casefold()), "dataset_id": dataset_id,
            "seq": seq, "set_no": seq // SET_SIZE, "reports_n": 0, **s} for seq, s in enumerate(chosen)]
    for i in range(0, len(new), BATCH):
        store.upsert_many("sentences", new[i:i + BATCH])
    if rejected:
        report = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rejected)
        store.put_file("archive", f"rejected-{dataset_id}.jsonl", report.encode("utf-8", "replace"))
    dataset = store.update("datasets", dataset_id, {"status": "ready", **counts})
    return {**dataset, "remaining": remaining}
