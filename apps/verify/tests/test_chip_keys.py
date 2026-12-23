"""Several chip master keys (FV_MASTER_KEY is number 1, FV_MASTER_KEYS holds the others). A chip keeps the key it was
written with for good. A seal answers only to its own key, and one key neither opens nor blocks the chips of another."""
import pytest
from fastapi.testclient import TestClient

from fv import proof, sdm
from fv.config import Settings, parse_chip_keys, settings_from_env
from fv.db import Database, get_seal_by_uid, get_tap, last_counter_unregistered, upsert_seal
from fv.enums import SealKind
from fv.main import create_app
from tests.conftest import TEST_SEED_HEX
from tests.test_own_record import JSON, new_pass
from tests.test_prod_keypath import MASTER as FIRST
from tests.test_prod_keypath import encrypted_sun

SECOND, THIRD, STRANGE = "0f" * 16, "1e" * 16, "77" * 16          # made-up keys
CHIP, OTHER_CHIP = "04C24EDA926980", "04A1B2C3D4E5F6"
TOP = 2**24 - 1                                                   # the highest counter a chip can show


def config(tmp_path, **over) -> Settings:
    return Settings(**{"server_seed_hex": TEST_SEED_HEX, "key_mode": "sdmbackend", "master_key_hex": FIRST,
                       "master_keys": f"2:{SECOND}", "dev_simulator": False, "db_path": tmp_path / "keys.db",
                       "media_dir": tmp_path / "media", "web_url": "http://web.test", "reconcile_interval_s": 0, **over})


@pytest.fixture()
def c(tmp_path):
    with TestClient(create_app(config(tmp_path))) as client:
        yield client


def tap(c, master: str, ctr: int, uid: str = CHIP) -> dict:
    picc, mac = encrypted_sun(master, uid, ctr)
    return c.get("/t", params={"picc_data": picc, "cmac": mac}, headers=JSON).json()


def verdicts(c, master: str, *counters: int, uid: str = CHIP) -> list[str]:
    return [tap(c, master, n, uid)["verdict"] for n in counters]


def attach(c, key_no: int, uid: str = CHIP) -> None:
    with c.app.state.db.connect() as conn:
        new_pass(conn, "SN-KEYS")
        upsert_seal(conn, uid_hash=proof.uid_hash(bytes.fromhex(uid)).hex(), uid_hex=uid, serial="SN-KEYS",
                    kind=SealKind.BOX, attached_at=1)
        conn.execute("UPDATE seals SET key_no=? WHERE uid_hex=?", (key_no, uid))


# ---------- the setting ----------

def test_the_list_of_keys(tmp_path):
    assert parse_chip_keys(None) == parse_chip_keys(" ") == ({}, None)
    assert parse_chip_keys(f" 2:{SECOND} , 10:{THIRD.upper()} ") == ({2: bytes.fromhex(SECOND), 10: bytes.fromhex(THIRD)}, None)
    s = config(tmp_path, master_keys=f"2:{SECOND},10:{THIRD}")
    assert list(s.chip_keys.items()) == [(10, bytes.fromhex(THIRD)), (2, bytes.fromhex(SECOND)), (1, bytes.fromhex(FIRST))]
    assert list(config(tmp_path, master_keys="").chip_keys) == [1]
    assert list(config(tmp_path, key_mode="factory").chip_keys) == [1]          # the null keys: nothing to tell apart


@pytest.mark.parametrize("value, problem", [
    (SECOND, "must be"), (f"2={SECOND}", "must be"), (f"2:{SECOND[:-1]}", "must be"), (f"2:{SECOND}00", "must be"),
    (f"2:{SECOND};3:{THIRD}", "must be"), (f"0:{SECOND}", "must be"), (f"100:{SECOND}", "must be"),
    (f"1:{SECOND}", "starts at number 2"), (f"2:{SECOND},2:{THIRD}", "key 2 twice"),
    (f"2:{'0' * 32}", "all zeros"), (f"2:{FIRST}", "1 and 2 are the same"), (f"2:{SECOND},3:{SECOND}", "2 and 3 are the same")])
def test_a_wrong_list_stops_the_start(tmp_path, value, problem):
    with pytest.raises(RuntimeError, match=problem) as exc:
        config(tmp_path, master_keys=value).check_startup()
    assert not any(key in str(exc.value) for key in (SECOND, THIRD, FIRST, SECOND[:-1]))          # the text goes into the log


