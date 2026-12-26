"""Export the append-only RAW tier from Appwrite as pipeline-ready JSONL.

Lives in infra/ (not pipeline/) so the pipeline itself stays Appwrite-free.

Usage:
    python infra/export_raw.py --out raw_export.jsonl

Requires env: APPWRITE_ENDPOINT, APPWRITE_PROJECT_ID, APPWRITE_API_KEY.
Optional: APPWRITE_DATABASE_ID (default "naijacorpus").

Output rows mirror the portal's exportRawJsonl(): payload is parsed from
Appwrite's JSON string into an object, which is what consensus.py expects.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import requests

PAGE_SIZE = 100


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"error: missing required env var {name}")
    return value


def fetch_all(endpoint: str, project: str, key: str, db: str) -> list[dict]:
    url = f"{endpoint.rstrip('/')}/databases/{db}/collections/raw_events/documents"
    headers = {"X-Appwrite-Project": project, "X-Appwrite-Key": key}
    docs: list[dict] = []
    cursor: str | None = None
    while True:
        params: dict[str, str] = {"limit": str(PAGE_SIZE)}
        if cursor:
            params["cursorAfter"] = cursor
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        batch = resp.json().get("documents", [])
        docs.extend(batch)
        if len(batch) < PAGE_SIZE:
            break
        cursor = batch[-1]["$id"]
    return docs


def to_pipeline_row(doc: dict) -> dict:
    payload = doc.get("payload") or "{}"
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            payload = {}
    return {
        "id": doc["$id"],
        "event_type": doc.get("event_type", ""),
        "doc_id": doc.get("doc_id", ""),
        "sentence_index": int(doc.get("sentence_index") or 0),
        "source_language": doc.get("source_language", ""),
        "target_language": doc.get("target_language", ""),
        "contributor_id": doc.get("contributor_id", ""),
        "chapter": doc.get("chapter", ""),
        "zone": doc.get("zone", ""),
        "primary_language": doc.get("primary_language", ""),
        "payload": payload,
        "created_at": doc.get("created_at", ""),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export RAW events from Appwrite to JSONL")
    parser.add_argument("--out", required=True, help="Output JSONL path")
    args = parser.parse_args()

    endpoint = require_env("APPWRITE_ENDPOINT")
    project = require_env("APPWRITE_PROJECT_ID")
    key = require_env("APPWRITE_API_KEY")
    db = os.environ.get("APPWRITE_DATABASE_ID") or "naijacorpus"

    docs = fetch_all(endpoint, project, key, db)
    with open(args.out, "w", encoding="utf-8") as fh:
        for doc in docs:
            fh.write(json.dumps(to_pipeline_row(doc), ensure_ascii=False) + "\n")
    print(f"Exported {len(docs)} RAW events -> {args.out}")


if __name__ == "__main__":
    main()
