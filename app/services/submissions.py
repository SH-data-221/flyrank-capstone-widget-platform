"""The hardened submission path (everything after the HTTP layer parsed the body)."""
import json
import sqlite3
from dataclasses import dataclass

from .. import repo
from ..config import settings
from ..db import transaction
from . import geo
from .auth import hash_ip
from .ratelimit import limiter
from .validation import clean_fields
from .widgets import origin_allowed


def _received(row: dict) -> dict:
    """Same body for the first answer and for every replay of it."""
    return {"status": "received", "submission_id": row["id"], "geo": {"country": row["country"], "provider": row["geo_provider"]}}


@dataclass
class Outcome:
    status: int
    body: dict
    headers: dict | None = None


def submit(conn: sqlite3.Connection, payload, ip: str, origin: str | None, idempotency_key: str) -> Outcome:
    widget = repo.public_widget(conn, payload.widget_id)
    if widget is None:
        return Outcome(404, {"error": "widget not found"})
    if not origin_allowed(widget, origin):
        return Outcome(403, {"error": "this website is not allowed to submit to this widget"})

    ok, retry_after = limiter.take(f"widget:{widget['id']}", settings.rate_widget_burst, settings.rate_widget_refill)
    if not ok:
        return Outcome(429, {"error": "this form is receiving too many submissions, try again shortly",
                             "retry_after_seconds": retry_after}, {"Retry-After": str(retry_after)})

    # Honeypot: a hidden field humans never see. Bots fill it -> silently dropped, the bot sees a normal answer.
    if payload.website.strip():
        return Outcome(202, {"status": "received"})

    previous = repo.find_submission(conn, widget["id"], idempotency_key)
    if previous:
        return Outcome(200, _received(previous), {"Idempotent-Replayed": "true"})

    clean = clean_fields(widget, payload.fields)  # raises FieldErrors -> 400
    where = geo.enrich(ip)  # never raises; all providers down -> None values
    row = {"widget_id": widget["id"], "tenant_id": widget["tenant_id"], "idempotency_key": idempotency_key,
           "data": json.dumps(clean, ensure_ascii=False), "ip_hash": hash_ip(ip, settings.ip_hash_salt), "origin": origin,
           "country": where["country"], "city": where["city"], "geo_provider": where["provider"]}
    try:
        with transaction(conn):
            sid = repo.insert_submission(conn, row)
            repo.enqueue_job(conn, "confirmation_email", sid)
            if widget.get("webhook_url"):
                repo.enqueue_job(conn, "webhook", sid)
    except sqlite3.IntegrityError:
        # Two retries raced past the lookup above; the UNIQUE(widget_id, idempotency_key) constraint decides.
        previous = repo.find_submission(conn, widget["id"], idempotency_key)
        return Outcome(200, _received(previous), {"Idempotent-Replayed": "true"})
    return Outcome(201, _received({"id": sid, "country": where["country"], "geo_provider": where["provider"]}))
