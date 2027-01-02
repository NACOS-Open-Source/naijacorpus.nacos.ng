# Naija Corpus backend

Hands out English sentences to volunteers, collects translations into Nigerian languages, has other volunteers check
them, grades everything and publishes the dataset. Python 3.12 on Appwrite (TablesDB, Functions, Auth, Storage).

Full explanation of the algorithms: `docs/engineering.html`.

## Layout

- `src/naijacorpus/config.py`: every tunable number
- `src/naijacorpus/schema.py`: tables, columns, indexes, buckets
- `src/naijacorpus/core/`: the rules (ingest, coverage, checking, scoring). Knows nothing about Appwrite
- `src/naijacorpus/api.py`: the HTTP routes
- `src/naijacorpus/jobs.py`: the scheduled archive, rescore and export
- `src/naijacorpus/store.py`: the storage interface and the in-memory version used by tests
- `src/naijacorpus/adapters/appwrite.py`: the same interface on Appwrite
- `src/naijacorpus/main.py`: the three Appwrite functions: `api`, `ingest`, `score`
- `infra/setup.py`: creates the database, buckets and functions
- `scripts/`: `deploy.py`, `simulate.py` (cheating tests), `capacity.py` (reads and writes per translation),
  `publish_hf.py` (copies the dataset to Hugging Face)

## Run the tests

    uv run pytest -q

## Deploy

Copy `.env.example` to `.env` and fill it in. Setup creates its own database, `naijacorpus_v2`. It never changes
or deletes anything that already exists, and stops if it finds something with the same id that differs.

    uv run --env-file .env python infra/setup.py --dry-run
    uv run --env-file .env python infra/setup.py
    uv run --env-file .env python scripts/deploy.py

## Add a dataset

Upload a `.jsonl`, `.csv`, `.tsv` or `.txt` file to the `uploads` bucket in the Appwrite console. The text column must be
called `source_text`, `sentence`, `text`, `english`, `en` or `source`. Optional columns: `doc_id`, `sentence_index`.
Lines that could not be used are listed, with the reason, in `rejected-<dataset id>.jsonl` in the `archive` bucket.

## Publish to Hugging Face

`.github/workflows/publish-dataset.yml` in the repository root runs `scripts/publish_hf.py` every day. It needs two repository secrets:
`HF_TOKEN` (write access) and `HF_DATASET_REPO` (like `someone/naija-corpus`). Without them nothing is published, and
the run fails once there are translations to publish. Only the translations and the dataset card are sent.
