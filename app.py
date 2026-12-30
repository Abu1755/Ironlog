from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

BASE_DIR = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("GYM_DB_PATH", BASE_DIR / "gym.db"))

KG_PER_LB = 0.45359237
KM_PER_MI = 1.609344

TAGS = ["Push", "Pull", "Legs", "Full Body", "Cardio", "General"]

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY", "dev-gym-tracker-secret")


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(DATABASE)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_exception: BaseException | None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATABASE)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS workouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workout_date TEXT NOT NULL,
                title TEXT NOT NULL,
                tag TEXT NOT NULL DEFAULT 'General',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workout_id INTEGER NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('strength', 'cardio')),
                exercise TEXT NOT NULL,
                sets INTEGER,
                reps INTEGER,
                weight_kg REAL,
                duration_min REAL,
                distance_km REAL,
                FOREIGN KEY (workout_id) REFERENCES workouts(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_workouts_date ON workouts(workout_date DESC);
            CREATE INDEX IF NOT EXISTS idx_entries_workout ON entries(workout_id);
            CREATE INDEX IF NOT EXISTS idx_entries_exercise ON entries(LOWER(exercise));
            """
        )
        conn.commit()
    finally:
        conn.close()


def parse_optional_int(raw: str) -> int | None:
    val = (raw or "").strip()
    if not val:
        return None
    num = int(val)
    if num < 0:
        raise ValueError("Value must be non-negative.")
    return num


def parse_optional_float(raw: str) -> float | None:
    val = (raw or "").strip()
    if not val:
        return None
    num = float(val)
    if num < 0:
        raise ValueError("Value must be non-negative.")
    return num


def compute_streak(dates: set[str]) -> int:
    if not dates:
        return 0
    today = date.today()
    current = today
    if current.isoformat() not in dates:
        current = today - timedelta(days=1)
        if current.isoformat() not in dates:
            return 0
    streak = 0
    while current.isoformat() in dates:
        streak += 1
        current -= timedelta(days=1)
    return streak


def format_num(val: float | None, decimals: int = 1) -> str:
    if val is None:
        return ""
    rounded = round(val, decimals)
    if float(rounded).is_integer():
        return str(int(rounded))
    return f"{rounded:.{decimals}f}".rstrip("0").rstrip(".")


@app.template_filter("fmt_num")
def fmt_num_filter(val: float | None, decimals: int = 1) -> str:
    return format_num(val, decimals)


@app.template_filter("pretty_date")
def pretty_date_filter(iso_date: str) -> str:
    try:
        dt = datetime.strptime(iso_date, "%Y-%m-%d").date()
        today = date.today()
        if dt == today:
            return "Today"
        if dt == today - timedelta(days=1):
            return "Yesterday"
        return dt.strftime("%b %d, %Y")
    except ValueError:
        return iso_date


@app.template_filter("date_with_ago")
def date_with_ago_filter(iso_date: str) -> str:
    try:
        dt = datetime.strptime(iso_date, "%Y-%m-%d").date()
        delta = (date.today() - dt).days
        formatted = dt.strftime("%b %d, %Y")
        if delta == 0:
            ago = "Today"
        elif delta == 1:
            ago = "1 day ago"
        elif delta > 1:
            ago = f"{delta} days ago"
        elif delta == -1:
            ago = "Tomorrow"
        else:
            ago = f"in {abs(delta)} days"
        return f"{formatted} ({ago})"
    except ValueError:
        return iso_date


def get_strength_prs(db: sqlite3.Connection) -> dict[str, float]:
    rows = db.execute(
        """
        SELECT LOWER(TRIM(exercise)) AS key, MAX(weight_kg) AS max_w
        FROM entries
        WHERE kind = 'strength' AND weight_kg IS NOT NULL AND weight_kg > 0
        GROUP BY LOWER(TRIM(exercise))
        """
    ).fetchall()
    return {row["key"]: float(row["max_w"]) for row in rows}


def fetch_workouts_with_entries(
    db: sqlite3.Connection,
    tag_filter: str = "",
    kind_filter: str = "",
    exercise_filter: str = "",
    limit: int | None = None,
) -> list[dict]:
    prs = get_strength_prs(db)

    query = "SELECT id, workout_date, title, tag, notes FROM workouts"
    conditions: list[str] = []
    params: list[object] = []

    if tag_filter and tag_filter != "All":
        conditions.append("tag = ?")
        params.append(tag_filter)

    if kind_filter in ("strength", "cardio"):
        conditions.append(
            "EXISTS (SELECT 1 FROM entries e WHERE e.workout_id = workouts.id AND e.kind = ?)"
        )
        params.append(kind_filter)

    ex_query = exercise_filter.strip().lower()
    if ex_query:
        conditions.append(
            "EXISTS (SELECT 1 FROM entries e WHERE e.workout_id = workouts.id AND LOWER(e.exercise) LIKE ?)"
        )
        params.append(f"%{ex_query}%")

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY workout_date DESC, id DESC"
    if limit is not None:
        query += " LIMIT ?"
        params.append(limit)

    workout_rows = db.execute(query, params).fetchall()
    if not workout_rows:
        return []

    workout_ids = [r["id"] for r in workout_rows]
    placeholders = ",".join("?" for _ in workout_ids)
    entry_rows = db.execute(
        f"""
        SELECT id, workout_id, kind, exercise, sets, reps, weight_kg, duration_min, distance_km
        FROM entries
        WHERE workout_id IN ({placeholders})
        ORDER BY id ASC
        """,
        workout_ids,
    ).fetchall()

    entries_by_workout: dict[int, list[dict]] = {wid: [] for wid in workout_ids}
    for row in entry_rows:
        if kind_filter in ("strength", "cardio") and row["kind"] != kind_filter:
            continue
        if ex_query and ex_query not in row["exercise"].lower():
            continue
        item = dict(row)
        item["is_pr"] = False
        if item["kind"] == "strength" and item["weight_kg"] and item["weight_kg"] > 0:
            key = item["exercise"].strip().lower()
            pr_val = prs.get(key)
            if pr_val is not None and abs(float(item["weight_kg"]) - pr_val) < 1e-6:
                item["is_pr"] = True
        entries_by_workout[row["workout_id"]].append(item)

    result = []
    for w in workout_rows:
        w_dict = dict(w)
        w_dict["entries"] = entries_by_workout.get(w["id"], [])
        if (kind_filter in ("strength", "cardio") or ex_query) and not w_dict["entries"]:
            continue
        result.append(w_dict)
    return result


def build_progress_chart(db: sqlite3.Connection, exercise_query: str) -> dict | None:
    name = exercise_query.strip()
    if not name:
        return None
    rows = db.execute(
        """
        SELECT w.workout_date, e.exercise, MAX(e.weight_kg) AS weight_kg
        FROM entries e
        JOIN workouts w ON w.id = e.workout_id
        WHERE e.kind = 'strength'
          AND e.weight_kg IS NOT NULL
          AND e.weight_kg > 0
          AND LOWER(TRIM(e.exercise)) = LOWER(TRIM(?))
        GROUP BY w.workout_date
        ORDER BY w.workout_date ASC
        """,
        (name,),
    ).fetchall()
    if len(rows) < 2:
        return None

    weights = [float(r["weight_kg"]) for r in rows]
    min_w = min(weights)
    max_w = max(weights)
    span = max_w - min_w if max_w > min_w else 1.0

    width = 600
    height = 140
    pad_x = 24
    pad_y = 20

    points = []
    for idx, r in enumerate(rows):
        x = pad_x + (idx / (len(rows) - 1)) * (width - 2 * pad_x)
        y = pad_y + (1.0 - (float(r["weight_kg"]) - min_w) / span) * (height - 2 * pad_y)
        points.append(
            {
                "x": round(x, 1),
                "y": round(y, 1),
                "date": r["workout_date"],
                "weight_kg": float(r["weight_kg"]),
            }
        )

    return {
        "exercise": rows[-1]["exercise"],
        "points": points,
        "polyline": " ".join(f"{p['x']},{p['y']}" for p in points),
        "min_kg": min_w,
        "max_kg": max_w,
        "latest_kg": weights[-1],
        "width": width,
        "height": height,
    }


def extract_entries_from_form(form) -> list[dict]:
    unit_system = form.get("unit_system", "metric")
    is_imperial = unit_system == "imperial"

    kinds = form.getlist("kind")
    exercises = form.getlist("exercise")
    sets_list = form.getlist("sets")
    reps_list = form.getlist("reps")
    weights_list = form.getlist("weight")
    durations_list = form.getlist("duration_min")
    distances_list = form.getlist("distance")

    parsed: list[dict] = []
    for i, raw_ex in enumerate(exercises):
        exercise = raw_ex.strip()
        if not exercise:
            continue
        kind = kinds[i] if i < len(kinds) and kinds[i] in ("strength", "cardio") else "strength"

        if kind == "strength":
            sets = parse_optional_int(sets_list[i] if i < len(sets_list) else "")
            reps = parse_optional_int(reps_list[i] if i < len(reps_list) else "")
            weight_val = parse_optional_float(weights_list[i] if i < len(weights_list) else "")
            weight_kg = None
            if weight_val is not None:
                weight_kg = weight_val * KG_PER_LB if is_imperial else weight_val
            parsed.append(
                {
                    "kind": "strength",
                    "exercise": exercise,
                    "sets": sets,
                    "reps": reps,
                    "weight_kg": weight_kg,
                    "duration_min": None,
                    "distance_km": None,
                }
            )
        else:
            duration_min = parse_optional_float(
                durations_list[i] if i < len(durations_list) else ""
            )
            dist_val = parse_optional_float(
                distances_list[i] if i < len(distances_list) else ""
            )
            distance_km = None
            if dist_val is not None:
                distance_km = dist_val * KM_PER_MI if is_imperial else dist_val
            parsed.append(
                {
                    "kind": "cardio",
                    "exercise": exercise,
                    "sets": None,
                    "reps": None,
                    "weight_kg": None,
                    "duration_min": duration_min,
                    "distance_km": distance_km,
                }
            )
    return parsed


# ---------------------------------------------------------------------------
# Routes (strictly 3 pages: /, /log, /history)
# ---------------------------------------------------------------------------

@app.route("/")
def dashboard():
    db = get_db()
    today = date.today()
    week_start = (today - timedelta(days=today.weekday())).isoformat()

    total_workouts = db.execute("SELECT COUNT(*) FROM workouts").fetchone()[0]
    week_workouts = db.execute(
        "SELECT COUNT(*) FROM workouts WHERE workout_date >= ?", (week_start,)
    ).fetchone()[0]
    week_cardio_min = db.execute(
        """
        SELECT COALESCE(SUM(e.duration_min), 0)
        FROM entries e
        JOIN workouts w ON w.id = e.workout_id
        WHERE e.kind = 'cardio' AND w.workout_date >= ?
        """,
        (week_start,),
    ).fetchone()[0]

    date_rows = db.execute("SELECT DISTINCT workout_date FROM workouts").fetchall()
    streak = compute_streak({r["workout_date"] for r in date_rows})

    top_prs = db.execute(
        """
        SELECT e.exercise, MAX(e.weight_kg) AS weight_kg, w.workout_date AS last_date
        FROM entries e
        JOIN workouts w ON w.id = e.workout_id
        WHERE e.kind = 'strength' AND e.weight_kg IS NOT NULL AND e.weight_kg > 0
        GROUP BY LOWER(TRIM(e.exercise))
        ORDER BY weight_kg DESC
        LIMIT 5
        """
    ).fetchall()

    recent_workouts = fetch_workouts_with_entries(db, limit=5)

    return render_template(
        "dashboard.html",
        total_workouts=total_workouts,
        week_workouts=week_workouts,
        week_cardio_min=week_cardio_min,
        streak=streak,
        top_prs=top_prs,
        recent_workouts=recent_workouts,
    )


@app.route("/log", methods=["GET", "POST"])
def log_workout():
    db = get_db()
    edit_id = request.args.get("edit", type=int) or request.form.get("edit_id", type=int)

    if request.method == "POST":
        workout_date = (request.form.get("workout_date") or "").strip() or date.today().isoformat()
        tag = (request.form.get("tag") or "General").strip()
        if tag not in TAGS:
            tag = "General"
        title = (request.form.get("title") or "").strip()
        notes = (request.form.get("notes") or "").strip()

        try:
            datetime.strptime(workout_date, "%Y-%m-%d")
        except ValueError:
            flash("Please pick a valid date.", "error")
            return redirect(url_for("log_workout", edit=edit_id) if edit_id else url_for("log_workout"))

        try:
            entries = extract_entries_from_form(request.form)
        except ValueError:
            flash("Sets, reps, weight, duration, and distance must be valid non-negative numbers.", "error")
            return redirect(url_for("log_workout", edit=edit_id) if edit_id else url_for("log_workout"))

        if not entries:
            flash("Add at least one exercise before saving.", "error")
            return redirect(url_for("log_workout", edit=edit_id) if edit_id else url_for("log_workout"))

        if not title:
            title = f"{tag} Session" if tag != "General" else entries[0]["exercise"]

        if edit_id:
            existing = db.execute("SELECT id FROM workouts WHERE id = ?", (edit_id,)).fetchone()
            if not existing:
                flash("Workout not found.", "error")
                return redirect(url_for("history"))
            db.execute(
                "UPDATE workouts SET workout_date = ?, title = ?, tag = ?, notes = ? WHERE id = ?",
                (workout_date, title, tag, notes, edit_id),
            )
            db.execute("DELETE FROM entries WHERE workout_id = ?", (edit_id,))
            workout_id = edit_id
            msg = "Workout updated."
        else:
            cur = db.execute(
                "INSERT INTO workouts (workout_date, title, tag, notes) VALUES (?, ?, ?, ?)",
                (workout_date, title, tag, notes),
            )
            workout_id = cur.lastrowid
            msg = "Workout saved."

        db.executemany(
            """
            INSERT INTO entries (workout_id, kind, exercise, sets, reps, weight_kg, duration_min, distance_km)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    workout_id,
                    e["kind"],
                    e["exercise"],
                    e["sets"],
                    e["reps"],
                    e["weight_kg"],
                    e["duration_min"],
                    e["distance_km"],
                )
                for e in entries
            ],
        )
        db.commit()
        flash(msg, "success")
        return redirect(url_for("history"))

    workout = None
    workout_entries: list[dict] = []
    if edit_id:
        row = db.execute(
            "SELECT id, workout_date, title, tag, notes FROM workouts WHERE id = ?",
            (edit_id,),
        ).fetchone()
        if not row:
            flash("Workout not found.", "error")
            return redirect(url_for("history"))
        workout = dict(row)
        e_rows = db.execute(
            """
            SELECT kind, exercise, sets, reps, weight_kg, duration_min, distance_km
            FROM entries WHERE workout_id = ? ORDER BY id ASC
            """,
            (edit_id,),
        ).fetchall()
        workout_entries = [dict(r) for r in e_rows]

    strength_names = [
        r[0]
        for r in db.execute(
            "SELECT DISTINCT exercise FROM entries WHERE kind = 'strength' ORDER BY LOWER(exercise)"
        ).fetchall()
    ]
    cardio_names = [
        r[0]
        for r in db.execute(
            "SELECT DISTINCT exercise FROM entries WHERE kind = 'cardio' ORDER BY LOWER(exercise)"
        ).fetchall()
    ]

    return render_template(
        "log.html",
        tags=TAGS,
        today=date.today().isoformat(),
        workout=workout,
        workout_entries=workout_entries,
        strength_names=strength_names,
        cardio_names=cardio_names,
    )


