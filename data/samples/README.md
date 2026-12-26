# Sample pipeline outputs

Place example outputs of the pipeline here for documentation and testing:

- `raw.sample.jsonl` — example RAW tier events (conforms to `schemas/raw_event.schema.json`)
- `proc.sample.jsonl` — example PROC tier records (conforms to `schemas/proc_record.schema.json`)
- `proc_distr.sample.jsonl` — example public distribution records (conforms to `schemas/proc_distr.schema.json`)

Regenerate them from a real RAW export with:

```bash
python pipeline/src/run_pipeline.py --raw data/samples/raw.sample.jsonl \
  --proc-out data/samples/proc.sample.jsonl \
  --distr-out data/samples/proc_distr.sample.jsonl
```

All three formats are validated against the JSON Schemas in `schemas/`.
