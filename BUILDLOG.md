# BUILDLOG: how this was built, and how AI was used

**Honest summary:** most of the code in this repo was written by an AI coding agent (Claude Code), working from the
capstone brief and my direction. I chose the capstone (Lead-Capture Widget, over Metering & Billing and AI Image
Matching) and reviewed the design. Every behaviour claimed in EVIDENCE.md was actually run: tests, curl against the
live server, and a real browser on a second origin. Nothing in EVIDENCE.md is typed by hand.

## Timeline (2026-12-17)

| Step | What happened | Commit |
|---|---|---|
| Design | One-page design: data model, embed flow, check order, rate-limit numbers, non-goals | Phase 1 |
| Schema | Two numbered SQL migrations + a tiny runner that records what's applied | `Add SQLite schema…` |
| Data layer | `repo.py` with every owner query scoped by `tenant_id`; atomic job claim with `UPDATE … RETURNING` | `Data layer…` |
| Services | Field validation, token buckets, geo chain with two mock providers, job worker, the submission pipeline | `Services…` |
| HTTP | CORS middleware, size/415/400 guards, owner CRUD, dashboard, dev fault-injection routes | `HTTP layer…` |
| Tests | 17 → 18 pytest tests covering all six probes + isolation, idempotency, caching | `Tests…` |
| Phase 3 | Widget bundle, demo site on :5500, HTML dashboard, probe script, docs, evidence | `Phase 3…` |

## Where the AI was wrong (and how it was caught)

1. **Migration runner split SQL on `;`.** The first version split each migration file on semicolons, and a semicolon
   inside a SQL comment broke it ("incomplete input"). Caught by running `python -m app.db`. Fixed by splitting with
   `sqlite3.complete_statement`, the parser's own notion of "a full statement".
2. **SQLite connection used across threads → every submit was a 500.** The submit route is `async`, but the
   connection dependency was created in a threadpool thread. Python's `sqlite3` refuses cross-thread use by default,
   so the first real `curl` returned `{"error":"internal error"}`. The generic 500 handler did its job: it logged the
   traceback, not the client. **The unit tests didn't catch this**, because the test client happened to use the same
   thread. Only running the real server did. Fixed with `check_same_thread=False`, which is safe because each request
   and the worker get their own connection.
3. **`HEAD` returned 405 on the delivery routes.** `curl -I` on the bundle and config failed, and so did the
   ETag→304 line of the probe script, which read the ETag from a HEAD. Found in the first live probe transcript. Fixed
   by allowing GET+HEAD and adding a test.
4. **The idempotent replay body differed from the first answer.** The replay left out `geo`, so a client retrying a
   timed-out request would get a different shape. Found while reading the transcript. The replay now builds the same
   body from the stored row.
5. **A clumsy validator hack.** The first `WidgetUpdate` reused `WidgetCreate`'s validators through lambdas, which
   was hard to read. It was rewritten as plain classmethod validators before commit.
6. **The design doc's check order was wrong in one place.** The plan put validation before the IP rate limit. The
   build moved the IP limit first, so a flood is rejected before any JSON is parsed. DESIGN.md has an "As built"
   section that says so, instead of silently editing the plan.
7. **Tests polluted the demo keys.** The test fixture called `seed()`, which overwrote `.seed-keys.json`, so the
   dashboard key stopped working after a test run. Fixed with `seed(write_keys=False)` in tests.

## What I verified myself, not just the AI's word

* `python -m pytest -v` → 18 passed.
* `bash scripts/probes.sh` against the running server → transcript in EVIDENCE.md: 201/200-replay, 400/413/415/404,
  the 429 burst with `Retry-After` and recovery, the B fallback then null geo, 3 attempts then `dead` + ALERT,
  honeypot 202 with the count unchanged, tenant isolation 404s, cache headers and 304.
* In Chrome: the widget renders on `http://localhost:5500`, the API's field error shows for a bad email, a good
  submit says thanks and appears in the dashboard with `origin: http://localhost:5500`.
* Real geo providers answered for a public resolver IP, and with A forced down, B answered.

## Cost

No LLM is called at runtime, so there is no per-request AI cost. The geo providers are free tiers (limits are in README).
