"""Export: PROC -> PROC_DISTR.

Strips contributor identities and internal ids, keeping only fields allowed by
schemas/proc_distr.schema.json, so the output is safe for GitHub / Hugging Face.
"""

from __future__ import annotations

import json
import sys
from typing import Iterable, Optional

# Exactly the fields allowed by proc_distr.schema.json; record-level fields
# come from the PROC record, translation-level from the candidate translation.

_MIN_CONFIDENCE = 0.5  # contested translations are excluded from the public set


def to_distr_record(proc_record: dict, translation: dict) -> Optional[dict]:
    """Project one candidate translation to a public record, or None to skip."""
    tier = translation.get("accuracy_tier", "unverified")
    if tier in ("contested", "unverified"):
        return None
    if translation.get("agreement_ratio", 0) < _MIN_CONFIDENCE:
        return None
    out = {
        "doc_id": proc_record.get("doc_id"),
        "sentence_index": proc_record.get("sentence_index"),
        "source_text": proc_record.get("source_text"),
        "language": proc_record.get("language"),
        "agreement_ratio": translation.get("agreement_ratio"),
        "accuracy_tier": tier,
        "gemma_score": translation.get("gemma_score"),
        "slide_score": translation.get("slide_score"),
        "translation": translation.get("text", ""),
    }
    if not out["translation"]:
        return None
    return out


def export_distr(proc_records: Iterable[dict]) -> list[dict]:
    """Flatten PROC records into PII-free distribution records (top translation only)."""
    records: list[dict] = []
    for proc in proc_records:
        candidates = sorted(
            proc.get("translations", []),
            key=lambda t: (t.get("agreement_ratio", 0), t["votes"].get("accurate", 0)),
            reverse=True,
        )
        for translation in candidates:
            record = to_distr_record(proc, translation)
            if record is not None:
                records.append(record)
                break  # only the best non-contested candidate per sentence
    return records


def load_jsonl(path: str) -> list[dict]:
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as err:
                print(f"[export_distr] skipping bad line {line_number}: {err}", file=sys.stderr)
    return records


def write_jsonl(path: str, records: Iterable[dict]) -> int:
    count = 0
    with open(path, "w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    return count
