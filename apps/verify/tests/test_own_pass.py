"""A pass of our own (passports.origin = 'own'): no wallet issued it, no transaction stands behind it, and nothing that
happens on a network can change it. Also here: the routes of the partner and wallet pages, which a release doesn't have."""
import re

import pytest
from fastapi.testclient import TestClient

import fv.routes_api
from fv import proof
from fv.chain import pda_passport, pda_seal
from fv.config import Settings, settings_from_env
from fv.db import Database, get_passport, insert_own_pass, upsert_seal
from fv.enums import EventType, Grade, SealKind
from fv.main import create_app
from tests.conftest import ADMIN, PROGRAM_ID, TEST_SEED_HEX, FakeRpc, fake_key, sig
from tests.test_chain import passport_bytes, seal_bytes
from tests.test_encrypted_sun import SUN2
from tests.test_own_record import land, new_pass, tag, tap_params
from tests.test_relay import body

OWN = "SN-2026-BCDF2345"
UID = "04AABBCCDDEE11"
STRANGER = fake_key("a stranger's wallet")
BOTTLE = {"brand": "Chanel", "name": "No. 5", "concentration": "EDP", "volume_ml": 100, "batch": "7401"}


def own_pass(conn, serial: str = OWN, **over) -> dict:
    return insert_own_pass(conn, **{"serial": serial, "serial_hash": proof.serial_hash(serial).hex(), "grade": Grade.A,
                                    "created_at": 1, **BOTTLE, **over})


def seal(conn, uid: str = UID, serial: str = OWN) -> dict:
    return upsert_seal(conn, uid_hash=proof.uid_hash(bytes.fromhex(uid)).hex(), uid_hex=uid, serial=serial,
                       kind=SealKind.NECK, last_counter=3, attached_at=1)


def everything(c, serial: str = OWN) -> tuple:
    """All we hold on a pass: its row, its seals and its events."""
    with c.app.state.db.connect() as conn:
        return tuple([dict(r) for r in conn.execute(f"SELECT * FROM {t} WHERE serial=?", (serial,))]
                     for t in ("passports", "seals", "events"))


# ---------- the database ----------

def test_passes_from_before_the_columns_came_from_the_chain(tmp_path):
    db = Database(tmp_path / "old.db")
    db.init()
    with db.connect() as conn:
        for col in ("origin", "concentration", "volume_ml"):
            conn.execute(f"ALTER TABLE passports DROP COLUMN {col}")           # as the build before this one made it
        new_pass(conn, "SN-OLD")
    db.init()
    db.init()                                                                  # idempotent
    with db.connect() as conn:
        old = get_passport(conn, "SN-OLD")
        assert (old["origin"], old["concentration"], old["volume_ml"]) == ("chain", None, None)
        new_pass(conn, "SN-MINTED")
        assert get_passport(conn, "SN-MINTED")["origin"] == "chain"
        own = own_pass(conn)
        assert (own["origin"], own["asset"], own["issuer"], own["issuer_label"], own["chain_copy"], own["void"]) == (
            "own", None, None, "FlaconVault", 0, 0)


def test_the_pass_page_gets_the_bottle(client):
    with client.app.state.db.connect() as conn:
        own_pass(conn)
    p = client.get(f"/api/passport/{OWN}").json()
    assert (p["brand"], p["name"], p["concentration"], p["volumeMl"], p["batch"]) == ("Chanel", "No. 5", "EDP", 100, "7401")
    assert p["issuerLabel"] == "FlaconVault" and p["asset"] is None and p["void"] is False
    demo = client.get("/api/passport/SN-2026-000001").json()
    assert demo["concentration"] is None and demo["volumeMl"] is None          # the older passes never said


# ---------- nothing on a network changes it ----------

