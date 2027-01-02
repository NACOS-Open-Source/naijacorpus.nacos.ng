"""Grades translations and rates reviewers from the check log of ONE language. Pure: no Store."""

from collections import defaultdict

from .. import config as c

_TESTS = ("trap", "known_good")
_VOTES = ("vote", "same")
_VERDICT = ("silver", "gold", "rejected")


def _clean(translations, checks):
    """One check per (user, translation), earliest wins, authors' own dropped. Independent of input order."""
    author = {t["id"]: t["author_id"] for t in translations}
    seen, out = set(), []
    # The key covers every field that matters, so tied timestamps cannot make input order count.
    for k in sorted(checks, key=lambda k: (k["created_at"], k["user_id"], k["translation_id"], k["kind"],
                                           str(k["answer"]), str(k.get("correct")))):
        pair = k["user_id"], k["translation_id"]
        if pair not in seen and author.get(pair[1]) != pair[0]:
            seen.add(pair)
            out.append(k)
    return out


def _support(yes, total):
    return yes / total if total else None


def _badge(score, n):
    if n >= c.GOLD_MIN_VOTES and score >= c.GOLD_MIN_SCORE:
        return "gold"
    if n >= c.SILVER_MIN_VOTES and score >= c.SILVER_MIN_SCORE:
        return "silver"
    if n >= c.PAUSE_MIN_VOTES and score < c.PAUSE_BELOW_SCORE:
        return "paused"
    return "bronze"


def score(translations: list[dict], checks: list[dict]) -> tuple[dict, dict]:
    known = {t["id"] for t in translations}
    votes, matches = defaultdict(list), defaultdict(list)
    tests, users = defaultdict(list), set()
    for k in _clean(translations, checks):
        uid, tid, kind = k["user_id"], k["translation_id"], k["kind"]
        users.add(uid)
        if kind in _TESTS:
            if k.get("correct") is not None and k["answer"] != "skip":
                tests[uid].append(bool(k["correct"]))  # already oldest first
        elif k["answer"] == "skip" or tid not in known:
            continue
        elif kind in _VOTES:
            votes[tid].append((uid, k["answer"] == "accurate"))
        elif kind == "match":
            matches[tid].append((uid, bool(k.get("correct"))))

    window = {u: tests[u][-c.TEST_WINDOW:] for u in users}
    failed = {u for u, w in window.items()
              if len(w) >= c.TEST_MIN and (sum(w) + 4) / (len(w) + 5) < c.TEST_PAUSE_BELOW}
    weight = {u: 0 if u in failed else c.WEIGHT["bronze"] for u in users}

    def totals(tid):
        total = yes = 0
        for u, v in votes.get(tid, ()):
            total += weight[u]
            yes += weight[u] * v
        return yes, total

    badge, scores, scored = {u: "paused" if u in failed else "bronze" for u in users}, {}, {}
    for _ in range(c.SCORE_ROUNDS):
        agreed, n = defaultdict(int), defaultdict(int)
        for tid, vs in votes.items():
            yes, total = totals(tid)
            for u, v in vs:
                others = total - weight[u]
                if not others:
                    continue
                s = (yes - weight[u] * v) / others
                if s >= c.SETTLED_HIGH or s <= c.SETTLED_LOW:
                    n[u] += 1
                    agreed[u] += v == (s >= c.SETTLED_HIGH)
        for u in users:
            scores[u], scored[u] = (agreed[u] + 5) / (n[u] + 10), n[u]
            badge[u] = "paused" if u in failed else _badge(scores[u], n[u])
        weight = {u: c.WEIGHT[badge[u]] for u in users}

    grades = {}
    for tid in sorted(known):
        yes, total = totals(tid)
        support = _support(yes, total)
        vs = [(u, v) for u, v in votes.get(tid, ()) if badge[u] != "paused"]
        ms = [ok for u, ok in matches.get(tid, ()) if badge[u] != "paused"]
        rate = _support(sum(ms), len(ms))
        matched = len(ms) >= c.MATCH_MIN and rate >= c.MATCH_PASS
        grade = "bronze"
        if not vs and not ms:
            reason = "unchecked"
        elif total >= c.REJECT_WEIGHT and support <= c.REJECT_SUPPORT:
            grade = reason = "rejected"
        elif total < c.SILVER_WEIGHT:
            reason = "needs_more_checks"
        elif support < c.SILVER_SUPPORT:
            reason = "disputed"
        elif len(ms) < c.MATCH_MIN:
            reason = "needs_more_checks"
        elif not matched:
            reason = "failed_match"
        else:
            reason = "accepted"
            strong = any(v and badge[u] in ("silver", "gold") for u, v in vs)
            grade = "gold" if total >= c.GOLD_WEIGHT and support >= c.GOLD_SUPPORT and strong else "silver"
        grades[tid] = {"grade": grade, "reason": reason, "support": support, "weight": total,
                       "match_rate": rate, "votes_n": len(vs), "matches_n": len(ms)}

    reviewers = {u: {"badge": badge[u], "score": scores[u], "votes_scored": scored[u],
                     "tests_passed": sum(window[u]), "tests_n": len(window[u])} for u in sorted(users)}
    return grades, reviewers


def points(translations: list[dict], grades: dict, checks: list[dict], reviewers: dict) -> dict[str, int]:
    out = defaultdict(int)
    for t in translations:
        if grades.get(t["id"], {}).get("grade") in ("silver", "gold"):
            out[t["author_id"]] += c.POINTS_TRANSLATION
    for k in _clean(translations, checks):
        u = k["user_id"]
        if (k["kind"] in (*_VOTES, "match") and k["answer"] != "skip"
                and grades.get(k["translation_id"], {}).get("grade") in _VERDICT
                and reviewers.get(u, {}).get("badge") != "paused"):
            out[u] += c.POINTS_CHECK
    for u, r in reviewers.items():
        if r["badge"] in c.POINTS_BADGE:
            out[u] += c.POINTS_BADGE[r["badge"]]
    return dict(out)
