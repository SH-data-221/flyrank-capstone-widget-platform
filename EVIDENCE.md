# EVIDENCE: one proof per requirement

All transcripts are real output from 2026-12-17. The API ran with `TRUST_PROXY=true python run.py` after `python -m app.seed`,
and the probes ran with `bash scripts/probes.sh` (re-run it yourself; it prints the same transcript). API keys are redacted.
`TRUST_PROXY=true` only lets the script pretend to be different visitors via `X-Forwarded-For`.

Automated suite (`python -m pytest -v`), deterministic: mock geo providers and injected faults.
```text
test_probe1_valid_submission_stored_and_visible PASSED [  5%]
test_preflight PASSED                            [ 11%]
test_origin_not_on_allow_list_is_403 PASSED      [ 16%]
test_probe2_malformed_and_oversized PASSED       [ 22%]
test_probe3_burst_gets_429_and_others_still_served PASSED [ 27%]
test_rate_limit_bucket_refills PASSED            [ 33%]
test_probe4_geo_fallback PASSED                  [ 38%]
test_probe5_failing_side_effect_never_blocks PASSED [ 44%]
test_side_effects_succeed_when_healthy PASSED    [ 50%]
test_probe6_honeypot PASSED                      [ 55%]
test_same_idempotency_key_stores_once PASSED     [ 61%]
test_owner_api_requires_auth PASSED              [ 66%]
test_widget_crud PASSED                          [ 72%]
test_tenant_isolation PASSED                     [ 77%]
test_delivery_and_cache_headers PASSED           [ 83%]
test_stats PASSED                                [ 88%]
test_ip_is_stored_hashed PASSED                  [ 94%]
test_head_requests_on_delivery_routes PASSED     [100%]
============================= 18 passed in 1.38s ==============================
```

---

## Widget management

### ☑ Authenticated CRUD endpoints for widgets; requests without valid auth are rejected
`tests/test_platform.py::test_widget_crud` creates (201, with snippet), patches (version → 2), lists, deletes (204),
then gets 404 and rejects `type: "survey"` and a signup widget without an email field (400).
`test_owner_api_requires_auth`: no key → 401, wrong key → 401. Live:
```text
no key: {"error":"missing API key: send 'Authorization: Bearer <api key>'"} 401
```

### ☑ Multi-tenant isolation proven: tenant A cannot read or modify tenant B's widgets or submissions
Globex Coffee's key against Acme Books' widget and data. It's a 404, not a 403, so we don't even reveal that the widget exists:
```text
GET /v1/widgets/w_acme_signup -> 404 {"error":"widget not found"}
PATCH /v1/widgets/w_acme_signup -> 404 {"error":"widget not found"}
DELETE /v1/widgets/w_acme_signup -> 404 {"error":"widget not found"}
GET /v1/dashboard/submissions?widget_id=w_acme_signup -> 404 {"error":"widget not found"}
Globex stats: {'tenant': 'Globex Coffee', 'total_submissions': 0}
no key: {"error":"missing API key: send 'Authorization: Bearer <api key>'"} 401
```
Every owner query in `app/repo.py` has `WHERE ... tenant_id = ?`, and `tenant_id` is copied onto each submission row.

## Widget delivery

### ☑ Embed snippet generated per widget · ☑ Config: small payload, correct cache headers · ☑ Versioned bundle
```text
{"widget_id":"w_acme_signup","snippet":"<script src=\"http://localhost:8000/widget.js?id=w_acme_signup\" async></script>"}
HTTP/1.1 200 OK
cache-control: public, max-age=300
(function(){var c=document.currentScript;var s=document.createElement('script');s.src="http://localhost:8000/static/widget.7e0551732a.js";s.async=true;s.setAttribute('data-widget-id',"w_acme_signup");c.parentNode.insertBefore(s,c.nextSibling);})();
/static/widget.7e0551732a.js  HTTP/1.1 200 OK
/static/widget.7e0551732a.js  cache-control: public, max-age=31536000, immutable
/static/widget.7e0551732a.js  content-length: 4827
HTTP/1.1 200 OK
cache-control: public, max-age=60
etag: "w_acme_signup-v1"
content-length: 423
{"id":"w_acme_signup","type":"signup","title":"Get the Acme Books newsletter","description":"One email a week with new arrivals. No spam, unsubscribe any time.","button_text":"Subscribe","fields":[{"name":"email","label":"Email","type":"email","required":true,"max_length":254},{"name":"name","label":"First name","type":"text","required":false,"max_length":60}],"display":{"theme":"light","position":"inline"},"version":1}
If-None-Match "w_acme_signup-v1" -> 304
```
The loader behind the snippet is cached for 5 minutes and points at a bundle whose URL contains a content hash
(`widget.7e0551732a.js`, cached for a year, `immutable`). A new release gets a new hash and so a new URL; an old hash is a 404
(`test_delivery_and_cache_headers`). The config is 423 bytes, cached for 60 s, with an `ETag` (304 when unchanged), and it
exposes no tenant id, webhook URL or origin list.

