"""Demo data: two tenants (with fresh API keys) and one widget each. Re-running resets the demo database.

Run: python -m app.seed      -> keys are printed once and saved to .seed-keys.json (git-ignored)
"""
import json

from . import repo
from .config import ROOT, settings
from .db import connect, migrate
from .services.auth import hash_key, new_api_key

DEMO_ORIGINS = [f"http://localhost:{settings.demo_site_port}", f"http://127.0.0.1:{settings.demo_site_port}"]

WIDGETS = {
    "Acme Books": {
        "id": "w_acme_signup",
        "type": "signup", "title": "Get the Acme Books newsletter",
        "description": "One email a week with new arrivals. No spam, unsubscribe any time.",
        "button_text": "Subscribe",
        "fields": [{"name": "email", "label": "Email", "type": "email", "required": True, "max_length": 254},
                   {"name": "name", "label": "First name", "type": "text", "required": False, "max_length": 60}],
        "allowed_origins": DEMO_ORIGINS, "display": {"theme": "light", "position": "inline"},
        "webhook_url": f"{settings.public_base_url}/dev/webhook-sink",
    },
    "Globex Coffee": {
        "id": "w_globex_contact",
        "type": "contact", "title": "Talk to Globex Coffee",
        "description": "Questions about wholesale? Leave a message.",
        "button_text": "Send",
        "fields": [{"name": "name", "label": "Name", "type": "text", "required": True, "max_length": 80},
                   {"name": "message", "label": "Message", "type": "textarea", "required": True, "max_length": 1000}],
        "allowed_origins": [], "display": {"theme": "dark", "position": "inline"}, "webhook_url": None,
    },
}


def seed(write_keys: bool = True) -> dict:
    if settings.database_path.exists():
        settings.database_path.unlink()
    for suffix in ("-wal", "-shm"):
        p = settings.database_path.with_name(settings.database_path.name + suffix)
        if p.exists():
            p.unlink()
    conn = connect()
    migrate(conn)
    keys = {}
    for tenant_name, w in WIDGETS.items():
        key = new_api_key()
        tid = repo.create_tenant(conn, tenant_name, hash_key(key))
        repo.insert_widget(conn, w["id"], tid, {k: v for k, v in w.items() if k != "id"})
        keys[tenant_name] = {"api_key": key, "widget_id": w["id"]}
    conn.close()
    if write_keys:
        (ROOT / ".seed-keys.json").write_text(json.dumps(keys, indent=2), encoding="utf-8")
    return keys


if __name__ == "__main__":
    for name, k in seed().items():
        print(f"{name:14} widget={k['widget_id']:17} api_key={k['api_key']}")
    print("saved to .seed-keys.json (git-ignored)")
