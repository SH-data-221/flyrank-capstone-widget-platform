# Widget & Lead-Capture Platform

A multi-tenant backend that lets a business create a **signup or contact form**, paste **one `<script>` line** into any
website, and collect submissions from visitors on *that* website. Those submissions come from a different origin, from
unknown and possibly hostile visitors. FlyRank Backend AI Engineering capstone.

* **Design (Phase 1):** [docs/DESIGN.md](docs/DESIGN.md)
* **Proof of every requirement, with real transcripts and screenshots:** [EVIDENCE.md](EVIDENCE.md)
* **How it was built, and the issues caught along the way:** [BUILDLOG.md](BUILDLOG.md)

![the widget rendered on a second-origin page after a submit](docs/widget-on-second-origin.jpg)

## Architecture

```text
 customer website (http://localhost:5500)                       this API (http://localhost:8000)
 ┌────────────────────────────────────────┐      ┌───────────────────────────────────────────────────────────────┐
 │ <script src=".../widget.js?id=W">      │─GET─▶│ /widget.js            loader, cache 5 min                     │
 │   loads /static/widget.<hash>.js       │─GET─▶│ /static/widget.<hash>.js   bundle, cache 1 year, immutable    │
 │   fetches the widget config            │─GET─▶│ /v1/public/widgets/W/config  ≤1 KB, cache 60 s, ETag → 304    │
 │   renders the form (no innerHTML)      │      │                                                               │
 │   visitor submits ─ OPTIONS preflight  │─────▶│ PublicCORS middleware (allow-list per widget, Vary: Origin)   │
 │                   ─ POST + Idem-Key    │─────▶│ POST /v1/public/submissions                                   │
 └────────────────────────────────────────┘      │   http/public.py   IP rate limit → 413 → 415 → 400 (JSON)     │
                                                  │   services/submissions.py                                     │
 owner (Bearer API key)                           │     widget 404 → origin 403 → widget rate limit 429           │
 ┌────────────────────────────────────────┐      │     → honeypot 202 (drop) → idempotent replay 200             │
 │ /v1/widgets CRUD + /snippet            │─────▶│     → field rules 400 → geo: A → B → none (never fails)       │
 │ /v1/dashboard/submissions, /stats      │─────▶│     → ONE transaction: insert submission + enqueue jobs → 201 │
 │ /dashboard (HTML)                      │      │   repo.py (all SQL, every owner query scoped by tenant_id)    │
 └────────────────────────────────────────┘      │   SQLite (WAL): tenants, widgets, submissions, jobs, alerts   │
                                                  │        ▲                                                      │
                                                  │   background Worker thread: confirmation email + webhook      │
                                                  │   3 attempts (1 s, 2 s backoff) → dead + alerts row + ALERT log│
                                                  └───────────────────────────────────────────────────────────────┘
```

Layers: `app/http/*` (routes, CORS, error shape) → `app/services/*` (rules) → `app/repo.py` (SQL) → SQLite.
Nothing in `services/` knows about HTTP, and nothing outside `repo.py` writes SQL.

## Run it

Needs Python 3.11+.

```bash
python -m venv .venv && . .venv/Scripts/activate      # macOS/Linux: . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                   # defaults work as-is for a local demo
python -m app.seed                                     # creates 2 tenants + 2 widgets, prints the API keys once
python run.py                                          # API on :8000, demo customer site on :5500, worker running
```

Then open **http://localhost:5500**, the "Acme Books" site on another origin, and submit the form. Open
**http://localhost:8000/dashboard**, paste Acme's key from `.seed-keys.json`, and the submission is there with its
country. API docs: http://localhost:8000/docs.

Tests (deterministic: mock geo providers, injected faults, no network):

```bash
python -m pytest -v          # 18 tests, ~2 s
```

The acceptance probes against the running server, as one transcript:

```bash
TRUST_PROXY=true python run.py    # in one terminal (lets the script pose as different visitor IPs)
bash scripts/probes.sh            # in another
```

## API

