"""Measure database reads and writes per translation with a simulated crowd, against Appwrite Pro's monthly quota."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tests"))
from test_end_to_end import Crowd, sentences  # noqa: E402

from naijacorpus import jobs  # noqa: E402

READS, WRITES = 1_750_000, 750_000  # appwrite.io/docs/advanced/billing/database-reads-and-writes


def main(people=50, lines=300, days=12, rounds=4):
    c = Crowd(9)
    c.load("d", sentences(lines, 9))
    users = [f"u{i}" for i in range(people)]
    for u in users:
        c.join(u, "yo")
    r0, w0, calls0, lap_done = c.store.reads, c.store.writes, c.calls, None
    for day in range(1, days + 1):
        for _ in range(rounds):
            for u in users:
                c.turn(u, "yo")
        c.now += 80_000
        jobs.run_scoring(c.store, c.now)
        done = len({t["sentence_id"] for t in c.store.t["translations"].values()})
        if lap_done is None and done == lines:
            lap_done = day
    tr = c.store.t["translations"].values()
    n, graded = len(tr), sum(t["grade"] != "bronze" for t in tr)
    reads, writes = (c.store.reads - r0) / n, (c.store.writes - w0) / n
    print(f"{people} people, {lines} sentences, {days} days: every sentence translated on day {lap_done}")
    print(f"{n} translations, {graded} settled, {len(c.store.t['checks']) / n:.1f} checks each, {(c.calls - calls0) / n:.1f} API calls each")
    print(f"per translation: {reads:.0f} reads, {writes:.0f} writes -> about {min(READS / reads, WRITES / writes):,.0f} translations a month")


if __name__ == "__main__":
    main()
