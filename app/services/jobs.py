"""Background worker for side effects. The request path only enqueues; this thread does the slow, failure-prone work.

Retries: up to 3 attempts with backoff (1 s, then 2 s). After the 3rd failure the job is marked dead, an alert row is
written and an ALERT line is logged. A failed side effect never touches the stored submission.
"""
import json
import logging
import threading
import time

import httpx

from .. import repo
from ..config import ROOT
from ..db import connect

log = logging.getLogger("jobs")
MAX_ATTEMPTS = 3
OUTBOX = ROOT / "logs" / "outbox.jsonl"

# Fault injection for the evaluation probes (toggled via /dev/side-effects, DEV_MODE only).
FAULTS = {"confirmation_email": False, "webhook": False}


class SideEffectFailed(Exception):
    pass


def send_confirmation_email(sub: dict) -> None:
    if FAULTS["confirmation_email"]:
        raise SideEffectFailed("SMTP unavailable (fault injected)")
    to = sub["data"].get("email")
    if not to:
        return  # nothing to confirm (e.g. a contact form without an email field)
    OUTBOX.parent.mkdir(parents=True, exist_ok=True)
    with OUTBOX.open("a", encoding="utf-8") as f:  # local "mail catcher": what would have been sent
        f.write(json.dumps({"to": to, "subject": f"Thanks for signing up: {sub['widget_title']}",
                            "submission_id": sub["id"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")


def call_webhook(sub: dict) -> None:
    if FAULTS["webhook"]:
        raise SideEffectFailed("webhook endpoint unavailable (fault injected)")
    url = sub.get("webhook_url")
    if not url:
        return
    payload = {"event": "submission.created", "submission_id": sub["id"], "widget_id": sub["widget_id"],
               "data": sub["data"], "country": sub["country"], "created_at": sub["created_at"]}
    r = httpx.post(url, json=payload, timeout=5)
    if r.status_code >= 300:
        raise SideEffectFailed(f"webhook answered {r.status_code}")


HANDLERS = {"confirmation_email": send_confirmation_email, "webhook": call_webhook}


def run_one(conn) -> bool:
    """Run one due job if there is one. Returns True if a job was processed."""
    job = repo.claim_due_job(conn)
    if not job:
        return False
    sub = repo.submission_with_widget(conn, job["submission_id"])
    try:
        if sub is None:
            raise SideEffectFailed("submission no longer exists")
        HANDLERS[job["kind"]](sub)
        repo.finish_job(conn, job["id"])
        log.info("job %s %s done (attempt %s)", job["id"], job["kind"], job["attempts"])
    except Exception as e:  # noqa: BLE001 - any failure is retried or dead-lettered, never raised
        err = f"{type(e).__name__}: {e}"
        if job["attempts"] >= MAX_ATTEMPTS:
            repo.kill_job(conn, job["id"], err)
            log.error("ALERT job %s %s for submission %s failed %s times, giving up: %s",
                      job["id"], job["kind"], job["submission_id"], job["attempts"], err)
        else:
            delay = 2 ** (job["attempts"] - 1)  # 1 s, 2 s
            repo.retry_job(conn, job["id"], err, time.time() + delay)
            log.warning("job %s %s attempt %s failed (%s); retry in %ss", job["id"], job["kind"], job["attempts"], err, delay)
    return True


class Worker:
    def __init__(self, poll_seconds: float = 0.25):
        self.poll = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="jobs-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        conn = connect()
        while not self._stop.is_set():
            try:
                busy = run_one(conn)
            except Exception:  # noqa: BLE001 - the worker must survive anything
                log.exception("worker loop error")
                busy = False
            if not busy:
                self._stop.wait(self.poll)
