"""A crowd of fake people uses only the public API, from dataset upload to published files."""

import json
import random

import pytest

from naijacorpus import api, jobs
from naijacorpus.core.ingest import import_dataset
from naijacorpus.store import MemoryStore

WORDS = ("market school river teacher yam bridge doctor rain village lorry farmer music window kitchen soldier tailor "
         "goat election mosque church engine pepper blanket journey cousin festival hospital library football mirror").split()


def sentences(n, seed):
    r = random.Random(seed)
    out = set()
    while len(out) < n:
        out.add(" ".join(r.choice(WORDS) for _ in range(r.randint(3, 14))).capitalize() + ".")
    return sorted(out)


class Crowd:
    def __init__(self, seed=1):
        self.store, self.rng, self.now = MemoryStore(), random.Random(seed), 1_800_000_000
        self.calls = 0

    def call(self, user, method, path, body=None):
        self.calls += 1
        status, out = api.handle(self.store, user, lambda: True, method, path, body or {}, self.now, self.rng)
        json.dumps(out)
        return status, out

    def ok(self, *a):
        status, out = self.call(*a)
        assert status == 200, out
        return out

    def join(self, user, lang):
        self.ok(user, "GET", "/languages")
        self.ok(user, "PUT", "/me", {"display_name": user, "languages": [lang], "consent": True, "adult": True})

    def load(self, name, lines):
        return import_dataset(self.store, name, f"{name}.txt", "\n".join(lines).encode(), self.now)

    def turn(self, user, lang, mode="auto", careless=False):
        """One round of work. A good translation is '~' + the English; a bad one is not."""
        self.now += 30
        job = self.ok(user, "GET", f"/next?language={lang}&mode={mode}")
        if job["type"] == "translate":
            for s in job["sentences"]:
                bad = careless or self.rng.random() < .15
                text = f"blah {self.rng.randrange(10**9)} blah" if bad else f"~{s['text']} {user}"
                self.ok(user, "POST", "/translations", {"claim_id": job["claim_id"], "sentence_id": s["id"], "text": text})
        elif job["type"] == "check":
            for q in job["questions"]:
                if q["kind"] == "match":
                    right = [o["id"] for o in q["options"] if q["translation"].startswith("~" + o["text"])]
                    a = self.rng.choice(q["options"])["id"] if careless or not right else right[0]
                else:
                    good = q["translation"].startswith("~" + q["source_text"])
                    a = "accurate" if careless or good != (self.rng.random() < .1) else "wrong"
                self.ok(user, "POST", "/answers", {"task_id": q["task_id"], "answer": a})
        return job["type"]


@pytest.fixture(scope="module")
def world():
    c = Crowd()
    c.load("news", sentences(40, 1))
    c.load("proverbs", sentences(10, 2))
    people = {l: [f"{l}{i}" for i in range(16)] for l in ("yo", "ha")}
    for l, us in people.items():
        for u in us:
            c.join(u, l)
    c.reads0, c.writes0 = c.store.reads, c.store.writes
    for day in range(14):
        for l, us in people.items():
            for u in us:
                for _ in range(3):
                    c.turn(u, l, careless=u.endswith("15"))
        c.now += 86_400
        jobs.run_scoring(c.store, c.now)
    c.people = people
    return c


def published(c, lang):
    return [json.loads(x) for x in c.store.get_file("dataset", f"translations-{lang}.jsonl").decode().splitlines()]


def test_every_sentence_of_every_dataset_is_translated(world):
    assert len(world.store.t["sentences"]) == 50
    for lang in ("yo", "ha"):
        assert len({r["source_text"] for r in published(world, lang)}) == 50


def test_everything_is_published_with_a_grade_and_no_identity(world):
    for lang in ("yo", "ha"):
        rows = published(world, lang)
        stored = [t for t in world.store.t["translations"].values() if t["language_id"] == lang]
        assert len(rows) == len(stored)
        assert {r["grade"] for r in rows} >= {"gold", "rejected"}
        assert all(r["language"] == lang for r in rows)
        assert not {"author_id", "user_id", "created_at"} & set(rows[0])


def test_grades_follow_the_truth(world):
    for lang in ("yo", "ha"):
        rows = published(world, lang)
        gold = [r for r in rows if r["grade"] == "gold"]
        assert len(gold) > len(rows) * .3
        assert sum(r["translation"].startswith("blah") for r in gold) <= len(gold) * .03


def test_careless_person_loses_their_vote(world):
    badges = {r["user_id"]: r["badge"] for r in world.store.t["reviewers"].values()}
    assert badges["yo15"] == badges["ha15"] == "paused"
    assert sum(b in ("silver", "gold") for b in badges.values()) >= 20


def test_nobody_checks_their_own_work_or_twice(world):
    tr = world.store.t["translations"]
    checks = list(world.store.t["checks"].values())
    assert all(tr[k["translation_id"]]["author_id"] != k["user_id"] for k in checks)
    assert len({(k["user_id"], k["translation_id"]) for k in checks}) == len(checks)


