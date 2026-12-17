import os
import tempfile
from pathlib import Path

# Settings are read at import time, so the test environment is set before the app is imported.
_tmp = Path(tempfile.mkdtemp(prefix="widget-tests-"))
os.environ.update({"DATABASE_PATH": str(_tmp / "test.db"), "GEO_MODE": "mock", "TRUST_PROXY": "true", "DEV_MODE": "true",
                   "RATE_IP_BURST": "5", "RATE_IP_REFILL_SECONDS": "2", "RATE_WIDGET_BURST": "30",
                   "PUBLIC_BASE_URL": "http://localhost:8000"})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.seed import seed  # noqa: E402
from app.services import geo, jobs  # noqa: E402
from app.services.ratelimit import limiter  # noqa: E402


@pytest.fixture
def keys():
    limiter.reset()
    geo.MOCK_A.up = geo.MOCK_B.up = True
    jobs.FAULTS.update({"confirmation_email": False, "webhook": False})
    return seed(write_keys=False)


@pytest.fixture
def client(keys):
    with TestClient(create_app(start_worker=False)) as c:  # jobs are run explicitly in tests via run_jobs()
        yield c


@pytest.fixture
def run_jobs():
    def _run(max_rounds: int = 20):
        conn = db.connect()
        try:
            for _ in range(max_rounds):
                conn.execute("UPDATE jobs SET run_at = 0 WHERE status = 'queued'")  # skip backoff waits in tests
                if not jobs.run_one(conn):
                    break
        finally:
            conn.close()
    return _run
