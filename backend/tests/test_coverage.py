import threading
from collections import Counter

import pytest

from naijacorpus.config import CLAIM_TTL, MAX_LAPS
from naijacorpus.core.coverage import finish_sentence, next_set, progress, release
from naijacorpus.core.ingest import import_dataset
from naijacorpus.core.text import make_id
from naijacorpus.store import MemoryStore

L = "yo"


def load(store, name="d", n=10, now=1):
    data = "".join(f"{name} sentence number {i}\n" for i in range(n)).encode()
    import_dataset(store, name, "x.txt", data, now)
    return {s["id"] for s in store.t["sentences"].values() if s["text"].startswith(name + " ")}


def ids(got):
    return [s["id"] for s in got["sentences"]]


def translate(store, user, sentence_id, grade="bronze"):
    tid = make_id(user, sentence_id)
    store.upsert_many("translations", [{
        "id": tid, "sentence_id": sentence_id, "dataset_id": "d", "language_id": L, "text": "t", "author_id": user,
        "lap": 0, "checks_n": 0, "checks_goal": 5, "needs_checks": True, "votes_n": 0, "matches_n": 0,
        "grade": grade, "reason": "unchecked", "weight": 0, "hidden": False, "created_at": 1}])
    return tid


def submit(store, user, got, grade="bronze"):
    for s in ids(got):
        translate(store, user, s, grade)
        finish_sentence(store, got["claim_id"], user, s)
    return ids(got)


def work(store, user, grade="bronze"):
    """Take one set and finish it; returns the sentence ids."""
    got = next_set(store, user, L, 10)
    return submit(store, user, got, grade) if got else []


def drain(store, prefix="u", rounds=60):
    return [s for i in range(rounds) for s in work(store, f"{prefix}{i}")]


def test_ten_sentences_three_laps_then_nothing():
    store = MemoryStore()
    everything = load(store)
    seen = drain(store)
    assert Counter(seen) == {s: MAX_LAPS for s in everything}
    assert set(seen[:10]) == everything
    assert next_set(store, "new", L, 10) is None
    assert progress(store, L) == [{"dataset_id": next(iter(store.t["datasets"])), "name": "d", "sets_handed": 4,
                                   "sets_n": 4, "lap": 2}]


def test_refresh_returns_same_set():
    store = MemoryStore()
    load(store)
    first = next_set(store, "a", L, 10)
    assert next_set(store, "a", L, 11) == first
    finish_sentence(store, first["claim_id"], "a", ids(first)[0])
    finish_sentence(store, first["claim_id"], "a", ids(first)[0])
    assert ids(next_set(store, "a", L, 12)) == ids(first)[1:]


