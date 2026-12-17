"""The acceptance probes plus the shared requirements, as deterministic tests (mock geo, injected faults)."""
import itertools
import json

from app import db

ORIGIN = {"Origin": "http://localhost:5500"}
_keys = itertools.count(1)


def submit(client, fields=None, ip="203.0.113.10", widget="w_acme_signup", key=None, extra=None, headers=None):
    body = {"widget_id": widget, "fields": fields or {"email": "reader@example.com", "name": "Sam"}, **(extra or {})}
    h = {**ORIGIN, "X-Forwarded-For": ip, "Idempotency-Key": key or f"test-key-{next(_keys):06d}", **(headers or {})}
    return client.post("/v1/public/submissions", json=body, headers=h)


def auth(keys, tenant="Acme Books"):
    return {"Authorization": f"Bearer {keys[tenant]['api_key']}"}


def count(sql, *args):
    conn = db.connect()
    try:
        return conn.execute(sql, args).fetchone()[0]
    finally:
        conn.close()


# --- PROBE 1: valid cross-origin submission -> stored, 2xx, visible in the dashboard ----------------------------------
def test_probe1_valid_submission_stored_and_visible(client, keys):
    r = submit(client)
    assert r.status_code == 201 and r.headers["access-control-allow-origin"] == "http://localhost:5500"
    sid = r.json()["submission_id"]
    d = client.get("/v1/dashboard/submissions", headers=auth(keys)).json()["submissions"]
    assert d[0]["id"] == sid and d[0]["data"] == {"email": "reader@example.com", "name": "Sam"} and d[0]["country"] == "TN"


def test_preflight(client):
    r = client.options("/v1/public/submissions", headers={**ORIGIN, "Access-Control-Request-Method": "POST",
                                                          "Access-Control-Request-Headers": "content-type, idempotency-key"})
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == "http://localhost:5500"
    assert "POST" in r.headers["access-control-allow-methods"] and "Idempotency-Key" in r.headers["access-control-allow-headers"]


def test_origin_not_on_allow_list_is_403(client):
    r = submit(client, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and "not allowed" in r.json()["error"]


# --- PROBE 2: malformed and oversized payloads -> clean 4xx JSON, never 500 ------------------------------------------
def test_probe2_malformed_and_oversized(client):
    bad_json = client.post("/v1/public/submissions", content=b'{"widget_id": "w_acme_signup", "fields": ',
                           headers={**ORIGIN, "Content-Type": "application/json", "X-Forwarded-For": "203.0.113.20"})
    assert bad_json.status_code == 400 and bad_json.json() == {"error": "malformed JSON body"}
    wrong_shape = submit(client, ip="203.0.113.21", extra={"admin": True})
    assert wrong_shape.status_code == 400 and wrong_shape.json()["details"][0]["field"] == "admin"
    bad_email = submit(client, ip="203.0.113.22", fields={"email": "not-an-email"})
    assert bad_email.status_code == 400 and bad_email.json()["details"][0]["field"] == "fields.email"
    unknown_field = submit(client, ip="203.0.113.23", fields={"email": "a@b.co", "password": "x"})
    assert unknown_field.status_code == 400 and "unknown field" in unknown_field.text
    huge = submit(client, ip="203.0.113.24", fields={"email": "a@b.co", "name": "x" * 20000})
    assert huge.status_code == 413 and "too large" in huge.json()["error"]
    not_json = client.post("/v1/public/submissions", content=b"email=a@b.co",
                           headers={**ORIGIN, "Content-Type": "application/x-www-form-urlencoded", "X-Forwarded-For": "203.0.113.25"})
    assert not_json.status_code == 415
    assert count("SELECT COUNT(*) FROM submissions") == 0


# --- PROBE 3: burst -> 429s, a normal request right after still succeeds --------------------------------------------
def test_probe3_burst_gets_429_and_others_still_served(client):
    codes = [submit(client, ip="198.51.100.7").status_code for _ in range(12)]
    assert codes[:5] == [201] * 5 and set(codes[5:]) == {429}
    limited = submit(client, ip="198.51.100.7")
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) >= 1
    assert submit(client, ip="198.51.100.8").status_code == 201  # a legitimate visitor is unaffected
    assert client.get("/health").status_code == 200


