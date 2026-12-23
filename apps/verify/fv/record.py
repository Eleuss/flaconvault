"""
The own record: what `record` in the API's answers says. A tap or a condition check is "saved" once its SCAN entry
stands confirmed in our own database, and this module reads nothing else: the copy on Solana that some passes get is a
second answer (`copy`, relayer.copy_view), and the chain has no say in this one. Only a scan that waits for a wallet's
transaction starts out pending; it is no record until that transaction confirms it.
"""
from __future__ import annotations

import json

from fv.enums import EventType, Purpose


def for_event(ev: dict | None) -> dict | None:
    """{state, eventId, purpose} of a confirmed SCAN, else None. A check read the card (it has indicators), a tap did not."""
    if not ev or int(ev["type"]) != EventType.SCAN or ev["status"] != "confirmed":
        return None
    purpose = Purpose.CHECK if "indicators" in json.loads(ev["payload_json"] or "{}") else Purpose.TAP
    return {"state": "saved", "eventId": ev["id"], "purpose": Purpose.name(purpose)}


def for_tap(conn, serial: str, seal_uid_hash: str, counter: int) -> dict | None:
    """The newest confirmed SCAN of this seal and counter: the tap's own entry, or the check that took its place."""
    row = conn.execute("""SELECT * FROM events WHERE serial=? AND type=? AND status='confirmed' AND seal_uid_hash=?
                            AND json_extract(payload_json, '$.counter')=? ORDER BY ts DESC, id DESC LIMIT 1""",
                       (serial, EventType.SCAN, seal_uid_hash.lower(), int(counter))).fetchone()
    return for_event(dict(row) if row else None)
