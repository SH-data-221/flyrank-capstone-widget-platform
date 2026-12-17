"""Fault injection + inspection for the evaluation probes. Only mounted when DEV_MODE=true."""
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from .. import repo
from ..services import geo, jobs
from .common import get_conn

router = APIRouter(prefix="/dev", tags=["dev only (DEV_MODE)"])
WEBHOOK_INBOX: list[dict] = []


class GeoToggle(BaseModel):
    a: Literal["up", "down"] | None = None
    b: Literal["up", "down"] | None = None


class SideEffectToggle(BaseModel):
    email: Literal["ok", "fail"] | None = None
    webhook: Literal["ok", "fail"] | None = None


def _state() -> dict:
    return {"geo": {"mode": geo.settings.geo_mode, "a": "up" if geo.MOCK_A.up else "down", "b": "up" if geo.MOCK_B.up else "down"},
            "side_effects": {"email": "fail" if jobs.FAULTS["confirmation_email"] else "ok",
                             "webhook": "fail" if jobs.FAULTS["webhook"] else "ok"}}


@router.get("/state")
def state():
    return _state()


@router.post("/geo")
def toggle_geo(body: GeoToggle):
    if body.a:
        geo.MOCK_A.up = body.a == "up"
    if body.b:
        geo.MOCK_B.up = body.b == "up"
    return _state()


@router.post("/side-effects")
def toggle_side_effects(body: SideEffectToggle):
    if body.email:
        jobs.FAULTS["confirmation_email"] = body.email == "fail"
    if body.webhook:
        jobs.FAULTS["webhook"] = body.webhook == "fail"
    return _state()


@router.get("/jobs")
def jobs_of(submission_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return {"submission_id": submission_id, "jobs": repo.jobs_for_submission(conn, submission_id)}


@router.get("/alerts")
def alerts(conn: sqlite3.Connection = Depends(get_conn)):
    return {"alerts": repo.recent_alerts(conn)}


@router.post("/webhook-sink")
async def webhook_sink(request: Request):
    """A local stand-in for a customer's webhook receiver."""
    WEBHOOK_INBOX.append(await request.json())
    return {"received": True}


@router.get("/webhook-sink")
def webhook_inbox():
    return {"received": WEBHOOK_INBOX[-20:]}
