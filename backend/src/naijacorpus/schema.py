"""Single source of truth for the database. infra/setup.py creates exactly this.

Column: (name, type, required). Types: id, str, text, int, float, bool; "[]" suffix = array.
No table gives users any permission: only the functions' API key can read or write.
Row ids are deterministic hashes (see core/text.py), so a duplicate insert fails instead of doubling.
"""

TABLES = {
    "datasets": {
        "columns": [("name", "str", True), ("source_lang", "str", True), ("status", "str", True),  # importing | ready | paused
                    ("sentences_n", "int", True), ("sets_n", "int", True), ("rejected_n", "int", True),
                    ("duplicates_n", "int", True), ("created_at", "int", True)],
        "indexes": [["status"]],
    },
    "sentences": {
        "columns": [("dataset_id", "id", True), ("seq", "int", True), ("set_no", "int", True),
                    ("text", "text", True), ("words", "int", True), ("doc_id", "str", False),
                    ("sentence_index", "int", False), ("reports_n", "int", True)],
        "indexes": [["dataset_id", "set_no"], ["dataset_id", "seq"]],
    },
    "languages": {
        "columns": [("name", "str", True), ("parent_id", "id", False), ("created_by", "id", False),
                    ("created_at", "int", True)],
        "indexes": [["parent_id"]],
    },
    "profiles": {  # row id = Appwrite user id
        "columns": [("display_name", "str", True), ("chapter", "str", False), ("zone", "str", False),
                    ("languages", "id[]", True), ("consent_version", "str", True), ("consent_at", "int", True),
                    ("rounds", "int", True), ("points", "int", True), ("is_withdrawn", "bool", True),
                    ("created_at", "int", True)],
        "indexes": [["points"]],
    },
    "lanes": {  # one per dataset and language: how far that language has walked through the dataset
        "columns": [("dataset_id", "id", True), ("language_id", "id", True), ("cursor", "int", True),
                    ("sets_n", "int", True)],
        "indexes": [["language_id"]],
    },
    "claims": {  # a set of sentences handed to one person
        "columns": [("user_id", "id", True), ("language_id", "id", True), ("dataset_id", "id", True),
                    ("set_no", "int", True), ("lap", "int", True), ("attempt", "int", True),
                    ("remaining", "id[]", True), ("passed_by", "id[]", True),
                    ("status", "str", True),  # open | done | released | replaced
                    ("expires_at", "int", True)],
        "indexes": [["user_id", "status"], ["language_id", "status", "expires_at"]],
    },
    "translations": {
        "columns": [("sentence_id", "id", True), ("dataset_id", "id", True), ("language_id", "id", True),
                    ("text", "text", True), ("author_id", "id", True), ("fix_of", "id", False),
                    ("lap", "int", True),
                    # checks_n is the live counter; votes_n and matches_n are written by the scoring job
                    ("checks_n", "int", True), ("checks_goal", "int", True), ("needs_checks", "bool", True),
                    ("votes_n", "int", True), ("matches_n", "int", True),
                    ("grade", "str", True), ("reason", "str", True),
                    ("support", "float", False), ("weight", "int", True), ("match_rate", "float", False),
                    ("hidden", "bool", True), ("created_at", "int", True)],
        "indexes": [["language_id", "needs_checks", "checks_n"], ["language_id", "grade"],
                    ["sentence_id", "language_id"], ["author_id"], ["hidden"]],
    },
    "tasks": {  # one row per handed-out set of questions, to save writes. The answers never leave the server.
        "columns": [("user_id", "id", True), ("language_id", "id", True), ("questions", "text", True),  # JSON list
                    ("answered", "bool", True), ("expires_at", "int", True)],
        "indexes": [["user_id", "answered"]],
    },
    "checks": {  # append-only: every answer ever given
        "columns": [("user_id", "id", True), ("language_id", "id", True), ("translation_id", "id", True),
                    ("kind", "str", True),    # vote | match | trap | known_good | same
                    ("answer", "str", True),  # accurate | needs_fixing | wrong | skip, or a sentence id for match
                    ("correct", "bool", False), ("created_at", "int", True)],
        "indexes": [["language_id"], ["translation_id"], ["user_id"]],
    },
    "reviewers": {  # one per user and language, written only by the scoring job
        "columns": [("user_id", "id", True), ("language_id", "id", True), ("badge", "str", True),
                    ("score", "float", True), ("votes_scored", "int", True),
                    ("tests_passed", "int", True), ("tests_n", "int", True)],
        "indexes": [["user_id"], ["language_id", "badge"]],
    },
    "state": {"columns": [("value", "text", True)], "indexes": []},
}

BUCKETS = {
    "uploads": {"public": False, "extensions": ["jsonl", "csv", "tsv", "txt"]},
    "archive": {"public": False, "extensions": ["jsonl", "json"]},
    "dataset": {"public": True, "extensions": ["jsonl", "json", "md"]},
}
