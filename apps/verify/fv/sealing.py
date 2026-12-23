"""
Sealing a bottle without a wallet (docs/sealing-api.md).

The marketplace knows who may seal, and asks with signed requests (fv.market). A signature alone makes no pass: it also
takes two taps of the new seal, both fresh and both made with one of our chip keys.

    first tap   start    the seal belongs to this sealing for half an hour
    second tap  finish   pass, seal and history are written together, with exactly what the person confirmed

Before the second tap there is no pass, no seal and no entry. What stands in `sealings` and `pass_log` is never shown to a
visitor; the page after a tap only learns that a seal is being put on, or that it has a pass by now (`tap_state`).

Two requests come without a tap: `correct`, for a typing mistake found on the first day, and `close`. The pass shows the
day of either; what it said before stays in `pass_log`. Together they have a small limit of their own.

Every request can be sent again after a lost answer: the same content gets the same answer and writes nothing twice.
"""
from __future__ import annotations

import json
import secrets
import unicodedata
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from fv import proof
from fv.config import Settings
from fv.db import (OWN_NAME, events_for, get_passport, get_seal_by_uid, get_tap, insert_event, insert_own_pass,
                   insert_seal, last_counter_unregistered, mark_seal_dead, mark_tap_adopted, update_event_payload, void_passport)
from fv.enums import SEAL_KIND_NAMES, UNREGISTERED, VALID, EventType, Grade, SealKind
from fv.service import token_matches
from fv.views import clean_text, uid_tail

SEALING_S = 30 * 60                  # from the first tap to the second
TAP_FRESH_S = 5 * 60                 # how old a tap may be when it is used
CORRECT_S = 24 * 3600                # how long after the second tap a pass can be corrected
DAY_S = 24 * 3600
PAGE = 200                           # passes in one answer of `list`
LETTERS = "BCDFGHJKLMNPQRSTVWXZ23456789"   # of a pass number: no vowels, so it spells nothing, and nothing that reads like 0 or 1
PLACES = {"carton": SealKind.BOX, "neck": SealKind.NECK}
PLACE_OF = {kind: place for place, kind in PLACES.items()}
TEST_KEY = 1                         # the chip key of the test phase: its stickers still read, but no new seal is made with them

REFUSALS = {                         # every refusal and its status; docs/sealing-api.md says what each one means
    "content_invalid": 422, "daily_limit": 429,
    "tap_invalid": 409, "tap_used": 409, "tap_too_old": 409, "tap_other_chip": 409,
    "chip_sealed": 409, "chip_open": 409, "chip_old_key": 409,
    "other_staff": 403, "sealing_unknown": 404, "sealing_conflict": 409, "sealing_ended": 409, "sealing_done": 409,
    "pass_unknown": 404, "pass_not_own": 409, "pass_closed": 409, "correct_too_late": 409}


def refusal(code: str) -> HTTPException:
    return HTTPException(REFUSALS[code], code)


# ---------- what the marketplace sends ----------

def _clean(limit: int) -> AfterValidator:
    """A text that already is what a page would show: one line, printable, single spaces. Nothing is changed here, so what
    ends up on the pass is what the person read before they confirmed it."""
    def check(v: str) -> str:
        if clean_text(v, limit) != v or unicodedata.normalize("NFC", v) != v:
            raise ValueError("not a clean text")
        return v
    return AfterValidator(check)


