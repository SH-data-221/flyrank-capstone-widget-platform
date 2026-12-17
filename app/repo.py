"""The data layer: every SQL statement lives here, and every owner-facing query is scoped by tenant_id."""
import json
import sqlite3
import time


def _widget(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    w = dict(row)
    for k in ("fields", "allowed_origins", "display"):
        w[k] = json.loads(w[k])
    return w


# --- tenants -------------------------------------------------------------------------------------------
def create_tenant(conn, name: str, api_key_hash: str) -> int:
    return conn.execute("INSERT INTO tenants (name, api_key_hash) VALUES (?, ?)", (name, api_key_hash)).lastrowid


def tenant_by_key_hash(conn, api_key_hash: str) -> dict | None:
    row = conn.execute("SELECT id, name FROM tenants WHERE api_key_hash = ?", (api_key_hash,)).fetchone()
    return dict(row) if row else None


# --- widgets (owner side: always tenant-scoped) --------------------------------------------------------
def insert_widget(conn, widget_id: str, tenant_id: int, w: dict) -> None:
    conn.execute(
        "INSERT INTO widgets (id, tenant_id, type, title, description, button_text, fields, allowed_origins, display, webhook_url)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (widget_id, tenant_id, w["type"], w["title"], w["description"], w["button_text"], json.dumps(w["fields"]),
         json.dumps(w["allowed_origins"]), json.dumps(w["display"]), w.get("webhook_url")))


def list_widgets(conn, tenant_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM widgets WHERE tenant_id = ? ORDER BY created_at, id", (tenant_id,))
    return [_widget(r) for r in rows]


def get_widget(conn, tenant_id: int, widget_id: str) -> dict | None:
    return _widget(conn.execute("SELECT * FROM widgets WHERE id = ? AND tenant_id = ?", (widget_id, tenant_id)).fetchone())


def update_widget(conn, tenant_id: int, widget_id: str, changes: dict) -> bool:
    sets, args = [], []
    for k, v in changes.items():
        sets.append(f"{k} = ?")
        args.append(json.dumps(v) if k in ("fields", "allowed_origins", "display") else v)
    sets += ["version = version + 1", "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"]
    cur = conn.execute(f"UPDATE widgets SET {', '.join(sets)} WHERE id = ? AND tenant_id = ?", (*args, widget_id, tenant_id))
    return cur.rowcount == 1


def delete_widget(conn, tenant_id: int, widget_id: str) -> bool:
    return conn.execute("DELETE FROM widgets WHERE id = ? AND tenant_id = ?", (widget_id, tenant_id)).rowcount == 1


# --- widgets (public side: by id only, returns public fields) ------------------------------------------
def public_widget(conn, widget_id: str) -> dict | None:
    return _widget(conn.execute("SELECT * FROM widgets WHERE id = ?", (widget_id,)).fetchone())


# --- submissions ---------------------------------------------------------------------------------------
def find_submission(conn, widget_id: str, idempotency_key: str) -> dict | None:
    row = conn.execute("SELECT * FROM submissions WHERE widget_id = ? AND idempotency_key = ?",
                       (widget_id, idempotency_key)).fetchone()
    return dict(row) if row else None


def insert_submission(conn, s: dict) -> int:
    return conn.execute(
        "INSERT INTO submissions (widget_id, tenant_id, idempotency_key, data, ip_hash, origin, country, city, geo_provider)"
        " VALUES (:widget_id, :tenant_id, :idempotency_key, :data, :ip_hash, :origin, :country, :city, :geo_provider)", s).lastrowid


def list_submissions(conn, tenant_id: int, widget_id: str | None, limit: int, offset: int) -> list[dict]:
    q = "SELECT id, widget_id, data, origin, country, city, geo_provider, created_at FROM submissions WHERE tenant_id = ?"
    args: list = [tenant_id]
    if widget_id:
        q += " AND widget_id = ?"
        args.append(widget_id)
    q += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
    rows = conn.execute(q, (*args, limit, offset))
    return [{**dict(r), "data": json.loads(r["data"])} for r in rows]


def stats(conn, tenant_id: int, days: int) -> dict:
    total = conn.execute("SELECT COUNT(*) FROM submissions WHERE tenant_id = ?", (tenant_id,)).fetchone()[0]
    per_widget = conn.execute(
        "SELECT w.id AS widget_id, w.title, COUNT(s.id) AS submissions, MAX(s.created_at) AS last_submission_at"
        " FROM widgets w LEFT JOIN submissions s ON s.widget_id = w.id"
        " WHERE w.tenant_id = ? GROUP BY w.id ORDER BY submissions DESC, w.id", (tenant_id,)).fetchall()
    per_day = conn.execute(
        "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS submissions FROM submissions"
        " WHERE tenant_id = ? AND created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)"
        " GROUP BY day ORDER BY day", (tenant_id, f"-{days} days")).fetchall()
    by_country = conn.execute(
        "SELECT COALESCE(country, 'unknown') AS country, COUNT(*) AS submissions FROM submissions"
        " WHERE tenant_id = ? GROUP BY COALESCE(country, 'unknown') ORDER BY submissions DESC, country", (tenant_id,)).fetchall()
    return {"total_submissions": total, "per_widget": [dict(r) for r in per_widget],
            "per_day": [dict(r) for r in per_day], "by_country": [dict(r) for r in by_country]}


# --- jobs ----------------------------------------------------------------------------------------------
def enqueue_job(conn, kind: str, submission_id: int) -> None:
    conn.execute("INSERT OR IGNORE INTO jobs (kind, submission_id, run_at) VALUES (?, ?, ?)", (kind, submission_id, time.time()))


def claim_due_job(conn) -> dict | None:
    """Atomically take one due job (UPDATE ... RETURNING), so two workers can never run the same job."""
    row = conn.execute(
        "UPDATE jobs SET status = 'running', attempts = attempts + 1"
        " WHERE id = (SELECT id FROM jobs WHERE status = 'queued' AND run_at <= ? ORDER BY run_at LIMIT 1)"
        " RETURNING *", (time.time(),)).fetchone()
    return dict(row) if row else None


def finish_job(conn, job_id: int) -> None:
    conn.execute("UPDATE jobs SET status = 'done', last_error = NULL WHERE id = ?", (job_id,))


def retry_job(conn, job_id: int, error: str, run_at: float) -> None:
    conn.execute("UPDATE jobs SET status = 'queued', last_error = ?, run_at = ? WHERE id = ?", (error, run_at, job_id))


def kill_job(conn, job_id: int, error: str) -> None:
    conn.execute("UPDATE jobs SET status = 'dead', last_error = ? WHERE id = ?", (error, job_id))
    conn.execute("INSERT INTO alerts (job_id, message) VALUES (?, ?)", (job_id, error))


def submission_with_widget(conn, submission_id: int) -> dict | None:
    row = conn.execute("SELECT s.*, w.title AS widget_title, w.webhook_url FROM submissions s JOIN widgets w ON w.id = s.widget_id"
                       " WHERE s.id = ?", (submission_id,)).fetchone()
    return {**dict(row), "data": json.loads(row["data"])} if row else None


def jobs_for_submission(conn, submission_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT id, kind, status, attempts, last_error FROM jobs WHERE submission_id = ?"
                                          " ORDER BY id", (submission_id,))]


def recent_alerts(conn, limit: int = 20) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,))]
