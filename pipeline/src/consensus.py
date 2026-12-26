"""Consensus: groups RAW events into PROC records.

Reads the append-only RAW tier (translation_submitted / verification_submitted
events) and produces one PROC record per (doc_id, sentence_index), grouping
identical translations and computing agreement_ratio + accuracy_tier per
candidate translation.

No Appwrite imports: the pipeline works on JSONL only.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime, timezone
from typing import Iterable, Optional

TRANSLATION = "translation_submitted"
VERIFICATION = "verification_submitted"

# Tier thresholds
GOLD_ACCURATE_SHARE = 0.9
SILVER_ACCURATE_SHARE = 0.7


def translation_id(text: str) -> str:
    """Stable content id for a translation (internal use; stripped on export)."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def group_votes(raw_events: Iterable[dict]) -> dict[tuple[str, int], dict]:
    """Group RAW events by (doc_id, sentence_index).

    Returns {key: {"source_text": str, "language": str,
                   "groups": {translation_id: {"text", "votes": {accurate, minor_error, inaccurate}}}}}
    """
    out: dict[tuple[str, int], dict] = {}
    for ev in raw_events:
        key = (ev["doc_id"], int(ev["sentence_index"]))
        entry = out.setdefault(
            key, {"source_text": "", "language": ev.get("target_language", ""), "groups": {}}
        )
        payload = ev.get("payload") or {}
        if ev["event_type"] == TRANSLATION:
            text = (payload.get("translation") or "").strip()
            if not text:
                continue
            tid = payload.get("translation_id") or translation_id(text)
            group = entry["groups"].setdefault(
                tid, {"text": text, "votes": {"accurate": 0, "minor_error": 0, "inaccurate": 0}}
            )
            # Keep the longest snapshot of the source text if it is missing.
            if not entry["source_text"] and payload.get("source_text"):
                entry["source_text"] = payload["source_text"]
        elif ev["event_type"] == VERIFICATION:
            tid = payload.get("translation_id")
            verdict = payload.get("verdict")
            if not tid or verdict not in ("accurate", "minor_error", "inaccurate"):
                continue
            if tid not in entry["groups"]:
                # Vote arrived for a translation we haven't seen submitted
                # (e.g. votes from another RAW export) — keep a text-less group.
                entry["groups"][tid] = {
                    "text": "",
                    "votes": {"accurate": 0, "minor_error": 0, "inaccurate": 0},
                }
            entry["groups"][tid]["votes"][verdict] += 1
    return out


def agreement_ratio(votes: dict[str, int], total: int) -> float:
    """Share of votes cast for the dominant verdict."""
    if total <= 0:
        return 0.0
    return max(votes.values()) / total


def accuracy_tier(votes: dict[str, int], total: int) -> str:
    """Map vote distribution to a consensus tier."""
    if total <= 0:
        return "unverified"
    accurate_share = votes["accurate"] / total
    inaccurate_share = votes["inaccurate"] / total
    if accurate_share >= GOLD_ACCURATE_SHARE:
        return "gold"
    if accurate_share >= SILVER_ACCURATE_SHARE:
        return "silver"
    if accurate_share > 0 and accurate_share >= inaccurate_share:
        return "bronze"
    return "contested"


def consensus(raw_events: Iterable[dict]) -> list[dict]:
    """Build PROC records from RAW events, sorted by (doc_id, sentence_index)."""
    grouped = group_votes(raw_events)
    records: list[dict] = []
    for (doc_id, sentence_index), entry in sorted(grouped.items()):
        translations = []
        for tid, group in entry["groups"].items():
            votes = group["votes"]
            total = sum(votes.values())
            translations.append(
                {
                    "translation_id": tid,
                    "text": group["text"],
                    "votes": {**votes, "total": total},
                    "agreement_ratio": round(agreement_ratio(votes, total), 4),
                    "accuracy_tier": accuracy_tier(votes, total),
                    "gemma_score": None,
                    "slide_score": None,
                }
            )
        records.append(
            {
                "doc_id": doc_id,
                "sentence_index": sentence_index,
                "source_text": entry["source_text"],
                "language": entry["language"],
                "translations": translations,
                "computed_at": _now(),
            }
        )
    return records
