"""The public paths: widget script, cached config, and the hardened submission endpoint."""
import hashlib
import json
import re
import sqlite3
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from .. import repo
from ..config import ROOT, settings
from ..schemas import SubmissionIn
from ..services import submissions as submission_service
from ..services.auth import hash_ip
from ..services.ratelimit import limiter
from ..services.validation import FieldErrors
from ..services.widgets import public_config
from .common import client_ip, get_conn

router = APIRouter()

BUNDLE_SOURCE = (ROOT / "static" / "widget.js").read_text(encoding="utf-8")
BUNDLE_HASH = hashlib.sha256(BUNDLE_SOURCE.encode("utf-8")).hexdigest()[:10]
BUNDLE_PATH = f"/static/widget.{BUNDLE_HASH}.js"
IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_\-]{8,80}$")
JS = "application/javascript; charset=utf-8"


@router.api_route("/widget.js", methods=["GET", "HEAD"], include_in_schema=False)
def loader(id: str = ""):
    """Tiny loader behind the snippet: short cache, points at the current versioned bundle."""
    if not re.fullmatch(r"[A-Za-z0-9_\-]{3,40}", id):
        return Response("/* widget.js: missing or invalid ?id= */", media_type=JS, status_code=400)
    body = ("(function(){var c=document.currentScript;var s=document.createElement('script');"
            f"s.src={json.dumps(settings.public_base_url + BUNDLE_PATH)};s.async=true;"
            f"s.setAttribute('data-widget-id',{json.dumps(id)});"
            "c.parentNode.insertBefore(s,c.nextSibling);})();")
    return Response(body, media_type=JS, headers={"Cache-Control": "public, max-age=300"})


@router.api_route("/static/widget.{version}.js", methods=["GET", "HEAD"], include_in_schema=False)
def bundle(version: str):
    """The versioned bundle: its URL changes when its content changes, so it can be cached for a year."""
    if version != BUNDLE_HASH:
        return Response("/* unknown bundle version */", media_type=JS, status_code=404,
                        headers={"Cache-Control": "no-store"})
    return Response(BUNDLE_SOURCE, media_type=JS, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.api_route("/v1/public/widgets/{widget_id}/config", methods=["GET", "HEAD"])
def widget_config(widget_id: str, request: Request, conn: sqlite3.Connection = Depends(get_conn)):
    w = repo.public_widget(conn, widget_id)
    if w is None:
        return JSONResponse({"error": "widget not found"}, status_code=404, headers={"Cache-Control": "no-store"})
    etag = f'"{w["id"]}-v{w["version"]}"'
    headers = {"Cache-Control": "public, max-age=60", "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return JSONResponse(public_config(w), headers=headers)


@router.post("/v1/public/submissions", status_code=201, responses={
    200: {"description": "idempotent replay: same Idempotency-Key, original result"},
    202: {"description": "accepted (also what a bot that filled the honeypot sees; nothing is stored)"},
    400: {"description": "malformed JSON or invalid fields"}, 403: {"description": "origin not allowed"},
    404: {"description": "unknown widget"}, 413: {"description": "payload too large"},
    429: {"description": "rate limited (Retry-After header)"}})
async def create_submission(request: Request, conn: sqlite3.Connection = Depends(get_conn)):
    ip = client_ip(request)
    ok, retry_after = limiter.take(f"ip:{hash_ip(ip, settings.ip_hash_salt)}", settings.rate_ip_burst, settings.rate_ip_refill)
    if not ok:
        return JSONResponse({"error": "too many submissions from this address, try again shortly",
                             "retry_after_seconds": retry_after}, status_code=429, headers={"Retry-After": str(retry_after)})

    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > settings.max_body_bytes:
        return JSONResponse({"error": f"payload too large (limit {settings.max_body_bytes} bytes)"}, status_code=413)
    body = b""
    async for chunk in request.stream():  # also enforce the limit when no Content-Length was sent
        body += chunk
        if len(body) > settings.max_body_bytes:
            return JSONResponse({"error": f"payload too large (limit {settings.max_body_bytes} bytes)"}, status_code=413)

    if "application/json" not in request.headers.get("content-type", ""):
        return JSONResponse({"error": "send the body as JSON with Content-Type: application/json"}, status_code=415)
    try:
        raw = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse({"error": "malformed JSON body"}, status_code=400)
    try:
        payload = SubmissionIn.model_validate(raw)
    except ValidationError as e:
        details = [{"field": ".".join(map(str, err["loc"])) or "body", "problem": err["msg"]} for err in e.errors()]
        return JSONResponse({"error": "invalid submission", "details": details}, status_code=400)

    key = request.headers.get("idempotency-key") or f"auto-{uuid.uuid4().hex}"
    if not IDEMPOTENCY_KEY.match(key):
        return JSONResponse({"error": "Idempotency-Key must be 8-80 characters of letters, digits, - or _"}, status_code=400)

    try:
        out = submission_service.submit(conn, payload, ip, request.headers.get("origin"), key)
    except FieldErrors as e:
        return JSONResponse({"error": "invalid submission", "details": e.errors}, status_code=400)
    return JSONResponse(out.body, status_code=out.status, headers=out.headers)