Staff = Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]         # the marketplace's number for a person, never a name
SealingId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Place = Literal["carton", "neck"]
Serial = Annotated[str, Field(max_length=64)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Bottle(Body):
    brand: Annotated[str, _clean(80)]
    name: Annotated[str, _clean(120)]
    concentration: Annotated[str, _clean(20)] | None
    volumeMl: Annotated[int, Field(ge=1, le=1000)]
    batch: Annotated[str, _clean(40)] | None


class Tapped(Body):
    """A request that comes with a tap: its number and its one-time token, both from the address of the tap page."""
    staff: Staff
    tap: Annotated[int, Field(ge=1, lt=2**63)]
    k: Annotated[str, Field(min_length=1, max_length=64)]


class Look(Tapped):
    pass


class Start(Tapped):
    sealing: SealingId


class Finish(Tapped):
    sealing: SealingId
    place: Place
    photo: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    bottle: Bottle

    def content(self) -> str:
        return json.dumps(self.model_dump(include={"place", "photo", "bottle"}), ensure_ascii=False, sort_keys=True)


class Cancel(Body):
    staff: Staff
    sealing: SealingId


class State(Body):
    sealing: SealingId


class Correct(Body):
    staff: Staff
    serial: Serial
    place: Place
    bottle: Bottle


class Close(Body):
    staff: Staff
    serial: Serial


class ListAfter(Body):
    after: Serial | None


# ---------- a sealing ----------

def state_of(row: dict, ts: int) -> str:
    """open, done, cancelled or expired. Nobody has to be running for a sealing to end: the clock decides when it is read."""
    return "expired" if row["state"] == "open" and row["ends_at"] <= ts else row["state"]


def view(row: dict, ts: int) -> dict:
    """The one form in which every answer describes a sealing."""
    return {"id": row["id"], "state": state_of(row, ts), "chip": row["uid_hex"], "chipKey": row["key_no"],
            "startedAt": row["started_at"], "endsAt": row["ends_at"], "sealedAt": row["ended_at"] if row["state"] == "done" else None,
            "serial": row["serial"], "content": json.loads(row["content_json"]) if row["content_json"] else None}


def _get(conn, sealing_id: str) -> dict:
    row = conn.execute("SELECT * FROM sealings WHERE id=?", (sealing_id,)).fetchone()
    if row is None:
        raise refusal("sealing_unknown")
    return dict(row)


def _open_on(conn, uid_hex: str, ts: int) -> dict | None:
    row = conn.execute("SELECT * FROM sealings WHERE uid_hex=? AND state='open' AND ends_at>?", (uid_hex, ts)).fetchone()
    return dict(row) if row else None


def _made(conn, uid_hex: str) -> dict | None:
    """The sealing that gave this chip its pass. None for a pass that came another way."""
    row = conn.execute("SELECT * FROM sealings WHERE uid_hex=? AND state='done'", (uid_hex,)).fetchone()
    return dict(row) if row else None


def tap_state(conn, tap: dict, ts: int) -> str | None:
    """For the page after a tap of a chip without a pass: "open" while somebody is sealing with it, "done" once it has one."""
    if tap["verdict"] != UNREGISTERED or not tap["uid_hex"]:
        return None
    if get_seal_by_uid(conn, tap["uid_hex"]):
        return "done"
    return "open" if _open_on(conn, tap["uid_hex"], ts) else None


# ---------- taps ----------

def _tap(conn, tap_id: int, k: str) -> dict:
    """The tap somebody has just made. A wrong token and an unknown tap get the same answer."""
    tap = get_tap(conn, tap_id)
    if not token_matches(k, (tap or {}).get("adopt_hash")) or tap["source"] != "t" or tap["verdict"] != UNREGISTERED:
        raise refusal("tap_invalid")
    return tap


def _stale(tap: dict, ts: int) -> str | None:
    if tap["adopted_at"] is not None:
        return "tap_used"
    return "tap_too_old" if ts - int(tap["ts"]) > TAP_FRESH_S else None


def _start_problem(conn, settings: Settings, tap: dict, ts: int) -> str | None:
    """Why this tap can't start a sealing."""
    key_no = int(tap["key_no"])
    if key_no != max(settings.chip_keys) or (key_no == TEST_KEY and not settings.dev_simulator):
        return "chip_old_key"
    return _stale(tap, ts) or ("daily_limit" if _limit_until(conn, settings, ts) else None)


def _finish_problem(row: dict, staff: str, tap: dict, ts: int) -> str | None:
    """Why this tap can't finish that open sealing."""
    if row["staff"] != staff:
        return "other_staff"
    if tap["uid_hex"] != row["uid_hex"] or int(tap["key_no"]) != row["key_no"]:
        return "tap_other_chip"
    older = int(tap["ctr"]) <= row["start_counter"]        # read from the chip before the start, only opened after it
    return _stale(tap, ts) or ("tap_too_old" if older else None)


def _limit_until(conn, settings: Settings, ts: int) -> int | None:
    """None while another sealing may start. Otherwise the time when one can: what counts are the sealings finished in the
    last 24 hours and the open ones, and each of them stops counting at a known moment."""
    free_again = [int(r[0]) for r in conn.execute(
        """SELECT ended_at + ? AS t FROM sealings WHERE state='done' AND ended_at>?
           UNION ALL SELECT ends_at FROM sealings WHERE state='open' AND ends_at>? ORDER BY t""", (DAY_S, ts - DAY_S, ts)).fetchall()]
    too_many = len(free_again) - settings.seals_per_day
    if too_many < 0:
        return None
    return free_again[too_many] if settings.seals_per_day > 0 else ts + DAY_S


# ---------- the requests; each runs in a write transaction of its caller ----------

def look(conn, settings: Settings, body: Look, ts: int) -> dict:
    """What this tap is good for. Changes nothing."""
    tap = _tap(conn, body.tap, body.k)
    seal = get_seal_by_uid(conn, tap["uid_hex"])
    row = _made(conn, tap["uid_hex"]) if seal else _open_on(conn, tap["uid_hex"], ts)
    if seal:
        chip, problem = "sealed", "chip_sealed"
    elif row:
        chip, problem = "open", _finish_problem(row, body.staff, tap, ts)
    else:
        chip, problem = "free", _start_problem(conn, settings, tap, ts)
    return {"chip": tap["uid_hex"], "state": chip, "problem": problem,
            "limitUntil": _limit_until(conn, settings, ts) if problem == "daily_limit" else None,
            "sealing": {**view(row, ts), "mine": row["staff"] == body.staff} if row else None,
            "serial": seal["serial"] if seal else None}


def start(conn, settings: Settings, body: Start, ts: int) -> dict:
    """First tap: the chip belongs to this sealing until it ends. Uses the tap up."""
    tap = _tap(conn, body.tap, body.k)
    known = conn.execute("SELECT * FROM sealings WHERE id=?", (body.sealing,)).fetchone()
    if known:
        if (known["staff"], known["first_tap"]) != (body.staff, body.tap):
            raise refusal("sealing_conflict")
        return view(dict(known), ts)
    uid_hex, key_no = tap["uid_hex"], int(tap["key_no"])
    if get_seal_by_uid(conn, uid_hex):
        raise refusal("chip_sealed")
    if _open_on(conn, uid_hex, ts):
        raise refusal("chip_open")
    problem = _start_problem(conn, settings, tap, ts)
    if problem or not mark_tap_adopted(conn, tap["id"], ts):
        raise refusal(problem or "tap_used")
    conn.execute("UPDATE sealings SET state='expired', ended_at=ends_at WHERE state='open' AND ends_at<=?", (ts,))
    conn.execute("""INSERT INTO sealings(id, staff, uid_hex, key_no, first_tap, start_counter, started_at, ends_at)
                    VALUES(?,?,?,?,?,?,?,?)""",
                 (body.sealing, body.staff, uid_hex, key_no, body.tap,
                  max(int(tap["ctr"]), last_counter_unregistered(conn, uid_hex, key_no)), ts, ts + SEALING_S))
    return view(_get(conn, body.sealing), ts)


def finish(conn, body: Finish, ts: int, *, market_key: int) -> dict:
    """Second tap: writes the pass. Uses the tap up."""
    row, content = _get(conn, body.sealing), body.content()
    if row["staff"] != body.staff:
        raise refusal("other_staff")
    state = state_of(row, ts)
    if state == "done":
        if row["content_json"] != content:
            raise refusal("sealing_done")
        return view(row, ts)
    if state != "open":
        raise refusal("sealing_ended")
    tap = _tap(conn, body.tap, body.k)
    problem = "chip_sealed" if get_seal_by_uid(conn, row["uid_hex"]) else _finish_problem(row, body.staff, tap, ts)
    if problem or not mark_tap_adopted(conn, tap["id"], ts):
        raise refusal(problem or "tap_used")
    serial = new_serial(ts)                                 # taken once in many billions: then nothing is written, and the same request works
    write_pass(conn, serial=serial, place=body.place, bottle=body.bottle, uid_hex=row["uid_hex"], key_no=row["key_no"], ts=ts,
               last_counter=max(int(tap["ctr"]), last_counter_unregistered(conn, row["uid_hex"], row["key_no"])),
               first_check={"counter": int(tap["ctr"]), "tapId": tap["id"]})
    conn.execute("UPDATE sealings SET state='done', ended_at=?, serial=?, content_json=? WHERE id=?",
                 (ts, serial, content, row["id"]))
    write_log(conn, ts=ts, serial=serial, staff=body.staff, action="seal", market_key=market_key, after=values(body))
    return view(_get(conn, row["id"]), ts)


def cancel(conn, body: Cancel, ts: int) -> dict:
    """Frees the chip. A sealing that has ended stays as it ended, and the answer says how."""
    row = _get(conn, body.sealing)
    if row["staff"] != body.staff:
        raise refusal("other_staff")
    if state_of(row, ts) == "open":
        conn.execute("UPDATE sealings SET state='cancelled', ended_at=? WHERE id=?", (ts, row["id"]))
        row = _get(conn, row["id"])
    return view(row, ts)


def show(conn, body: State, ts: int) -> dict:
    return view(_get(conn, body.sealing), ts)


# ---------- a pass made by sealing ----------

_PASSES = """SELECT p.*, s.id AS sealing, s.uid_hex, s.key_no, s.ended_at AS sealed_at, s.content_json, x.kind, x.uid_hash,
                    (SELECT MAX(ts) FROM pass_log l WHERE l.serial=p.serial AND l.action='correct') AS corrected_at,
                    (SELECT MAX(ts) FROM pass_log l WHERE l.serial=p.serial AND l.action='close') AS closed_at
             FROM sealings s JOIN passports p ON p.serial=s.serial JOIN seals x ON x.uid_hex=s.uid_hex
             WHERE s.state='done' AND"""


def pass_view(r: dict) -> dict:
    """A pass as it is now. `photo` is the one that was confirmed. `correctedAt` gives a correction away that somebody else
    asked for, even if it has been taken back since."""
    return {"serial": r["serial"], "sealing": r["sealing"], "chip": r["uid_hex"], "chipKey": r["key_no"],
            "photo": json.loads(r["content_json"])["photo"], "place": PLACE_OF[r["kind"]],
            "bottle": {"brand": r["brand"], "name": r["name"], "concentration": r["concentration"], "volumeMl": r["volume_ml"],
                       "batch": r["batch"]},
            "sealedAt": r["sealed_at"], "correctedAt": r["corrected_at"],
            "closed": bool(r["void"]), "closedAt": r["closed_at"] if r["void"] else None}


def sealed_pass(conn, serial: str) -> dict | None:
    row = conn.execute(f"{_PASSES} p.serial=?", (serial,)).fetchone()
    return dict(row) if row else None


def _pass(conn, serial: str) -> dict:
    row = sealed_pass(conn, serial)
    if row is None:
        raise refusal("pass_not_own" if get_passport(conn, serial) else "pass_unknown")
    return row


def _check_changes_left(conn, settings: Settings, ts: int) -> None:
    done = conn.execute("SELECT COUNT(*) FROM pass_log WHERE action IN ('correct','close') AND ts>?", (ts - DAY_S,)).fetchone()[0]
    if done >= settings.changes_per_day:
        raise refusal("daily_limit")


def correct(conn, settings: Settings, body: Correct, ts: int, *, market_key: int) -> dict:
    """Sets everything the form asked for, on the first day. The pass then shows the day of the correction."""
    row = _pass(conn, body.serial)
    was, wanted = {k: pass_view(row)[k] for k in ("place", "bottle")}, values(body)
    if was == wanted:
        return pass_view(row)
    if row["void"]:
        raise refusal("pass_closed")
    if ts - row["sealed_at"] > CORRECT_S:
        raise refusal("correct_too_late")
    _check_changes_left(conn, settings, ts)
    write_values(conn, row, body.place, body.bottle)
    write_log(conn, ts=ts, serial=body.serial, staff=body.staff, action="correct", market_key=market_key, before=was, after=wanted)
    return pass_view(_pass(conn, body.serial))


def close(conn, settings: Settings, body: Close, ts: int, *, market_key: int) -> dict:
    """The pass is closed and its seal out of use, for good. The history says when."""
    row = _pass(conn, body.serial)
    if row["void"]:
        return pass_view(row)
    _check_changes_left(conn, settings, ts)
    write_closing(conn, row, ts)
    write_log(conn, ts=ts, serial=body.serial, staff=body.staff, action="close", market_key=market_key)
    return pass_view(_pass(conn, body.serial))


def list_passes(conn, body: ListAfter) -> dict:
    """Every pass made by sealing, ordered by number, a page at a time: the marketplace compares them with its own."""
    rows = [dict(r) for r in conn.execute(f"{_PASSES} p.serial>? ORDER BY p.serial LIMIT ?", (body.after or "", PAGE + 1))]
    return {"passes": [pass_view(r) for r in rows[:PAGE]], "next": rows[PAGE - 1]["serial"] if len(rows) > PAGE else None}


# ---------- what is written, here and when a pass is repaired by hand (fv.repair) ----------

def values(body) -> dict:
    return {"place": body.place, "bottle": body.bottle.model_dump()}


def _place(kind: int) -> dict:
    return {"kind": kind, "kindName": SEAL_KIND_NAMES[kind]}


def write_log(conn, *, ts: int, serial: str, staff: str, action: str, market_key: int | None, before: dict | None = None,
              after: dict | None = None) -> None:
    text = lambda v: None if v is None else json.dumps(v, ensure_ascii=False, sort_keys=True)  # noqa: E731
    conn.execute("INSERT INTO pass_log(ts, serial, staff, action, market_key, before_json, after_json) VALUES(?,?,?,?,?,?,?)",
                 (ts, serial, staff, action, market_key, text(before), text(after)))


def new_serial(ts: int) -> str:
    """Random, so nobody can count our bottles by their numbers, and a restored database gives none of them out again."""
    year = datetime.fromtimestamp(ts, timezone.utc).year
    return f"SN-{year}-" + "".join(secrets.choice(LETTERS) for _ in range(8))


def write_pass(conn, *, serial: str, place: Place, bottle: Bottle, uid_hex: str, key_no: int, last_counter: int, ts: int,
               first_check: dict) -> None:
    """Pass, seal and the first three entries. Plain inserts: a number or a chip that is taken stops everything."""
    insert_own_pass(conn, serial=serial, serial_hash=proof.serial_hash(serial).hex(), brand=bottle.brand, name=bottle.name,
                    concentration=bottle.concentration, volume_ml=bottle.volumeMl, batch=bottle.batch, grade=Grade.A, created_at=ts)
    uid_hash, kind = proof.uid_hash(bytes.fromhex(uid_hex)).hex(), PLACES[place]
    insert_seal(conn, uid_hash=uid_hash, uid_hex=uid_hex, serial=serial, kind=kind, key_no=key_no, attached_at=ts, last_counter=last_counter)
    ours = dict(serial=serial, ts=ts, actor_pubkey=None, actor_label=OWN_NAME, tx_sig=None, status="confirmed",
                grade_after=Grade.A, country=None, city=None)
    # no perfume in the first entry: it would go on naming the wrong one after a correction
    insert_event(conn, **ours, type=EventType.MINT, seal_uid_hash=None, payload={})
    insert_event(conn, **ours, type=EventType.SEAL_ATTACH, seal_uid_hash=uid_hash,
                 payload={"uidHash": "0x" + uid_hash, "uidTail": uid_tail(uid_hex), **_place(kind)})
    insert_event(conn, **ours, type=EventType.SCAN, seal_uid_hash=uid_hash,
                 payload={"tier": 0, "verdict": VALID, "purpose": "BIRTH", **first_check})


def write_values(conn, row: dict, place: Place, bottle: Bottle) -> None:
    kind = PLACES[place]
    conn.execute("UPDATE passports SET brand=?, name=?, concentration=?, volume_ml=?, batch=? WHERE serial=?",
                 (bottle.brand, bottle.name, bottle.concentration, bottle.volumeMl, bottle.batch, row["serial"]))
    conn.execute("UPDATE seals SET kind=? WHERE uid_hash=?", (kind, row["uid_hash"]))
    for e in events_for(conn, row["serial"]):
        if e["type"] == EventType.SEAL_ATTACH and e["seal_uid_hash"] == row["uid_hash"]:      # the history names the place
            update_event_payload(conn, e["id"], {**json.loads(e["payload_json"]), **_place(kind)})


def write_closing(conn, row: dict, ts: int) -> None:
    void_passport(conn, row["serial"], Grade.VOID)
    mark_seal_dead(conn, row["uid_hash"])
    insert_event(conn, serial=row["serial"], type=EventType.SEAL_DEAD, ts=ts, actor_pubkey=None, actor_label=OWN_NAME, tx_sig=None,
                 status="confirmed", seal_uid_hash=row["uid_hash"], payload={"uidTail": uid_tail(row["uid_hex"])},
                 grade_after=Grade.VOID, country=None, city=None)
