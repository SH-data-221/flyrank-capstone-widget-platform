"""Shared HTTP helpers: DB per request, tenant auth, client IP, JSON errors."""
import sqlite3
from typing import Iterator

from fastapi import Depends, Header, HTTPException, Request

from .. import repo
from ..config import settings
from ..db import connect
from ..services.auth import hash_key


def get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def current_tenant(authorization: str | None = Header(default=None), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing API key: send 'Authorization: Bearer <api key>'")
    tenant = repo.tenant_by_key_hash(conn, hash_key(authorization.removeprefix("Bearer ").strip()))
    if tenant is None:
        raise HTTPException(401, "invalid API key")
    return tenant


def client_ip(request: Request) -> str:
    if settings.trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "0.0.0.0"
