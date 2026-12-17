"""IP -> geolocation with a provider fallback chain: A, then B, then give up (the submission is stored anyway)."""
import ipaddress
import logging

import httpx

from ..config import settings

log = logging.getLogger("geo")


class ProviderDown(Exception):
    pass


class IpApiCom:
    """Provider A: ip-api.com (free, no key, 45 requests/minute; HTTP only on the free plan)."""
    name = "ip-api.com"

    def lookup(self, ip: str) -> dict:
        r = httpx.get(f"http://ip-api.com/json/{ip}", params={"fields": "status,message,countryCode,city"},
                      timeout=settings.geo_timeout)
        r.raise_for_status()
        body = r.json()
        if body.get("status") != "success":
            raise ProviderDown(f"ip-api.com: {body.get('message', 'failed')}")
        return {"country": body.get("countryCode"), "city": body.get("city")}


class IpApiCo:
    """Provider B: ipapi.co (free tier ~1,000 lookups/day, no key)."""
    name = "ipapi.co"

    def lookup(self, ip: str) -> dict:
        r = httpx.get(f"https://ipapi.co/{ip}/json/", timeout=settings.geo_timeout,
                      headers={"User-Agent": "flyrank-capstone-widget-platform/1.0"})
        r.raise_for_status()
        body = r.json()
        if body.get("error"):
            raise ProviderDown(f"ipapi.co: {body.get('reason', 'failed')}")
        return {"country": body.get("country_code"), "city": body.get("city")}


class MockProvider:
    """Deterministic stand-in used to prove the fallback chain. Its up/down state is toggled via /dev/geo."""

    def __init__(self, name: str, country: str, city: str):
        self.name, self.country, self.city, self.up = name, country, city, True

    def lookup(self, ip: str) -> dict:
        if not self.up:
            raise ProviderDown(f"{self.name} is down (toggled)")
        return {"country": self.country, "city": self.city}


MOCK_A = MockProvider("mock-a", "TN", "Tunis")
MOCK_B = MockProvider("mock-b", "FR", "Paris")


def providers() -> list:
    return [IpApiCom(), IpApiCo()] if settings.geo_mode == "real" else [MOCK_A, MOCK_B]


def enrich(ip: str) -> dict:
    """Never raises. Returns {country, city, provider}; all None when every provider failed."""
    if settings.geo_mode == "real":
        try:
            if not ipaddress.ip_address(ip).is_global:
                return {"country": None, "city": None, "provider": None}  # private/loopback: nothing to look up
        except ValueError:
            return {"country": None, "city": None, "provider": None}
    for p in providers():
        try:
            geo = p.lookup(ip)
            return {**geo, "provider": p.name}
        except Exception as e:  # noqa: BLE001 - any provider failure means "try the next one"
            log.warning("geo provider %s failed: %s", p.name, type(e).__name__ if not isinstance(e, ProviderDown) else e)
    log.warning("all geo providers failed; storing submission without geo")
    return {"country": None, "city": None, "provider": None}
