# NaijaCorpus

Open-source **Nigerian languages, Pidgin & Nigerian English** data-collection and
cross-verification portal for **NACOS National**.

Contributors translate academic source snippets into their language, cross-verify
other contributors' work, and the offline Python pipeline turns the append-only
RAW tier into peer-verified, PII-free open datasets for GitHub / Hugging Face.

## Repository layout

```text
naijacorpus.nacos.ng/                  # application root (this directory)
├── web/                               # Next.js (App Router) + Tailwind CSS, driven by Bun
│   ├── app/
│   │   ├── page.tsx                   # Landing + public leaderboard
│   │   ├── work/page.tsx              # 2-action loop: Translate & Cross-Verify
│   │   └── admin/page.tsx             # Admin-only: seed upload + pipeline status
│   ├── components/
│   │   ├── AuthGate.tsx               # Google OAuth + 3-field onboarding modal
│   │   ├── TranslateCard.tsx          # Source snippet + translation input
│   │   └── VerifyCard.tsx             # Accurate / Minor Error / Inaccurate
│   └── lib/
│       ├── types.ts                   # Shared TS types (mirrors schemas/*.json)
│       ├── storage-adapter.ts         # Backend-agnostic StorageAdapter interface
│       └── adapters/
│           └── appwrite.ts            # ONLY file in the app importing the Appwrite SDK
├── pipeline/                          # External Python worker (no Appwrite imports)
│   ├── src/
│   │   ├── consensus.py               # RAW votes → agreement_ratio & accuracy_tier
│   │   ├── slide_eval.py              # SLIDE: sliding-window reference-free MT eval (v1 stub)
│   │   ├── gemma_judge.py             # google/gemma-4-26B-A4B-it → 1-10 score or null
│   │   ├── export_distr.py            # Strips PII/internal ids → clean JSONL
│   │   └── run_pipeline.py            # Orchestrates RAW → PROC → PROC_DISTR
│   └── requirements.txt
├── backend/                           # Python backend on Appwrite (see backend/README.md)
├── schemas/                           # JSON Schemas for the three data tiers
├── infra/appwrite/
│   └── setup_collections.ts           # Bun script: DB, collections & indexes
├── data/
│   ├── seed/sample_seed.jsonl         # Sample Nigerian-English academic seed snippets
│   └── samples/                       # Placeholders for sample RAW/PROC/PROC_DISTR files
├── .env.example
├── package.json                       # Bun workspace root
└── README.md
```

## Quickstart

```bash
# from this directory (naijacorpus.nacos.ng/)
bun install
bun run dev          # runs `bun run --cwd naijacorpus.nacos.ng dev`
```

## Backend setup (Appwrite)

1. Create an Appwrite project (cloud or self-hosted — the adapter is the only
   place the SDK is imported, so the backend can be swapped later).
2. Configure env vars: copy `.env.example` → `.env` and fill in
   `NEXT_PUBLIC_APPWRITE_ENDPOINT`, `NEXT_PUBLIC_APPWRITE_PROJECT_ID`, and the
   server-side `APPWRITE_*` values.
3. Provision the schema:

   ```bash
   bun run setup:appwrite     # creates DB, collections, attributes, indexes
   ```

4. In the Appwrite console:
   - **Auth → Providers**: enable the Google OAuth2 provider.
   - **Auth → Users**: grant maintainers the `admin` auth label. Everyone else
     is a default contributor — no passwords anywhere.
5. Seed data: log in as an admin, open `/admin`, and upload
   `data/seed/sample_seed.jsonl`.

## Data flow

```text
        contributors (portal)                 pipeline (offline Python)
  ┌────────────────────────────┐          ┌──────────────────────────────────┐
  │ translate → verification → │  JSONL   │ consensus → SLIDE → gemma judge  │
  │   RAW  (append-only!)      │ ───────► │ → export_distr                   │
  └────────────────────────────┘          └──────────────────────────────────┘
                                                          │
                                              PROC ───────┴──────► PROC_DISTR
```

- **RAW** (`raw_events`) — append-only, never updated or deleted. One row per
  contribution event (translation or verification vote).
- **PROC** (`proc_records`) — pipeline output: candidate translations grouped
  per sentence with `agreement_ratio` and `accuracy_tier` (gold/silver/bronze/
  contested/unverified).
- **PROC_DISTR** — public, PII-free subset for release. Contributor ids,
  chapters and internal ids are stripped; only non-contested candidates pass.

Run the pipeline:

```bash
pip install -r pipeline/requirements.txt
python pipeline/src/run_pipeline.py --raw raw_export.jsonl \
  --proc-out proc.jsonl --distr-out proc_distr.jsonl [--seed data/seed/sample_seed.jsonl] [--gemma]
```

## CI pipeline (GitHub Actions)

`.github/workflows/pipeline.yml` runs the full flow automatically:

1. `infra/export_raw.py` exports RAW from Appwrite (server-side, API key —
   the `pipeline/` directory stays Appwrite-free)
2. `run_pipeline.py` produces `proc.jsonl` + `proc_distr.jsonl`
3. Outputs are uploaded as workflow artifacts (90 days)

`.github/workflows/publish-dataset.yml` copies the dataset from the new backend to
Hugging Face every day. The pipeline above no longer publishes there.

Triggers: daily cron (03:17 UTC), the **Run pipeline now** button in `/admin`,
or a manual `workflow_dispatch` (with an optional `gemma` checkbox — the LLM
judge only runs when `OPENROUTER_API_KEY` is set and explicitly requested).

Required repository secrets:

| Secret | Purpose |
| --- | --- |
| `APPWRITE_ENDPOINT` / `APPWRITE_PROJECT_ID` / `APPWRITE_DATABASE_ID` / `APPWRITE_API_KEY` | RAW export (key needs `databases.read`) |
| `HF_TOKEN` / `HF_DATASET_REPO` | HuggingFace publish (e.g. `you/naijacorpus`) |
| `GITHUB_DISPATCH_TOKEN` | PAT with Actions: write — powers the `/admin` trigger (server env `GITHUB_DISPATCH_TOKEN` + `GITHUB_REPOSITORY`) |
| `OPENROUTER_API_KEY` | optional Gemma judge |


## Constraints (v1)

- **Bun everywhere** for the JS/TS workspace (`bun install`, `bun run`,
  `bunx`). Frontend scripts always run via `bun run --cwd web`.
- **Infra-agnostic**: Appwrite imports are isolated to `web/lib/adapters/appwrite.ts`
  and `infra/appwrite/`. All UI and business logic goes through
  `web/lib/storage-adapter.ts`.
- **RAW immutable**: no update or delete path exists for `raw_events` in the
  client SDK permissions.
- **Auth labels**: admins carry the `admin` label; the onboarding modal captures
  exactly three fields — `chapter`, `zone`, `primary_language`.

## Roadmap (post-v1)

- Real model-backed SLIDE implementation (replace the lexical-overlap stub in
  `pipeline/src/slide_eval.py`).
- Pipeline auto-load of PROC_DISTR back into Appwrite.
- Weekly leaderboard seasons and chapter-level stats.