@app.route("/history")
def history():
    db = get_db()
    tag_filter = request.args.get("tag", "All")
    kind_filter = request.args.get("kind", "all")
    exercise_filter = request.args.get("exercise", "").strip()

    workouts = fetch_workouts_with_entries(
        db,
        tag_filter=tag_filter,
        kind_filter=kind_filter,
        exercise_filter=exercise_filter,
    )
    all_exercises = [
        r[0]
        for r in db.execute(
            "SELECT DISTINCT exercise FROM entries ORDER BY LOWER(exercise)"
        ).fetchall()
    ]
    chart = build_progress_chart(db, exercise_filter) if exercise_filter else None

    return render_template(
        "history.html",
        workouts=workouts,
        tags=["All"] + TAGS,
        tag_filter=tag_filter,
        kind_filter=kind_filter,
        exercise_filter=exercise_filter,
        all_exercises=all_exercises,
        chart=chart,
    )


@app.route("/history/<int:workout_id>/delete", methods=["POST"])
def delete_workout(workout_id: int):
    db = get_db()
    cur = db.execute("DELETE FROM workouts WHERE id = ?", (workout_id,))
    db.commit()
    if cur.rowcount:
        flash("Workout deleted.", "success")
    else:
        flash("Workout not found.", "error")
    return redirect(url_for("history"))


init_db()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
