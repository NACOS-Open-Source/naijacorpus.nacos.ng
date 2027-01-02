"""Everything a signed-in person can do. No Appwrite here: main.py passes in who is calling."""

from .config import (CONSENT_VERSION, MAX_LANGUAGES_PER_USER, TRANSLATE_EVERY_FIRST_LAP, TRANSLATE_EVERY_LATER)
from .core import checking, coverage
from .core.checking import Problem
from .core.text import clean, make_id
from .store import Exists

# The prototype's list. Anyone can add a language or dialect with POST /languages.
LANGUAGES = {"yo": "Yoruba", "ha": "Hausa", "ig": "Igbo", "pcm": "Nigerian Pidgin", "ff": "Fulfulde", "tiv": "Tiv",
             "efi": "Efik", "ibb": "Ibibio", "kr": "Kanuri", "urh": "Urhobo", "ijc": "Ijaw (Izon)", "idu": "Idoma",
             "igl": "Igala", "anw": "Annang"}


def seed_languages(store, now):
    store.upsert_many("languages", [{"id": k, "name": v, "parent_id": None, "created_by": None, "created_at": now}
                                    for k, v in LANGUAGES.items()])


def handle(store, user_id, email_verified, method, path, body, now, rng):
    path, _, query = path.partition("?")
    args = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
    route = ROUTES.get((method, path.rstrip("/")))
    try:
        if not user_id:
            return 401, {"error": "signed_out", "message": "Sign in first."}
        if not route:
            return 404, {"error": "not_found", "message": "No such address."}
        if not isinstance(body, dict):
            raise Problem("bad_request", "Send a JSON object.")
        call, needs_profile = route
        profile = store.get("profiles", user_id)
        if needs_profile:
            if not profile:
                raise Problem("no_profile", "Finish setting up your profile first.")
            if profile["is_withdrawn"]:
                raise Problem("withdrawn", "You have withdrawn from the project.")
            if profile["consent_version"] != CONSENT_VERSION:
                raise Problem("consent_needed", "The terms have changed. Please review them.")
        return 200, call(store=store, user_id=user_id, profile=profile, args=args, body=body, now=now, rng=rng,
                         email_verified=email_verified)
    except Problem as p:
        return 400, {"error": p.code, "message": str(p)}


def _text(body, key, limit=128, required=True):
    value = body.get(key)
    value = clean(value) if isinstance(value, str) else ""
    if (required and not value) or len(value) > limit:
        raise Problem("bad_request", f"'{key}' is missing or too long.")
    return value


def _language(store, profile, language_id):
    if language_id not in profile["languages"]:
        raise Problem("not_your_language", "Add this language to your profile first.")
    return language_id


def get_me(store, user_id, profile, **_):
    if not profile:
        return {"profile": None, "consent_version": CONSENT_VERSION}
    reviews = store.find("reviewers", [("user_id", "=", user_id)], limit=MAX_LANGUAGES_PER_USER * 4)
    shown = ("display_name", "chapter", "zone", "languages", "points", "is_withdrawn", "consent_version")
    # A paused badge is shown as such, but scores stay private so nobody can probe for hidden tests.
    return {"profile": {k: profile.get(k) for k in shown}, "consent_version": CONSENT_VERSION,
            "badges": {r["language_id"]: r["badge"] for r in reviews}}


def put_me(store, user_id, profile, body, now, email_verified, **_):
    if profile and profile["is_withdrawn"]:
        raise Problem("withdrawn", "You have withdrawn from the project.")
    if body.get("consent") is not True or body.get("adult") is not True:
        raise Problem("consent_needed", "You must be 18 or older and accept the terms.")
    languages = body.get("languages")
    if not isinstance(languages, list) or not 1 <= len(set(map(str, languages))) <= MAX_LANGUAGES_PER_USER:
        raise Problem("bad_request", f"Choose 1 to {MAX_LANGUAGES_PER_USER} languages.")
    languages = list(dict.fromkeys(map(str, languages)))
    if any(not store.get("languages", l) for l in languages):
        raise Problem("unknown_language", "One of these languages does not exist.")
    if not profile and not email_verified():
        raise Problem("email_not_verified", "Verify your email address first.")
    data = {"display_name": _text(body, "display_name", 60), "chapter": _text(body, "chapter", required=False),
            "zone": _text(body, "zone", required=False), "languages": languages,
            "consent_version": CONSENT_VERSION, "consent_at": now}
    if profile:
        store.update("profiles", user_id, data)
    else:
        try:
            store.create("profiles", user_id, {**data, "rounds": 0, "points": 0, "is_withdrawn": False, "created_at": now})
        except Exists:
            pass  # the same request sent twice
    return {"ok": True}


