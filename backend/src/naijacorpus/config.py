"""Every tunable number in one place. Times are in seconds."""

# --- coverage ---
SET_SIZE = 3                  # one short, one medium, one long sentence
MAX_LAPS = 3                  # independent translations we try to collect per sentence and language
CLAIM_TTL = 24 * 3600         # an unfinished set is handed to someone else after this
MAX_SENTENCES_PER_IMPORT = 50_000
MIN_WORDS, MAX_WORDS = 2, 40

# --- checking ---
CHECKS_PER_SET = 5
CHECK_ORDER = ("vote", "match", "vote", "match", "vote", "match", "vote", "vote")  # nth check of a translation
VOTES_GOAL, MATCHES_GOAL = CHECK_ORDER.count("vote"), CHECK_ORDER.count("match")
VOTES_MAX = 10                # raised to this when the first votes don't settle it
MATCH_OPTIONS = 4
TEST_RATE = 0.20              # share of check tasks that are hidden tests (traps, known-good)
TEST_RATE_PAUSED = 0.50       # paused reviewers get more, so they can earn their way back
CHECK_TTL = 24 * 3600
# Auto mode: translate every Nth round. First lap favours coverage, later laps favour checking.
TRANSLATE_EVERY_FIRST_LAP = 2
TRANSLATE_EVERY_LATER = 6

# --- reviewer badges, per language ---
WEIGHT = {"paused": 0, "bronze": 1, "silver": 2, "gold": 3}
SILVER_MIN_VOTES, SILVER_MIN_SCORE = 15, 0.75
GOLD_MIN_VOTES, GOLD_MIN_SCORE = 30, 0.85
PAUSE_MIN_VOTES, PAUSE_BELOW_SCORE = 15, 0.60
TEST_MIN, TEST_PAUSE_BELOW, TEST_WINDOW = 8, 0.75, 30
SETTLED_HIGH, SETTLED_LOW = 0.75, 0.25   # only clear results count towards a reviewer's score
SCORE_ROUNDS = 8

# --- translation grades ---
SILVER_WEIGHT, SILVER_SUPPORT = 3, 0.70
GOLD_WEIGHT, GOLD_SUPPORT = 6, 0.80
REJECT_WEIGHT, REJECT_SUPPORT = 3, 0.30
MATCH_MIN, MATCH_PASS = 2, 0.66

# --- points ---
POINTS_TRANSLATION = 10       # when it reaches Silver or Gold
POINTS_CHECK = 2              # per real check, once the translation is graded
POINTS_BADGE = {"silver": 50, "gold": 150}

MAX_LANGUAGES_PER_USER = 3
CONSENT_VERSION = "2027-01"
