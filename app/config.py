"""All settings come from the environment (.env in development). Nothing secret is ever logged."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def _bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    port: int = int(os.getenv("PORT", "8000"))
    demo_site_port: int = int(os.getenv("DEMO_SITE_PORT", "5500"))
    database_path: Path = ROOT / os.getenv("DATABASE_PATH", "data/widgets.db")
    ip_hash_salt: str = os.getenv("IP_HASH_SALT", "dev-salt-change-me")
    geo_mode: str = os.getenv("GEO_MODE", "mock")
    geo_timeout: float = float(os.getenv("GEO_TIMEOUT_SECONDS", "2"))
    trust_proxy: bool = _bool("TRUST_PROXY", "false")
    dev_mode: bool = _bool("DEV_MODE", "true")
    rate_ip_burst: int = int(os.getenv("RATE_IP_BURST", "5"))
    rate_ip_refill: float = float(os.getenv("RATE_IP_REFILL_SECONDS", "2"))
    rate_widget_burst: int = int(os.getenv("RATE_WIDGET_BURST", "30"))
    rate_widget_refill: float = float(os.getenv("RATE_WIDGET_REFILL_SECONDS", "1"))
    max_body_bytes: int = int(os.getenv("MAX_BODY_BYTES", "16384"))


settings = Settings()
