# Design: Embeddable Widget & Lead-Capture Platform (one page)

## Problem
A customer (tenant) wants a signup or contact form on a website they own, without building a backend. They create a
widget in our admin API, paste one `<script>` line into their site, and read the leads in a dashboard API. The
submission endpoint is public: its input comes from browsers and bots we don't control, so it must validate
everything, resist floods and spam, and never let a slow or broken dependency (geo lookup, email) break a
submission.

## Data model (SQLite, schema as numbered SQL migrations)
| Table | Key columns | Notes |
|---|---|---|
| `tenants` | id, name, api_key_hash (sha256), created_at | the raw API key is shown once at seed time and never stored |
| `widgets` | id (public slug), tenant_id → tenants, type (`signup`/`contact`), title, description, button_text, fields (JSON), allowed_origins (JSON), display (JSON), version, created_at, updated_at | index (tenant_id) |
| `submissions` | id, widget_id, tenant_id, idempotency_key, data (JSON), ip_hash, origin, country, city, geo_provider, created_at | unique (widget_id, idempotency_key); index (tenant_id, created_at), (widget_id, created_at) |
| `jobs` | id, kind, submission_id, payload, status (`queued`/`done`/`dead`), attempts, run_at, last_error | unique (kind, submission_id); index (status, run_at) |
| `alerts` | id, job_id, message, created_at | a job that exhausts its retries raises an alert row and an `ALERT` log line |

`tenant_id` is copied onto every submission so every dashboard query filters by it directly. Isolation is enforced in
the data layer, not the UI.

## The embed flow
```
snippet   <script src="{API}/widget.js?id=W" async></script>     (owner pastes once, never changes)
loader    GET /widget.js?id=W        tiny, Cache-Control max-age=300 → injects the versioned bundle
bundle    GET /static/widget.<hash>.js   Cache-Control: public, max-age=31536000, immutable (new release = new hash = new URL)
config    GET /v1/public/widgets/W/config   small JSON, max-age=60 + ETag → 304
render    a div with the form, plus a hidden honeypot input
submit    POST /v1/public/submissions   (CORS + preflight, Idempotency-Key header = one key per submit attempt)
```

## API surface (three request paths, kept separate in code)
* **Owner (authenticated, `Authorization: Bearer <api key>`)**: `POST/GET /v1/widgets`, `GET/PATCH/DELETE /v1/widgets/{id}`,
  `GET /v1/widgets/{id}/snippet`, `GET /v1/dashboard/submissions`, `GET /v1/dashboard/stats`. Another tenant's widget → **404**
  (we don't reveal it exists); missing or bad key → **401**.
* **Customer site (public, cached)**: `GET /widget.js`, `GET /static/widget.<hash>.js`, `GET /v1/public/widgets/{id}/config`.
* **Visitor (public, CORS, protected)**: `POST /v1/public/submissions`:
  size limit (16 KB → 413) → JSON + schema validation (400/422 JSON) → origin check against the widget's allowed origins (403)
  → rate limit per IP and per widget (429 + Retry-After) → honeypot (silently dropped: 202, nothing stored)
  → idempotency (a replay returns the original row, 200) → geo enrichment, provider A → B → none → store (201)
  → enqueue the confirmation-email and webhook jobs (a background worker retries 3× with backoff, then dead-letters and alerts).

## Layers
`app/http/*` (routes, CORS, error shape) → `app/services/*` (rules: validation against widget fields, rate limiting,
spam, geo chain, jobs) → `app/repo.py` (all SQL, every query tenant-scoped) → SQLite.

## Decisions
* Rate limiting is a token bucket per IP (burst 5, then 1 token every 2 s) and per widget (burst 30, 1 token per second),
  kept in memory. Legitimate traffic keeps flowing: other IPs are unaffected, and the flooding IP recovers in seconds.
* Geo providers: ip-api.com (A) and ipapi.co (B) for real lookups. `GEO_MODE=mock` swaps in two deterministic mock
  providers whose up/down state can be toggled, so the fallback proof is repeatable.
* The visitor IP is stored only as a salted hash; the raw IP is used for the geo lookup and then dropped.

## Non-goals
* No visual form builder or styling system: one minimal form widget (signup or contact) proves the pattern.
* No real hosting, domain or CDN: the "customer site" is a static page on a second local port.
* No real email delivery: the confirmation email goes to a local outbox file. What's graded is that its failure never
  blocks a submission.

## As built: changes from this plan (written after Phase 2)
* **Check order.** The per-IP rate limit runs *first*, before the body is even read. That way a flood costs one dictionary
  lookup per request, not a JSON parse. The final order is: IP rate limit (429) → size (413) → content type (415) →
  JSON parse (400) → schema (400) → widget exists (404) → origin allowed (403) → per-widget rate limit (429) →
  honeypot (202, dropped) → idempotent replay (200) → per-field rules (400) → geo → store + enqueue (201).
* **400, not 422**, for every validation failure, with `{"error", "details":[{"field","problem"}]}`. One status code
  for "your input is wrong" is simpler for the widget to handle.
* **The replay body equals the first response** (including geo), plus an `Idempotent-Replayed: true` header.
* **HEAD is allowed** on the three delivery routes, so CDNs and `curl -I` can check the cache headers.
