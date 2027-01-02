"""Text cleaning and row ids."""

import hashlib
import re
import unicodedata

_PRIVATE = re.compile(r"https?://|www\.|[\w.+-]+@[\w-]+\.\w|(?:\+?\d[\s-]?){10,}", re.I)


def clean(text: str) -> str:
    """NFC and single spaces. Never touches tone marks, underdots or hooked letters."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def make_id(*parts: object) -> str:
    """Deterministic row id: the same parts always give the same id, so duplicates collide."""
    return hashlib.sha256("\x1f".join(map(str, parts)).encode()).hexdigest()[:32]


def translation_id(sentence_id: str, language_id: str, text: str) -> str:
    # Language is part of the id: the prototype left it out and mixed languages up.
    return make_id("tr", sentence_id, language_id, clean(text).casefold().rstrip(".!?"))


def has_private_data(text: str) -> bool:
    """Links, emails and phone numbers must not end up in a public dataset."""
    return bool(_PRIVATE.search(text))


def overlap(a: str, b: str) -> float:
    """Share of words two sentences have in common, 0 to 1."""
    x, y = (set(re.findall(r"\w+", t.casefold())) for t in (a, b))
    return len(x & y) / len(x | y) if x | y else 1.0
