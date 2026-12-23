"""GET /t — real tag landing (SUN URL). GET /api/tap/<id> — stored tap for the web /t page.

A VALID /t tap of a registered, live seal is saved in our own database at once, as an entry of the pass (a tier-0
sighting). Tap views carry `record`, that entry (or the condition check that took its place, fv.record), and `copy`,
its copy on Solana. Only a pass with a copy has one (fv.relayer): there the tap is also queued as a TAP, due once the
adopt window has passed, unless a scan session adopts the tap first (its CHECK then takes the counter).

The tap of a chip without a pass carries `sealing`: "open" while the chip is being put on a bottle (fv.sealing), "done" once
it has a pass.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from contextlib import closing
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import JSONResponse, RedirectResponse

from fv import proof, record, relayer, sealing
from fv.config import Settings
from fv.db import (Database, get_seal_by_uid, get_tap, insert_event, insert_tap_random_id, now, purge_invalid_taps,
                   transaction)
from fv.deps import get_conn, get_db, get_settings
from fv.enums import ActorKind, EventType, INVALID, Indicator, NO_RESPONSE, Purpose, Tamper, Tier, UNREGISTERED, VALID
from fv.ratelimit import rate_limit
from fv.service import authenticate_tap, check_tap, new_adopt_token
from fv.strings import tap_message
from fv.views import tap_view

log = logging.getLogger("fv.tag")
router = APIRouter()

MAX_ID = 2**63 - 1
_UID_HEX = re.compile(r"^[0-9A-Fa-f]{14}$")
INVALID_TAP_RETENTION_S = 24 * 3600
PURGE_EVERY_S = 600.0
_purge_lock = threading.Lock()
_last_purge = [float("-inf")]   # never purged yet: the first /t after start purges (monotonic clocks start near 0 on fresh hosts)


def _wants_json(request: Request) -> bool:
    if request.query_params.get("format") == "json":
        return True
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept.split(",")[0]


def record_and_copy(conn, settings: Settings, tap: dict | None) -> dict:
    """`record` and `copy` of a tap, both null unless it is VALID: only a genuine tap of a live seal has an entry. (A
    REPLAY carries the seal and counter of an earlier tap and must not pass that one's entry off as its own.)"""
    nothing = {"record": None, "copy": None}
    if not tap or tap["verdict"] != VALID or not tap["serial"] or not tap["uid_hex"] or tap["ctr"] is None:
        return nothing
    try:
        uid_hash_hex = proof.uid_hash(bytes.fromhex(tap["uid_hex"])).hex()
    except ValueError:
        return nothing
    counter = int(tap["ctr"])
    return {"record": record.for_tap(conn, tap["serial"], uid_hash_hex, counter),
            "copy": relayer.copy_view(relayer.row_for_tap(conn, uid_hash_hex, counter), settings)}


def tap_fields(ts: int) -> dict:
    """The FVSCAN2 fields of a P1 TAP (§3.4): tier 0, role 0, tamper/uv/hum/heat unknown/missing, no fill, no media."""
    return {"tier": Tier.SIGHTING, "role": 0, "site_id": 0, "tamper": Tamper.UNKNOWN, "heat": Indicator.MISSING,
            "hum": Indicator.MISSING, "uv": Indicator.MISSING, "heat_levels": 0, "fill": proof.FILL_NONE, "country": None,
            "media_hash_b": proof.ZERO32, "nonce_b": os.urandom(32), "issued_at": ts}


def _maybe_purge(conn, ts: int) -> None:
    with _purge_lock:
        if time.monotonic() - _last_purge[0] < PURGE_EVERY_S:
            return
        _last_purge[0] = time.monotonic()
    purge_invalid_taps(conn, ts - INVALID_TAP_RETENTION_S)


def _to_web(settings: Settings, **query) -> RedirectResponse:
    """302 to the web app's /t page with those of the `query` parameters that are set."""
    q = urlencode({k: v for k, v in query.items() if v is not None})
    return RedirectResponse(url=f"{settings.web_url}/t" + (f"?{q}" if q else ""), status_code=302)


@router.get("/t")
def tag_landing(request: Request, uid: str | None = None, ctr: str | None = None, cmac: str | None = None,
                picc_data: str | None = None, enc: str | None = None,
                db: Database = Depends(get_db), settings: Settings = Depends(get_settings)):
    """
    Plain mirror: ?uid&ctr&cmac — encrypted SUN (NFC Developer App / sdm-backend `/tag`, `/tagtt`): ?picc_data&cmac[&enc].
    A genuine tap of a dead seal answers NO_RESPONSE (no adoption token, no sighting). A request without a parsable
    chip UID is not stored at all: a forged or damaged link, whose phone goes to the web /t page with
    ?error=not_recognised (that page warns), or no tap at all, which goes to the plain /t page (how to tap).

    A phone never stays on this service: over the rate limit it goes to the web /t page with ?error=busy and the tap's
    own parameters, after an unexpected error with ?error=failed. A caller that wants JSON gets the 429 or the 500.
    """
    tap_params = {"uid": uid, "ctr": ctr, "cmac": cmac, "picc_data": picc_data, "enc": enc}
    try:
        rate_limit(request)                            # before the tap is used, so the same tap can be tried again
    except HTTPException:
        if _wants_json(request):
            raise
        return _to_web(settings, error="busy", **tap_params)
    try:
        with closing(db.connect()) as conn:            # opened here: a database that does not open must not strand a phone
            return _land_tap(request, conn, settings, **tap_params)
    except Exception:
        log.exception("GET /t: the tap could not be handled")
        if _wants_json(request):
            raise
        return _to_web(settings, error="failed")


def _land_tap(request: Request, conn, settings: Settings, *, uid: str | None, ctr: str | None, cmac: str | None,
              picc_data: str | None, enc: str | None):
    """Check and store one tap, and answer it: JSON, or the redirect to the web /t page."""
    ts = now()
    token = None
    auth = authenticate_tap(settings, uid, ctr, cmac, picc_data=picc_data, enc=enc)   # crypto outside the write lock
    with transaction(conn):
        chk = check_tap(conn, settings, uid, ctr, cmac, consume=True, auth=auth)
        verdict = chk.verdict
        if verdict == VALID and chk.seal_dead:
            verdict = NO_RESPONSE                      # a voided chip (e.g. moved onto another bottle) never reads genuine
        message = tap_message(verdict, chk.counter)
        if verdict == INVALID and not (chk.uid_hex and _UID_HEX.match(chk.uid_hex)):
            tap = None                                 # nothing to show and no replay state: not persisted
        else:
            adopt_hash = None
            if verdict == VALID or (verdict == UNREGISTERED and settings.market_public_keys):
                # one-time capability for this tap: /api/verify can adopt a genuine one, sealing uses that of a chip
                # without a pass (only the token's sha256 is stored)
                token, adopt_hash = new_adopt_token()
            tap = insert_tap_random_id(conn, ts=ts, source="t", uid_hex=chk.uid_hex, ctr=chk.counter, cmac=chk.cmac_hex,
                                       verdict=verdict, serial=chk.serial, message=message, adopt_hash=adopt_hash,
                                       key_no=chk.key_no)
        if verdict == VALID and chk.seal and tap:
            # Tier-0 sighting: the tap is saved with this entry, nothing waits for a chain
            p = conn.execute("SELECT grade, void FROM passports WHERE serial=?", (chk.serial,)).fetchone()
            sighting = insert_event(conn, serial=chk.serial, type=EventType.SCAN, ts=ts, actor_pubkey=None, actor_label=None,
                                    tx_sig=None, status="confirmed", seal_uid_hash=chk.seal["uid_hash"],
                                    payload={"tier": 0, "verdict": VALID, "counter": chk.counter, "tapId": tap["id"]},
                                    grade_after=(4 if p and p["void"] else (p["grade"] if p else None)), country=None, city=None)
            # a pass with a copy (no other gets a row): the TAP is sent once nobody can adopt this tap any more (a CHECK
            # of an adopting session replaces it); signed now, with ts = this tap (D13)
            relayer.queue_scan(conn, settings, event=sighting, seal=chk.seal, counter=chk.counter, purpose=Purpose.TAP,
                               actor_kind=ActorKind.NONE, ts=ts, due_at=ts + relayer.TAP_DUE_DELAY_S,
                               bundle_fields=tap_fields(ts), now=ts)
        saved = record_and_copy(conn, settings, tap)
        sealing_state = sealing.tap_state(conn, tap, ts) if tap else None
        _maybe_purge(conn, ts)
    if _wants_json(request):
        if tap is None:
            return JSONResponse({"tapId": None, "ts": ts, "verdict": INVALID, "counter": None, "uid": None, "serial": None,
                                 "serialHash": None, "uidHash": None, "sealKind": None, "sealDead": None, "message": message,
                                 **saved, "sealing": None})
        out = {**tap_view(tap, chk.seal, raw_uid=settings.expert_api), **saved, "sealing": sealing_state}
        if token:
            out["tapToken"] = token
        return JSONResponse(out)
    if chk.recheck:
        return _to_web(settings, error="failed")       # "says nothing about the bottle, hold your phone to the seal again"
    if tap is None:
        return _to_web(settings, error="not_recognised" if any((uid, ctr, cmac, picc_data, enc)) else None)
    return _to_web(settings, tap=tap["id"], k=token)


@router.get("/api/tap/{tap_id}")
def get_tap_row(tap_id: int = Path(ge=1, le=MAX_ID), conn=Depends(get_conn), settings: Settings = Depends(get_settings)):
    tap = get_tap(conn, tap_id)
    if not tap:
        raise HTTPException(404, "tap not found")
    seal = get_seal_by_uid(conn, tap["uid_hex"]) if tap["uid_hex"] else None
    return {**tap_view(tap, seal, raw_uid=settings.expert_api), **record_and_copy(conn, settings, tap),
            "sealing": sealing.tap_state(conn, tap, now())}