def test_rate_limit_bucket_refills():
    from app.services.ratelimit import TokenBuckets
    b = TokenBuckets()
    assert all(b.take("k", 2, 2.0, now=0.0)[0] for _ in range(2))
    assert b.take("k", 2, 2.0, now=0.5) == (False, 2)
    assert b.take("k", 2, 2.0, now=2.5)[0] is True  # one token back after 2 s


# --- PROBE 4: geo fallback chain ---------------------------------------------------------------------------------------
def test_probe4_geo_fallback(client):
    client.post("/dev/geo", json={"a": "down"})
    r = submit(client, ip="192.0.2.1")
    assert r.status_code == 201 and r.json()["geo"] == {"country": "FR", "provider": "mock-b"}
    client.post("/dev/geo", json={"b": "down"})
    r = submit(client, ip="192.0.2.2")
    assert r.status_code == 201 and r.json()["geo"] == {"country": None, "provider": None}
    assert count("SELECT COUNT(*) FROM submissions WHERE geo_provider IS NULL") == 1


# --- PROBE 5: side effect throws -> submission still succeeds and is stored ------------------------------------------
def test_probe5_failing_side_effect_never_blocks(client, run_jobs):
    client.post("/dev/side-effects", json={"email": "fail", "webhook": "fail"})
    r = submit(client)
    assert r.status_code == 201
    sid = r.json()["submission_id"]
    run_jobs()
    js = client.get(f"/dev/jobs?submission_id={sid}").json()["jobs"]
    assert {j["kind"]: (j["status"], j["attempts"]) for j in js} == {"confirmation_email": ("dead", 3), "webhook": ("dead", 3)}
    assert len(client.get("/dev/alerts").json()["alerts"]) == 2
    assert count("SELECT COUNT(*) FROM submissions WHERE id = ?", sid) == 1


def test_side_effects_succeed_when_healthy(client, run_jobs, monkeypatch):
    import app.services.jobs as jobs_mod
    sent = []
    monkeypatch.setattr(jobs_mod.httpx, "post", lambda url, json, timeout: sent.append((url, json)) or type("R", (), {"status_code": 200})())
    sid = submit(client).json()["submission_id"]
    run_jobs()
    js = client.get(f"/dev/jobs?submission_id={sid}").json()["jobs"]
    assert all(j["status"] == "done" and j["attempts"] == 1 for j in js) and len(js) == 2
    assert sent and sent[0][1]["event"] == "submission.created"


# --- PROBE 6: honeypot -> silently dropped ---------------------------------------------------------------------------
def test_probe6_honeypot(client):
    r = submit(client, extra={"website": "http://spam.example"})
    assert r.status_code == 202 and r.json() == {"status": "received"}
    assert count("SELECT COUNT(*) FROM submissions") == 0


# --- Idempotency: the retried action happens once --------------------------------------------------------------------
def test_same_idempotency_key_stores_once(client):
    a = submit(client, key="retry-key-12345678")
    b = submit(client, key="retry-key-12345678")
    assert a.status_code == 201 and b.status_code == 200 and b.headers["idempotent-replayed"] == "true"
    assert a.json() == b.json()  # the replay mirrors the first answer exactly
    assert count("SELECT COUNT(*) FROM submissions") == 1 and count("SELECT COUNT(*) FROM jobs") == 2


# --- Owner API: auth, CRUD, tenant isolation -------------------------------------------------------------------------
def test_owner_api_requires_auth(client):
    assert client.get("/v1/widgets").status_code == 401
    assert client.get("/v1/widgets", headers={"Authorization": "Bearer lc_wrong"}).status_code == 401


