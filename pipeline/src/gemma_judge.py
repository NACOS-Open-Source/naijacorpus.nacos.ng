"""Gemma LLM judge: scores a (source, translation) pair 1-10.

Calls google/gemma-4-26B-A4B-it through an OpenAI-compatible chat endpoint
(OpenRouter by default). Returns an integer 1-10, or None when the request
fails or the model's output cannot be parsed — never raises for parse issues.
"""

from __future__ import annotations

import os
import re
from typing import Optional

import requests

DEFAULT_MODEL = os.environ.get("GEMMA_MODEL", "google/gemma-4-26B-A4B-it")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

PROMPT_TEMPLATE = """You are an expert linguist for Nigerian languages and Nigerian Pidgin.
Score the quality of the translation from 1 (unusable) to 10 (perfect), judging
fidelity to the source, naturalness, and register.

Source text:
{source}

Translation:
{translation}

Reply with ONLY a single integer between 1 and 10."""


def judge(
    source: str,
    translation: str,
    api_key: Optional[str] = None,
    model: str = DEFAULT_MODEL,
    timeout: float = 30.0,
) -> Optional[int]:
    """Return a 1-10 score, or None on any failure (parse, HTTP, missing key)."""
    api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        return None

    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": PROMPT_TEMPLATE.format(source=source, translation=translation),
            }
        ],
        "max_tokens": 8,
        "temperature": 0.0,
    }
    try:
        resp = requests.post(
            OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
    except Exception:
        return None

    match = re.search(r"\b(10|[1-9])\b", content)
    return int(match.group(1)) if match else None
