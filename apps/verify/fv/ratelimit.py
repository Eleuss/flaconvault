"""
In-process per-IP rate limiting (token buckets) as FastAPI dependencies.

  * `rate_limit` — every POST route and GET /t: FV_RATE_LIMIT_PER_MIN requests per minute and client IP (default 60,
    burst = the same number). Over the limit → 429 `rate_limited`. GET /t calls it itself and answers a browser with a
    redirect to the web app instead (fv.routes_tag).
  * `report_allowed(request)` — the stricter bucket for unverified SEAL_DEAD reports (FV_REPORT_LIMIT_PER_HOUR,
    default 3 per hour and IP). Over the limit → 429 `report_limited`.
  * byte budgets (`allows` / `spend`, used by fv.media_store for /api/media) and the per-client cap on transaction
    lookups in flight (fv.txverify) use the same client key.

Client IP: the socket peer, unless the peer is the platform proxy (a non-global address: Railway's edge reaches the
container over its private network). Only then is X-Forwarded-For used, and only its last entry — the address the
proxy itself saw (the first hop in front of us); everything to the left of it can be written by the client.
FV_TRUSTED_PROXY_HOPS (default 1) raises the number of trusted proxies in front of the app. The limits come from
Settings (rate_limit_per_min, report_limit_per_hour, trusted_proxy_hops); the FV_* environment variable wins when set.

Bucket key (`client_key`): an IPv4 client by its address, an IPv6 client by its /64 — one host controls a whole /64,
so per-address buckets could be sidestepped by rotating source addresses.

The buckets live in the app process (app.state), so the limit is per replica. A bucket that is full again holds nothing
back, so its key, the client's address, is dropped: `forget_idle`, which the background loop calls every cycle. That is a
minute after the last tap or check, an hour after a report, about a day after the last upload of photos (a budget per
day). With the loop off (FV_RECONCILE_INTERVAL_S=0) the keys stay until MAX_KEYS or the next start.
"""
from __future__ import annotations

import ipaddress
import os
import threading
import time

from fastapi import HTTPException, Request

DEFAULT_PER_MIN = 60
DEFAULT_REPORTS_PER_HOUR = 3
MAX_KEYS = 50_000                      # memory bound: least recently refilled buckets are dropped beyond this


def _env_float(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, "") or default)
    except ValueError:
        return default
    return v if v > 0 else default


class TokenBucket:
    __slots__ = ("tokens", "at")

    def __init__(self, tokens: float, at: float):
        self.tokens, self.at = tokens, at


