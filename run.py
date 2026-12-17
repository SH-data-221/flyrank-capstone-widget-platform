"""One command to run everything: python run.py

* the API on PUBLIC port (default 8000), with migrations and the background worker
* the demo "customer site" on a second origin (default 5500), so the widget really is cross-origin
* seeds demo data first if the database has no tenants yet
"""
import functools
import http.server
import threading

import uvicorn

from app.config import ROOT, settings
from app.db import connect, migrate


def ensure_seeded() -> None:
    conn = connect()
    migrate(conn)
    empty = conn.execute("SELECT COUNT(*) FROM tenants").fetchone()[0] == 0
    conn.close()
    if empty:
        from app.seed import seed
        for name, k in seed().items():
            print(f"seeded {name}: widget={k['widget_id']} api_key={k['api_key']}")


def serve_demo_site() -> None:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT / "demo-site"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", settings.demo_site_port), handler)
    threading.Thread(target=server.serve_forever, name="demo-site", daemon=True).start()
    print(f"demo customer site: http://localhost:{settings.demo_site_port}/  (a different origin from the API)")


if __name__ == "__main__":
    ensure_seeded()
    serve_demo_site()
    print(f"API: {settings.public_base_url}   docs: {settings.public_base_url}/docs   dashboard: {settings.public_base_url}/dashboard")
    uvicorn.run("app.main:app", host="127.0.0.1", port=settings.port, log_level="info")