def test_accounts_under_its_number_change_nothing(chain_client):
    """An account on a network can carry any number, ours too. Whatever it says, our pass and its seal stay as they are."""
    c, rpc = chain_client, chain_client.app.state.rpc
    minted, minted_uid = "SN-MINTED", "04AABBCCDDEE22"
    with c.app.state.db.connect() as conn:
        own_pass(conn)
        seal(conn)
        new_pass(conn, minted)
        seal(conn, minted_uid, minted)
    for serial, uid in ((OWN, UID), (minted, minted_uid)):
        s_hash, u_hash = proof.serial_hash(serial), proof.uid_hash(bytes.fromhex(uid))
        rpc.accounts[str(pda_passport(PROGRAM_ID, s_hash))] = passport_bytes(serial_hash=s_hash, grade=Grade.VOID, void=True)
        rpc.accounts[str(pda_seal(PROGRAM_ID, u_hash))] = seal_bytes(uid_hash=u_hash, last_counter=99, dead=True)
    before = everything(c)
    assert c.post("/api/reconcile", headers=ADMIN).json()["refreshed"] == {"passports": 1, "seals": 1}
    assert everything(c) == before
    ((p,), (s,), _) = everything(c, minted)
    assert (p["void"], s["dead"], s["last_counter"]) == (1, 1, 99)             # a pass that came from there follows it


@pytest.mark.parametrize("type", ["MINT", "SEAL_ATTACH", "SEAL_DEAD", "LIST", "RESERVE", "SHIP", "RECEIVE", "RELEASE", "DISPUTE"])
def test_no_transaction_changes_it(chain_client, type):
    c = chain_client
    with c.app.state.db.connect() as conn:
        own_pass(conn)
        seal(conn)
    c.rpc.mint_tx(sig("m"), OWN, STRANGER)
    c.rpc.attach_tx(sig("s"), OWN, "04AABBCCDDEE33", STRANGER)
    c.rpc.dead_tx(sig("d"), OWN, UID, STRANGER)
    tx = {"SEAL_ATTACH": sig("s"), "SEAL_DEAD": sig("d")}.get(type, sig("m"))
    before = everything(c)
    r = c.post("/api/events", json={"serial": OWN, "type": type, "txSig": tx, "actor": STRANGER,
                                    "payload": {"brand": "Other", "name": "Bottle", "uid": "04AABBCCDDEE33"}})
    assert (r.status_code, r.json()["detail"]) == (409, "pass_not_on_chain")
    assert everything(c) == before and "getTransaction" not in c.rpc.calls     # refused before anything is looked up


def test_a_bottle_sealed_while_a_transaction_is_looked_up(chain_client, monkeypatch):
    """The lookup takes seconds and runs outside the lock: the pass that is there afterwards is the one that counts."""
    c, real = chain_client, fv.routes_api._verify_tx

    def slow(*a, **k):
        with c.app.state.db.connect() as conn:
            own_pass(conn)
        return real(*a, **k)
    monkeypatch.setattr(fv.routes_api, "_verify_tx", slow)
    c.rpc.mint_tx(sig("m"), OWN, STRANGER)
    r = c.post("/api/events", json={"serial": OWN, "type": "MINT", "txSig": sig("m"), "actor": STRANGER,
                                    "payload": {"brand": "Other", "name": "Bottle"}})
    assert (r.status_code, r.json()["detail"]) == (409, "pass_not_on_chain")
    ((p,), _, events) = everything(c)
    assert (p["brand"], p["issuer"], events) == ("Chanel", None, [])


def test_a_check_goes_into_our_record_and_never_to_a_wallet(chain_client):
    c = chain_client
    with c.app.state.db.connect() as conn:
        own_pass(conn)
    uid = tag(c, OWN)
    tap = c.post("/api/dev/tap", json={"uid": uid}).json()
    r = c.post("/api/verify", json=body(c, tap=tap, anchor="wallet"))
    assert (r.status_code, r.json()["detail"]) == (409, "wallet_anchor_not_allowed")
    v = c.post("/api/verify", json=body(c, tap=tap)).json()                    # the refusal didn't use the tap
    assert v["verdict"] == "VALID" and v["record"]["state"] == "saved" and v["copy"] is None
    r = c.post("/api/events", json={"eventId": v["eventId"], "txSig": sig("x"), "actor": STRANGER})
    assert r.status_code == 422                                                # nothing about it waits for a transaction


# ---------- the routes of the partner and wallet pages ----------

EXPERT = [("POST", "/api/session"), ("POST", "/api/preview"), ("POST", "/api/verify"), ("GET", "/api/verify/1?token=x"),
          ("GET", "/api/verify/1/record?token=x"), ("POST", "/api/media"), ("POST", "/api/events"), ("GET", "/api/passports"),
          ("GET", f"/api/attester/{STRANGER}")]


