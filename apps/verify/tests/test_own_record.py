"""The service without a chain. Our own database alone says what is saved (fv.record); a copy on Solana is decided per
pass, and the default is none. Also here: a phone never strands on GET /t, the clean-up runs without a program id, sample
passes are marked, and the placeholder shop name is gone from real passes."""
import logging
import os
import sqlite3
import time
from urllib.parse import parse_qsl, urlparse

import pytest
from fastapi.testclient import TestClient

import fv.arweave
import fv.routes_tag
from fv import proof, record, relayer
from fv.db import (Database, get_seal_by_uid, insert_event, mark_seal_dead, replace_placeholder_shop, upsert_attester,
                   upsert_passport, upsert_seal, void_passport)
from fv.enums import EventType, Grade, SealKind
from fv.main import create_app
from tests.conftest import FakeRpc, fake_key, sig
from tests.test_encrypted_sun import SUN1, SUN2
from tests.test_relay import FakeRelayRpc, attach, body, event, relay_client, rows, run, saved, t_tap  # noqa: F401 (a fixture)
from tests.test_startup import _production

SERIAL = "SN-2026-000001"
SHOP = "Parfümerie X, Düsseldorf"
JSON = {"Accept": "application/json"}
PHONE = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


def tag(c, serial: str | None = SERIAL, kind: int = SealKind.NECK) -> str:
    """A virtual tag on an ordinary pass: nobody switched a copy on (passports.chain_copy is 0)."""
    return c.post("/api/dev/tag", json={"serial": serial, "kind": kind}).json()["uid"]


def dev_tap(c, uid: str) -> dict:
    return c.post("/api/dev/tap", json={"uid": uid}).json()


def tap_params(c, uid: str) -> dict:
    """The parameters the chip puts into the URL of its next tap (plain mirror)."""
    return dict(parse_qsl(urlparse(dev_tap(c, uid)["url"]).query))


def land(c, params) -> dict:
    """GET /t for a caller that wants JSON."""
    return c.get("/t", params=params, headers=JSON).json()


def new_pass(conn, serial: str, **over) -> None:
    upsert_passport(conn, **{"serial": serial, "serial_hash": proof.serial_hash(serial).hex(), "brand": "B", "name": "N",
                             "batch": None, "asset": None, "issuer": None, "issuer_label": None, "grade": 0, "void": False,
                             "created_at": 1, **over})


# ---------- saved, with or without a copy ----------

def test_five_taps_in_a_row_are_all_saved_and_none_is_copied(relay_client, monkeypatch):
    """The relay is on, the pass is an ordinary one. (The relay copies three taps a day at most; that never limits what is
    saved.)"""
    c = relay_client
    monkeypatch.setattr(relayer, "sign_scan", lambda *a, **k: pytest.fail("a tap of a pass without a copy signs nothing"))
    uid, ids = tag(c), []
    for n in range(1, 6):
        j = land(c, tap_params(c, uid))
        assert j["verdict"] == "VALID" and j["counter"] == n
        ids.append(j["record"]["eventId"])
        assert j["record"] == saved(ids[-1], "TAP") and j["copy"] is None
        shown = c.get(f"/api/tap/{j['tapId']}").json()
        assert shown["record"] == j["record"] and shown["copy"] is None
        ev = event(c, ids[-1])
        assert (ev["status"], ev["tx_sig"]) == ("confirmed", None)
    assert len(set(ids)) == 5 and set(ids) <= {e["id"] for e in c.get(f"/api/passport/{SERIAL}").json()["events"]}
    assert rows(c) == []
    run(c, time.time() + 3600)
    assert c.fake.sent == []


def test_every_tap_keeps_its_own_entry(relay_client):
    """Not simply the newest entry of the pass: its other seal has the same counters, and a later tap is another tap."""
    c = relay_client
    neck, box = tag(c), tag(c, kind=SealKind.BOX)
    taps = [land(c, tap_params(c, uid)) for uid in (neck, box, neck, box)]
    assert [j["counter"] for j in taps] == [1, 1, 2, 2] and len({j["record"]["eventId"] for j in taps}) == 4
    for j in taps:
        assert c.get(f"/api/tap/{j['tapId']}").json()["record"] == j["record"]


