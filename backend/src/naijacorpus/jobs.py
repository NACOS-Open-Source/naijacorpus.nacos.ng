"""The scheduled job: archive new rows, rescore the languages that changed, publish the dataset."""

import json
from collections import defaultdict

from .config import CHECK_ORDER, MATCHES_GOAL, VOTES_GOAL, VOTES_MAX
from .core.coverage import progress
from .core.scoring import points, score
from .core.text import make_id

SETTLE = 300  # leave very new rows for the next run, so none is missed while still being saved


def _lines(items):
    return "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items).encode()


def _read(store, bucket, name, default):
    data = store.get_file(bucket, name)
    return json.loads(data) if data else default


def _archive(store, now):
    """Copy rows added since last time into files, so each database row is read only once, ever."""
    row = store.get("state", "archive")
    state = json.loads(row["value"]) if row else {"after": {}, "chunks": {}}
    new = defaultdict(lambda: {"translations": [], "checks": []})
    sentences, datasets = {}, {d["id"]: d["name"] for d in store.scan("datasets")}
    for table in ("translations", "checks"):
        batch = list(store.scan(table, after=state["after"].get(table), older_than=now - SETTLE))
        if not batch:
            continue
        state["after"][table] = batch[-1]["id"]
        if table == "translations":
            ids = sorted({t["sentence_id"] for t in batch})
            for i in range(0, len(ids), 100):
                sentences |= {s["id"]: s for s in store.find("sentences", [("id", "in", ids[i:i + 100])], limit=100)}
        for r in batch:
            if table == "translations":
                s = sentences[r["sentence_id"]]
                r = {k: r[k] for k in ("id", "author_id", "fix_of", "lap", "text", "created_at")} | {
                    "dataset": datasets[r["dataset_id"]], "doc_id": s.get("doc_id"), "sentence_index": s.get("sentence_index"),
                    "source_text": s["text"], "language_id": r["language_id"]}
            new[r["language_id"]][table].append(r)
    for lang, tables in new.items():
        n = state["chunks"].get(lang, 0)
        # Same file name if the last run crashed before saving its position, so nothing is doubled.
        store.put_file("archive", f"raw-{lang}-{n}.jsonl",
                       _lines([{"table": t, **r} for t, rows in tables.items() for r in rows]))
        state["chunks"][lang] = n + 1
    return state, sorted(new)


def load_archive(store, lang, chunks):
    out = {"translations": [], "checks": []}
    for n in range(chunks):
        for line in store.get_file("archive", f"raw-{lang}-{n}.jsonl").decode().splitlines():
            r = json.loads(line)
            out[r.pop("table")].append(r)
    return out["translations"], out["checks"]


def _plan(grade, counted, votes, matches):
    """What a translation still needs after its first checks: (checks_n, checks_goal), or None.

    checks_n is a position in CHECK_ORDER, so moving it back to a 'match' slot asks for another match.
    """
    base = len(CHECK_ORDER)
    if counted < base or grade["grade"] in ("gold", "rejected"):
        return None
    if matches < MATCHES_GOAL and grade["match_rate"] is None:
        short = MATCHES_GOAL - matches
        slots = [i for i, k in enumerate(CHECK_ORDER) if k == "match"]
        return slots[-short], base
    if votes < VOTES_MAX and (grade["grade"] == "bronze" or votes < VOTES_GOAL):
        return base, base + VOTES_MAX - votes
    return None


def _rescore(store, lang, chunks):
    translations, checks = load_archive(store, lang, chunks)
    grades, reviewers = score(translations, checks)
    earned = points(translations, grades, checks, reviewers)
    old = _read(store, "archive", f"scores-{lang}.json", {"grades": {}, "reviewers": {}, "plans": {}})

    counted, votes, matches = defaultdict(int), defaultdict(int), defaultdict(int)
    for c in checks:
        if c["answer"] == "skip" or c["kind"] not in ("vote", "same", "match"):
            continue
        counted[c["translation_id"]] += 1
        if reviewers.get(c["user_id"], {}).get("badge") != "paused":
            (matches if c["kind"] == "match" else votes)[c["translation_id"]] += 1
    plans = {}
    for tid, g in grades.items():
        changes = {k: g[k] for k in g} if old["grades"].get(tid) != g else {}
        plan = _plan(g, counted[tid], votes[tid], matches[tid])
        if plan:
            plans[tid] = [*plan, counted[tid]]  # with the count, so new answers can trigger a new request
            if old["plans"].get(tid) != plans[tid]:
                changes |= {"checks_n": plan[0], "checks_goal": plan[1], "needs_checks": True}
        if changes:
            store.update("translations", tid, changes)
    changed = [{"id": make_id("r", u, lang), "user_id": u, "language_id": lang, **r}
               for u, r in reviewers.items() if old["reviewers"].get(u) != r]
    if changed:
        store.upsert_many("reviewers", changed)
    store.put_file("archive", f"scores-{lang}.json", json.dumps(
        {"grades": grades, "reviewers": reviewers, "plans": plans, "points": earned}).encode())