def test_the_environment_and_no_secret_in_a_log_line(tmp_path, monkeypatch):
    for name, value in {"FV_SERVER_ED25519_SEED": TEST_SEED_HEX, "FV_MASTER_KEY": FIRST, "FV_MASTER_KEYS": f"2:{SECOND}",
                        "FV_KEY_MODE": "sdmbackend"}.items():
        monkeypatch.setenv(name, value)
    s = settings_from_env()
    assert list(s.chip_keys) == [2, 1]
    assert not any(secret in repr(s) for secret in (FIRST, SECOND, TEST_SEED_HEX))


def test_a_start_without_a_key_that_seals_need(tmp_path):
    """Without it every one of these bottles would read as a forgery, and /health would say that all is well."""
    with TestClient(create_app(config(tmp_path))) as c:
        attach(c, 2)
    with pytest.raises(RuntimeError, match="seals with chip key 2, which FV_MASTER_KEYS does not have"):
        with TestClient(create_app(config(tmp_path, master_keys=f"3:{THIRD}"))):
            pass
    with TestClient(create_app(config(tmp_path, master_keys=f"2:{SECOND},3:{THIRD}"))) as c:
        assert verdicts(c, SECOND, 1) == ["VALID"]


# ---------- a tap ----------

def test_a_chip_of_every_key_is_read_and_its_number_kept(c):
    for master, uid, key_no in ((FIRST, CHIP, 1), (SECOND, OTHER_CHIP, 2)):
        j = tap(c, master, 1, uid)
        assert j["verdict"] == "UNREGISTERED"
        with c.app.state.db.connect() as conn:
            assert get_tap(conn, j["tapId"])["key_no"] == key_no
    j = tap(c, STRANGE, 1)
    assert (j["verdict"], j["tapId"]) == ("INVALID", None)


def test_plain_links_too(tmp_path):
    with TestClient(create_app(config(tmp_path, key_mode="diversified"))) as c:
        for master, want in ((FIRST, "UNREGISTERED"), (SECOND, "UNREGISTERED"), (STRANGE, "INVALID")):
            uid = bytes.fromhex(CHIP)
            mac = sdm.sdm_cmac(uid, 7, sdm.key_for_uid("diversified", bytes.fromhex(master), uid))
            assert c.get("/t", params={"uid": CHIP, "ctr": "000007", "cmac": mac.hex()}, headers=JSON).json()["verdict"] == want


@pytest.mark.parametrize("own, other, key_no", [(FIRST, SECOND, 1), (SECOND, FIRST, 2)])
def test_a_seal_answers_only_to_its_own_key(c, own, other, key_no):
    attach(c, key_no)
    assert verdicts(c, own, 1) == ["VALID"]
    forged = tap(c, other, TOP)
    assert (forged["verdict"], forged["serial"], forged["record"]) == ("INVALID", None, None) and "tapToken" not in forged
    with c.app.state.db.connect() as conn:
        assert get_seal_by_uid(conn, CHIP)["last_counter"] == 1                 # the forged one used nothing up
    assert verdicts(c, own, 2, 2) == ["VALID", "REPLAY"]


# ---------- a chip without a seal ----------

def test_a_sticker_written_again_starts_counting_again(c):
    assert verdicts(c, FIRST, 40) == ["UNREGISTERED"]
    assert verdicts(c, SECOND, 1, 2, 2) == ["UNREGISTERED", "UNREGISTERED", "REPLAY"]


def test_a_link_made_with_another_key_blocks_nothing(c):
    assert verdicts(c, FIRST, TOP) == ["UNREGISTERED"]
    assert verdicts(c, SECOND, 1) == ["UNREGISTERED"]
    with c.app.state.db.connect() as conn:
        assert (last_counter_unregistered(conn, CHIP, 1), last_counter_unregistered(conn, CHIP, 2)) == (TOP, 1)


# ---------- the database ----------

def test_seals_and_taps_from_before_the_numbers_have_key_1(tmp_path):
    db = Database(tmp_path / "old.db")
    db.init()
    with db.connect() as conn:
        for table in ("seals", "taps"):
            conn.execute(f"ALTER TABLE {table} DROP COLUMN key_no")             # as the build before this one made it
        conn.execute("INSERT INTO taps(ts, uid_hex, ctr, verdict, message) VALUES(1, ?, 9, 'UNREGISTERED', '')", (CHIP,))
        new_pass(conn, "SN-OLD")
        conn.execute("INSERT INTO seals(uid_hash, uid_hex, serial, kind, attached_at) VALUES('ab', '04AABBCCDDEE11', 'SN-OLD', 1, 1)")
    db.init()
    db.init()                                                                   # idempotent
    with db.connect() as conn:
        assert get_seal_by_uid(conn, "04AABBCCDDEE11")["key_no"] == 1
        assert (last_counter_unregistered(conn, CHIP), last_counter_unregistered(conn, CHIP, 2)) == (9, 0)
