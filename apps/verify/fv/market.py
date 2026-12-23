"""
Requests that only the marketplace can make. Each one is signed with the marketplace's own Ed25519 key, whose public half
stands in FV_MARKET_KEYS; the form is described in docs/sealing-api.md.

The signature covers the raw body, so the body is read here and handed on unparsed: a route takes `signed_request` and parses
its body. A request is good for a minute and only once. Its id is used up as soon as the signature is right, whatever
becomes of the request afterwards, and is kept in the database (market_requests), so a restart doesn't forget it.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import re
from typing import NamedTuple

from fastapi import Depends, HTTPException, Request

from fv import proof
from fv.config import Settings
from fv.db import now, transaction, use_market_request
from fv.deps import get_conn, get_settings
from fv.ratelimit import RateLimiter, limiter, rate_limit

log = logging.getLogger("fv.market")
VERSION = "FVREQ1"
MAX_AGE_S, MAX_AHEAD_S = 60, 10          # a request's time against our clock
KEEP_S = 3600                            # a used id is remembered this long after the request could last have been good
PER_MIN = 120                            # signed requests a minute, per key

_FORMS = {"x-fv-key": re.compile(r"[1-9][0-9]?"), "x-fv-time": re.compile(r"[0-9]{10}"),
          "x-fv-request": re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"),
          "x-fv-signature": re.compile(r"[A-Za-z0-9_-]{86}")}


class Signed(NamedTuple):
    """A request the marketplace signed: its raw body, and the number of the key that signed it."""
    body: bytes
    key: int


def signed_text(*, origin: str, path: str, key: str, time: str, request_id: str, body: bytes) -> bytes:
    """What the marketplace signs. One line per value, and none of the values can hold a line break."""
    return "\n".join((VERSION, origin, "POST", path, key, time, request_id, hashlib.sha256(body).hexdigest())).encode()


def _signed(settings: Settings, request: Request, body: bytes) -> dict[str, str] | None:
    """The request's headers, if one of the marketplace's keys signed exactly this request."""
    head = {name: request.headers.get(name) or "" for name in _FORMS}
    if not all(form.fullmatch(head[name]) for name, form in _FORMS.items()):
        return None
    public_key = settings.market_public_keys.get(int(head["x-fv-key"]))
    text = signed_text(origin=settings.verifier_host, path=request.scope["path"], key=head["x-fv-key"], time=head["x-fv-time"],
                       request_id=head["x-fv-request"], body=body)
    signature = base64.urlsafe_b64decode(head["x-fv-signature"] + "==")
    return head if public_key and proof.verify(public_key, text, signature) else None


async def _raw_body(request: Request) -> bytes:
    return await request.body()


def signed_request(request: Request, body: bytes = Depends(_raw_body), conn=Depends(get_conn),
                   settings: Settings = Depends(get_settings)) -> Signed:
    """
    Dependency: a request the marketplace signed. Refused with 503 `sealing_off` (no key is set), 401 `signature_invalid`,
    409 `request_used`, 401 `request_expired`, 429 `rate_limited`.
    """
    if not settings.market_public_keys:
        raise HTTPException(503, "sealing_off")
    head = _signed(settings, request, body)
    if head is None:
        rate_limit(request)                                # costs the sender's address, as every other request does
        log.warning("a signed request was refused: unknown key, wrong signature or another address than %s", settings.verifier_host)
        raise HTTPException(401, "signature_invalid")
    ts, sent = now(), int(head["x-fv-time"])
    with transaction(conn):
        fresh = use_market_request(conn, head["x-fv-request"], ts=ts, keep_until=max(ts, sent) + MAX_AGE_S + KEEP_S)
    if not fresh:
        raise HTTPException(409, "request_used")
    if not ts - MAX_AGE_S <= sent <= ts + MAX_AHEAD_S:
        raise HTTPException(401, "request_expired")
    per_key, key = limiter(request, "market", lambda: RateLimiter.per_minute(PER_MIN)), head["x-fv-key"]
    if not per_key.hit(key):
        raise HTTPException(429, "rate_limited", headers={"Retry-After": str(per_key.retry_after(key))})
    return Signed(body, int(key))
