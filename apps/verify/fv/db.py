"""
SQLite (stdlib sqlite3, WAL) + thin repository functions. One short-lived connection per
request via Database.connect(); write flows wrap their checks in `transaction()` (BEGIN IMMEDIATE)
so counter/nonce updates are atomic.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Iterator

from fv.proof import passport_after_scan

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
TABLES = ("passports", "seals", "events", "attesters", "nonces", "taps", "sim_tags", "media", "escrow_orders", "chain_state",
          "arweave_queue", "relay_tx", "relay_budget", "market_requests", "sealings", "pass_log", "backup_log")
ORDER_RELEASED, ORDER_DISPUTE = 5, 7   # escrow ORDER_STATE_*
ORIGIN_CHAIN, ORIGIN_OWN = "chain", "own"   # passports.origin


def now() -> int:
    return int(time.time())


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as conn:                  # the last one to close leaves a single file (fv.repair moves it)
            schema = SCHEMA_PATH.read_text(encoding="utf-8")
            conn.executescript(schema)
            migrate(conn, schema)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    def wipe(self) -> None:
        with self.connect() as conn:
            for t in TABLES:
                conn.execute(f"DROP TABLE IF EXISTS {t}")
        self.init()

    def is_empty(self) -> bool:
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM passports").fetchone()[0] == 0


def migrate(conn: sqlite3.Connection, schema: str) -> None:
    """
    Bring a database created by an older schema.sql up to date (CREATE TABLE IF NOT EXISTS never alters a table):
      * taps.adopt_hash / taps.adopted_at (one-time /t adoption tokens),
      * events.status CHECK constraint gains 'reported' — SQLite cannot alter a CHECK, so the table is rebuilt,
      * relay_tx.server_pubkey (the scan key that signed a row; rows of an earlier P1 build have none),
      * relay_tx.earlier_sigs (the attempts a row sent and gave up on; none for rows of an earlier P1 build),
      * passports.chain_copy (is this pass copied to Solana? 0 for every pass that was there before the column),
      * passports.origin ('chain' for every pass that was there before the column), concentration and volume_ml,
      * seals.key_no and taps.key_no (every chip from before the columns has key 1),
      * seals.key_check (set by the next genuine tap of each seal) and seals.recheck (set only by a restore, fv.repair).
    New tables (relay_tx, relay_budget: the public-record relay; market_requests, sealings, pass_log, backup_log) otherwise need
    nothing here: schema.sql creates them with CREATE TABLE IF NOT EXISTS before this runs. An index on a column added here has to be
    made here too: schema.sql runs first, when an older database doesn't have the column yet. Idempotent; a no-op on a fresh
    database.
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(taps)").fetchall()}
    for col, decl in (("adopt_hash", "TEXT"), ("adopted_at", "INTEGER"), ("key_no", "INTEGER NOT NULL DEFAULT 1")):
        if col not in cols:
            conn.execute(f"ALTER TABLE taps ADD COLUMN {col} {decl}")
    seal_cols = {r["name"] for r in conn.execute("PRAGMA table_info(seals)").fetchall()}
    for col, decl in (("key_no", "INTEGER NOT NULL DEFAULT 1"), ("key_check", "TEXT"), ("recheck", "INTEGER NOT NULL DEFAULT 0")):
        if col not in seal_cols:
            conn.execute(f"ALTER TABLE seals ADD COLUMN {col} {decl}")
    relay_cols = {r["name"] for r in conn.execute("PRAGMA table_info(relay_tx)").fetchall()}
    for col in ("server_pubkey", "earlier_sigs"):
        if col not in relay_cols:
            conn.execute(f"ALTER TABLE relay_tx ADD COLUMN {col} TEXT")
    pass_cols = {r["name"] for r in conn.execute("PRAGMA table_info(passports)").fetchall()}
    for col, decl in (("chain_copy", "INTEGER NOT NULL DEFAULT 0"), ("origin", "TEXT NOT NULL DEFAULT 'chain'"),
                      ("concentration", "TEXT"), ("volume_ml", "INTEGER")):
        if col not in pass_cols:
            conn.execute(f"ALTER TABLE passports ADD COLUMN {col} {decl}")
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='events'").fetchone()
    if row and "'reported'" not in row["sql"]:
        m = re.search(r"CREATE TABLE IF NOT EXISTS events \((.*?)\n\);", schema, re.S)
        if not m:
            raise RuntimeError("schema.sql: events table definition not found")
        old_cols = [r["name"] for r in conn.execute("PRAGMA table_info(events)").fetchall()]
        cols_sql = ", ".join(old_cols)
        conn.execute("BEGIN IMMEDIATE")
        try:
            seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='events'").fetchone()
            conn.execute(f"CREATE TABLE events_new ({m.group(1)}\n)")
            conn.execute(f"INSERT INTO events_new({cols_sql}) SELECT {cols_sql} FROM events")
            conn.execute("DROP TABLE events")
            conn.execute("ALTER TABLE events_new RENAME TO events")
            conn.execute("CREATE INDEX IF NOT EXISTS events_serial_ts ON events(serial, ts)")
            conn.execute("CREATE INDEX IF NOT EXISTS events_actor ON events(actor_pubkey)")
            if seq is not None:
                conn.execute("UPDATE sqlite_sequence SET seq=MAX(seq, ?) WHERE name='events'", (seq[0],))
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    migrate_trust_columns(conn)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _row(r: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(r) if r is not None else None


def _rows(rs: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rs]


# ---------- repair on start: the placeholder shop name ----------

PLACEHOLDER_SHOP = "Parfümerie X, Düsseldorf"     # the invented shop of the demo seed (docs/seed/passports.json)
OWN_NAME = "FlaconVault"


def replace_placeholder_shop(conn) -> int:
    """
    Early runs of scripts/bind-chip.ts named the invented shop of the demo seed as the issuer of real passes. Those
    passes get our own name instead; so do the wallets that issued them (attesters.label) and the MINT and SEAL_ATTACH
    events of these wallets (actor_label), where they have no label or the placeholder. Any other label stays. Returns
    the number of passes; a second run finds none and changes nothing. Never for demo data, where the shop belongs to
    the story: the app calls this only while settings.seed_enabled is false.
    """
    issuers = "SELECT issuer FROM passports WHERE issuer_label=?"
    args = (OWN_NAME, PLACEHOLDER_SHOP, PLACEHOLDER_SHOP)
    with transaction(conn):
        conn.execute(f"UPDATE attesters SET label=? WHERE (label IS NULL OR label=?) AND pubkey IN ({issuers})", args)
        conn.execute(f"""UPDATE events SET actor_label=? WHERE type IN (0, 1) AND (actor_label IS NULL OR actor_label=?)
                         AND actor_pubkey IN ({issuers})""", args)
        # the passes last: until here they name the wallets
        cur = conn.execute("UPDATE passports SET issuer_label=? WHERE issuer_label=?", (OWN_NAME, PLACEHOLDER_SHOP))
        return cur.rowcount


# ---------- passports ----------

def get_passport(conn, serial: str) -> dict | None:
    return _row(conn.execute("SELECT * FROM passports WHERE serial=?", (serial,)).fetchone())


def upsert_passport(conn, *, serial: str, serial_hash: str, brand: str, name: str, batch: str | None,
                    asset: str | None, issuer: str | None, issuer_label: str | None, grade: int, void: bool,
                    created_at: int) -> dict:
    """
    Create a passport, or update an existing one with chain facts (asset, issuer). Brand, name and batch of an existing
    passport are never replaced — they come from a client payload (the chain only holds hashes), so a replayed mint tx
    must not rename a passport; an empty batch may still be filled in.
    """
    conn.execute(
        """INSERT INTO passports(serial, serial_hash, brand, name, batch, asset, issuer, issuer_label, grade, void, created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(serial) DO UPDATE SET batch=COALESCE(passports.batch, excluded.batch),
             asset=COALESCE(excluded.asset, passports.asset), issuer=COALESCE(excluded.issuer, passports.issuer),
             issuer_label=COALESCE(excluded.issuer_label, passports.issuer_label)""",
        (serial, serial_hash, brand, name, batch, asset, issuer, issuer_label, grade, int(void), created_at))
    return get_passport(conn, serial)  # type: ignore[return-value]


def insert_own_pass(conn, *, serial: str, serial_hash: str, brand: str, name: str, concentration: str | None,
                    volume_ml: int, batch: str | None, grade: int, created_at: int) -> dict:
    """
    A new pass of our own: no wallet issued it and no transaction stands behind it. A plain INSERT, never an upsert: a
    number that is taken raises sqlite3.IntegrityError and changes nothing.
    """
    conn.execute(
        """INSERT INTO passports(serial, serial_hash, brand, name, concentration, volume_ml, batch, issuer_label, grade,
                                 created_at, origin) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (serial, serial_hash, brand, name, concentration, volume_ml, batch, OWN_NAME, grade, created_at, ORIGIN_OWN))
    return get_passport(conn, serial)  # type: ignore[return-value]


def set_passport_grade(conn, serial: str, grade: int, *, latest: bool = True) -> None:
    """
    Apply a confirmed scan's grade with record_scan's rule (proof.passport_after_scan): VOID is sticky (void passport,
    or a scan graded VOID — which also sets the void flag), C is sticky once any scan graded C, otherwise A/B/D follow
    the scan — only when it is the newest confirmed one (`latest`), so a late confirmation of an older scan can still
    make the passport C or VOID but never overwrites a newer fill reading. Runs inside the caller's write transaction.
    """
    row = conn.execute("SELECT grade, void FROM passports WHERE serial=?", (serial,)).fetchone()
    if row is None:
        return
    new_grade, new_void = passport_after_scan(int(row["grade"]), bool(row["void"]), int(grade), latest=latest)
    if new_grade != int(row["grade"]) or new_void != bool(row["void"]):
        conn.execute("UPDATE passports SET grade=?, void=? WHERE serial=?", (new_grade, int(new_void), serial))


def void_passport(conn, serial: str, grade_void: int) -> None:
    conn.execute("UPDATE passports SET void=1, grade=? WHERE serial=?", (grade_void, serial))


# ---------- seals ----------

def get_seal_by_uid(conn, uid_hex: str) -> dict | None:
    return _row(conn.execute("SELECT * FROM seals WHERE uid_hex=?", (uid_hex.upper(),)).fetchone())


def get_seal_by_hash(conn, uid_hash: str) -> dict | None:
    return _row(conn.execute("SELECT * FROM seals WHERE uid_hash=?", (uid_hash.lower(),)).fetchone())


def seals_for(conn, serial: str) -> list[dict]:
    return _rows(conn.execute("SELECT * FROM seals WHERE serial=? ORDER BY attached_at", (serial,)).fetchall())


def upsert_seal(conn, *, uid_hash: str, uid_hex: str, serial: str, kind: int, last_counter: int = 0,
                dead: bool = False, attached_at: int) -> dict:
    """
    Create/update a seal. The counter is seeded with the highest counter of any CMAC-valid tap already seen for this
    uid (taken while it was unregistered), so a SUN URL captured before the attach can never be replayed afterwards.
    The seals made this way (through a transaction, and the simulator's) have chip key 1.
    """
    last_counter = max(int(last_counter), last_counter_unregistered(conn, uid_hex))
    conn.execute(
        """INSERT INTO seals(uid_hash, uid_hex, serial, kind, last_counter, dead, attached_at) VALUES(?,?,?,?,?,?,?)
           ON CONFLICT(uid_hash) DO UPDATE SET serial=excluded.serial, kind=excluded.kind,
             dead=MAX(seals.dead, excluded.dead), last_counter=MAX(seals.last_counter, excluded.last_counter)""",
        (uid_hash.lower(), uid_hex.upper(), serial, kind, last_counter, int(dead), attached_at))
    return get_seal_by_hash(conn, uid_hash)  # type: ignore[return-value]


def insert_seal(conn, *, uid_hash: str, uid_hex: str, serial: str, kind: int, key_no: int, last_counter: int, attached_at: int) -> None:
    """The seal of a pass of our own. A plain INSERT: a chip that has a seal raises sqlite3.IntegrityError and stays where it is."""
    conn.execute("INSERT INTO seals(uid_hash, uid_hex, serial, kind, key_no, last_counter, attached_at) VALUES(?,?,?,?,?,?,?)",
                 (uid_hash.lower(), uid_hex.upper(), serial, kind, key_no, last_counter, attached_at))


def advance_seal_counter(conn, uid_hash: str, counter: int, key_check: str) -> None:
    conn.execute("UPDATE seals SET last_counter=?, key_check=? WHERE uid_hash=? AND last_counter<?", (counter, key_check, uid_hash.lower(), counter))


def catch_up_seal(conn, uid_hash: str, counter: int) -> None:
    """The first tap after a restore: its counter is the lowest that counts from now on (seals.recheck)."""
    conn.execute("UPDATE seals SET last_counter=?, recheck=0 WHERE uid_hash=?", (counter, uid_hash.lower()))


def mark_seal_dead(conn, uid_hash: str) -> None:
    conn.execute("UPDATE seals SET dead=1 WHERE uid_hash=?", (uid_hash.lower(),))


def last_counter_unregistered(conn, uid_hex: str, key_no: int = 1) -> int:
    """
    Replay memory for uids without a seal row: highest counter of a CMAC-valid tap seen so far, for each chip key of its
    own. A sticker written again with a newer key starts counting at 0, and what one key made says nothing about the
    chips of another.
    """
    r = conn.execute("SELECT MAX(ctr) FROM taps WHERE uid_hex=? AND key_no=? AND verdict IN ('VALID','UNREGISTERED')",
                     (uid_hex.upper(), key_no)).fetchone()
    return int(r[0] or 0)


def corrected_at(conn, serial: str) -> int | None:
    """When the details of a pass were last corrected (fv.sealing), None if they never were."""
    return conn.execute("SELECT MAX(ts) FROM pass_log WHERE serial=? AND action='correct'", (serial,)).fetchone()[0]


def seal_key_numbers(conn) -> set[int]:
    """The chip keys that seals in the database were made with."""
    return {int(r[0]) for r in conn.execute("SELECT DISTINCT key_no FROM seals").fetchall()}


# ---------- events ----------

def insert_event(conn, *, serial: str, type: int, ts: int, actor_pubkey: str | None, actor_label: str | None,
                 tx_sig: str | None, status: str, seal_uid_hash: str | None, payload: dict, ar_bundle: str | None = None,
                 ar_media: str | None = None, grade_after: int | None, country: str | None, city: str | None) -> dict:
    cur = conn.execute(
        """INSERT INTO events(serial, type, ts, actor_pubkey, actor_label, tx_sig, status, seal_uid_hash, payload_json,
                              ar_bundle, ar_media, grade_after, country, city)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (serial, type, ts, actor_pubkey, actor_label, tx_sig, status, seal_uid_hash.lower() if seal_uid_hash else None,
         json.dumps(payload, ensure_ascii=False, sort_keys=True), ar_bundle, ar_media, grade_after, country, city))
    return get_event(conn, cur.lastrowid)  # type: ignore[return-value]


def get_event(conn, event_id: int) -> dict | None:
    return _row(conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone())


def events_for(conn, serial: str) -> list[dict]:
    return _rows(conn.execute("SELECT * FROM events WHERE serial=? ORDER BY ts ASC, id ASC", (serial,)).fetchall())


MISSING_INDICATOR = 3   # enums.json indicator.MISSING


def _reads_indicators(payload: dict) -> bool:
    ind = payload.get("indicators")
    if not isinstance(ind, dict):
        return False
    return ind.get("heat", MISSING_INDICATOR) != MISSING_INDICATOR or ind.get("humidity", MISSING_INDICATOR) != MISSING_INDICATOR


# A visitor scan (public-record actor NONE): evidence only — it never sets the passport header or grade (D14).
_NOT_VISITOR = "COALESCE(json_extract(payload_json, '$.actorKind'), '') != 'NONE'"
# A scan without a wallet (anchor "relay"): no ScanProof; on a pass with a copy fv.relayer sends and settles it.
_NOT_RELAY = "COALESCE(json_extract(payload_json, '$.anchor'), '') != 'relay'"


def latest_scan_with_indicators(conn, serial: str) -> dict | None:
    """
    Latest *confirmed* SCAN that actually read an indicator (heat or humidity not MISSING) — the passport header.
    Pending/failed scans, no-photo scans (both indicators MISSING) and visitor scans (actor NONE) never blank or
    overwrite it.
    """
    for r in conn.execute(f"""SELECT * FROM events WHERE serial=? AND type=2 AND status='confirmed' AND {_NOT_VISITOR}
                              ORDER BY ts DESC, id DESC""", (serial,)).fetchall():
        if _reads_indicators(json.loads(r["payload_json"] or "{}")):
            return dict(r)
    return None


def previous_scan_before(conn, serial: str, before_id: int) -> dict | None:
    """The confirmed bundle-carrying SCAN right before `before_id` (attester agreement statistics)."""
    for r in conn.execute("SELECT * FROM events WHERE serial=? AND type=2 AND id<? AND status='confirmed' ORDER BY id DESC",
                          (serial, before_id)).fetchall():
        payload = json.loads(r["payload_json"] or "{}")
        if "indicators" in payload:
            return dict(r)
    return None


def newer_confirmed_scan_exists(conn, event: dict) -> bool:
    """
    True if record_scan applied another confirmed, bundle-carrying SCAN of the same passport after `event`: on the same
    seal one with a higher counter (the program only accepts rising counters per seal), on another seal one signed later
    (ts, then id). Tier-0 /t sightings and visitor scans (actor NONE) carry no grade and never count.
    """
    payload = json.loads(event.get("payload_json") or "{}")
    counter, seal = payload.get("counter"), event.get("seal_uid_hash")
    for r in conn.execute(f"""SELECT id, ts, seal_uid_hash, json_extract(payload_json, '$.counter') AS ctr FROM events
                             WHERE serial=? AND type=2 AND status='confirmed' AND id!=?
                               AND json_extract(payload_json, '$.indicators') IS NOT NULL AND {_NOT_VISITOR}""",
                          (event["serial"], event["id"])).fetchall():
        if seal and r["seal_uid_hash"] == seal and counter is not None and r["ctr"] is not None:
            if int(r["ctr"]) > int(counter):
                return True
        elif (int(r["ts"]), int(r["id"])) > (int(event["ts"]), int(event["id"])):
            return True
    return False


def onchain_scan_count(conn, serial: str) -> int:
    """Confirmed SCANs the program counted in passport.scan_count (passport_stats onChainScanCount)."""
    return int(conn.execute(f"SELECT COUNT(*) FROM events WHERE serial=? AND type=2 AND status='confirmed' AND {_ON_CHAIN_SCAN}",
                            (serial,)).fetchone()[0])


# Tier of a confirmed SCAN: the on-chain ScanProof tier written by reconcile (payload.chain) wins, then the verified tier
# written on confirmation (payload.tier), then, for rows confirmed before either existed, the tier claimed in the bundle —
# but only when the confirmed signer is the claimed attester (a claim anchored by someone else counts as tier 0).
_SCAN_TIER = ("COALESCE(json_extract(payload_json, '$.chain.tier'), json_extract(payload_json, '$.tier'), "
              "CASE WHEN actor_pubkey IS NOT NULL AND actor_pubkey = json_extract(payload_json, '$.attester.pubkey') "
              "THEN json_extract(payload_json, '$.attester.tier') END, 0)")
# A SCAN the program counted in passport.scan_count (one per record_scan): a signed bundle scan (Tier-0 /t sightings carry
# neither indicators nor a msgHex and never go on chain) backed by its record_scan tx, by the ScanProof PDA the reconcile
# job found, or by decoded chain data. Seeded demo rows carry fake txSigs and are never on chain.
_ON_CHAIN_SCAN = ("(json_extract(payload_json, '$.indicators') IS NOT NULL OR json_extract(payload_json, '$.msgHex') IS NOT NULL) "
                  "AND COALESCE(json_extract(payload_json, '$.seed'), 0) = 0 "
                  "AND (tx_sig IS NOT NULL OR json_extract(payload_json, '$.reconcile.scanPda') IS NOT NULL "
                  "OR json_extract(payload_json, '$.chain') IS NOT NULL)")


def passport_stats(conn, serial: str) -> dict:
    """
    Scan statistics from *confirmed* SCAN events only (pending scans and their claimed attesters never count).
    onChainScanCount is the number the program's passport.scan_count should equal ('Check live on-chain').
    """
    r = conn.execute(
        f"""SELECT COUNT(*) AS scan_count,
                  COUNT(DISTINCT actor_pubkey) AS attester_count,
                  SUM(CASE WHEN {_SCAN_TIER} >= 3 THEN 1 ELSE 0 END) AS certified_count,
                  SUM(CASE WHEN {_ON_CHAIN_SCAN} THEN 1 ELSE 0 END) AS on_chain_count
           FROM events WHERE serial=? AND type=2 AND status='confirmed'""", (serial,)).fetchone()
    return {"scanCount": int(r["scan_count"] or 0), "attesterCount": int(r["attester_count"] or 0),
            "certifiedCount": int(r["certified_count"] or 0), "onChainScanCount": int(r["on_chain_count"] or 0)}


def has_event_type(conn, serial: str, type: int, *, status: str | None = None) -> bool:
    if status is None:
        return conn.execute("SELECT 1 FROM events WHERE serial=? AND type=? LIMIT 1", (serial, type)).fetchone() is not None
    return conn.execute("SELECT 1 FROM events WHERE serial=? AND type=? AND status=? LIMIT 1", (serial, type, status)).fetchone() is not None


def event_actors(conn, serial: str, type: int) -> list[str]:
    """Distinct actor pubkeys of the events of one type for a serial (e.g. the sellers that listed it)."""
    return [r[0] for r in conn.execute("SELECT DISTINCT actor_pubkey FROM events WHERE serial=? AND type=? AND actor_pubkey IS NOT NULL",
                                       (serial, type)).fetchall()]


# ---------- attesters ----------

def get_attester(conn, pubkey: str) -> dict | None:
    return _row(conn.execute("SELECT * FROM attesters WHERE pubkey=?", (pubkey,)).fetchone())


def upsert_attester(conn, *, pubkey: str, first_seen: int, label: str | None = None, is_partner: bool | None = None,
                    **counts: int) -> dict:
    conn.execute("INSERT INTO attesters(pubkey, first_seen) VALUES(?,?) ON CONFLICT(pubkey) DO NOTHING", (pubkey, first_seen))
    if label is not None:
        conn.execute("UPDATE attesters SET label=? WHERE pubkey=?", (label, pubkey))
    if is_partner is not None:
        conn.execute("UPDATE attesters SET is_partner=? WHERE pubkey=?", (int(is_partner), pubkey))
    for col, v in counts.items():
        if col not in ("scan_count", "certified_count", "escrows_ok", "escrows_disputed", "agree_count", "compare_count"):
            raise ValueError(col)
        conn.execute(f"UPDATE attesters SET {col}=? WHERE pubkey=?", (int(v), pubkey))
    return get_attester(conn, pubkey)  # type: ignore[return-value]


def bump_attester(conn, pubkey: str, ts: int, *, scans: int = 0, certified: int = 0, agree: int = 0, compare: int = 0) -> None:
    conn.execute("INSERT INTO attesters(pubkey, first_seen) VALUES(?,?) ON CONFLICT(pubkey) DO NOTHING", (pubkey, ts))
    conn.execute("""UPDATE attesters SET scan_count=scan_count+?, certified_count=certified_count+?,
                    agree_count=agree_count+?, compare_count=compare_count+? WHERE pubkey=?""",
                 (scans, certified, agree, compare, pubkey))


# ---------- nonces ----------

def insert_nonce(conn, nonce_hex: str, issued_at: int, expires_at: int) -> None:
    conn.execute("INSERT INTO nonces(nonce_hex, issued_at, expires_at) VALUES(?,?,?)", (nonce_hex.lower(), issued_at, expires_at))


def get_nonce(conn, nonce_hex: str) -> dict | None:
    return _row(conn.execute("SELECT * FROM nonces WHERE nonce_hex=?", (nonce_hex.lower(),)).fetchone())


def consume_nonce(conn, nonce_hex: str, used_at: int) -> None:
    conn.execute("UPDATE nonces SET used_at=? WHERE nonce_hex=?", (used_at, nonce_hex.lower()))


def purge_nonces(conn, before: int) -> None:
    conn.execute("DELETE FROM nonces WHERE expires_at < ? AND (used_at IS NOT NULL OR expires_at < ?)", (before, before - 3600))


# ---------- taps ----------

def insert_tap(conn, *, ts: int, source: str, uid_hex: str | None, ctr: int | None, cmac: str | None, verdict: str,
               serial: str | None, message: str, adopt_hash: str | None = None) -> dict:
    cur = conn.execute("INSERT INTO taps(ts, source, uid_hex, ctr, cmac, verdict, serial, message, adopt_hash) VALUES(?,?,?,?,?,?,?,?,?)",
                       (ts, source, uid_hex.upper() if uid_hex else None, ctr, cmac.upper() if cmac else None, verdict, serial,
                        message, adopt_hash))
    return get_tap(conn, cur.lastrowid)  # type: ignore[return-value]


def mark_tap_adopted(conn, tap_id: int, ts: int) -> bool:
    """Atomically claim a tap for adoption; False if it was already adopted (single use)."""
    return conn.execute("UPDATE taps SET adopted_at=? WHERE id=? AND adopted_at IS NULL", (ts, tap_id)).rowcount == 1


def get_tap(conn, tap_id: int) -> dict | None:
    return _row(conn.execute("SELECT * FROM taps WHERE id=?", (tap_id,)).fetchone())


# ---------- simulator ----------

def get_sim_tag(conn, uid_hex: str) -> dict | None:
    return _row(conn.execute("SELECT * FROM sim_tags WHERE uid_hex=?", (uid_hex.upper(),)).fetchone())


def list_sim_tags(conn) -> list[dict]:
    return _rows(conn.execute("SELECT * FROM sim_tags ORDER BY created_at, uid_hex").fetchall())


def upsert_sim_tag(conn, *, uid_hex: str, key_hex: str, counter: int, alive: bool, created_at: int, serial: str | None) -> dict:
    conn.execute(
        """INSERT INTO sim_tags(uid_hex, key_hex, counter, alive, created_at, serial) VALUES(?,?,?,?,?,?)
           ON CONFLICT(uid_hex) DO UPDATE SET serial=COALESCE(excluded.serial, sim_tags.serial), key_hex=excluded.key_hex""",
        (uid_hex.upper(), key_hex, counter, int(alive), created_at, serial))
    return get_sim_tag(conn, uid_hex)  # type: ignore[return-value]


def update_sim_tag(conn, uid_hex: str, **fields: Any) -> dict | None:
    allowed = {"counter", "alive", "serial", "last_url", "key_hex"}
    for k in fields:
        if k not in allowed:
            raise ValueError(k)
    if fields:
        sets = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE sim_tags SET {sets} WHERE uid_hex=?", (*[int(v) if isinstance(v, bool) else v for v in fields.values()], uid_hex.upper()))
    return get_sim_tag(conn, uid_hex)


# ---------- signed requests of the marketplace ----------

def use_market_request(conn, request_id: str, *, ts: int, keep_until: int) -> bool:
    """True the first time a request id is seen. Drops the ids nobody could use again on the way."""
    conn.execute("DELETE FROM market_requests WHERE keep_until<?", (ts,))
    return conn.execute("INSERT OR IGNORE INTO market_requests(id, keep_until) VALUES(?,?)", (request_id, keep_until)).rowcount == 1


# ---------- reconcile / registry helpers ----------

def pending_scan_events(conn) -> list[dict]:
    return _rows(conn.execute("SELECT * FROM events WHERE type=2 AND status='pending' AND seal_uid_hash IS NOT NULL ORDER BY id").fetchall())


def set_event_status(conn, event_id: int, status: str, tx_sig: str | None) -> None:
    conn.execute("UPDATE events SET status=?, tx_sig=COALESCE(tx_sig, ?) WHERE id=?", (status, tx_sig, event_id))


def update_event_payload(conn, event_id: int, payload: dict) -> None:
    conn.execute("UPDATE events SET payload_json=? WHERE id=?", (json.dumps(payload, ensure_ascii=False, sort_keys=True), event_id))


def has_pending_events(conn, serial: str) -> bool:
    return conn.execute("SELECT 1 FROM events WHERE serial=? AND status='pending' LIMIT 1", (serial,)).fetchone() is not None


def chain_passports(conn) -> list[dict]:
    """The passes the reconcile job compares with Solana: those that came from there. A pass of our own is never looked up
    on a network, so an account somebody creates under its number changes nothing."""
    return _rows(conn.execute("SELECT * FROM passports WHERE origin=? ORDER BY serial", (ORIGIN_CHAIN,)).fetchall())


def chain_seals(conn) -> list[dict]:
    """The seals of those passes."""
    return _rows(conn.execute("""SELECT s.* FROM seals s JOIN passports p ON p.serial=s.serial WHERE p.origin=?
                                 ORDER BY s.attached_at""", (ORIGIN_CHAIN,)).fetchall())


def find_event(conn, serial: str, type: int, seal_uid_hash: str | None = None) -> dict | None:
    if seal_uid_hash:
        r = conn.execute("SELECT * FROM events WHERE serial=? AND type=? AND seal_uid_hash=? ORDER BY id LIMIT 1",
                         (serial, type, seal_uid_hash.lower())).fetchone()
    else:
        r = conn.execute("SELECT * FROM events WHERE serial=? AND type=? ORDER BY id LIMIT 1", (serial, type)).fetchone()
    return _row(r)


def partner_pubkeys(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT pubkey FROM attesters WHERE is_partner=1 ORDER BY first_seen").fetchall()]


def scan_events_to_reconcile(conn, failed_since: int) -> list[dict]:
    """
    SCAN events the reconcile job checks against their ScanProof PDA: every pending one, plus failed ones newer than
    `failed_since` — a signed scan stays anchorable in the web app, so a ScanProof may still appear after the timeout.
    Public-record (relay) scans never get a ScanProof and are confirmed from the start. One that a build before December
    2026 left pending waits for its copy, which fv.relayer settles, and never times out here.
    """
    return _rows(conn.execute(
        f"""SELECT * FROM events WHERE type=2 AND seal_uid_hash IS NOT NULL AND json_extract(payload_json, '$.counter') IS NOT NULL
             AND (status='pending' OR (status='failed' AND ts>=?)) AND {_NOT_RELAY} ORDER BY id""", (failed_since,)).fetchall())


def stale_pending_events(conn, before: int) -> list[dict]:
    """Pending events that no ScanProof can ever confirm (other types, or a SCAN without seal/counter), older than `before`."""
    return _rows(conn.execute(
        """SELECT * FROM events WHERE status='pending' AND ts<?
             AND NOT (type=2 AND seal_uid_hash IS NOT NULL AND json_extract(payload_json, '$.counter') IS NOT NULL)
           ORDER BY id""", (before,)).fetchall())


def sync_registry_partners(conn, partners: list[str], ts: int) -> int:
    """is_partner follows the on-chain registry: partners get a row (if new) and the flag, everybody else loses it."""
    for pk in partners:
        conn.execute("INSERT INTO attesters(pubkey, first_seen) VALUES(?,?) ON CONFLICT(pubkey) DO NOTHING", (pk, ts))
    marks = ",".join("?" * len(partners)) or "NULL"
    cur = conn.execute(f"UPDATE attesters SET is_partner=CASE WHEN pubkey IN ({marks}) THEN 1 ELSE 0 END "
                       f"WHERE is_partner != CASE WHEN pubkey IN ({marks}) THEN 1 ELSE 0 END", (*partners, *partners))
    return cur.rowcount


ORDER_TERMINAL = (ORDER_RELEASED, ORDER_DISPUTE, 8)   # RELEASED, DISPUTE, CANCELLED: final for one listing
_TERMINAL_SQL = ",".join(str(x) for x in ORDER_TERMINAL)


def upsert_escrow_order(conn, order_pda: str, o: dict, ts: int) -> None:
    """
    An Order account as read from chain (reconcile). A listing in a final state is never moved back (a read taken
    before a release must not undo the RELEASE the verifier recorded), and a placeholder row that a RELEASE/DISPUTE of
    this listing wrote while the Order was unreadable (negative listed_at, see record_escrow_outcome) is merged into it.
    """
    listed_at = int(o["listedAt"])
    ph = conn.execute("SELECT state FROM escrow_orders WHERE order_pda=? AND listed_at<0 AND -listed_at>=? "
                      "ORDER BY listed_at LIMIT 1", (order_pda, listed_at)).fetchone()
    state = int(o["state"])
    if ph is not None:
        conn.execute("DELETE FROM escrow_orders WHERE order_pda=? AND listed_at<0 AND -listed_at>=?", (order_pda, listed_at))
        if state not in ORDER_TERMINAL:
            state = int(ph["state"])
    conn.execute(
        f"""INSERT INTO escrow_orders(order_pda, listed_at, passport, seller, buyer, price, state, updated_at) VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(order_pda, listed_at) DO UPDATE SET buyer=excluded.buyer, price=excluded.price, state=excluded.state,
             updated_at=excluded.updated_at
           WHERE escrow_orders.state NOT IN ({_TERMINAL_SQL})
             AND (escrow_orders.state != excluded.state OR COALESCE(escrow_orders.buyer, '') != COALESCE(excluded.buyer, '')
                  OR escrow_orders.price != excluded.price)""",
        (order_pda, listed_at, o["passport"], o["seller"], o["buyer"], int(o["price"]), state, ts))


def record_escrow_outcome(conn, order_pda: str, *, state: int, at: int | None, ts: int, order: dict | None = None,
                          passport: str | None = None, seller: str | None = None, buyer: str | None = None,
                          price: int | None = None) -> None:
    """
    A confirmed RELEASE / DISPUTE (a verified release, release_after_timeout, dispute or resolve tx at block time `at`)
    becomes the final `state` of its listing in escrow_orders — the single source of attesters.escrows_ok /
    escrows_disputed — so the outcome keeps counting after close_order removes the account:
      * the Order read with the tx (`order`) is that listing if it was listed by then (a re-list after close has a
        later listed_at);
      * otherwise the newest known listing of the PDA listed by then;
      * otherwise (never seen, already closed) a placeholder row keyed by -at, merged into the real row should the
        reconcile job still read the account.
    The counters of seller and buyer are recomputed right away.
    """
    state = int(state)
    if order is not None and (at is None or int(order["listedAt"]) <= at):
        conn.execute(
            """INSERT INTO escrow_orders(order_pda, listed_at, passport, seller, buyer, price, state, updated_at) VALUES(?,?,?,?,?,?,?,?)
               ON CONFLICT(order_pda, listed_at) DO UPDATE SET buyer=COALESCE(excluded.buyer, escrow_orders.buyer),
                 price=excluded.price, state=excluded.state, updated_at=excluded.updated_at""",
            (order_pda, int(order["listedAt"]), order["passport"], order["seller"], order.get("buyer") or buyer,
             int(order["price"]), state, ts))
        seller, buyer = order["seller"], order.get("buyer") or buyer
    else:
        row = conn.execute("""SELECT listed_at, seller, buyer FROM escrow_orders WHERE order_pda=? AND listed_at>=0
                                AND (? IS NULL OR listed_at<=?) ORDER BY listed_at DESC LIMIT 1""",
                           (order_pda, at, at)).fetchone()
        if row is not None:
            conn.execute("UPDATE escrow_orders SET state=?, buyer=COALESCE(buyer, ?), updated_at=? WHERE order_pda=? AND listed_at=?",
                         (state, buyer, ts, order_pda, row["listed_at"]))
            seller, buyer = row["seller"], row["buyer"] or buyer
        elif passport and seller:
            conn.execute(
                """INSERT INTO escrow_orders(order_pda, listed_at, passport, seller, buyer, price, state, updated_at) VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(order_pda, listed_at) DO UPDATE SET state=excluded.state, updated_at=excluded.updated_at""",
                (order_pda, -int(at if at is not None else ts), passport, seller, buyer, int(price or 0), state, ts))
        else:
            return
    sync_escrow_counters(conn, ts, pubkeys=[pk for pk in (seller, buyer) if pk])


def sync_escrow_counters(conn, ts: int, pubkeys: list[str] | None = None) -> int:
    """
    attesters.escrows_ok / escrows_disputed from escrow_orders (on-chain orders read by the reconcile job, final states
    recorded by confirmed RELEASE / DISPUTE events): RELEASED counts as an escrow without dispute and DISPUTE as a
    disputed one, for seller and buyer alike. Every order participant gets an attester row. `pubkeys` limits the
    recomputation to those wallets (one order's participants).
    """
    conn.execute("""INSERT INTO attesters(pubkey, first_seen)
                    SELECT pk, MIN(t) FROM (SELECT seller AS pk, ABS(listed_at) AS t FROM escrow_orders
                                            UNION ALL SELECT buyer, ABS(listed_at) FROM escrow_orders WHERE buyer IS NOT NULL)
                    GROUP BY pk ON CONFLICT(pubkey) DO NOTHING""")
    only = ""
    params: tuple = (ORDER_RELEASED, ORDER_DISPUTE, ORDER_RELEASED, ORDER_DISPUTE)
    if pubkeys is not None:
        if not pubkeys:
            return 0
        only = f"AND pubkey IN ({','.join('?' * len(pubkeys))})"
        params = (*params, *pubkeys)
    cur = conn.execute(
        f"""UPDATE attesters SET
             escrows_ok=(SELECT COUNT(*) FROM escrow_orders o WHERE o.state=? AND (o.seller=attesters.pubkey OR o.buyer=attesters.pubkey)),
             escrows_disputed=(SELECT COUNT(*) FROM escrow_orders o WHERE o.state=? AND (o.seller=attesters.pubkey OR o.buyer=attesters.pubkey))
           WHERE (escrows_ok != (SELECT COUNT(*) FROM escrow_orders o WHERE o.state=? AND (o.seller=attesters.pubkey OR o.buyer=attesters.pubkey))
              OR escrows_disputed != (SELECT COUNT(*) FROM escrow_orders o WHERE o.state=? AND (o.seller=attesters.pubkey OR o.buyer=attesters.pubkey)))
              {only}""",
        params)
    return cur.rowcount


def get_chain_state(conn, key: str) -> dict | None:
    r = conn.execute("SELECT value_json, updated_at FROM chain_state WHERE key=?", (key,)).fetchone()
    return {"value": json.loads(r["value_json"]), "updatedAt": r["updated_at"]} if r else None


def set_chain_state(conn, key: str, value: Any, ts: int) -> None:
    conn.execute("""INSERT INTO chain_state(key, value_json, updated_at) VALUES(?,?,?)
                    ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at""",
                 (key, json.dumps(value, ensure_ascii=False, sort_keys=True), ts))


# ---------- media / arweave ----------

def get_media(conn, sha256_hex: str) -> dict | None:
    return _row(conn.execute("SELECT * FROM media WHERE sha256=?", (sha256_hex.lower(),)).fetchone())


def upsert_media(conn, *, sha256_hex: str, bytes_: int, files: int, content_type: str | None, ar: str | None, url: str | None,
                 ar_preview: str | None, created_at: int) -> dict:
    conn.execute(
        """INSERT INTO media(sha256, bytes, files, content_type, ar, url, ar_preview, created_at) VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(sha256) DO UPDATE SET ar=COALESCE(excluded.ar, media.ar), url=COALESCE(excluded.url, media.url),
             ar_preview=COALESCE(excluded.ar_preview, media.ar_preview), content_type=COALESCE(excluded.content_type, media.content_type)""",
        (sha256_hex.lower(), bytes_, files, content_type, ar, url, ar_preview, created_at))
    return get_media(conn, sha256_hex)  # type: ignore[return-value]


def set_event_arweave(conn, event_id: int, ar_bundle: str | None, ar_media: str | None) -> None:
    conn.execute("UPDATE events SET ar_bundle=COALESCE(?, ar_bundle), ar_media=COALESCE(?, ar_media) WHERE id=?", (ar_bundle, ar_media, event_id))


def arweave_queue(conn, now_ts: int, limit: int) -> list[dict]:
    """
    Confirmed SCANs (not seeded, with a bundle, not a public-record relay scan: P1 does not archive those, D14) that
    still need an upload — no ar_bundle yet, or media that is not archived — and are due (never tried, or their retry time has come). Fewest failed attempts first, then newest, so a
    row that keeps failing goes to the back of the queue and never blocks the others.
    """
    return _rows(conn.execute(
        """SELECT e.*, COALESCE(q.attempts, 0) AS ar_attempts FROM events e LEFT JOIN arweave_queue q ON q.event_id = e.id
           WHERE e.type=2 AND e.status='confirmed' AND json_extract(e.payload_json, '$.indicators') IS NOT NULL
             AND COALESCE(json_extract(e.payload_json, '$.seed'), 0) = 0 AND COALESCE(q.done, 0) = 0
             AND COALESCE(json_extract(e.payload_json, '$.anchor'), '') != 'relay'
             AND COALESCE(q.next_at, 0) <= ?
             AND (e.ar_bundle IS NULL OR (e.ar_media IS NULL AND json_extract(e.payload_json, '$.media[0].sha256') IS NOT NULL))
           ORDER BY COALESCE(q.attempts, 0) ASC, e.id DESC LIMIT ?""", (now_ts, limit)).fetchall())


def set_arweave_attempt(conn, event_id: int, *, done: bool, error: str | None, next_at: int, ts: int) -> None:
    """Record one archiving attempt of a SCAN: done (nothing left), or failed (`error`) and due again at `next_at`."""
    conn.execute(
        """INSERT INTO arweave_queue(event_id, attempts, next_at, done, last_error, updated_at) VALUES(?,?,?,?,?,?)
           ON CONFLICT(event_id) DO UPDATE SET attempts=arweave_queue.attempts + excluded.attempts, next_at=excluded.next_at,
             done=excluded.done, last_error=excluded.last_error, updated_at=excluded.updated_at""",
        (event_id, 0 if done else 1, next_at, int(done), error, ts))


# ---------- verifier trust (resume tokens, media budget, confirmed-only stats, reports, taps) ----------

def migrate_trust_columns(conn) -> None:
    """
    Columns added by the verifier trust hardening (idempotent, called from migrate()):
      * events.resume_hash — sha256 of the one-time resume token of a pending signed scan (GET /api/verify/{id}),
      * nonces.media_files — files uploaded to /api/media under this session nonce (at most 6).
    """
    for table, col, decl in (("events", "resume_hash", "TEXT"), ("nonces", "media_files", "INTEGER NOT NULL DEFAULT 0")):
        if col not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def set_event_resume_hash(conn, event_id: int, resume_hash: str | None) -> None:
    conn.execute("UPDATE events SET resume_hash=? WHERE id=?", (resume_hash, event_id))


passport_stats_confirmed = passport_stats      # confirmed-only stats (one implementation, see passport_stats)


def list_passports_confirmed(conn) -> list[dict]:
    return _rows(conn.execute(
        """SELECT p.serial, p.brand, p.name, p.grade, p.void,
                  (SELECT COUNT(*) FROM events e WHERE e.serial=p.serial AND e.type=2 AND e.status='confirmed') AS scan_count,
                  (SELECT MAX(ts) FROM events e WHERE e.serial=p.serial AND e.status IN ('confirmed','reported')) AS last_event_ts
           FROM passports p ORDER BY p.serial""").fetchall())


def recent_confirmed_serials_for(conn, pubkey: str, limit: int = 10) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT serial FROM events WHERE actor_pubkey=? AND status='confirmed' GROUP BY serial ORDER BY MAX(ts) DESC LIMIT ?",
        (pubkey, limit)).fetchall()]


list_passports = list_passports_confirmed            # the passport list counts confirmed scans only
recent_serials_for = recent_confirmed_serials_for    # pending claims never link a wallet to a serial


def drop_superseded_sighting(conn, serial: str, seal_uid_hash: str, counter: int, keep_id: int) -> int:
    """A confirmed signed scan replaces the Tier-0 /t sighting of the same physical tap (same seal, same counter)."""
    return conn.execute(
        """DELETE FROM events WHERE serial=? AND type=2 AND id!=? AND tx_sig IS NULL AND seal_uid_hash=?
             AND json_extract(payload_json, '$.counter')=? AND json_extract(payload_json, '$.indicators') IS NULL
             AND COALESCE(json_extract(payload_json, '$.tier'), 0)=0""",
        (serial, keep_id, seal_uid_hash.lower(), counter)).rowcount


def reserve_nonce_media(conn, nonce_hex: str, files: int, max_files: int, now_ts: int) -> str:
    """
    Count `files` uploads against an unexpired, unused session nonce: 'ok', 'full' (would exceed max_files) or
    'invalid' (unknown, expired or already consumed by /api/verify).
    """
    cur = conn.execute("""UPDATE nonces SET media_files=media_files+? WHERE nonce_hex=? AND used_at IS NULL AND expires_at>=?
                          AND media_files+?<=?""", (files, nonce_hex.lower(), now_ts, files, max_files))
    if cur.rowcount == 1:
        return "ok"
    n = get_nonce(conn, nonce_hex)
    if n and n["used_at"] is None and n["expires_at"] >= now_ts:
        return "full"
    return "invalid"


def open_seal_dead_report(conn, serial: str, seal_uid_hash: str | None, since: int) -> bool:
    """An unverified SEAL_DEAD report for this seal (or one without a seal) of this passport since `since`."""
    h = seal_uid_hash.lower() if seal_uid_hash else None
    return conn.execute(
        """SELECT 1 FROM events WHERE serial=? AND type=9 AND status='reported' AND ts>=?
             AND (? IS NULL OR seal_uid_hash IS NULL OR seal_uid_hash=?) LIMIT 1""",
        (serial, since, h, h)).fetchone() is not None


TAP_ID_MIN, TAP_ID_MAX = 1 << 32, (1 << 53) - 1      # random, unguessable and still exact as a JavaScript number


def insert_tap_random_id(conn, *, ts: int, source: str, uid_hex: str | None, ctr: int | None, cmac: str | None,
                         verdict: str, serial: str | None, message: str, adopt_hash: str | None = None, key_no: int = 1) -> dict:
    """insert_tap with a random id, so taps cannot be enumerated through GET /api/tap/{id}."""
    import secrets
    for _ in range(8):
        tap_id = TAP_ID_MIN + secrets.randbelow(TAP_ID_MAX - TAP_ID_MIN)
        try:
            conn.execute("""INSERT INTO taps(id, ts, source, uid_hex, ctr, cmac, verdict, serial, message, adopt_hash, key_no)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                         (tap_id, ts, source, uid_hex.upper() if uid_hex else None, ctr, cmac.upper() if cmac else None,
                          verdict, serial, message, adopt_hash, key_no))
        except sqlite3.IntegrityError:
            continue
        return get_tap(conn, tap_id)  # type: ignore[return-value]
    raise RuntimeError("could not allocate a tap id")


def purge_invalid_taps(conn, before: int) -> int:
    """INVALID taps are kept only briefly (the web /t page reads them right after the redirect); they hold no replay state."""
    return conn.execute("DELETE FROM taps WHERE verdict='INVALID' AND ts<?", (before,)).rowcount
