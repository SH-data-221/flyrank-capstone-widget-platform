-- 002: background jobs for side effects (email, webhook) + alerts for jobs that run out of retries
CREATE TABLE jobs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT NOT NULL CHECK (kind IN ('confirmation_email', 'webhook')),
    submission_id  INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    status         TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'dead')),
    attempts       INTEGER NOT NULL DEFAULT 0,
    run_at         REAL NOT NULL,                      -- unix time the job may next run
    last_error     TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (kind, submission_id)                       -- a side effect is enqueued at most once per submission
);
CREATE INDEX idx_jobs_status_run_at ON jobs(status, run_at);

CREATE TABLE alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    message     TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