def test_a_check_on_an_ordinary_pass_is_saved_at_once(relay_client):
    c = relay_client
    v = c.post("/api/verify", json=body(c, tap=dev_tap(c, tag(c)))).json()
    assert v["verdict"] == "VALID" and v["anchor"] == "relay" and v["serverSig"]
    assert v["record"] == saved(v["eventId"], "CHECK") and v["copy"] is None and rows(c) == []
    ev = event(c, v["eventId"])
    assert (ev["status"], ev["tx_sig"]) == ("confirmed", None)
    assert c.get(f"/api/verify/{v['eventId']}/record?token={v['resumeToken']}").json() == {
        "eventId": v["eventId"], "record": v["record"], "copy": None}


def test_a_check_is_saved_even_when_its_copy_never_lands(relay_client):
    """On a pass with a copy. What a copy that does land adds is in test_relay.py."""
    c = relay_client
    v = c.post("/api/verify", json=body(c, tap=dev_tap(c, attach(c)))).json()
    assert v["verdict"] == "VALID" and v["copy"]["state"] == "pending"
    assert v["record"] == saved(v["eventId"], "CHECK")                         # saved before anything is sent
    run(c, rows(c)[0]["deadline_at"] + 1)                                      # nothing could be sent in time
    answer = c.get(f"/api/verify/{v['eventId']}/record?token={v['resumeToken']}").json()
    assert (answer["copy"]["state"], answer["copy"]["reason"]) == ("failed", "expired") and c.fake.sent == []
    assert answer["record"] == saved(v["eventId"], "CHECK")


def test_an_adopted_tap_is_saved_as_the_check_that_took_its_place(relay_client):
    c = relay_client
    tap_id, token = t_tap(c, tag(c))
    sighting = c.get(f"/api/tap/{tap_id}").json()["record"]
    assert sighting["purpose"] == "TAP"
    v = c.post("/api/verify", json=body(c, tap_id=tap_id, token=token)).json()
    assert v["record"] == saved(v["eventId"], "CHECK") and v["eventId"] != sighting["eventId"]
    shown = c.get(f"/api/tap/{tap_id}").json()
    assert shown["record"] == v["record"] and shown["copy"] is None and rows(c) == []
    ids = [e["id"] for e in c.get(f"/api/passport/{SERIAL}").json()["events"]]
    assert v["eventId"] in ids and sighting["eventId"] not in ids              # one tap, one entry


@pytest.mark.parametrize("chain_copy", [0, 1])
def test_a_tap_of_a_pass_whose_other_seal_is_dead(relay_client, chain_copy):
    """A dead seal voids its pass. The other seal still answers genuinely, so its taps and checks are saved; a void pass gets
    no copies, even with the copy switched on. The dead seal itself saves nothing."""
    c = relay_client
    alive, dead = tag(c), tag(c, kind=SealKind.BOX)
    with c.db.connect() as conn:
        conn.execute("UPDATE passports SET chain_copy=? WHERE serial=?", (chain_copy, SERIAL))
        mark_seal_dead(conn, proof.uid_hash(bytes.fromhex(dead)).hex())
        void_passport(conn, SERIAL, Grade.VOID)
    j = land(c, tap_params(c, alive))
    assert j["verdict"] == "VALID" and j["record"] == saved(j["record"]["eventId"], "TAP") and j["copy"] is None
    v = c.post("/api/verify", json=body(c, tap_id=j["tapId"], token=j["tapToken"])).json()
    assert v["verdict"] == "VALID" and v["record"] == saved(v["eventId"], "CHECK") and v["copy"] is None
    j = land(c, tap_params(c, dead))
    shown = c.get(f"/api/tap/{j['tapId']}").json()
    v = c.post("/api/verify", json=body(c, tap=dev_tap(c, dead))).json()
    for answer in (j, shown, v):
        assert (answer["verdict"], answer["record"], answer["copy"]) == ("NO_RESPONSE", None, None)
    assert rows(c) == []