def test_widget_crud(client, keys):
    h = auth(keys)
    new = {"type": "signup", "title": "Launch list", "fields": [{"name": "email", "label": "Email", "type": "email", "required": True}],
           "allowed_origins": ["https://acme.example"]}
    r = client.post("/v1/widgets", json=new, headers=h)
    assert r.status_code == 201 and r.json()["snippet"].startswith('<script src="http://localhost:8000/widget.js?id=w_')
    wid = r.json()["id"]
    assert client.patch(f"/v1/widgets/{wid}", json={"title": "Launch list v2"}, headers=h).json()["version"] == 2
    assert len(client.get("/v1/widgets", headers=h).json()["widgets"]) == 2
    assert client.delete(f"/v1/widgets/{wid}", headers=h).status_code == 204
    assert client.get(f"/v1/widgets/{wid}", headers=h).status_code == 404
    bad = client.post("/v1/widgets", json={**new, "type": "survey"}, headers=h)
    assert bad.status_code == 400 and bad.json()["details"][0]["field"] == "type"
    no_email = client.post("/v1/widgets", json={**new, "fields": [{"name": "name", "label": "Name"}]}, headers=h)
    assert no_email.status_code == 400


def test_tenant_isolation(client, keys):
    submit(client)  # a submission to Acme's widget
    globex = auth(keys, "Globex Coffee")
    assert client.get("/v1/widgets/w_acme_signup", headers=globex).status_code == 404
    assert client.patch("/v1/widgets/w_acme_signup", json={"title": "pwned"}, headers=globex).status_code == 404
    assert client.delete("/v1/widgets/w_acme_signup", headers=globex).status_code == 404
    assert client.get("/v1/dashboard/submissions?widget_id=w_acme_signup", headers=globex).status_code == 404
    assert client.get("/v1/dashboard/submissions", headers=globex).json()["submissions"] == []
    assert client.get("/v1/dashboard/stats", headers=globex).json()["total_submissions"] == 0
    assert client.get("/v1/widgets/w_acme_signup", headers=auth(keys)).json()["title"].startswith("Get the Acme")


# --- Delivery: snippet, cached config, versioned bundle -----------------------------------------------------------------
def test_delivery_and_cache_headers(client):
    loader = client.get("/widget.js?id=w_acme_signup")
    assert loader.status_code == 200 and loader.headers["cache-control"] == "public, max-age=300"
    bundle_url = json.loads(loader.text.split("s.src=")[1].split(";")[0])
    assert "/static/widget." in bundle_url
    bundle = client.get(bundle_url.replace("http://localhost:8000", ""))
    assert bundle.status_code == 200 and bundle.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert client.get("/static/widget.0000000000.js").status_code == 404
    cfg = client.get("/v1/public/widgets/w_acme_signup/config", headers=ORIGIN)
    assert cfg.status_code == 200 and cfg.headers["cache-control"] == "public, max-age=60"
    assert set(cfg.json()) == {"id", "type", "title", "description", "button_text", "fields", "display", "version"}
    assert len(cfg.content) < 1024
    again = client.get("/v1/public/widgets/w_acme_signup/config", headers={"If-None-Match": cfg.headers["etag"]})
    assert again.status_code == 304
    assert client.get("/v1/public/widgets/w_nope/config").status_code == 404


def test_stats(client, keys):
    for i in range(3):
        submit(client, ip=f"203.0.113.{100 + i}")
    s = client.get("/v1/dashboard/stats", headers=auth(keys)).json()
    assert s["total_submissions"] == 3 and s["per_widget"][0]["submissions"] == 3
    assert s["by_country"] == [{"country": "TN", "submissions": 3}] and sum(d["submissions"] for d in s["per_day"]) == 3


def test_ip_is_stored_hashed(client):
    submit(client, ip="203.0.113.77")
    conn = db.connect()
    row = conn.execute("SELECT ip_hash FROM submissions").fetchone()
    conn.close()
    assert "203.0.113.77" not in row[0] and len(row[0]) == 32


def test_head_requests_on_delivery_routes(client):
    assert client.head("/v1/public/widgets/w_acme_signup/config").headers["etag"] == '"w_acme_signup-v1"'
    assert client.head("/widget.js?id=w_acme_signup").status_code == 200
