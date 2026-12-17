"""Owner API: widget CRUD + embed snippet. Everything is tenant-scoped; another tenant's widget is a 404."""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Response

from .. import repo
from ..schemas import WidgetCreate, WidgetUpdate
from ..services.widgets import new_widget_id, snippet
from .common import current_tenant, get_conn

router = APIRouter(prefix="/v1/widgets", tags=["widgets (owner)"])


def _out(w: dict) -> dict:
    return {**{k: v for k, v in w.items() if k != "tenant_id"}, "snippet": snippet(w["id"])}


@router.post("", status_code=201)
def create_widget(body: WidgetCreate, tenant: dict = Depends(current_tenant), conn: sqlite3.Connection = Depends(get_conn)):
    wid = new_widget_id()
    repo.insert_widget(conn, wid, tenant["id"], body.model_dump())
    return _out(repo.get_widget(conn, tenant["id"], wid))


@router.get("")
def list_widgets(tenant: dict = Depends(current_tenant), conn: sqlite3.Connection = Depends(get_conn)):
    return {"widgets": [_out(w) for w in repo.list_widgets(conn, tenant["id"])]}


@router.get("/{widget_id}")
def get_widget(widget_id: str, tenant: dict = Depends(current_tenant), conn: sqlite3.Connection = Depends(get_conn)):
    w = repo.get_widget(conn, tenant["id"], widget_id)
    if w is None:
        raise HTTPException(404, "widget not found")
    return _out(w)


@router.get("/{widget_id}/snippet")
def get_snippet(widget_id: str, tenant: dict = Depends(current_tenant), conn: sqlite3.Connection = Depends(get_conn)):
    if repo.get_widget(conn, tenant["id"], widget_id) is None:
        raise HTTPException(404, "widget not found")
    return {"widget_id": widget_id, "snippet": snippet(widget_id)}


@router.patch("/{widget_id}")
def update_widget(widget_id: str, body: WidgetUpdate, tenant: dict = Depends(current_tenant),
                  conn: sqlite3.Connection = Depends(get_conn)):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(400, "nothing to update")
    if "fields" in changes and repo.get_widget(conn, tenant["id"], widget_id) is not None:
        w = repo.get_widget(conn, tenant["id"], widget_id)
        if w["type"] == "signup" and not any(f["type"] == "email" for f in changes["fields"]):
            raise HTTPException(400, "a signup widget needs an email field")
    if not repo.update_widget(conn, tenant["id"], widget_id, changes):
        raise HTTPException(404, "widget not found")
    return _out(repo.get_widget(conn, tenant["id"], widget_id))


@router.delete("/{widget_id}", status_code=204)
def delete_widget(widget_id: str, tenant: dict = Depends(current_tenant), conn: sqlite3.Connection = Depends(get_conn)):
    if not repo.delete_widget(conn, tenant["id"], widget_id):
        raise HTTPException(404, "widget not found")
    return Response(status_code=204)