def test_only_a_genuine_fresh_tap_is_saved(relay_client):
    c = relay_client
    uid, stranger = tag(c), tag(c, serial=None)                                # a chip no pass knows
    first = tap_params(c, uid)
    entry = land(c, first)["record"]
    for params, verdict in ((first, "REPLAY"), ({**tap_params(c, uid), "cmac": "00" * 8}, "INVALID"),
                            ({"uid": "zz"}, "INVALID"), (tap_params(c, stranger), "UNREGISTERED")):
        j = land(c, params)
        assert (j["verdict"], j["record"], j["copy"]) == (verdict, None, None)
        if j["tapId"]:
            shown = c.get(f"/api/tap/{j['tapId']}").json()
            assert (shown["verdict"], shown["record"], shown["copy"]) == (verdict, None, None)
    with c.db.connect() as conn:                                               # not for want of an entry: the first tap's
        assert record.for_tap(conn, SERIAL, proof.uid_hash(bytes.fromhex(uid)).hex(), 1) == entry
    fresh = dev_tap(c, uid)
    for b, verdict in ((body(c, tap=fresh, nonce="0x" + "ab" * 32), "NONCE_INVALID"),
                       (body(c, tap=fresh, cmac="00" * 8), "INVALID"),
                       (body(c, tap={**fresh, "ctrHex": first["ctr"], "cmac": first["cmac"]}), "REPLAY"),
                       (body(c, tap=dev_tap(c, stranger)), "UNREGISTERED")):
        v = c.post("/api/verify", json=b).json()
        assert (v["verdict"], v["record"], v["copy"]) == (verdict, None, None)


def test_a_wallet_scan_is_saved_once_its_transaction_is_confirmed(relay_client):
    c, wallet = relay_client, fake_key("visitor")
    tap_id, token = t_tap(c, tag(c))
    v = c.post("/api/verify", json=body(c, tap_id=tap_id, token=token, anchor="wallet", attester=wallet)).json()
    assert v["verdict"] == "VALID" and v["anchor"] == "wallet"
    for answer in (v, c.get(f"/api/verify/{v['eventId']}?token={v['resumeToken']}").json()):
        assert (answer["record"], answer["copy"]) == (None, None)
    assert c.get(f"/api/tap/{tap_id}").json()["record"]["purpose"] == "TAP"     # the tap before it was saved by /t
    c.app.state.rpc.scan_tx(sig("w"), v, wallet)
    r = c.post("/api/events", json={"eventId": v["eventId"], "txSig": sig("w"), "actor": wallet})
    assert r.json()["status"] == "confirmed"
    shown = c.get(f"/api/tap/{tap_id}").json()
    assert shown["record"] == saved(v["eventId"], "CHECK") and shown["copy"] is None


def test_a_database_from_before_the_column_starts_without_copies(tmp_path):
    db = Database(tmp_path / "old.db")
    db.init()
    with db.connect() as conn:
        conn.execute("ALTER TABLE passports DROP COLUMN chain_copy")           # as the build before this one made it
        new_pass(conn, "SN-OLD")
    db.init()
    db.init()                                                                  # idempotent
    with db.connect() as conn:
        (col,) = [r for r in conn.execute("PRAGMA table_info(passports)") if r["name"] == "chain_copy"]
        assert (col["type"], col["notnull"], col["dflt_value"]) == ("INTEGER", 1, "0")
        new_pass(conn, "SN-NEW")
        assert {r["serial"]: r["chain_copy"] for r in conn.execute("SELECT * FROM passports")} == {"SN-OLD": 0, "SN-NEW": 0}
        seal = upsert_seal(conn, uid_hash="ab" * 32, uid_hex="04AABBCCDDEE11", serial="SN-OLD", kind=SealKind.NECK,
                           attached_at=1)
        assert relayer.relayable(conn, seal) is False
        conn.execute("UPDATE passports SET chain_copy=1 WHERE serial='SN-OLD'")
    db.init()                                                                  # the next start keeps what was decided
    with db.connect() as conn:
        assert relayer.relayable(conn, get_seal_by_uid(conn, "04AABBCCDDEE11")) is True


# ---------- GET /t never leaves a phone on raw text ----------

