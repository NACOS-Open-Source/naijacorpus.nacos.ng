---
license: cc-by-4.0
language:
  - en
  - pidgin
  - ha
  - yo
  - ig
  - pcm
task_categories:
  - translation
tags:
  - nigerian-languages
  - nigerian-pidgin
  - nigerian-english
  - low-resource
dataset_info:
  config:
    features:
      - name: doc_id
        dtype: string
      - name: sentence_index
        dtype: int32
      - name: source_text
        dtype: string
      - name: language
        dtype: string
      - name: agreement_ratio
        dtype: float64
      - name: accuracy_tier
        dtype: string
      - name: gemma_score
        dtype: float64
      - name: slide_score
        dtype: float64
      - name: translation
        dtype: string
---

# NaijaCorpus

Peer-verified translations of academic source snippets into Nigerian languages,
Nigerian Pidgin, and Nigerian English, collected through the NaijaCorpus portal
(NACOS National).

Each row is one sentence's best candidate translation that passed cross-verification:

- `agreement_ratio` — share of verifier votes for the dominant verdict (min 0.5)
- `accuracy_tier` — gold / silver / bronze (contested and unverified excluded)
- `gemma_score` — optional LLM judge score (1-10, may be null)
- `slide_score` — reference-free sliding-window similarity score

Contributor identities and internal ids are stripped. RAW contributions are
append-only; this dataset is regenerated daily by GitHub Actions from the
peer-verified tier.
