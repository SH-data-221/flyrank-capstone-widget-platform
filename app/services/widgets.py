"""Widget rules: ids, embed snippet, public config shape."""
import secrets

from ..config import settings


def new_widget_id() -> str:
    return "w_" + secrets.token_hex(5)


def snippet(widget_id: str) -> str:
    return f'<script src="{settings.public_base_url}/widget.js?id={widget_id}" async></script>'


def public_config(w: dict) -> dict:
    """What any website may see: no tenant id, no webhook URL, no origin allow-list."""
    return {k: w[k] for k in ("id", "type", "title", "description", "button_text", "fields", "display", "version")}


def origin_allowed(w: dict, origin: str | None) -> bool:
    allowed = w["allowed_origins"]
    if not allowed:
        return True
    return origin is not None and origin in allowed
