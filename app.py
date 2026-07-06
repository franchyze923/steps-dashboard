"""Steps dashboard: daily step counts pulled from Garmin Connect, SQLite-backed.

A background thread syncs from Garmin Connect on an interval (unofficial API
via the garminconnect library). Auth tokens are persisted to TOKEN_DIR so the
email/password login only happens when the token store is missing or expired.
"""
import logging
import os
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone

from flask import Flask, g, jsonify, request

DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(DATA_DIR, "steps.db")
TOKEN_DIR = os.environ.get("TOKEN_DIR", os.path.join(DATA_DIR, "garmin-tokens"))
SYNC_INTERVAL_MINUTES = int(os.environ.get("SYNC_INTERVAL_MINUTES", "60"))
# Initial backfill when the database is empty.
BACKFILL_DAYS = int(os.environ.get("BACKFILL_DAYS", "365"))
# Rolling window re-fetched every sync: catches late watch syncs revising
# recent days upward.
RESYNC_DAYS = int(os.environ.get("RESYNC_DAYS", "7"))
# Garmin's daily-steps endpoint rejects long ranges; chunk requests.
MAX_RANGE_DAYS = 28

app = Flask(__name__, static_folder="static", static_url_path="")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("steps")

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_steps (
  day        TEXT PRIMARY KEY,
  steps      INTEGER NOT NULL,
  goal       INTEGER,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_state (
  id         INTEGER PRIMARY KEY CHECK (id = 1),
  last_sync  TEXT,
  status     TEXT,
  error      TEXT
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    db.execute("INSERT OR IGNORE INTO sync_state (id, status) VALUES (1, 'never')")
    db.commit()
    db.close()


# --- Garmin sync (background thread; owns its own sqlite connection) --------

sync_wanted = threading.Event()


def garmin_client():
    import garminconnect

    garmin = garminconnect.Garmin()
    try:
        garmin.login(TOKEN_DIR)
        return garmin
    except Exception as e:  # noqa: BLE001 - any token failure falls back to creds
        log.info("token login failed (%s); trying credential login", e)
    email = os.environ.get("GARMIN_EMAIL", "")
    password = os.environ.get("GARMIN_PASSWORD", "")
    if not (email and password):
        raise RuntimeError(
            "no valid tokens in TOKEN_DIR and GARMIN_EMAIL/GARMIN_PASSWORD not set"
        )
    garmin = garminconnect.Garmin(email=email, password=password)
    garmin.login()
    garmin.garth.dump(TOKEN_DIR)
    log.info("credential login ok; tokens saved to %s", TOKEN_DIR)
    return garmin


def fetch_days(garmin, start, end):
    """Yield (day, steps, goal) from Garmin for [start, end], chunked."""
    while start <= end:
        chunk_end = min(start + timedelta(days=MAX_RANGE_DAYS - 1), end)
        for row in garmin.get_daily_steps(start.isoformat(), chunk_end.isoformat()):
            steps = row.get("totalSteps")
            if steps is None:
                continue
            yield row["calendarDate"], int(steps), row.get("stepGoal")
        start = chunk_end + timedelta(days=1)


def run_sync(db):
    garmin = garmin_client()
    today = date.today()
    have = db.execute("SELECT COUNT(*) FROM daily_steps").fetchone()[0]
    if have == 0:
        start = today - timedelta(days=BACKFILL_DAYS)
        log.info("empty database; backfilling from %s", start)
    else:
        start = today - timedelta(days=RESYNC_DAYS)
    n = 0
    for day, steps, goal in fetch_days(garmin, start, today):
        db.execute(
            "INSERT INTO daily_steps (day, steps, goal, updated_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT (day) DO UPDATE SET"
            " steps = excluded.steps, goal = excluded.goal,"
            " updated_at = excluded.updated_at",
            (day, steps, goal, now()),
        )
        n += 1
    db.execute(
        "UPDATE sync_state SET last_sync = ?, status = 'ok', error = NULL WHERE id = 1",
        (now(),),
    )
    db.commit()
    log.info("sync ok: %d days upserted (from %s)", n, start)


def sync_loop():
    db = sqlite3.connect(DB_PATH)
    while True:
        try:
            run_sync(db)
        except Exception as e:  # noqa: BLE001 - keep the loop alive, surface via API
            db.rollback()
            db.execute(
                "UPDATE sync_state SET status = 'error', error = ? WHERE id = 1",
                (str(e),),
            )
            db.commit()
            log.exception("sync failed")
        sync_wanted.wait(timeout=SYNC_INTERVAL_MINUTES * 60)
        sync_wanted.clear()


# --- API ---------------------------------------------------------------------


@app.get("/healthz")
def healthz():
    get_db().execute("SELECT 1")
    return {"ok": True}


@app.get("/")
def index():
    return app.send_static_file("index.html")


def sync_info(db):
    row = db.execute(
        "SELECT last_sync, status, error FROM sync_state WHERE id = 1"
    ).fetchone()
    return dict(row) if row else {"last_sync": None, "status": "never", "error": None}


@app.get("/api/steps")
def api_steps():
    days = min(int(request.args.get("days", 365)), 3650)
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    rows = [
        dict(r)
        for r in get_db().execute(
            "SELECT day, steps, goal FROM daily_steps WHERE day >= ? ORDER BY day",
            (since,),
        )
    ]
    return jsonify({"days": rows, "sync": sync_info(get_db())})


@app.get("/api/summary")
def api_summary():
    db = get_db()
    today = date.today()

    def avg(n):
        since = (today - timedelta(days=n - 1)).isoformat()
        row = db.execute(
            "SELECT AVG(steps) FROM daily_steps WHERE day >= ?", (since,)
        ).fetchone()
        return round(row[0]) if row[0] is not None else None

    trow = db.execute(
        "SELECT steps, goal FROM daily_steps WHERE day = ?", (today.isoformat(),)
    ).fetchone()
    best = db.execute(
        "SELECT day, steps FROM daily_steps ORDER BY steps DESC LIMIT 1"
    ).fetchone()
    # Current goal streak: consecutive days (ending today or yesterday) >= goal.
    streak = 0
    d = today
    while True:
        row = db.execute(
            "SELECT steps, goal FROM daily_steps WHERE day = ?", (d.isoformat(),)
        ).fetchone()
        if row is None or not row["goal"] or row["steps"] < row["goal"]:
            if d == today:  # today isn't over; don't break the streak on it
                d -= timedelta(days=1)
                continue
            break
        streak += 1
        d -= timedelta(days=1)
    return jsonify(
        {
            "today": dict(trow) if trow else None,
            "avg_7d": avg(7),
            "avg_30d": avg(30),
            "best": dict(best) if best else None,
            "goal_streak": streak,
            "sync": sync_info(db),
        }
    )


@app.post("/api/sync")
def api_sync():
    sync_wanted.set()
    return {"ok": True, "note": "sync requested"}, 202


@app.get("/metrics")
def metrics():
    db = get_db()
    trow = db.execute(
        "SELECT steps, goal FROM daily_steps WHERE day = ?", (date.today().isoformat(),)
    ).fetchone()
    info = sync_info(db)
    ts = 0
    if info["last_sync"]:
        ts = int(datetime.fromisoformat(info["last_sync"]).timestamp())
    lines = [
        "# TYPE steps_today gauge",
        f"steps_today {trow['steps'] if trow else 0}",
        "# TYPE steps_goal gauge",
        f"steps_goal {(trow['goal'] if trow and trow['goal'] else 0)}",
        "# TYPE steps_last_sync_timestamp_seconds gauge",
        f"steps_last_sync_timestamp_seconds {ts}",
        "# TYPE steps_sync_ok gauge",
        f"steps_sync_ok {1 if info['status'] == 'ok' else 0}",
    ]
    return "\n".join(lines) + "\n", 200, {"Content-Type": "text/plain; version=0.0.4"}


init_db()
# Single gunicorn worker (-w 1): exactly one sync thread per pod.
threading.Thread(target=sync_loop, daemon=True, name="garmin-sync").start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