def test_threads_never_share_a_set():
    store = MemoryStore()
    everything = load(store, n=90)
    got, barrier = [], threading.Barrier(30)

    def go(user):
        barrier.wait()
        got.append(ids(next_set(store, user, L, 10)))

    threads = [threading.Thread(target=go, args=(f"u{i}",)) for i in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert Counter(s for g in got for s in g) == {s: 1 for s in everything}


def test_abandoned_set_comes_back_once():
    store = MemoryStore()
    load(store)
    first = next_set(store, "a", L, 10)
    finish_sentence(store, first["claim_id"], "a", ids(first)[0])
    assert not set(ids(next_set(store, "b", L, 10))) & set(ids(first))
    later = 10 + CLAIM_TTL
    assert ids(next_set(store, "c", L, later)) == ids(first)[1:]
    assert not set(ids(next_set(store, "d", L, later))) & set(ids(first))
    finish_sentence(store, first["claim_id"], "a", ids(first)[1])
    assert store.get("claims", first["claim_id"])["status"] == "replaced"


def test_released_set_goes_to_someone_else():
    store = MemoryStore()
    load(store)
    first = next_set(store, "a", L, 10)
    release(store, first["claim_id"], "intruder")
    assert next_set(store, "a", L, 10) == first
    release(store, first["claim_id"], "a")
    release(store, first["claim_id"], "a")
    assert ids(next_set(store, "a", L, 10)) != ids(first)
    assert ids(next_set(store, "b", L, 10)) == ids(first)


def test_dataset_added_midway_is_served_next():
    store = MemoryStore()
    old = load(store)
    seen = drain(store, "u", rounds=6)  # old is now in its second lap
    new = load(store, "late", now=5)
    next_four = drain(store, "v", rounds=4)
    assert set(next_four) == new
    seen += next_four + drain(store, "w")
    assert Counter(seen) == {s: MAX_LAPS for s in old | new}


def test_crash_between_claim_and_increment():
    class Crash(MemoryStore):
        boom = False

        def increment(self, *args, **kwargs):
            if self.boom:
                self.boom = False
                raise RuntimeError
            return super().increment(*args, **kwargs)

    store = Crash()
    everything = load(store)
    seen = work(store, "u0")
    store.boom = True
    with pytest.raises(RuntimeError):
        next_set(store, "a", L, 10)
    seen += drain(store, "v")
    mine = next_set(store, "a", L, 10)
    seen += submit(store, "a", mine)
    assert Counter(seen) == {s: MAX_LAPS for s in everything}


def test_crash_while_replacing():
    class Crash(MemoryStore):
        boom = False

        def update(self, *args, **kwargs):
            if self.boom:
                self.boom = False
                raise RuntimeError
            return super().update(*args, **kwargs)

    store = Crash()
    load(store)
    first = next_set(store, "a", L, 10)
    release(store, first["claim_id"], "a")
    store.boom = True
    with pytest.raises(RuntimeError):
        next_set(store, "b", L, 10)
    assert ids(next_set(store, "c", L, 10)) != ids(first)
    assert store.get("claims", first["claim_id"])["status"] == "replaced"
    assert ids(next_set(store, "b", L, 10)) == ids(first)


@pytest.mark.parametrize("how", ["translation", "same"])
def test_user_who_cannot_do_a_set_does_not_lose_it(how):
    store = MemoryStore()
    everything = load(store, n=3)
    one = sorted(everything)[0]
    if how == "translation":
        translate(store, "a", one)
    else:
        tid = translate(store, "x", one)
        store.create("checks", make_id("k", "a", tid), {
            "user_id": "a", "language_id": L, "translation_id": tid, "kind": "same", "answer": "accurate",
            "created_at": 1})
    assert set(work(store, "b")) == everything  # lap 0
    assert next_set(store, "a", L, 10) is None  # parks laps 1 and 2
    assert set(work(store, "c")) == everything
    assert set(work(store, "d")) == everything
    assert next_set(store, "e", L, 10) is None


def test_gold_sentences_drop_out_after_first_lap():
    store = MemoryStore()
    everything = load(store, n=6)
    gold = work(store, "a", grade="gold")
    rest = work(store, "b")
    assert set(gold) | set(rest) == everything
    assert Counter(drain(store)) == {s: MAX_LAPS - 1 for s in rest}


def test_claims_passed_by_user_do_not_hide_later_ones():
    store = MemoryStore()
    load(store, n=450)
    claims = [next_set(store, f"u{i}", L, 10) for i in range(130)]
    for i, claim in enumerate(claims):
        release(store, claim["claim_id"], f"u{i}")
    for claim in claims[:-1]:
        store.t["claims"][claim["claim_id"]]["passed_by"].append("me")
    assert ids(next_set(store, "me", L, 10)) == ids(claims[-1])


def test_claims_user_cannot_do_are_examined_once():
    store = MemoryStore()
    load(store, n=90)
    claims = [next_set(store, f"u{i}", L, 10) for i in range(30)]
    for i, claim in enumerate(claims):
        release(store, claim["claim_id"], f"u{i}")
    for claim in claims[:25]:
        translate(store, "me", ids(claim)[0])
    assert next_set(store, "me", L, 10) is None  # both per-request limits reached
    assert all("me" in store.t["claims"][c["claim_id"]]["passed_by"] for c in claims[:20])
    assert ids(next_set(store, "me", L, 10)) == ids(claims[25])