| Who | Method & path | What it does |
|---|---|---|
| Owner | `POST /v1/widgets` | Create a widget; returns it with its embed `snippet` |
| Owner | `GET /v1/widgets`, `GET/PATCH/DELETE /v1/widgets/{id}` | Manage your widgets (PATCH bumps `version`, which changes the config ETag) |
| Owner | `GET /v1/widgets/{id}/snippet` | The one-line `<script>` to paste |
| Owner | `GET /v1/dashboard/submissions?widget_id=&limit=&offset=` | Your submissions, newest first, with geo |
| Owner | `GET /v1/dashboard/stats?days=30` | Totals, per widget, per day, per country |
| Site | `GET /widget.js?id=W` | Loader (cache 5 min) pointing at the versioned bundle |
| Site | `GET /static/widget.<hash>.js` | The bundle (cache 1 year, immutable; wrong hash → 404) |
| Site | `GET /v1/public/widgets/{id}/config` | Public config only (no tenant, webhook or origins), ETag/304 |
| Visitor | `POST /v1/public/submissions` | `{"widget_id", "fields": {...}, "website": ""}` + `Idempotency-Key` header |
| Dev only | `/dev/geo`, `/dev/side-effects`, `/dev/jobs`, `/dev/alerts`, `/dev/webhook-sink` | Fault injection for the probes; only mounted when `DEV_MODE=true` |

Owner calls need `Authorization: Bearer <api key>`: missing or wrong → 401; another tenant's widget → 404.
Errors are always JSON: `{"error": "...", "details": [{"field", "problem"}]}`. There are no HTML error pages and no stack traces.

| Status | When |
|---|---|
| 201 | Stored (body: `submission_id`, `geo`) |
| 200 + `Idempotent-Replayed: true` | Same `Idempotency-Key` again: same body, nothing stored twice |
| 202 | Honeypot filled: looks accepted, nothing stored |
| 400 | Malformed JSON, unknown property, failed field rule |
| 403 / 404 | Origin not on the widget's allow-list / unknown widget |
| 413 / 415 | Body over 16 KB / not JSON |
| 429 + `Retry-After` | Per-IP (burst 5, +1 per 2 s) or per-widget (burst 30, +1/s) bucket empty |

## Configuration

All settings are in [.env.example](.env.example). The important ones: `GEO_MODE` (`mock` = two toggleable fake providers
for repeatable proofs; `real` = ip-api.com, then ipapi.co), `TRUST_PROXY` (read `X-Forwarded-For` only when behind a
proxy you control), `DEV_MODE` (mounts `/dev/*`; never in production), `IP_HASH_SALT`.

## Limitations (honest list)

* **Single process.** Rate-limit buckets live in memory, and the job worker is a thread. Two API processes would each
  have their own buckets. The next step is Redis for buckets and a real queue for jobs.
* **SQLite.** Fine for this load (WAL, one writer at a time). Postgres would be the production choice, and the
  migrations are plain SQL so they port.
* **The confirmation email is not sent.** It is written to `logs/outbox.jsonl` (a local mail catcher). Wiring SMTP or a
  provider is one function in `app/services/jobs.py`.
* **Honeypot only.** It stops naive bots. A targeted bot that skips hidden fields would need a challenge
  (Turnstile/hCaptcha) or a signed, time-stamped form token. It is not built.
* **Real geo depends on free tiers.** ip-api.com is free over HTTP only and rate-limited (45/min); ipapi.co ~1k/day.
  Local and private IPs are never looked up (they have no location), so local demos use `GEO_MODE=mock`.
* **API keys can't be rotated through the API yet.** Re-seed, or add a key table with `revoked_at`.
* **Not deployed.** It runs locally. `capstone.yaml` lists the commands.

## Layout

```text
app/
  main.py            app factory: routers, CORS, JSON error handlers, worker lifespan, /health, /dashboard
  config.py          settings from env (.env)
  db.py              connection, transaction(), migration runner
  migrations/        001_init.sql (tenants, widgets, submissions + indexes), 002_jobs.sql (jobs, alerts)
  schemas.py         Pydantic request models (extra="forbid")
  repo.py            all SQL, tenant-scoped
  seed.py            demo tenants + widgets
  http/              public.py (delivery + submit), admin.py, dashboard.py, dev.py, cors.py, common.py
  services/          submissions.py (the pipeline), validation.py, ratelimit.py, geo.py, jobs.py, widgets.py, auth.py
static/              widget.js (the embeddable bundle), dashboard.html
demo-site/           the second-origin "customer website"
scripts/probes.sh    the acceptance probes against a running server
tests/               18 pytest tests
```

MIT licensed.