class RateLimiter:
    """`capacity` tokens per key, refilled continuously at `rate_per_s`. hit() takes one token or returns False."""

    def __init__(self, capacity: float, rate_per_s: float, max_keys: int = MAX_KEYS):
        self.capacity, self.rate, self.max_keys = float(capacity), float(rate_per_s), max_keys
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    @classmethod
    def per_minute(cls, n: float) -> "RateLimiter":
        return cls(capacity=n, rate_per_s=n / 60.0)

    @classmethod
    def per_hour(cls, n: float) -> "RateLimiter":
        return cls(capacity=n, rate_per_s=n / 3600.0)

    def hit(self, key: str, cost: float = 1.0, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            b = self._refilled(key, now)
            if b.tokens >= cost:
                b.tokens -= cost
                return True
            return False

    def _refilled(self, key: str, now: float) -> TokenBucket:
        """The key's bucket, refilled up to `now` (created full). Caller holds the lock."""
        b = self._buckets.get(key)
        if b is None:
            if len(self._buckets) >= self.max_keys:
                self._evict(now)
            b = self._buckets[key] = TokenBucket(self.capacity, now)
        else:
            b.tokens = min(self.capacity, b.tokens + (now - b.at) * self.rate)
            b.at = now
        return b

    def allows(self, key: str, cost: float = 1.0, now: float | None = None) -> bool:
        """Would `cost` tokens be available now? Takes nothing (a byte budget is charged with spend() afterwards)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            return self._refilled(key, now).tokens >= cost

    def spend(self, key: str, cost: float, now: float | None = None) -> None:
        """Take `cost` tokens unconditionally (the balance may go negative: an overshoot is paid back by waiting)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            self._refilled(key, now).tokens -= cost

    def retry_after(self, key: str, cost: float = 1.0) -> int:
        with self._lock:
            b = self._buckets.get(key)
            missing = cost - (b.tokens if b else 0.0)
        return max(1, int(missing / self.rate) + 1) if self.rate > 0 else 60

    def forget_idle(self, now: float | None = None) -> None:
        """Drop every bucket that is full again: it carries no state worth keeping."""
        now = time.monotonic() if now is None else now
        with self._lock:
            self._drop_full(now)

    def _drop_full(self, now: float) -> None:
        """Caller holds the lock."""
        for k in [k for k, b in self._buckets.items() if b.tokens + (now - b.at) * self.rate >= self.capacity]:
            del self._buckets[k]

    def _evict(self, now: float) -> None:
        # the full buckets first; if that is not enough, the oldest half
        self._drop_full(now)
        if len(self._buckets) >= self.max_keys:
            for k, _ in sorted(self._buckets.items(), key=lambda kv: kv[1].at)[: len(self._buckets) // 2]:
                del self._buckets[k]


# ---------- client identity ----------

def _is_platform_proxy(peer: str) -> bool:
    try:
        return not ipaddress.ip_address(peer).is_global
    except ValueError:
        return False


def _setting(request: Request, attr: str, env: str, default: float) -> float:
    """A limit from the environment (wins, so tests and operators can override it) or from Settings."""
    app = getattr(request, "app", None)
    settings = getattr(getattr(app, "state", None), "settings", None)
    return _env_float(env, float(getattr(settings, attr, None) or default))


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    xff = request.headers.get("x-forwarded-for")
    if xff and _is_platform_proxy(peer):
        hops = [h.strip() for h in xff.split(",") if h.strip()]
        n = int(_setting(request, "trusted_proxy_hops", "FV_TRUSTED_PROXY_HOPS", 1))
        if hops:
            return hops[-min(n, len(hops))]
    return peer or "unknown"


def address_key(addr: str) -> str:
    """Bucket key of one client address: IPv4 (and IPv4-mapped IPv6) per address, IPv6 per /64 network."""
    try:
        ip = ipaddress.ip_address(addr.strip("[]"))
    except ValueError:
        return addr
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def client_key(request: Request) -> str:
    """The identity every per-client budget is keyed by (rate limits, reports, media bytes, tx lookups in flight)."""
    return address_key(client_ip(request))


# ---------- per-app limiters ----------

_INIT_LOCK = threading.Lock()


def _limiter(request: Request, name: str, factory=None) -> RateLimiter:
    """The app's limiter `name`, created on first use (by `factory()` when given)."""
    state = request.app.state
    limiters = getattr(state, "rate_limiters", None)
    if limiters is None:
        with _INIT_LOCK:
            limiters = getattr(state, "rate_limiters", None)
            if limiters is None:
                limiters = state.rate_limiters = {}
    lim = limiters.get(name)
    if lim is None:
        with _INIT_LOCK:
            lim = limiters.get(name)
            if lim is None:
                if factory is not None:
                    lim = factory()
                elif name == "report":
                    lim = RateLimiter.per_hour(_setting(request, "report_limit_per_hour", "FV_REPORT_LIMIT_PER_HOUR",
                                                        DEFAULT_REPORTS_PER_HOUR))
                else:
                    lim = RateLimiter.per_minute(_setting(request, "rate_limit_per_min", "FV_RATE_LIMIT_PER_MIN", DEFAULT_PER_MIN))
                limiters[name] = lim
    return lim


limiter = _limiter
setting = _setting


def forget_idle(app) -> None:
    """Every limiter of the app forgets the clients it holds nothing back for. Called by the background loop (fv.main)."""
    for lim in list((getattr(app.state, "rate_limiters", None) or {}).values()):
        lim.forget_idle()


def rate_limit(request: Request) -> None:
    """Dependency of every POST route and the resume GETs; GET /t calls it directly."""
    lim, key = _limiter(request, "default"), client_key(request)
    if not lim.hit(key):
        raise HTTPException(429, "rate_limited", headers={"Retry-After": str(lim.retry_after(key))})


def report_allowed(request: Request) -> None:
    """Called by the SEAL_DEAD report path (unverified reports have their own, much smaller budget)."""
    lim, key = _limiter(request, "report"), client_key(request)
    if not lim.hit(key):
        raise HTTPException(429, "report_limited", headers={"Retry-After": str(lim.retry_after(key))})