### ☑ The widget renders on a page served from a different origin than the API
`demo-site/index.html` is served from `http://localhost:5500` (started by `run.py`); the API is on `http://localhost:8000`.
The page contains only the one-line snippet. Below, after a real submit in Chrome:

![widget on the second origin](docs/widget-on-second-origin.jpg)

Invalid input from the browser gets the API's field error back:

![validation error shown by the widget](docs/widget-validation-error.png)

The browser submission as stored (origin recorded as `http://localhost:5500`):
```json
{"id":13,"widget_id":"w_acme_signup","data":{"email":"browser.test@example.com","name":"Iheb"},"origin":"http://localhost:5500","country":"TN","city":"Tunis","geo_provider":"mock-a","created_at":"2026-12-17T03:16:24Z"}
```

## Public submission API

### ☑ Cross-origin submissions work: CORS headers correct, preflight (OPTIONS) handled · ☑ Valid submissions stored, linked to the right widget and tenant (PROBE 1)
```text
HTTP/1.1 204 No Content
access-control-allow-origin: http://localhost:5500
access-control-expose-headers: Retry-After, Idempotent-Replayed
access-control-allow-methods: GET, POST, OPTIONS
access-control-allow-headers: Content-Type, Idempotency-Key
access-control-max-age: 600
HTTP/1.1 201 Created
access-control-allow-origin: http://localhost:5500
{"status":"received","submission_id":1,"geo":{"country":"TN","provider":"mock-a"}}
same Idempotency-Key again (a network retry):
HTTP/1.1 200 OK
idempotent-replayed: true
{"status":"received","submission_id":1,"geo":{"country":"TN","provider":"mock-a"}}
dashboard (Acme's key):
{"submissions":[{"id":1,"widget_id":"w_acme_signup","data":{"email":"reader@example.com","name":"Sam"},"origin":"http://localhost:5500","country":"TN","city":"Tunis","geo_provider":"mock-a","created_at":"2026-12-17T03:15:38Z"}],"limit":1,"offset":0}
```
The same data in the owner dashboard (`/dashboard`, Acme's key), including the browser submission and the
FR / unknown rows from PROBE 4:

![dashboard](docs/dashboard.jpg)

Origins not on a widget's allow-list get **403** (`test_origin_not_on_allow_list_is_403`). The admin and dashboard APIs
send no CORS headers at all.

### ☑ All input validated; malformed and oversized payloads rejected with 4xx JSON (PROBE 2)
```text
truncated JSON:      400 {"error":"malformed JSON body"}
unexpected property: 400 {"error":"invalid submission","details":[{"field":"admin","problem":"Extra inputs are not permitted"}]}
invalid email:       400 {"error":"invalid submission","details":[{"field":"fields.email","problem":"is not a valid email address"}]}
field not on widget: 400 {"error":"invalid submission","details":[{"field":"fields.password","problem":"unknown field for this widget"}]}
20 KB payload:       413 {"error":"payload too large (limit 16384 bytes)"}
form-encoded body:   415 {"error":"send the body as JSON with Content-Type: application/json"}
unknown widget:      404 {"error":"widget not found"}
```
Nothing above was stored, and no path returns a 500 (`test_probe2_malformed_and_oversized` asserts the table is still empty).

## Abuse protection

### ☑ Rate limiting per IP and per widget returns 429 under a burst, and the API keeps serving legitimate traffic (PROBE 3)
```text
burst status codes: 201 201 201 201 201 429 429 429 201 429 429 429
HTTP/1.1 429 Too Many Requests
retry-after: 1
{"error":"too many submissions from this address, try again shortly","retry_after_seconds":1}
normal visitor right after (other IP): 201 {"status":"received","submission_id":8,"geo":{"country":"TN","provider":"mock-a"}}
health during the flood: {"status":"ok"} 200 in 0.206240s
same flooding IP 2 s later (a token refilled): 201 {"status":"received","submission_id":9,"geo":{"country":"TN","provider":"mock-a"}}
```
The per-IP token bucket allows a burst of 5, then refills 1 token every 2 s; that is why one request in the middle of the
burst got through. The per-widget bucket (burst 30, 1/s) protects one form from a distributed flood.
`test_rate_limit_bucket_refills` checks the bucket arithmetic with a fake clock.

### ☑ At least one spam-prevention technique demonstrably blocks a spam submission (PROBE 6)
```text
bot:  202 {"status":"received"}
stored submissions before: 12, after: 12
```
The hidden `website` field (off-screen, `tabindex=-1`, `aria-hidden`) is left empty by humans and filled by bots. A filled
honeypot gets the same kind of answer as success (202), so the bot learns nothing, and nothing is stored.

## Enrichment & safe side effects

### ☑ Provider A down → provider B answers → enriched · ☑ All providers down → submission still succeeds (PROBE 4)
Deterministic proof with the two mock providers toggled through `/dev/geo`:
```text
{"geo":{"mode":"mock","a":"down","b":"up"},"side_effects":{"email":"ok","webhook":"ok"}}
provider A down:  201 {"status":"received","submission_id":10,"geo":{"country":"FR","provider":"mock-b"}}
{"geo":{"mode":"mock","a":"down","b":"down"},"side_effects":{"email":"ok","webhook":"ok"}}
both down:        201 {"status":"received","submission_id":11,"geo":{"country":null,"provider":null}}
{"geo":{"mode":"mock","a":"up","b":"up"},"side_effects":{"email":"ok","webhook":"ok"}}
```
The real providers (`GEO_MODE=real`: ip-api.com, then ipapi.co) run through the same chain. Checked with a public
resolver address, not a visitor's:
```text
WARNING geo: geo provider ip-api.com (forced down) failed: simulated outage
provider A alone: {'country': 'US', 'city': 'Ashburn'}
provider B alone: {'country': 'US', 'city': 'Mountain View'}
chain: {'country': 'US', 'city': 'Ashburn', 'provider': 'ip-api.com'}
chain with A down: {'country': 'US', 'city': 'Mountain View', 'provider': 'ipapi.co'}
loopback (no lookup): {'country': None, 'city': None, 'provider': None}
```

### ☑ A failing confirmation email / webhook does not prevent the submission from being stored (PROBE 5)
```text
{"geo":{"mode":"mock","a":"up","b":"up"},"side_effects":{"email":"fail","webhook":"fail"}}
submit: 201 {"status":"received","submission_id":12,"geo":{"country":"TN","provider":"mock-a"}}
waiting 5 s for the worker's 3 attempts (1 s, 2 s backoff)...
{"submission_id":12,"jobs":[{"id":23,"kind":"confirmation_email","status":"dead","attempts":3,"last_error":"SideEffectFailed: SMTP unavailable (fault injected)"},{"id":24,"kind":"webhook","status":"dead","attempts":3,"last_error":"SideEffectFailed: webhook endpoint unavailable (fault injected)"}]}
stored: 12 {'email': 'sidefx@example.com'}
{"geo":{"mode":"mock","a":"up","b":"up"},"side_effects":{"email":"ok","webhook":"ok"}}
```
The submission is stored and answered 201 **before** any side effect runs: the email and webhook are rows in `jobs`,
processed by the background worker. Each one is tried 3 times (backoff 1 s, 2 s), then marked `dead`, with an `alerts` row
and an `ALERT` log line:
```text
ERROR jobs: ALERT job 23 confirmation_email for submission 12 failed 3 times, giving up: SideEffectFailed: SMTP unavailable (fault injected)
```
When healthy, the "email" lands in `logs/outbox.jsonl` (the local mail catcher) and the webhook reaches `/dev/webhook-sink`:
```json
{"to": "browser.test@example.com", "subject": "Thanks for signing up: Get the Acme Books newsletter", "submission_id": 13, "at": "2026-12-17T03:16:24Z"}
```

## Documentation

### ☑ README with architecture diagram, setup and API docs; required files present
`README.md` (diagram, run + seed, API table, limitations), `capstone.yaml`, `EVIDENCE.md` (this file), `BUILDLOG.md`,
`.env.example`, `docs/DESIGN.md` (the Phase 1 one-pager), plus OpenAPI docs at `/docs` when the server runs.

---

## The shared requirements

| # | Requirement | Where / proof |
|---|---|---|
| 1 | Layered architecture | `app/http/*` (routes, CORS, error shape) → `app/services/*` (rules) → `app/repo.py` (all SQL) → SQLite |
| 2 | Validation at the boundary | Pydantic models with `extra="forbid"`, plus per-widget field rules; PROBE 2 above; no 500s anywhere in the transcript |
| 3 | ≥1 background job, retries + failure alert | `app/services/jobs.py` worker thread; PROBE 5 (3 attempts → `dead` + alert); `test_side_effects_succeed_when_healthy` |
| 4 | Real persistence: migrations, indexes, isolated tenants | `app/migrations/001_init.sql`, `002_jobs.sql` applied once by `app/db.py` (tracked in `schema_migrations`); indexes on (tenant_id, created_at), (widget_id, created_at), (status, run_at); isolation transcript above |
| 5 | Idempotency where it matters | `Idempotency-Key` + `UNIQUE(widget_id, idempotency_key)`: the replay returns the identical body with `Idempotent-Replayed: true` (PROBE 1 transcript); jobs are `UNIQUE(kind, submission_id)` and claimed atomically with `UPDATE … RETURNING` |
| 6 | Secrets clean | API keys stored only as SHA-256 hashes and never logged; visitor IPs stored as salted hashes (`test_ip_is_stored_hashed`); `.env` and `.seed-keys.json` git-ignored |
| 7 | Cost tracked, if AI is used | No AI in this capstone. The paid-API-like dependencies (geo lookups) are metered by the free tiers' limits and logged on failure |
