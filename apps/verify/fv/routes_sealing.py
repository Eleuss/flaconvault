"""
POST /api/sealing/… — what the marketplace asks for (docs/sealing-api.md). Every request is signed (fv.market) and its body
is parsed only after that. One that changes something runs in a single write transaction, so it happens completely or not
at all. The rules stand in fv.sealing.
"""
from __future__ import annotations

import logging
from typing import TypeVar

from fastapi import APIRouter, Depends
from pydantic import ValidationError

from fv import sealing
from fv.config import Settings
from fv.db import now, transaction
from fv.deps import get_conn, get_settings
from fv.market import Signed, signed_request

log = logging.getLogger("fv.sealing")
router = APIRouter(prefix="/api/sealing")
B = TypeVar("B", bound=sealing.Body)


def _parse(form: type[B], signed: Signed) -> B:
    try:
        return form.model_validate_json(signed.body)
    except ValidationError:                       # its text would quote the request
        raise sealing.refusal("content_invalid") from None


@router.post("/look")
def look(signed: Signed = Depends(signed_request), conn=Depends(get_conn), settings: Settings = Depends(get_settings)):
    body = _parse(sealing.Look, signed)
    return sealing.look(conn, settings, body, now())


@router.post("/start")
def start(signed: Signed = Depends(signed_request), conn=Depends(get_conn), settings: Settings = Depends(get_settings)):
    body = _parse(sealing.Start, signed)
    with transaction(conn):
        return sealing.start(conn, settings, body, now())


@router.post("/finish")
def finish(signed: Signed = Depends(signed_request), conn=Depends(get_conn)):
    body = _parse(sealing.Finish, signed)
    with transaction(conn):
        done = sealing.finish(conn, body, now(), market_key=signed.key)
    log.info("sealed: %s", done["serial"])
    return done


@router.post("/cancel")
def cancel(signed: Signed = Depends(signed_request), conn=Depends(get_conn)):
    body = _parse(sealing.Cancel, signed)
    with transaction(conn):
        return sealing.cancel(conn, body, now())


@router.post("/state")
def state(signed: Signed = Depends(signed_request), conn=Depends(get_conn)):
    body = _parse(sealing.State, signed)
    return sealing.show(conn, body, now())


@router.post("/correct")
def correct(signed: Signed = Depends(signed_request), conn=Depends(get_conn), settings: Settings = Depends(get_settings)):
    body = _parse(sealing.Correct, signed)
    with transaction(conn):
        return sealing.correct(conn, settings, body, now(), market_key=signed.key)


@router.post("/close")
def close(signed: Signed = Depends(signed_request), conn=Depends(get_conn), settings: Settings = Depends(get_settings)):
    body = _parse(sealing.Close, signed)
    with transaction(conn):
        return sealing.close(conn, settings, body, now(), market_key=signed.key)


@router.post("/list")
def list_passes(signed: Signed = Depends(signed_request), conn=Depends(get_conn)):
    body = _parse(sealing.ListAfter, signed)
    return sealing.list_passes(conn, body)