def _release(tmp_path, **over) -> Settings:
    return Settings(**{"server_seed_hex": TEST_SEED_HEX, "key_mode": "sdmbackend", "master_key_hex": "0123456789ABCDEF" * 2,
                       "db_path": tmp_path / "fv.db", "media_dir": tmp_path / "media", "web_url": "http://web.test",
                       "reconcile_interval_s": 0, "program_id": PROGRAM_ID, **over})


def test_a_release_does_not_have_them(tmp_path):
    settings = _release(tmp_path)
    settings.check_startup()
    app = create_app(settings)
    app.state.rpc = FakeRpc()
    with TestClient(app) as c:
        with app.state.db.connect() as conn:
            own_pass(conn)
        for method, path in EXPERT:
            r = c.request(method, path, **({"json": {}} if method == "POST" else {}))
            assert (r.status_code, r.json()) == (404, {"detail": "Not Found"}), path
        for path in ("/health", "/t", f"/api/passport/{OWN}", "/api/registry", "/api/sites"):
            assert c.get(path, follow_redirects=False).status_code in (200, 302), path
        # the description of a wallet's asset, and a pass of our own has none
        assert c.get(f"/api/passport/{OWN}/metadata.json").status_code == 404
        paths = {p for r in app.routes if (p := getattr(r, "path", None))}
        assert not {re.sub(r"\?.*", "", p) for _, p in EXPERT} & paths


def test_every_route_of_them_is_in_the_list_above():
    """A new route for these pages belongs on `expert`, and into EXPERT: the test above then looks for it."""
    def shape(path):
        return re.sub(r"/(\{[^}]+\}|1|%s)(?=/|$)" % STRANGER, "/*", path.split("?")[0])
    assert {(m, shape(r.path)) for r in fv.routes_api.expert.routes for m in r.methods} == {(m, shape(p)) for m, p in EXPERT}


@pytest.mark.parametrize("env, simulator, on", [(None, "true", True), (None, "false", False), ("", "false", False),
                                                ("true", "false", True), ("false", "true", False)])
def test_the_switch_follows_the_simulator_unless_it_is_set(monkeypatch, env, simulator, on):
    monkeypatch.setenv("FV_SERVER_ED25519_SEED", TEST_SEED_HEX)
    monkeypatch.setenv("FV_DEV_SIMULATOR", simulator)
    monkeypatch.setenv("FV_EXPERT_API", env) if env is not None else monkeypatch.delenv("FV_EXPERT_API", raising=False)
    assert settings_from_env().expert_api is on


def test_a_chips_number_is_shown_to_those_pages_alone_and_never_once_it_has_a_seal(client):
    """The certify page takes the raw number of a new chip from its last tap. Nobody else needs it, and a chip that is on a
    bottle now keeps it to itself, whatever an older tap says."""
    c = client
    uid = tag(c, None)
    tap = land(c, tap_params(c, uid))
    assert tap["verdict"] == "UNREGISTERED" and tap["uid"] == uid
    link = f"/api/tap/{tap['tapId']}"
    assert c.get(link).json()["uid"] == uid
    c.app.state.settings.expert_api = False
    assert c.get(link).json()["uid"] is None and land(c, tap_params(c, uid))["uid"] is None
    c.app.state.settings.expert_api = True
    with c.app.state.db.connect() as conn:
        own_pass(conn)
        seal(conn, uid)
    assert c.get(link).json()["uid"] is None
    enc = land(c, {"picc_data": SUN2["picc"], "enc": SUN2["enc"], "cmac": SUN2["cmac"]})
    assert enc["verdict"] == "UNREGISTERED" and enc["uid"]


def test_a_report_about_a_seal_still_reaches_us(client):
    """Without a transaction it is only a note in the history, for the pages that can send one."""
    c = client
    with c.app.state.db.connect() as conn:
        own_pass(conn)
    nonce = c.post("/api/session", json={}).json()["nonce"]
    r = c.post("/api/events", json={"serial": OWN, "type": "SEAL_DEAD", "nonce": nonce})
    assert r.status_code == 200 and r.json()["status"] == "reported" and r.json()["type"] == EventType.SEAL_DEAD
    assert c.get(f"/api/passport/{OWN}").json()["void"] is False