def get_languages(store, now, **_):
    rows = list(store.scan("languages"))
    if not rows:
        seed_languages(store, now)
        rows = list(store.scan("languages"))
    return {"languages": [{"id": r["id"], "name": r["name"], "parent_id": r.get("parent_id")} for r in rows]}


def post_languages(store, user_id, body, now, **_):
    name, parent = _text(body, "name", 60), body.get("parent_id")
    if parent and not store.get("languages", str(parent)):
        raise Problem("unknown_language", "The parent language does not exist.")
    for r in store.scan("languages"):
        if r["name"].casefold() == name.casefold():
            return {"id": r["id"]}
    lid = make_id("l", name.casefold())
    try:
        store.create("languages", lid, {"name": name, "parent_id": parent or None, "created_by": user_id, "created_at": now})
    except Exists:
        pass
    return {"id": lid}


def get_next(store, user_id, profile, args, now, rng, **_):
    lang, mode = _language(store, profile, args.get("language")), args.get("mode", "auto")
    if mode not in ("auto", "translate", "check"):
        raise Problem("bad_request", "mode must be auto, translate or check.")

    def translate():
        s = coverage.next_set(store, user_id, lang, now)
        return s and {"type": "translate", **s}

    def check():
        q = checking.next_checks(store, user_id, lang, now, rng)
        return q and {"type": "check", "questions": q}

    order = [translate, check]
    if mode == "auto":
        # Finish what you started before getting something new.
        if store.find("claims", [("user_id", "=", user_id), ("status", "=", "open"), ("language_id", "=", lang),
                                 ("expires_at", ">", now)], limit=1):
            return translate() or {"type": "none"}
        pending = checking.open_questions(store, user_id, lang, now)
        if pending:
            return {"type": "check", "questions": pending}
        lanes = coverage.progress(store, lang)
        every = TRANSLATE_EVERY_FIRST_LAP if not lanes or min(l["lap"] for l in lanes) == 0 else TRANSLATE_EVERY_LATER
        if profile["rounds"] % every:
            order.reverse()
        store.increment("profiles", user_id, "rounds")
    elif mode == "check":
        return check() or {"type": "none"}
    else:
        return translate() or {"type": "none"}
    return order[0]() or order[1]() or {"type": "none"}


def post_translations(store, user_id, body, now, **_):
    return checking.submit_translation(store, user_id, _text(body, "claim_id", 36), _text(body, "sentence_id", 36),
                                       body.get("text") if isinstance(body.get("text"), str) else "", now)


def post_release(store, user_id, body, **_):
    coverage.release(store, _text(body, "claim_id", 36), user_id)
    return {"ok": True}


def post_answers(store, user_id, body, now, **_):
    fix = body.get("fix") if isinstance(body.get("fix"), str) else None
    return checking.answer(store, user_id, _text(body, "task_id", 50), _text(body, "answer", 36), now, fix)


def post_reports(store, user_id, body, **_):
    sid = _text(body, "sentence_id", 36)
    if not store.get("sentences", sid):
        raise Problem("unknown_sentence", "No such sentence.")
    try:
        store.create("state", make_id("report", user_id, sid), {"value": _text(body, "reason", 300)})
        store.increment("sentences", sid, "reports_n")
    except Exists:
        pass
    return {"ok": True}


def post_withdraw(store, user_id, **_):
    """Hide everything this person wrote from future exports and stop new work."""
    for t in list(store.scan("translations", [("author_id", "=", user_id), ("hidden", "=", False)])):
        store.update("translations", t["id"], {"hidden": True})
    store.update("profiles", user_id, {"is_withdrawn": True, "display_name": "Withdrawn"})
    return {"ok": True}


ROUTES = {  # (method, path): (function, needs a finished profile)
    ("GET", "/me"): (get_me, False), ("PUT", "/me"): (put_me, False),
    ("GET", "/languages"): (get_languages, False), ("POST", "/languages"): (post_languages, False),
    ("GET", "/next"): (get_next, True), ("POST", "/translations"): (post_translations, True),
    ("POST", "/release"): (post_release, True), ("POST", "/answers"): (post_answers, True),
    ("POST", "/reports"): (post_reports, True), ("POST", "/withdraw"): (post_withdraw, True),
}
