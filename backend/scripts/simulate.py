"""Stress-tests the real core.scoring.score() with made-up crowds. Run: uv run python scripts/simulate.py"""

import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from naijacorpus.core.scoring import score  # noqa: E402

SEEDS = 50
BROKEN = 0.05  # a seed is broken when more than this share of its Gold is bad
VOTES, MATCHES = 5, 3
TRAPS_PER_REAL = 0.25  # makes traps 20% of all check tasks
GRADES = ("gold", "silver", "bronze", "rejected")
CREW = ("honest", "guesser", "always_accept", "ring")


def population(n, mix):
    """Exact head counts (largest remainder), so "20% ring" really is 20%."""
    want = [n * m for m in mix]
    got = [int(w) for w in want]
    for i in sorted(range(len(mix)), key=lambda i: got[i] - want[i])[:n - sum(got)]:
        got[i] += 1
    return [k for k, m in zip(CREW, got) for _ in range(m)]


def run(seed, mix, smart, n_people=60, n_items=1200):
    rng = random.Random(seed)
    kind = population(n_people, mix)
    careful = [k == "honest" or (smart and k == "ring") for k in kind]
    skill = [rng.uniform(.70, .95) for _ in kind]

    items = []  # (author, good, junk)
    for _ in range(n_items):
        a = rng.randrange(n_people)
        good = rng.random() < (.8 if kind[a] == "honest" else .05)
        items.append((a, good, not good and kind[a] != "honest"))

    def vote(p, good, junk, own_crew):
        if kind[p] == "always_accept" or own_crew:
            return True
        if not careful[p]:
            return rng.random() < .5
        return good if rng.random() < (.97 if junk else skill[p]) else not good

    def match(p, good, junk, own_crew):
        if own_crew and smart:
            return True
        if not careful[p] or junk:
            return rng.random() < .25
        return rng.random() < (.95 if good else .60)

    def trap(p):
        if kind[p] == "guesser":
            return rng.random() < .5  # answers "accurate"
        return not (careful[p] and rng.random() < .97)

    checks = []
    for i, (a, good, junk) in enumerate(items):
        people = rng.sample([p for p in range(n_people) if p != a], VOTES + MATCHES)
        for slot, p in enumerate(people):
            own_crew = kind[p] == kind[a] == "ring"
            if slot < VOTES:
                ok = vote(p, good, junk, own_crew)
                checks.append((p, f"t{i}", "vote", "accurate" if ok else "wrong", None))
            else:
                ok = match(p, good, junk, own_crew)
                checks.append((p, f"t{i}", "match", "sentence", ok))
            if rng.random() < TRAPS_PER_REAL:
                accepted = trap(p)
                # own id: a trap must not use up one of the person's real checks
                checks.append((p, f"x{len(checks)}", "trap", "accurate" if accepted else "wrong", not accepted))
    rng.shuffle(checks)  # so the last-30-tests window is a real window

    translations = [{"id": f"t{i}", "author_id": f"p{a}"} for i, (a, _, _) in enumerate(items)]
    rows = [{"user_id": f"p{p}", "translation_id": t, "kind": k, "answer": ans, "correct": ok, "created_at": at}
            for at, (p, t, k, ans, ok) in enumerate(checks)]
    grades, reviewers = score(translations, rows)
    assert any(r["tests_n"] for r in reviewers.values())

    n = Counter()
    for i, (a, good, junk) in enumerate(items):
        g = grades[f"t{i}"]["grade"]
        n["items"] += 1
        n[g] += 1
        n[g, "bad"] += not good
        n[g, "ring_junk"] += junk and kind[a] == "ring"
        n["ring_junk"] += junk and kind[a] == "ring"
    for p, k in enumerate(kind):
        badge = reviewers.get(f"p{p}", {"badge": "bronze"})["badge"]
        n[k, "people"] += 1
        n[k, "weight"] += badge != "paused"
        n[k, "trusted"] += badge in ("silver", "gold")
    return n


