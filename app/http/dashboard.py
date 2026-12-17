"""Owner dashboard API: submissions and stats, tenant-scoped."""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import repo
from .common import current_tenant, get_conn

router = APIRouter(prefix="/v1/dashboard", tags=["dashboard (owner)"])


@router.get("/submissions")
def submissions(widget_id: str | None = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                tenant: dict = Depends(current_tenant), conn: sqlite3.Connection = Depends(get_conn)):
    if widget_id and repo.get_widget(conn, tenant["id"], widget_id) is None:
        raise HTTPException(404, "widget not found")
    return {"submissions": repo.list_submissions(conn, tenant["id"], widget_id, limit, offset), "limit": limit, "offset": offset}


@router.get("/stats")
def stats(days: int = Query(30, ge=1, le=365), tenant: dict = Depends(current_tenant),
          conn: sqlite3.Connection = Depends(get_conn)):
    return {"tenant": tenant["name"], "days": days, **repo.stats(conn, tenant["id"], days)}
