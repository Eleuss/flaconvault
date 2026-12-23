"""
Repairs by hand, for the day something was lost or changed that shouldn't have been (docs/deploy.md, "Backup"), and the
keys that day needs.

    uv run --frozen python -m fv.repair new-key <key file>
    uv run --frozen python -m fv.repair decrypt <copy> --key <key file> --to <file>
    uv run --frozen python -m fv.repair restore <copy> --key <key file> --to <new database file>
    uv run --frozen python -m fv.repair compare <list of the marketplace> --db <database file> [--apply]
    uv run --frozen python -m fv.repair reopen --since 2027-01-05T14:00 [--db <database file>] [--apply]

`new-key` makes a key pair for the copies and prints its public key. `decrypt` opens a file that was encrypted to it, such as
the marketplace's own copies. `restore` opens a copy of fv.backup and makes a database of it that can go back into service.
`compare` holds that database against the marketplace's list of the passes it had sealed, and writes what happened after the
copy was made: only that, and only after a yes for each pass. `reopen` takes back closings. Both only show what they would do
without --apply. No command writes over a file that is there.

What is written here stands in `pass_log` without a marketplace key, so it can be told from a request.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, BinaryIO

import pyrage
from pydantic import Field

from fv import backup, sealing
from fv.db import Database, get_seal_by_uid, now, transaction
from fv.enums import EventType, Grade
from fv.sealing import Body, Bottle, Place, SealingId, Serial

BY_HAND = "0" * 16                   # stands where a request has the marketplace's number for a person
SLACK_S = 60                         # a request that was running when the copy was made


def utc(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


# ---------- keys and copies ----------

def _new(to: Path) -> BinaryIO:
    """A file that wasn't there before and that nobody else on this computer can read."""
    try:
        return os.fdopen(os.open(to, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb")
    except FileExistsError:
        raise SystemExit(f"{to} is there already, so nothing was written") from None


def new_key(to: Path) -> str:
    """A key file as age-keygen writes it. Whoever has it can open every copy made for its public key."""
    identity = pyrage.x25519.Identity.generate()
    public = str(identity.to_public())
    with _new(to) as f:
        f.write(f"# created: {utc(now())}\n# public key: {public}\n{identity}\n".encode())
    return public


def _opened(copy: Path, key_file: Path) -> bytes:
    lines = [line.strip() for line in key_file.read_text(encoding="utf-8").splitlines()]
    secrets = [line for line in lines if line.startswith("AGE-SECRET-KEY-1")]
    if not secrets:
        raise SystemExit(f"{key_file} holds no age secret key")
    try:
        return pyrage.decrypt(copy.read_bytes(), [pyrage.x25519.Identity.from_str(s) for s in secrets])
    except (pyrage.DecryptError, pyrage.IdentityError):
        raise SystemExit(f"{key_file} doesn't open {copy}") from None


def decrypt(copy: Path, key_file: Path, to: Path) -> None:
    data = _opened(copy, key_file)
    with _new(to) as f:
        f.write(data)


# ---------- restore ----------

def restore(copy: Path, key_file: Path, to: Path) -> dict:
    """
    Makes a database of the copy. Every seal gets `recheck`: links that were opened after the copy was made would otherwise
    count as new taps, so the first tap of each seal only sets its counter. `sealed` counts the passes the marketplace has in
    its list too; examples and older passes are only in `passports`.
    """
    try:
        data = gzip.decompress(_opened(copy, key_file))
    except gzip.BadGzipFile:
        data = b""
    if not data.startswith(b"SQLite format 3\0"):              # the marketplace's files are in the same storage
        raise SystemExit(f"{copy} is not a copy of the service's database, so nothing was written")
    f = _new(to)
    try:
        with f:
            f.write(data)
        backup.check(to)
        db = Database(to)
        db.init()                                              # an older copy gets the columns of today
        with closing(db.connect()) as conn:
            conn.execute("UPDATE seals SET recheck=1")
            count = lambda rows: conn.execute(f"SELECT COUNT(*) FROM {rows}").fetchone()[0]  # noqa: E731
            return {"made_at": made_at(conn), "sealed": count("sealings WHERE state='done'"),
                    **{t: count(t) for t in ("passports", "seals", "events", "taps")}}
    except BaseException:                                      # a file that stays would keep the right copy from its place
        to.unlink()
        raise


def made_at(conn) -> int:
    """When the copy was made that this database came from."""
    at = conn.execute("SELECT MAX(made_at) FROM backup_log").fetchone()[0]
    if at is None:
        raise SystemExit("This database doesn't come from a copy of fv.backup.")
    return int(at)


# ---------- compare ----------

class Listed(Body):
    """A pass as `list` shows it (docs/sealing-api.md), here from the marketplace's own table."""
    serial: Serial
    sealing: SealingId
    chip: Annotated[str, Field(pattern=r"^[0-9A-F]{14}$")]
    chipKey: Annotated[int, Field(ge=1, le=99)]
    photo: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    place: Place
    bottle: Bottle
    sealedAt: int
    correctedAt: int | None
    closed: bool
    closedAt: int | None


Repair = Callable[[], None]


def differences(conn, listed: list[Listed]):
    """
    (pass, what is different, how to put it right or None), one after the other: the next one is looked for when the caller
    is done with the last. Only what happened after the copy was made can be put right here. An older difference is not the
    loss we are repairing, so somebody has to find out what it is.
    """
    since = made_at(conn) - SLACK_S
    for p in listed:
        ours = sealing.sealed_pass(conn, p.serial)
        if ours is None:
            seal = get_seal_by_uid(conn, p.chip)               # a seal has one pass
            if seal:
                yield p.serial, f"is missing here (sealed {utc(p.sealedAt)}), and its seal belongs to {seal['serial']}", None
            else:
                yield p.serial, f"is missing here (sealed {utc(p.sealedAt)})", (lambda p=p: _seal_again(conn, p)) if p.sealedAt >= since else None
            continue
        view = sealing.pass_view(ours)
        if (view["sealing"], view["chip"], view["chipKey"], view["photo"], view["sealedAt"]) != (p.sealing, p.chip, p.chipKey, p.photo, p.sealedAt):
            yield p.serial, "is another sealing here", None
            continue
        if ({"place": view["place"], "bottle": view["bottle"]}, view["correctedAt"]) != (sealing.values(p), p.correctedAt):
            newer = p.correctedAt is not None and p.correctedAt >= since
            yield p.serial, f"says something else here (corrected {utc(p.correctedAt)})" if p.correctedAt else "says something else here", (
                (lambda p=p, ours=ours: _correct_again(conn, p, ours)) if newer else None)
        if p.closed and not view["closed"]:
            newer = p.closedAt is not None and p.closedAt >= since
            yield p.serial, f"is open here (closed {utc(p.closedAt)})" if p.closedAt else "is open here", (
                (lambda p=p, ours=ours: _close_again(conn, p, ours)) if newer else None)
        elif (view["closed"], view["closedAt"]) != (p.closed, p.closedAt):
            yield p.serial, "is closed here, which the marketplace doesn't know or knows another time for", None
    known = {p.serial for p in listed}
    for r in conn.execute("SELECT serial FROM sealings WHERE state='done' ORDER BY serial").fetchall():
        if r["serial"] not in known:
            yield r["serial"], "is not in the marketplace's list", None


def _seal_again(conn, p: Listed) -> None:
    sealing.write_pass(conn, serial=p.serial, place=p.place, bottle=p.bottle, uid_hex=p.chip, key_no=p.chipKey, ts=p.sealedAt,
                       last_counter=0, first_check={})
    conn.execute("UPDATE seals SET recheck=1 WHERE uid_hex=?", (p.chip,))
    content = json.dumps({"place": p.place, "photo": p.photo, "bottle": p.bottle.model_dump()}, ensure_ascii=False, sort_keys=True)
    conn.execute("""INSERT INTO sealings(id, staff, uid_hex, key_no, first_tap, start_counter, started_at, ends_at, state, ended_at, serial, content_json)
                    VALUES(?,?,?,?,0,0,?,?,'done',?,?,?)
                    ON CONFLICT(id) DO UPDATE SET state='done', ended_at=excluded.ended_at, serial=excluded.serial, content_json=excluded.content_json""",
                 (p.sealing, BY_HAND, p.chip, p.chipKey, p.sealedAt, p.sealedAt, p.sealedAt, p.serial, content))
    _log(conn, p, "seal", p.sealedAt, after=sealing.values(p))
    if p.correctedAt is not None:
        _log(conn, p, "correct", p.correctedAt, after=sealing.values(p))
    if p.closed:
        _close_again(conn, p, sealing.sealed_pass(conn, p.serial))


def _correct_again(conn, p: Listed, ours: dict) -> None:
    was = sealing.pass_view(ours)
    sealing.write_values(conn, ours, p.place, p.bottle)
    _log(conn, p, "correct", p.correctedAt, before={"place": was["place"], "bottle": was["bottle"]}, after=sealing.values(p))


def _close_again(conn, p: Listed, ours: dict) -> None:
    at = p.closedAt or now()
    sealing.write_closing(conn, ours, at)
    _log(conn, p, "close", at)


def _log(conn, p: Listed, action: str, ts: int, **what) -> None:
    sealing.write_log(conn, ts=ts, serial=p.serial, staff=BY_HAND, action=action, market_key=None, **what)


# ---------- reopen ----------

def closings(conn, since: int):
    """The passes that were closed since then and still are, in the same form as `differences`."""
    for r in conn.execute("""SELECT p.serial, p.brand, p.name, MAX(l.ts) AS ts FROM pass_log l JOIN passports p ON p.serial=l.serial
                             WHERE l.action='close' AND p.void=1 GROUP BY p.serial HAVING MAX(l.ts)>=? ORDER BY ts""", (since,)).fetchall():
        yield r["serial"], f"{r['brand']} {r['name']}, was closed {utc(r['ts'])}", lambda serial=r["serial"]: _reopen(conn, serial)


def _reopen(conn, serial: str) -> None:
    """As if the pass had never been closed: its page shows no closing any more, `pass_log` keeps both."""
    ours = sealing.sealed_pass(conn, serial)
    conn.execute("UPDATE passports SET void=0, grade=? WHERE serial=?", (Grade.A, serial))
    conn.execute("UPDATE seals SET dead=0 WHERE uid_hash=?", (ours["uid_hash"],))
    conn.execute("DELETE FROM events WHERE serial=? AND type=? AND seal_uid_hash=?", (serial, EventType.SEAL_DEAD, ours["uid_hash"]))
    sealing.write_log(conn, ts=now(), serial=serial, staff=BY_HAND, action="reopen", market_key=None)


# ---------- the command ----------

def _go_through(conn, found, *, apply: bool, question: str) -> int:
    """Shows each one. With `apply` it asks, and writes after a yes. The number of those that are still open afterwards."""
    left = 0
    for serial, text, repair in found:
        print(f"{serial} {text}" + ("" if repair else ". Not something to repair here"))
        if repair and apply and input(f"  {question} [y/N] ").strip().lower() in ("y", "yes"):
            with transaction(conn):
                repair()
            print("  Done.")
        else:
            left += 1
    return left


def _time(text: str) -> int:
    at = datetime.fromisoformat(text)
    return int((at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp())


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m fv.repair", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="what", required=True)
    a = sub.add_parser("new-key", help="make a key pair for the copies")
    a.add_argument("file", type=Path)
    for name, text in (("decrypt", "open an encrypted file"), ("restore", "make a database of a copy")):
        a = sub.add_parser(name, help=text)
        a.add_argument("copy", type=Path)
        a.add_argument("--key", type=Path, required=True, help="file with an age secret key")
        a.add_argument("--to", type=Path, required=True, help="the new file")
    a = sub.add_parser("compare", help="hold a restored database against the marketplace's list")
    a.add_argument("list", type=Path)
    a.add_argument("--db", type=Path, required=True)
    a.add_argument("--apply", action="store_true")
    a = sub.add_parser("reopen", help="take back closings")
    a.add_argument("--since", type=_time, required=True, help="time in UTC, 2027-01-05T14:00")
    a.add_argument("--db", type=Path, default=os.environ.get("FV_DB_PATH"), required="FV_DB_PATH" not in os.environ)
    a.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)

    if args.what == "new-key":
        print(new_key(args.file))
        return 0
    if args.what == "decrypt":
        decrypt(args.copy, args.key, args.to)
        return 0
    if args.what == "restore":
        r = restore(args.copy, args.key, args.to)
        print(f"{args.to}: the copy of {utc(r['made_at'])}, {(now() - r['made_at']) // 3600} hours old")
        print(f"sealed bottles: {r['sealed']} (passes in all: {r['passports']}, seals: {r['seals']}, entries: {r['events']}, taps: {r['taps']})")
        return 0
    if not Path(args.db).is_file():
        ap.error(f"{args.db} is not there")
    with closing(Database(args.db).connect()) as conn:
        if args.what == "compare":
            listed = [Listed.model_validate(p) for p in json.loads(args.list.read_text(encoding="utf-8"))["passes"]]
            left = _go_through(conn, differences(conn, listed), apply=args.apply, question="Write it as the marketplace has it?")
            print(f"{len(listed)} passes compared, {left} still different" if left else f"{len(listed)} passes compared, nothing is different")
        else:
            left = _go_through(conn, closings(conn, args.since), apply=args.apply, question="Open it again?")
            print(f"{left} closed since {utc(args.since)}")
        return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
