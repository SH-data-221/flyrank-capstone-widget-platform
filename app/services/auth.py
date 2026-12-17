"""Tenant API keys: random, shown once, stored only as a SHA-256 hash, never logged."""
import hashlib
import secrets


def new_api_key() -> str:
    return "lc_" + secrets.token_urlsafe(24)


def hash_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def hash_ip(ip: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{ip}".encode("utf-8")).hexdigest()[:32]