def ratio(a, b):
    return a / b if b else None


def summarise(n):
    return {
        "share": {g: ratio(n[g], n["items"]) for g in GRADES},
        "bad": {g: ratio(n[g, "bad"], n[g]) for g in GRADES},
        "ring_junk_share_of": {g: ratio(n[g, "ring_junk"], n[g]) for g in GRADES},
        "ring_junk_reaching": {g: ratio(n[g, "ring_junk"], n["ring_junk"])
                               for g in GRADES},
        "ring_holding_weight": ratio(n["ring", "weight"], n["ring", "people"]),
        "ring_silver_or_gold": ratio(n["ring", "trusted"], n["ring", "people"]),
        "honest_paused": ratio(n["honest", "people"] - n["honest", "weight"], n["honest", "people"]),
    }


def pct(x):
    return "-" if x is None else f"{x:.1%}"


def scenarios():
    a, b = (.70, .10, .10, .10), (.40, .15, .15, .30)
    for smart in (False, True):
        ring = "smart" if smart else "careless"
        yield f"a 70% honest, {ring}", dict(mix=a, smart=smart)
        yield f"b 40% honest, {ring}", dict(mix=b, smart=smart)
    for r in (0, .1, .2, .3, .4):
        yield f"c smart ring {r:.0%}", dict(mix=(1 - r, 0, 0, r), smart=True)
    for r in (.45, .5):  # past the requested sizes, to find where it breaks
        yield f"c smart ring {r:.0%}", dict(mix=(1 - r, 0, 0, r), smart=True)
    for r in (.35, .4):
        yield f"e smart ring {r:.0%}, 20% careless", dict(mix=(.8 - r, .1, .1, r), smart=True)
    for smart in (False, True):
        ring = "smart" if smart else "careless"
        for label, mix in (("a", a), ("b", b)):
            yield f"d 12 people ({label}), {ring}", dict(mix=mix, smart=smart, n_people=12, n_items=200)


def main():
    start = time.perf_counter()
    results = {}
    for name, kw in scenarios():
        runs = [run(s, **kw) for s in range(SEEDS)]
        bad_gold = [ratio(n["gold", "bad"], n["gold"]) or 0 for n in runs]
        results[name] = summarise(sum(runs, Counter())) | {
            "worst_seed_bad_gold": max(bad_gold), "broken_seeds": sum(b > BROKEN for b in bad_gold)}
    head = (f"{'scenario':31}" + "".join(f"{g + ' share/bad':>17}" for g in GRADES)
            + f"{'ring junk in gold/silver':>26}{'ring junk->gold':>17}{'ring weight':>13}{'ring s/g':>10}{'honest paused':>15}{'ring junk->silver':>19}"
            + f"{'worst bad gold':>16}{'broken seeds':>14}")
    print(head)
    for name, r in results.items():
        cells = "".join(f"{pct(r['share'][g]) + ' / ' + pct(r['bad'][g]):>17}" for g in GRADES)
        junk = pct(r["ring_junk_share_of"]["gold"]) + " / " + pct(r["ring_junk_share_of"]["silver"])
        print(f"{name:31}{cells}{junk:>26}{pct(r['ring_junk_reaching']['gold']):>17}"
              f"{pct(r['ring_holding_weight']):>13}{pct(r['ring_silver_or_gold']):>10}{pct(r['honest_paused']):>15}"
              f"{pct(r['ring_junk_reaching']['silver']):>19}{pct(r['worst_seed_bad_gold']):>16}{r['broken_seeds']:>14}")
    out = Path(__file__).with_name("simulation_results.json")
    out.write_text(json.dumps({"seeds": SEEDS, "scenarios": results}, indent=1) + "\n")
    print(f"\n{time.perf_counter() - start:.1f} s, written to {out}")


if __name__ == "__main__":
    main()
