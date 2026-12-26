"""NaijaCorpus pipeline orchestrator: RAW -> PROC -> PROC_DISTR.

Usage:
    python pipeline/src/run_pipeline.py --raw RAW.jsonl \
        --proc-out proc.jsonl --distr-out proc_distr.jsonl [--gemma] [--seed seed.jsonl]

Stages:
  1. consensus   — group RAW events into candidate translations + vote tallies
  2. SLIDE       — reference-free sliding-window scores (heuristic stub in v1)
  3. gemma judge — optional 1-10 LLM score (skipped without OPENROUTER_API_KEY / --gemma)
  4. export      — strip PII/internal ids into the public distribution set

Reads/writes JSONL only; no Appwrite imports anywhere in the pipeline.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from consensus import consensus, translation_id  # noqa: E402
from export_distr import export_distr, load_jsonl, write_jsonl  # noqa: E402
from gemma_judge import judge  # noqa: E402
from slide_eval import slide_score  # noqa: E402


def backfill_source_text(records: list[dict], seed_path: str | None) -> None:
    """Fill missing source_text from the seed file (joined on doc_id/sentence_index)."""
    if not seed_path:
        return
    seed = {
        (row["doc_id"], int(row["sentence_index"])): row["source_text"]
        for row in load_jsonl(seed_path)
    }
    for record in records:
        if not record["source_text"]:
            record["source_text"] = seed.get(
                (record["doc_id"], record["sentence_index"]), ""
            )


def enrich(records: list[dict], use_gemma: bool) -> dict:
    """Add slide_score (always) and gemma_score (optional) to each translation."""
    stats = {"gemma_scored": 0, "gemma_null": 0, "slide_scored": 0}
    for record in records:
        windows = []
        for t in record["translations"]:
            windows.append((record["source_text"], t["text"]))
            if use_gemma:
                score = judge(record["source_text"], t["text"])
                t["gemma_score"] = score
                stats["gemma_scored" if score is not None else "gemma_null"] += 1
        for t in record["translations"]:
            t["slide_score"] = slide_score(windows)
            if t["slide_score"] is not None:
                stats["slide_scored"] += 1
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="RAW -> PROC -> PROC_DISTR")
    parser.add_argument("--raw", required=True, help="RAW events JSONL (schemas/raw_event.schema.json)")
    parser.add_argument("--seed", help="Optional seed JSONL to backfill source_text")
    parser.add_argument("--proc-out", required=True, help="Output PROC JSONL path")
    parser.add_argument("--distr-out", required=True, help="Output PROC_DISTR JSONL path")
    parser.add_argument("--gemma", action="store_true", help="Call the Gemma LLM judge")
    args = parser.parse_args()

    raw_events = load_jsonl(args.raw)
    print(f"[1/4] consensus: {len(raw_events)} RAW events")
    records = consensus(raw_events)
    backfill_source_text(records, args.seed)

    print("[2/4] SLIDE scores (reference-free window heuristic)")
    stats = enrich(records, use_gemma=args.gemma)

    print(f"[3/4] writing PROC -> {args.proc_out}")
    proc_count = write_jsonl(args.proc_out, records)

    print(f"[4/4] exporting distribution -> {args.distr_out}")
    distr_count = write_jsonl(args.distr_out, export_distr(records))

    print(
        "\nSummary: "
        f"{len(records)} PROC records, {proc_count} translations written, "
        f"{distr_count} distribution records; "
        f"gemma scored={stats['gemma_scored']} null={stats['gemma_null']}, "
        f"slide scored={stats['slide_scored']}"
    )


if __name__ == "__main__":
    main()
