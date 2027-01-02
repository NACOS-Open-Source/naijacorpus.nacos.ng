"""Hand out sets so that every sentence gets translated, once per lap and per language.

A lane's cursor counts the sets handed out. The claim id is fixed by (lane, lap, set, attempt), so
only one person can win a set. Each winner increases the cursor once; nobody "repairs" a lost
increment. Claimed positions therefore stay a gap-free run at or ahead of the cursor: a crash costs
a failed lookup on later calls but can never skip a set.
"""

from ..config import CLAIM_TTL, MAX_LAPS
from ..store import Exists, Row, Store
from .text import make_id

# shortcut: one request closes or parks at most this many undoable sets, then returns None; the next
# request carries on from the cursor. Raise it if people see "nothing to do" while work remains.
MAX_PARKS = 20
MAX_LOOKS = 20  # same idea for released and expired claims examined by one request


def next_set(store: Store, user_id: str, language_id: str, now: int) -> dict | None:
    claim = (_own(store, user_id, language_id, now)
             or _take_over(store, user_id, language_id, now)
             or _new(store, user_id, language_id, now))
    if claim is None:
        return None
    sentences = [store.get("sentences", s) for s in claim["remaining"]]
    return {"claim_id": claim["id"], "dataset_id": claim["dataset_id"],
            "sentences": [{"id": s["id"], "text": s["text"]} for s in sentences]}


def _own(store: Store, user_id: str, language_id: str, now: int) -> Row | None:
    for claim in store.scan("claims", [("user_id", "=", user_id), ("status", "=", "open"),
                                       ("language_id", "=", language_id), ("expires_at", ">", now)]):
        if claim["remaining"]:
            return claim
    return None


def _look(store: Store, user_id: str, language_id: str, ids: list[str], lap: int) -> tuple[list[str], bool]:
    """The sentences still worth translating, and whether this user has already done any of them."""
    left, did = [], False
    for sentence_id in ids:
        found = store.find("translations", [("sentence_id", "=", sentence_id), ("language_id", "=", language_id)])
        if lap and any(t["grade"] == "gold" and not t["hidden"] for t in found):
            continue
        left.append(sentence_id)
        # Typing a translation someone else already gave leaves only a "same" check, not a row.
        did = did or any(
            t["author_id"] == user_id
            or (store.get("checks", make_id("k", user_id, t["id"])) or {}).get("kind") == "same"
            for t in found)
    return left, did


def _take_over(store: Store, user_id: str, language_id: str, now: int) -> Row | None:
    """Replace a released or expired claim that this user can do, oldest first."""
    language = ("language_id", "=", language_id)
    stale = [*store.scan("claims", [language, ("status", "=", "released")]),
             *store.scan("claims", [language, ("status", "=", "open"), ("expires_at", "<=", now)])]
    if not stale:
        return None
    ready = {d["id"] for d in store.scan("datasets", [("status", "=", "ready")])}
    looks = 0
    for old in sorted(stale, key=lambda c: c["expires_at"]):
        if user_id in old["passed_by"] or old["dataset_id"] not in ready:
            continue
        if looks == MAX_LOOKS:
            break
        looks += 1
        left, did = _look(store, user_id, language_id, old["remaining"], old["lap"])
        if not left:
            store.update("claims", old["id"], {"status": "done", "remaining": []})
            continue
        if did:
            # remembered, so this user never pays to examine it again
            store.update("claims", old["id"], {"passed_by": old["passed_by"] + [user_id]})
            continue
        lane_id = make_id("lane", old["dataset_id"], language_id)
        attempt = old["attempt"] + 1
        passed_by = old["passed_by"] + ([old["user_id"]] if old["user_id"] != user_id else [])
        row = {k: old[k] for k in ("language_id", "dataset_id", "set_no", "lap")}
        try:
            claim = store.create("claims", make_id("c", lane_id, old["lap"], old["set_no"], attempt), {
                **row, "user_id": user_id, "attempt": attempt, "remaining": left,
                "passed_by": passed_by, "status": "open", "expires_at": now + CLAIM_TTL})
        except Exists:
            claim = None
        # also on Exists: finishes the job of a winner that crashed before this line
        store.update("claims", old["id"], {"status": "replaced"})
        if claim:
            return claim
    return None