def chip_params(c, chip: str) -> dict:
    if chip == "encrypted":
        return {"picc_data": SUN1["picc"], "cmac": SUN1["cmac"]}
    if chip == "encrypted_with_file_data":
        return {"picc_data": SUN2["picc"], "enc": SUN2["enc"], "cmac": SUN2["cmac"]}
    plain = tap_params(c, tag(c))
    return {"uid": "x".join((plain["uid"], plain["ctr"], plain["cmac"]))} if chip == "plain_in_one_parameter" else plain


def web_page(response) -> tuple[str, dict]:
    """(address without the query, query parameters) a browser is sent to."""
    assert response.status_code == 302
    url = urlparse(response.headers["location"])
    pairs = parse_qsl(url.query, keep_blank_values=True)
    assert len(pairs) == len(dict(pairs))
    return f"{url.scheme}://{url.netloc}{url.path}", dict(pairs)


@pytest.mark.parametrize("chip, verdict", [("plain", "VALID"), ("plain_in_one_parameter", "VALID"), ("encrypted", "VALID"),
                                           ("encrypted_with_file_data", "UNREGISTERED")])
def test_over_the_rate_limit_a_phone_keeps_its_tap(client, monkeypatch, chip, verdict):
    c, params = client, chip_params(client, chip)
    monkeypatch.setenv("FV_RATE_LIMIT_PER_MIN", "1")
    c.app.state.rate_limiters = {}
    assert c.post("/api/session", json={}).status_code == 200                  # the one request of this minute
    page, query = web_page(c.get("/t", params={**params, "other": "1"}, headers=PHONE, follow_redirects=False))
    assert page == "http://web.test/t" and query == {"error": "busy", **params}
    r = c.get("/t", params=params, headers=JSON)
    assert r.status_code == 429 and r.json()["detail"] == "rate_limited" and int(r.headers["retry-after"]) >= 1
    # later, with the parameters the web page was given: the tap was not used up
    c.app.state.rate_limiters = {}
    del query["error"]
    assert land(c, query)["verdict"] == verdict


def test_the_busy_page_gets_the_parameters_as_they_were_and_no_others(client, monkeypatch):
    monkeypatch.setenv("FV_RATE_LIMIT_PER_MIN", "1")
    client.app.state.rate_limiters = {}
    client.post("/api/session", json={})
    for params in ({"uid": "04 A1&error=none#", "ctr": "", "cmac": "ü%26"}, {}):
        page, query = web_page(client.get("/t", params=params, headers=PHONE, follow_redirects=False))
        assert page == "http://web.test/t" and query == {"error": "busy", **params}


def test_a_link_no_seal_of_ours_made_leads_to_the_warning(client):
    """Parameters in the form of a seal's link that no chip of ours worked out. Without any, nobody tapped: how to tap."""
    for params in ({"picc_data": "AB" * 16, "cmac": "00" * 8}, {"picc_data": "zz", "cmac": "00", "enc": "00"},
                   {"uid": "zz", "ctr": "1", "cmac": "2"}, {"cmac": "00" * 8}):
        assert web_page(client.get("/t", params=params, headers=PHONE, follow_redirects=False)) == (
            "http://web.test/t", {"error": "not_recognised"}), params
        assert client.get("/t", params=params, headers=JSON).json()["tapId"] is None
    assert client.get("/t", headers=PHONE, follow_redirects=False).headers["location"] == "http://web.test/t"