def run_scoring(store, now):
    state, dirty = _archive(store, now)
    for lang in dirty:
        _rescore(store, lang, state["chunks"][lang])
    if dirty:
        totals = defaultdict(int)
        for lang in state["chunks"]:
            for user, p in _read(store, "archive", f"scores-{lang}.json", {}).get("points", {}).items():
                totals[user] += p
        before = _read(store, "archive", "points.json", {})
        for user, p in totals.items():
            if before.get(user) != p:
                store.update("profiles", user, {"points": p})
        store.put_file("archive", "points.json", json.dumps(totals).encode())
    exported = export(store, now, state, dirty)
    # Saved last: if anything above fails, the next run repeats it safely.
    store.upsert_many("state", [{"id": "archive", "value": json.dumps(state)}])
    return {"rescored": dirty, **exported}


# --- publishing ---

README = """---
license: {licence}
task_categories: [translation]
tags: [nigerian-languages, low-resource]
---
# Naija Corpus

English sentences translated by volunteers into Nigerian languages. **Every** translation is included, good or bad.
Use `grade` to choose what you need.

| grade | meaning |
|---|---|
| gold | strong agreement, a trusted reviewer approved it, and readers could match it back to the English |
| silver | good agreement and readers could match it back to the English |
| bronze | not settled: see `reason` (unchecked, needs_more_checks, disputed, failed_match) |
| rejected | most reviewers said it is not accurate |

Grades come from volunteers, not professional translators. `support` is the weighted share of reviewers who said
"accurate". `match_rate` is how often readers picked the right English sentence out of four.
No contributor details are published.
"""


def export(store, now, state, languages):
    """Write the public files for the languages that changed, or for all when someone withdrew."""
    hidden = sorted(t["id"] for t in store.scan("translations", [("hidden", "=", True)]))
    withdrawn = hidden != _read(store, "archive", "hidden.json", [])
    if withdrawn:
        languages = sorted(state["chunks"])
    names = {l["id"]: l["name"] for l in store.scan("languages")}
    stats = _read(store, "dataset", "stats.json", {"languages": {}})
    skip = set(hidden)
    for lang in languages:
        translations, _ = load_archive(store, lang, state["chunks"][lang])
        grades = _read(store, "archive", f"scores-{lang}.json", {"grades": {}})["grades"]
        rows, by_grade = [], defaultdict(int)
        for t in translations:
            if t["id"] in skip:
                continue
            g = grades[t["id"]]
            by_grade[g["grade"]] += 1
            rows.append({"translation_id": t["id"], "dataset": t["dataset"], "doc_id": t["doc_id"],
                         "sentence_index": t["sentence_index"], "source_text": t["source_text"], "language": lang,
                         "language_name": names[lang], "translation": t["text"], "grade": g["grade"],
                         "reason": g["reason"], "support": g["support"], "votes": g["votes_n"],
                         "matches": g["matches_n"], "match_rate": g["match_rate"], "is_fix": bool(t["fix_of"]), "lap": t["lap"]})
        store.put_file("dataset", f"translations-{lang}.jsonl", _lines(rows))
        stats["languages"][lang] = {"name": names[lang], "translations": len(rows), "grades": dict(by_grade)}
    for lang in stats["languages"]:
        stats["languages"][lang]["coverage"] = progress(store, lang)
    stats["updated_at"] = now
    store.put_file("dataset", "stats.json", json.dumps(stats, ensure_ascii=False).encode())
    top = store.find("profiles", [("points", ">", 0)], ["-points"], 100)
    store.put_file("dataset", "leaderboard.json", json.dumps(
        [{"name": p["display_name"], "chapter": p.get("chapter"), "points": p["points"]} for p in top if not p["is_withdrawn"]],
        ensure_ascii=False).encode())
    store.put_file("dataset", "README.md", README.format(licence="other").encode())
    if withdrawn:  # only now: after a crash, the next run must still remove the hidden text everywhere
        store.put_file("archive", "hidden.json", json.dumps(hidden).encode())
    return {"exported": languages}
