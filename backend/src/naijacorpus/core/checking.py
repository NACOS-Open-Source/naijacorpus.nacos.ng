"""Hands out questions about translations and records the answers."""

import json

from ..config import (CHECK_ORDER, CHECK_TTL, CHECKS_PER_SET, MATCH_OPTIONS, TEST_RATE, TEST_RATE_PAUSED)
from ..store import Exists
from .coverage import finish_sentence
from .text import clean, has_private_data, make_id, overlap, translation_id

VERDICTS = ("accurate", "needs_fixing", "wrong", "skip")
MAX_TEXT = 2000
# Appwrite bills every row read, so pages are kept small.
POOL, PAGE = 12, 12


class Problem(Exception):
    """The request can't be done. `code` is for the client, the message is for the person."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def new_translation(sentence, language_id, text, author_id, lap, now, fix_of=None):
    return {"sentence_id": sentence["id"], "dataset_id": sentence["dataset_id"], "language_id": language_id,
            "text": text, "author_id": author_id, "fix_of": fix_of, "lap": lap, "checks_n": 0,
            "checks_goal": len(CHECK_ORDER), "needs_checks": True, "votes_n": 0, "matches_n": 0, "grade": "bronze",
            "reason": "unchecked", "support": None, "weight": 0, "match_rate": None, "hidden": False, "created_at": now}


# --- submitting a translation ---

def valid_text(text, source):
    text = clean(text)
    if not text:
        raise Problem("empty", "Write a translation first.")
    if len(text) > MAX_TEXT:
        raise Problem("too_long", f"Keep translations under {MAX_TEXT} characters.")
    if has_private_data(text):
        raise Problem("private_data", "Remove links, email addresses and phone numbers.")
    if text.casefold() == source.casefold():
        raise Problem("same_as_english", "That is the English sentence. Translate it, or skip this one.")
    return text


def submit_translation(store, user_id, claim_id, sentence_id, text, now):
    claim = store.get("claims", claim_id)
    sentence = store.get("sentences", sentence_id)
    if not claim or claim["user_id"] != user_id:
        raise Problem("unknown_claim", "This set was not given to you.")
    if not sentence or (sentence["dataset_id"], sentence["set_no"]) != (claim["dataset_id"], claim["set_no"]):
        raise Problem("unknown_sentence", "This sentence is not in your set.")
    language_id = claim["language_id"]
    text = valid_text(text, sentence["text"])
    mine = store.find("translations", [("sentence_id", "=", sentence_id), ("language_id", "=", language_id),
                                       ("author_id", "=", user_id), ("fix_of", "=", None)], limit=1)
    # One translation per person per sentence. Late work is still kept, even if the set was given to someone else.
    if not mine:
        save_translation(store, sentence, language_id, text, user_id, claim["lap"], now)
    finish_sentence(store, claim_id, user_id, sentence_id)
    return {"ok": True}


def save_translation(store, sentence, language_id, text, user_id, lap, now, fix_of=None):
    tid = translation_id(sentence["id"], language_id, text)
    try:
        store.create("translations", tid, new_translation(sentence, language_id, text, user_id, lap, now, fix_of))
    except Exists:
        # Someone wrote exactly the same thing on their own: strong evidence, so it counts as a vote.
        if store.get("translations", tid)["author_id"] != user_id:
            record(store, user_id, language_id, tid, "same", "accurate", None, now)


# --- asking ---

class _Sentences:
    """Random sentences from a dataset, fetched once per request."""

    def __init__(self, store, rng):
        self.store, self.rng, self.pools, self.sizes = store, rng, {}, {}

    def similar(self, sentence, n, max_overlap):
        ds = sentence["dataset_id"]
        if ds not in self.pools:
            size = self.store.get("datasets", ds)["sentences_n"]
            seqs = self.rng.sample(range(size), min(size, POOL))
            self.pools[ds] = self.store.find("sentences", [("dataset_id", "=", ds), ("seq", "in", seqs)], limit=POOL)
        picked = []
        for s in sorted(self.pools[ds], key=lambda s: (abs(s["words"] - sentence["words"]), s["id"])):
            if all(overlap(s["text"], o["text"]) < max_overlap for o in [sentence, *picked]):
                picked.append(s)
            if len(picked) == n:
                return picked
        return None


def _make(kind, tr, sentence, pool, rng):
    """Build one stored question, or None when the dataset is too small for this kind."""
    q = {"kind": kind, "translation_id": tr["id"], "translation": tr["text"], "shown": sentence["text"]}
    if kind == "trap":
        other = pool.similar(sentence, 1, 0.3)
        if not other:
            return None
        q["shown"] = other[0]["text"]
    elif kind == "match":
        others = pool.similar(sentence, MATCH_OPTIONS - 1, 0.5)
        if not others:
            return None
        options = [{"id": s["id"], "text": s["text"]} for s in [sentence, *others]]
        rng.shuffle(options)
        q |= {"options": options, "expected": sentence["id"]}
    return q


def _public(task_id, q):
    if q["kind"] == "match":
        return {"task_id": task_id, "kind": "match", "translation": q["translation"], "options": q["options"]}
    return {"task_id": task_id, "kind": "vote", "source_text": q["shown"], "translation": q["translation"]}


def _seen(store, user_id, translation_ids):
    rows = store.find("checks", [("user_id", "=", user_id), ("translation_id", "in", translation_ids)],
                      limit=len(translation_ids)) if translation_ids else []
    return {r["translation_id"] for r in rows}


def open_questions(store, user_id, language_id, now):
    """Questions already handed out and not answered yet, so a refresh shows the same set."""
    for task in store.find("tasks", [("user_id", "=", user_id), ("answered", "=", False)], limit=20):
        if task["language_id"] != language_id:
            continue
        questions = json.loads(task["questions"])
        seen = _seen(store, user_id, [q["translation_id"] for q in questions])
        left = [_public(f"{task['id']}:{i}", q) for i, q in enumerate(questions) if q["translation_id"] not in seen]
        if left and task["expires_at"] > now:
            return left
        store.update("tasks", task["id"], {"answered": True})
    return []


def _waiting(store, user_id, language_id, want):
    """Translations still needing checks, fewest checks first, that this person may judge."""
    found, after = [], None
    while len(found) < want:
        page = store.find("translations", [("language_id", "=", language_id), ("needs_checks", "=", True),
                                           ("hidden", "=", False)], ["checks_n", "created_at"], PAGE, after)
        seen = _seen(store, user_id, [t["id"] for t in page])
        found += [t for t in page if t["author_id"] != user_id and t["id"] not in seen]
        if len(page) < PAGE:
            break
        after = page[-1]["id"]
    return found[:want]


def _for_tests(store, user_id, language_id, now, rng, skip):
    """Older translations to build hidden tests from. A random starting point avoids always using the same ones."""
    start = store.get("languages", language_id)["created_at"]
    pivot = rng.randint(start, max(start, now))
    for where in ([("created_at", ">=", pivot)], [("created_at", "<", pivot)]):
        page = store.find("translations", [("language_id", "=", language_id), ("needs_checks", "=", False),
                                           ("hidden", "=", False), *where], ["created_at"], PAGE)
        seen = _seen(store, user_id, [t["id"] for t in page])
        usable = [t for t in page if t["author_id"] != user_id and t["id"] not in seen | skip]
        if usable:
            rng.shuffle(usable)
            return usable
    return []


def next_checks(store, user_id, language_id, now, rng):
    waiting = open_questions(store, user_id, language_id, now)
    if waiting:
        return waiting
    reviewer = store.get("reviewers", make_id("r", user_id, language_id))
    paused = bool(reviewer) and reviewer["badge"] == "paused"
    rate = TEST_RATE_PAUSED if paused else TEST_RATE
    todo = _waiting(store, user_id, language_id, CHECKS_PER_SET)
    if not todo:
        return []
    tests_n = sum(rng.random() < rate for _ in range(CHECKS_PER_SET))
    older = _for_tests(store, user_id, language_id, now, rng, {t["id"] for t in todo}) if tests_n else []
    if not older:  # young language: use the tail of today's queue as trap material
        older = todo[CHECKS_PER_SET - tests_n:] if len(todo) == CHECKS_PER_SET else []
    chosen = [("test", t) for t in older[:tests_n]]
    used = {t["id"] for _, t in chosen}
    chosen += [("real", t) for t in todo if t["id"] not in used][:CHECKS_PER_SET - len(chosen)]
    rng.shuffle(chosen)

    ids = sorted({t["sentence_id"] for _, t in chosen})
    sentences = {s["id"]: s for s in store.find("sentences", [("id", "in", ids)], limit=len(ids))}
    pool, questions = _Sentences(store, rng), []
    for use, tr in chosen:
        sentence = sentences[tr["sentence_id"]]
        if use == "test":
            kind = "known_good" if tr["grade"] == "gold" and rng.random() < 0.5 else "trap"
        else:
            kind = CHECK_ORDER[tr["checks_n"]] if tr["checks_n"] < len(CHECK_ORDER) else "vote"
        q = _make(kind, tr, sentence, pool, rng) or _make("vote", tr, sentence, pool, rng)
        questions.append({**q, "counts": not paused})
    row = make_id("t", user_id, language_id, now)
    try:
        store.create("tasks", row, {"user_id": user_id, "language_id": language_id, "questions": json.dumps(questions, ensure_ascii=False),
                                    "answered": False, "expires_at": now + CHECK_TTL})
    except Exists:  # the same request sent twice
        return open_questions(store, user_id, language_id, now)
    return [_public(f"{row}:{i}", q) for i, q in enumerate(questions)]


# --- answering ---

def record(store, user_id, language_id, tid, kind, answer, correct, now, counts=True):
    """Save a check once. Returns False if this person already checked this translation."""
    try:
        store.create("checks", make_id("k", user_id, tid), {
            "user_id": user_id, "language_id": language_id, "translation_id": tid, "kind": kind, "answer": answer,
            "correct": correct, "created_at": now})
    except Exists:
        return False
    if counts and kind in ("vote", "match", "same") and answer != "skip":
        tr = store.increment("translations", tid, "checks_n")
        if tr["needs_checks"] and tr["checks_n"] >= tr["checks_goal"]:
            store.update("translations", tid, {"needs_checks": False})
    return True


def answer(store, user_id, task_id, answer, now, fix=None):
    row, _, index = task_id.partition(":")
    task = store.get("tasks", row)
    questions = json.loads(task["questions"]) if task else []
    if not task or task["user_id"] != user_id or not index.isdigit() or int(index) >= len(questions):
        raise Problem("unknown_task", "This question was not given to you.")
    q = questions[int(index)]
    allowed = [o["id"] for o in q["options"]] + ["skip"] if q["kind"] == "match" else VERDICTS
    if answer not in allowed:
        raise Problem("bad_answer", "Choose one of the answers shown.")
    if task["expires_at"] <= now:
        raise Problem("expired", "This question has expired. Load a new set.")
    correct = None
    if answer != "skip":
        correct = {"match": answer == q.get("expected"), "trap": answer != "accurate",
                   "known_good": answer == "accurate"}.get(q["kind"])
    first = record(store, user_id, task["language_id"], q["translation_id"], q["kind"], answer, correct, now,
                   q["counts"])
    if first and fix and answer == "needs_fixing" and q["kind"] == "vote":
        tr = store.get("translations", q["translation_id"])
        text = clean(fix)
        if text and text != tr["text"]:
            sentence = store.get("sentences", tr["sentence_id"])
            save_translation(store, sentence, tr["language_id"], valid_text(text, sentence["text"]), user_id, tr["lap"], now, tr["id"])
    return {"ok": True}