@pytest.mark.parametrize("broken", ["database", "in_the_middle"])
def test_a_phone_is_sent_on_when_its_tap_cannot_be_handled(client, monkeypatch, caplog, broken):
    c, params = client, tap_params(client, tag(client))

    def fail(*_a, **_k):
        raise sqlite3.OperationalError("disk I/O error")
    caplog.set_level(logging.ERROR, logger="fv.tag")
    with monkeypatch.context() as m:
        if broken == "database":
            m.setattr(c.app.state.db, "connect", fail)
        else:
            m.setattr(fv.routes_tag, "insert_event", fail)                     # the chip's counter is already advanced here
        r = c.get("/t", params=params, headers=PHONE, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "http://web.test/t?error=failed"
        assert TestClient(c.app, raise_server_exceptions=False).get("/t", params=params, headers=JSON).status_code == 500
    assert [(r.name, r.exc_info[0]) for r in caplog.records] == [("fv.tag", sqlite3.OperationalError)] * 2
    assert params["cmac"] not in caplog.text and params["uid"] not in caplog.text
    assert land(c, params)["verdict"] == "VALID"                               # rolled back: the tap was not used up


# ---------- the clean-up without a chain ----------

def old_photo(settings):
    """A photo older than the retention that no scan and no media row knows."""
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    f = settings.media_dir / ("ab" * 32 + ".bin")
    f.write_bytes(b"\xff\xd8old")
    then = time.time() - settings.media_retention_s - 60
    os.utime(f, (then, then))
    return f


def test_the_clean_up_loop_runs_without_a_program_id(settings, monkeypatch, caplog):
    """An interval is enough to start the loop. Without FV_PROGRAM_ID it deletes photos nobody references and asks neither
    the RPC nor Irys (whose balance matters only for archiving, which needs a program id)."""
    settings.reconcile_interval_s = 0.02
    settings.arweave, settings.irys_key = True, str(settings.media_dir / "no-irys-key.json")
    probes: list = []
    monkeypatch.setattr(fv.arweave, "probe", probes.append)
    photo = old_photo(settings)
    app = create_app(settings)
    app.state.rpc, app.state.relay_rpc = FakeRpc(), FakeRelayRpc()
    caplog.set_level(logging.INFO, logger="fv")
    with TestClient(app):
        for _ in range(250):
            if not photo.exists():
                break
            time.sleep(0.02)
    assert not photo.exists()
    assert app.state.rpc.calls == [] and app.state.relay_rpc.calls == [] and probes == []
    assert any("only the clean-up of photos" in r.getMessage() for r in caplog.records)


def test_the_loop_forgets_the_addresses_the_rate_limits_no_longer_need(settings, monkeypatch):
    monkeypatch.setenv("FV_RATE_LIMIT_PER_MIN", "1")
    settings.reconcile_interval_s = 0.02
    app = create_app(settings)
    app.state.rpc, app.state.relay_rpc = FakeRpc(), FakeRelayRpc()
    with TestClient(app, client=("203.0.113.7", 1)) as c:
        c.get("/t", headers=PHONE, follow_redirects=False)
        clients = app.state.rate_limiters["default"]._buckets
        assert list(clients) == ["203.0.113.7"]
        time.sleep(0.2)                                                        # some cycles later: it still has to wait
        assert list(clients) == ["203.0.113.7"]
        clients["203.0.113.7"].at -= 61                                        # a minute later
        for _ in range(250):
            if not clients:
                break
            time.sleep(0.02)
        assert not clients


def test_an_interval_of_zero_keeps_the_clean_up_off(settings, caplog):
    photo = old_photo(settings)
    caplog.set_level(logging.INFO, logger="fv")
    with TestClient(create_app(settings)):                                     # FV_RECONCILE_INTERVAL_S=0 in every test
        time.sleep(0.1)
    assert photo.exists()
    assert any("photos nobody references are not deleted" in r.getMessage() for r in caplog.records)


# ---------- sample passes ----------

def test_sample_passes_are_marked(client):
    with client.app.state.db.connect() as conn:
        new_pass(conn, "SN-2026-000099")
        new_pass(conn, "SN-2026-000100")
    listed = {p["serial"]: p["example"] for p in client.get("/api/passports").json()}
    assert listed == {"SN-2026-000001": True, "SN-2026-000002": True, "SN-2026-000003": True, "SN-2026-000099": True,
                      "SN-2026-000100": False}
    assert {s: client.get(f"/api/passport/{s}").json()["example"] for s in listed} == listed


# ---------- the placeholder shop name ----------

def labels(db) -> dict:
    with db.connect() as conn:
        events = conn.execute("SELECT serial, type, actor_label FROM events").fetchall()
        return {"passes": dict(conn.execute("SELECT serial, issuer_label FROM passports").fetchall()),
                "wallets": dict(conn.execute("SELECT pubkey, label FROM attesters").fetchall()),
                "events": {(serial, EventType.name(etype)): label for serial, etype, label in events}}


def test_the_placeholder_shop_name_is_replaced_once(settings, caplog):
    db = Database(settings.db_path)
    db.init()
    unnamed, misnamed, shop, other = (fake_key(k) for k in ("unnamed", "misnamed", "a-shop", "another-partner"))
    with db.connect() as conn:
        for wallet, label in ((unnamed, None), (misnamed, SHOP), (shop, "A Shop"), (other, None)):
            upsert_attester(conn, pubkey=wallet, first_seen=1, label=label)
        for serial, issuer, label in (("SN-1", unnamed, SHOP), ("SN-2", misnamed, SHOP), ("SN-3", shop, SHOP),
                                      ("SN-4", shop, "A Shop"), ("SN-5", other, None)):
            new_pass(conn, serial, issuer=issuer, issuer_label=label)
        for serial, etype, actor, label in (
                ("SN-1", EventType.MINT, unnamed, None), ("SN-1", EventType.SEAL_ATTACH, unnamed, SHOP),
                ("SN-1", EventType.SCAN, unnamed, None), ("SN-2", EventType.MINT, misnamed, "Kept"),
                ("SN-2", EventType.SEAL_ATTACH, other, None), ("SN-5", EventType.MINT, other, None)):
            insert_event(conn, serial=serial, type=etype, ts=1, actor_pubkey=actor, actor_label=label, tx_sig=None,
                         status="confirmed", seal_uid_hash=None, payload={}, grade_after=0, country=None, city=None)
    caplog.set_level(logging.INFO, logger="fv")
    _production(settings)
    for start in (1, 2):
        caplog.clear()
        with TestClient(create_app(settings)):
            pass
        assert labels(db) == {
            "passes": {"SN-1": "FlaconVault", "SN-2": "FlaconVault", "SN-3": "FlaconVault", "SN-4": "A Shop", "SN-5": None},
            "wallets": {unnamed: "FlaconVault", misnamed: "FlaconVault", shop: "A Shop", other: None},
            "events": {("SN-1", "MINT"): "FlaconVault", ("SN-1", "SEAL_ATTACH"): "FlaconVault", ("SN-1", "SCAN"): None,
                       ("SN-2", "MINT"): "Kept", ("SN-2", "SEAL_ATTACH"): None, ("SN-5", "MINT"): None}}
        said = [r.getMessage() for r in caplog.records if "placeholder" in r.getMessage()]
        assert said == (["placeholder shop name replaced by our own on 3 passes"] if start == 1 else [])


def test_the_name_is_replaced_in_one_transaction(tmp_path):
    db = Database(tmp_path / "x.db")
    db.init()
    with db.connect() as conn:
        upsert_attester(conn, pubkey="W", first_seen=1)
        new_pass(conn, "SN-1", issuer="W")
        before = conn.total_changes
        assert replace_placeholder_shop(conn) == 0 and conn.total_changes == before       # nothing to do, nothing written
        conn.execute("UPDATE passports SET issuer_label=?", (SHOP,))
        conn.execute("CREATE TRIGGER stop BEFORE UPDATE ON passports BEGIN SELECT RAISE(ABORT, 'stop'); END")
        with pytest.raises(sqlite3.IntegrityError, match="stop"):
            replace_placeholder_shop(conn)
        assert conn.execute("SELECT label FROM attesters").fetchone()[0] is None
        conn.execute("DROP TRIGGER stop")
        assert replace_placeholder_shop(conn) == 1 and replace_placeholder_shop(conn) == 0


@pytest.mark.parametrize("simulator", [True, False])
def test_demo_data_keeps_its_invented_shop(settings, simulator):
    if not simulator:
        _production(settings).seed_demo = True
    for _ in range(2):                                                         # the first start seeds, the second finds the name
        with TestClient(create_app(settings)) as c:
            p = c.get(f"/api/passport/{SERIAL}").json()
            assert p["issuerLabel"] == SHOP and p["events"][0]["actorLabel"] == SHOP
            assert c.get(f"/api/attester/{p['issuer']}").json()["label"] == SHOP