def test_second_scoring_run_changes_nothing(world):
    before = json.dumps(world.store.t, sort_keys=True)
    jobs.run_scoring(world.store, world.now + 1)
    jobs.run_scoring(world.store, world.now + 2)
    assert json.dumps(world.store.t, sort_keys=True) == before


def test_questions_do_not_reveal_answers():
    c = Crowd(3)
    c.load("d", sentences(30, 4))
    for u in "abcdefgh":
        c.join(u, "yo")
    for u in "abcdefg":
        for _ in range(3):
            c.turn(u, "yo", "translate")
    seen = set()
    for _ in range(4):
        c.now += 30
        job = c.ok("h", "GET", "/next?language=yo&mode=check")
        again = c.ok("h", "GET", "/next?language=yo&mode=check")
        assert job == again, "a refresh must show the same questions"
        for q in job["questions"]:
            assert set(q) in ({"task_id", "kind", "source_text", "translation"}, {"task_id", "kind", "translation", "options"})
            assert q["kind"] in ("vote", "match")
            first = c.ok("h", "POST", "/answers", {"task_id": q["task_id"], "answer": "skip"})
            n = len(c.store.t["checks"])
            assert c.ok("h", "POST", "/answers", {"task_id": q["task_id"], "answer": "skip"}) == first
            assert len(c.store.t["checks"]) == n
            seen.add(q["kind"])
    kinds = {k["kind"] for k in c.store.t["checks"].values()}
    assert "trap" in kinds and "vote" in kinds


def test_rules_at_the_door():
    c = Crowd(5)
    c.load("d", sentences(9, 6))
    assert c.call(None, "GET", "/me")[0] == 401
    assert c.call("a", "GET", "/next?language=yo")[1]["error"] == "no_profile"
    c.ok("a", "GET", "/languages")
    base = {"display_name": "A", "languages": ["yo"], "adult": True}
    assert c.call("a", "PUT", "/me", base)[1]["error"] == "consent_needed"
    status, out = api.handle(c.store, "a", lambda: False, "PUT", "/me", {**base, "consent": True}, c.now, c.rng)
    assert out["error"] == "email_not_verified"
    c.join("a", "yo")
    c.join("b", "yo")
    assert c.call("a", "GET", "/next?language=ha")[1]["error"] == "not_your_language"
    job = c.ok("a", "GET", "/next?language=yo&mode=translate")
    s = job["sentences"][0]
    send = lambda user, text, sid=s["id"]: c.call(user, "POST", "/translations", {"claim_id": job["claim_id"], "sentence_id": sid, "text": text})[1]
    assert send("b", "hi")["error"] == "unknown_claim"
    assert send("a", "")["error"] == "empty"
    assert send("a", s["text"])["error"] == "same_as_english"
    assert send("a", "call 08031234567")["error"] == "private_data"
    assert send("a", "ok one") == send("a", "ok one") == send("a", "different") == {"ok": True}
    assert len(c.store.t["translations"]) == 1


def test_fix_and_withdraw():
    c = Crowd(7)
    c.load("d", sentences(9, 8))
    for u in "abc":
        c.join(u, "yo")
    c.turn("a", "yo", "translate")
    q = next(q for q in c.ok("b", "GET", "/next?language=yo&mode=check")["questions"] if q["kind"] == "vote")
    c.ok("b", "POST", "/answers", {"task_id": q["task_id"], "answer": "needs_fixing", "fix": "a better one"})
    fixes = [t for t in c.store.t["translations"].values() if t["fix_of"]]
    assert [(t["text"], t["author_id"]) for t in fixes] == [("a better one", "b")]
    c.now += 1000
    jobs.run_scoring(c.store, c.now)
    assert len(published(c, "yo")) == 4
    c.ok("a", "POST", "/withdraw")
    jobs.run_scoring(c.store, c.now + 1000)
    assert [r["translation"] for r in published(c, "yo")] == ["a better one"]
    assert c.call("a", "GET", "/next?language=yo")[1]["error"] == "withdrawn"


def test_crashed_export_still_removes_withdrawn_text_next_time():
    c = Crowd(7)
    c.load("d", sentences(6, 7))
    for user, lang in (("a", "ha"), ("b", "yo")):
        c.join(user, lang)
        c.turn(user, lang, "translate")
    c.now += 10_000
    jobs.run_scoring(c.store, c.now)
    public = lambda lang: c.store.get_file("dataset", f"translations-{lang}.jsonl").strip()
    assert public("ha") and public("yo")
    c.ok("b", "POST", "/withdraw")
    c.turn("a", "ha", "translate")  # new work in another language, so the job also has something to rescore
    c.now += 10_000
    save = c.store.put_file

    def broken(bucket, name, data):
        if name == "translations-yo.jsonl":
            raise OSError("storage is down")
        save(bucket, name, data)

    c.store.put_file = broken
    with pytest.raises(OSError):
        jobs.run_scoring(c.store, c.now)
    c.store.put_file = save
    jobs.run_scoring(c.store, c.now)
    assert not public("yo")
    ids = [json.loads(line)["translation_id"] for line in public("ha").splitlines()]
    assert len(ids) == len(set(ids)) == 6
