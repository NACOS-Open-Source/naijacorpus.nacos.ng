import random
import time

import pytest

from naijacorpus import config as c
from naijacorpus.core.scoring import points, score


def tr(tid, author="author"):
    return {"id": tid, "author_id": author}


def ck(user, tid, kind="vote", answer="accurate", correct=None, at=0):
    return {"user_id": user, "translation_id": tid, "kind": kind, "answer": answer,
            "correct": correct, "created_at": at}


def panel(tid="t", yes=5, no=0, right=3, wrong=0):
    out = [ck(f"v{i}", tid, answer="accurate" if i < yes else "wrong") for i in range(yes + no)]
    return out + [ck(f"m{i}", tid, "match", "s", i < right) for i in range(right + wrong)]


def grade(checks):
    return score([tr("t")], checks)[0]["t"]


def seasoned(users, n=16):
    """Enough agreed votes, on other translations, to lift these users to silver."""
    ts = [tr(f"w{i}") for i in range(n)]
    return ts, [ck(u, t["id"]) for t in ts for u in users]


@pytest.mark.parametrize("checks,expected", [
    ([], ("bronze", "unchecked")),
    (panel(yes=2, right=0), ("bronze", "needs_more_checks")),
    (panel(right=1), ("bronze", "needs_more_checks")),
    (panel(yes=3, no=2), ("bronze", "disputed")),
    (panel(right=1, wrong=2), ("bronze", "failed_match")),
    (panel(yes=7, no=3, right=2, wrong=1), ("silver", "accepted")),  # support 0.7, match 2/3
    (panel(yes=3, no=7), ("rejected", "rejected")),                  # support 0.3
    (panel(yes=8), ("silver", "accepted")),                          # no silver approver, so not gold
])
def test_grade_and_reason(checks, expected):
    g = grade(checks)
    assert (g["grade"], g["reason"]) == expected


def test_gold_needs_seasoned_approver():
    ts, history = seasoned([f"v{i}" for i in range(5)])
    grades, reviewers = score([tr("t")] + ts, panel() + history)
    assert reviewers["v0"]["badge"] == "silver"
    assert grades["t"]["grade"] == "gold"
    earned = points([tr("t")] + ts, grades, panel() + history, reviewers)
    assert earned["author"] >= c.POINTS_TRANSLATION
    assert earned["v0"] >= c.POINTS_BADGE["silver"] + c.POINTS_CHECK


def test_gold_at_exact_support():
    ts, history = seasoned([f"v{i}" for i in range(5)])
    g = score([tr("t")] + ts, panel(yes=4, no=1) + history)[0]["t"]
    assert (g["grade"], g["support"]) == ("gold", 0.8)


def test_paused_by_votes():
    ts, history = seasoned([f"v{i}" for i in range(5)])
    checks = panel() + history + [ck("contrary", t["id"], answer="wrong") for t in ts]
    grades, reviewers = score([tr("t")] + ts, checks + [ck("contrary", "t", answer="wrong")])
    assert reviewers["contrary"]["badge"] == "paused" and reviewers["contrary"]["tests_n"] == 0
    assert grades["t"]["support"] == 1


def test_self_votes_and_repeats_ignored():
    base = panel(yes=2, right=3)
    own = base + [ck("author", "t"), ck("v0", "t", answer="wrong", at=9)]
    assert score([tr("t")], own) == score([tr("t")], base)


def test_traps_never_change_a_grade():
    base = panel()
    traps = [ck(f"x{i}", "t", kind, "accurate", i % 2 == 0) for i in range(6) for kind in ("trap", "known_good")]
    assert score([tr("t")], base + traps)[0] == score([tr("t")], base)[0]


def test_paused_reviewer_has_no_say():
    fails = [ck("bad", f"x{i}", "trap", correct=False) for i in range(c.TEST_MIN)]
    checks = panel() + [ck("bad", "t", answer="wrong"), ck("bad", "u", "match", "s", False)] + fails
    grades, reviewers = score([tr("t"), tr("u")], checks)
    assert reviewers["bad"]["badge"] == "paused" and reviewers["bad"]["tests_passed"] == 0
    assert grades["t"]["support"] == 1 and grades["t"]["votes_n"] == 5
    assert grades["u"]["reason"] == "unchecked"
    assert "bad" not in points([tr("t"), tr("u")], grades, checks, reviewers)


def random_log(n_checks, n_users=200, seed=1):
    rng = random.Random(seed)
    ts = [tr(f"t{i}", f"u{rng.randrange(n_users)}") for i in range(max(1, n_checks // 8))]
    checks = [ck(f"u{rng.randrange(n_users)}", rng.choice(ts)["id"], rng.choice(["vote", "vote", "match", "trap"]),
                 rng.choice(["accurate", "accurate", "wrong", "skip"]), rng.random() < .8, rng.randrange(50))
              for _ in range(n_checks)]
    return ts, checks


def test_order_independent():
    ts, checks = random_log(3000, n_users=20)
    first = score(ts, checks)
    random.Random(2).shuffle(ts)
    random.Random(3).shuffle(checks)
    assert score(ts, checks) == first


def test_100k_checks_fast():
    ts, checks = random_log(100_000)
    start = time.perf_counter()
    score(ts, checks)
    assert time.perf_counter() - start < 30