def _lanes(store: Store, language_id: str) -> list[tuple[Row, Row]]:
    """(dataset, lane) for every ready dataset, making missing lanes."""
    lanes = {x["dataset_id"]: x for x in store.scan("lanes", [("language_id", "=", language_id)])}
    out = []
    for dataset in store.scan("datasets", [("status", "=", "ready")]):
        if not dataset["sets_n"]:
            continue
        lane = lanes.get(dataset["id"])
        if lane is None:
            lane_id = make_id("lane", dataset["id"], language_id)
            try:
                lane = store.create("lanes", lane_id, {"dataset_id": dataset["id"], "language_id": language_id,
                                                       "cursor": 0, "sets_n": dataset["sets_n"]})
            except Exists:
                lane = store.get("lanes", lane_id)
        out.append((dataset, lane))
    return out


def _new(store: Store, user_id: str, language_id: str, now: int) -> Row | None:
    walk = [[dataset, lane, lane["cursor"]] for dataset, lane in _lanes(store, language_id)]
    parks = 0
    while parks < MAX_PARKS:
        walk = [w for w in walk if w[2] < w[1]["sets_n"] * MAX_LAPS]
        if not walk:
            break
        # lowest lap, then lowest share of that lap, then oldest dataset
        best = min(walk, key=lambda w: (w[2] // w[1]["sets_n"], w[2] % w[1]["sets_n"] / w[1]["sets_n"],
                                        w[0]["created_at"], w[0]["id"]))
        dataset, lane, position = best
        best[2] += 1
        lap, set_no = divmod(position, lane["sets_n"])
        claim_id = make_id("c", lane["id"], lap, set_no, 1)
        if store.get("claims", claim_id):
            continue
        ids = [s["id"] for s in store.find(
            "sentences", [("dataset_id", "=", dataset["id"]), ("set_no", "=", set_no)], ["seq"])]
        left, did = _look(store, user_id, language_id, ids, lap) if lap else (ids, False)
        # A set this user cannot do is still claimed, as released, so that others pick it up.
        status = "done" if not left else "released" if did else "open"
        try:
            claim = store.create("claims", claim_id, {
                "user_id": user_id, "language_id": language_id, "dataset_id": dataset["id"], "set_no": set_no,
                "lap": lap, "attempt": 1, "remaining": left, "passed_by": [user_id] if status == "released" else [],
                "status": status, "expires_at": now + CLAIM_TTL})
        except Exists:
            continue
        store.increment("lanes", lane["id"], "cursor")
        if status == "open":
            return claim
        parks += 1
    return None


def finish_sentence(store: Store, claim_id: str, user_id: str, sentence_id: str) -> None:
    claim = store.get("claims", claim_id)
    if not claim or claim["user_id"] != user_id or claim["status"] != "open" or sentence_id not in claim["remaining"]:
        return
    # shortcut: read-modify-write, so two parallel submits can leave a finished sentence in the set
    # (it gets asked again, never lost). Needs an atomic array removal in the Store to close.
    remaining = [s for s in claim["remaining"] if s != sentence_id]
    # status is only written when empty, so a release or takeover landing in between is not undone
    store.update("claims", claim_id, {"remaining": remaining, **({} if remaining else {"status": "done"})})


def release(store: Store, claim_id: str, user_id: str) -> None:
    claim = store.get("claims", claim_id)
    if claim and claim["user_id"] == user_id and claim["status"] == "open":
        passed_by = [u for u in claim["passed_by"] if u != user_id] + [user_id]
        store.update("claims", claim_id, {"status": "released", "passed_by": passed_by})


def progress(store: Store, language_id: str) -> list[dict]:
    lanes = {x["dataset_id"]: x for x in store.scan("lanes", [("language_id", "=", language_id)])}
    out = []
    for dataset in store.scan("datasets", [("status", "=", "ready")]):
        n = dataset["sets_n"]
        if not n:
            continue
        cursor = lanes.get(dataset["id"], {}).get("cursor", 0)
        lap = min(cursor // n, MAX_LAPS - 1)
        out.append({"dataset_id": dataset["id"], "name": dataset["name"],
                    "sets_handed": min(cursor - lap * n, n), "sets_n": n, "lap": lap})
    return out
