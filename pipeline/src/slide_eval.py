"""SLIDE: sliding-window, reference-free MT evaluation (v1 heuristic stub).

Goal (full design): score a translation over a *sliding document window* of
source sentences without human references, so quality is judged in context
(cohesion, discourse flow) rather than sentence-by-sentence.

This module defines that interface. The v1 `score_window` ships a
lexical-overlap heuristic (normalised token overlap between source and
translation) so the pipeline runs end-to-end; replace it with a model-backed
implementation (e.g. a small scoring model called over each window) without
changing the callers.
"""

from __future__ import annotations

import re
from typing import Optional, Sequence

TOKEN_RE = re.compile(r"[\w']+")

# Nigerian-language function words / particles can dominate lexical overlap;
# drop very short tokens in the heuristic.
_MIN_TOKEN_LEN = 2


def tokenize(text: str) -> set[str]:
    return {
        tok.lower()
        for tok in TOKEN_RE.findall(text or "")
        if len(tok) >= _MIN_TOKEN_LEN
    }


def score_window(source: str, translation: str) -> Optional[float]:
    """Score one window. Returns a float in [0, 1] or None if not computable.

    v1 heuristic: Jaccard overlap of content tokens. Real signal is weak for
    low-resource targets; swap in a proper reference-free scorer here.
    """
    src, tgt = tokenize(source), tokenize(translation)
    if not src or not tgt:
        return None
    intersection = len(src & tgt)
    union = len(src | tgt)
    if union == 0:
        return None
    return round(intersection / union, 4)


def slide_score(
    windows: Sequence[tuple[str, str]],
    window_size: int = 3,
    stride: int = 1,
) -> Optional[float]:
    """Average reference-free scores over sliding document windows.

    `windows` is a sequence of (source_text, translation_text) pairs covering
    a document. A window of `window_size` consecutive pairs is scored with
    `score_window` (source and translation texts concatenated within the
    window) and the scores are averaged. Returns None when nothing scores.
    """
    if not windows:
        return None
    scores: list[float] = []
    for start in range(0, max(len(windows) - window_size + 1, 1), stride):
        chunk = windows[start : start + window_size]
        source = " ".join(s for s, _ in chunk)
        translation = " ".join(t for _, t in chunk if t)
        value = score_window(source, translation)
        if value is not None:
            scores.append(value)
    if not scores:
        return None
    return round(sum(scores) / len(scores), 4)
