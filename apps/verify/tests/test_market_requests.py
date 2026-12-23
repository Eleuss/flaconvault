"""Requests that only the marketplace can make (fv.market): signed with its key, good for a minute, and only once."""
import base64
import json
import re
import uuid
from pathlib import Path

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

import fv.market
from fv import proof
from fv.config import Settings, parse_market_keys
from fv.main import create_app
from tests.conftest import TEST_SEED_HEX

VECTOR = json.loads((Path(__file__).parent / "data" / "market-request.json").read_text(encoding="utf-8"))
SEED, SECOND_SEED, OTHER_SEED = bytes.fromhex(VECTOR["seedHex"]), b"\x02" * 32, b"\x03" * 32
KEYS = f"1:{proof.public_key(SEED).hex()}"
TWO_KEYS = f"{KEYS}, 2:{proof.public_key(SECOND_SEED).hex()}"
PATH = "/api/sealing/echo"
NOW = 1_790_000_000


def sign(body: bytes, *, seed: bytes = SEED, key="1", time=NOW, request_id: str | None = None, origin="http://verify.test",
         path: str = PATH) -> dict:
    """The headers the marketplace sends with `body`."""
    request_id = request_id or str(uuid.uuid4())
    text = fv.market.signed_text(origin=origin, path=path, key=str(key), time=str(time), request_id=request_id, body=body)
    return {"X-FV-Key": str(key), "X-FV-Time": str(time), "X-FV-Request": request_id,
            "X-FV-Signature": base64.urlsafe_b64encode(proof.sign(seed, text)).decode().rstrip("=")}


def market_app(settings, keys: str = TWO_KEYS):
    """The app with one more route, which returns what a signed request carried."""
    settings.market_keys = keys
    settings.__post_init__()
    app = create_app(settings)

    @app.post(PATH)
    def echo(signed: fv.market.Signed = Depends(fv.market.signed_request)):
        return {"body": signed.body.decode()}
    return app


@pytest.fixture()
def clock(monkeypatch):
    """Our clock, as fv.market reads it: clock[0] is the time."""
    at = [NOW]
    monkeypatch.setattr(fv.market, "now", lambda: at[0])
    return at


@pytest.fixture()
def market(settings, clock):
    with TestClient(market_app(settings)) as c:
        yield c


def send(c, body: bytes = b"{}", headers: dict | None = None, **signing):
    r = c.post(PATH, content=body, headers=sign(body, **signing) if headers is None else headers)
    return r.status_code, r.json().get("detail") if r.status_code != 200 else r.json()["body"]


# ---------- the signature ----------

def test_both_sides_sign_the_same_text():
    """The same file is in the marketplace's tests. When one side changes the form, its own test fails."""
    v = VECTOR
    text = fv.market.signed_text(origin=v["origin"], path=v["path"], key=v["key"], time=v["time"], request_id=v["requestId"],
                                 body=v["body"].encode())
    assert text.decode() == v["text"] and proof.public_key(SEED).hex() == v["publicKeyHex"]
    assert sign(v["body"].encode(), time=v["time"], request_id=v["requestId"], origin=v["origin"], path=v["path"]) == {
        "X-FV-Key": "1", "X-FV-Time": v["time"], "X-FV-Request": v["requestId"], "X-FV-Signature": v["signature"]}


def test_a_signed_request_arrives_as_it_was_sent(market):
    body = VECTOR["body"].encode()
    assert send(market, body) == (200, VECTOR["body"])
    assert send(market, body, key=2, seed=SECOND_SEED) == (200, VECTOR["body"])


@pytest.mark.parametrize("change", [{"seed": OTHER_SEED}, {"key": 2}, {"key": 3}, {"origin": "https://verify.example"},
                                    {"path": "/api/sealing/other"}])
def test_a_signature_for_something_else(market, change):
    assert send(market, **change) == (401, "signature_invalid")


@pytest.mark.parametrize("name, value", [("X-FV-Key", "2"), ("X-FV-Time", str(NOW + 1)), ("X-FV-Request", str(uuid.UUID(int=7)))])
def test_a_header_changed_on_the_way(market, name, value):
    assert send(market, headers={**sign(b"{}"), name: value}) == (401, "signature_invalid")


def test_a_body_changed_on_the_way(market):
    assert send(market, b'{"a":2}', headers=sign(b'{"a":1}')) == (401, "signature_invalid")


@pytest.mark.parametrize("name", ["X-FV-Key", "X-FV-Time", "X-FV-Request", "X-FV-Signature"])
@pytest.mark.parametrize("value", [None, "", "0", "x", "1\t1", "1" * 86, "é"])
def test_a_header_that_is_missing_or_has_another_form(market, name, value):
    headers = {k: v.encode() for k, v in sign(b"{}").items()}
    headers.pop(name)
    if value is not None:
        headers[name] = value.encode()
    assert send(market, headers=headers) == (401, "signature_invalid")


# ---------- once, and only for a minute ----------

@pytest.mark.parametrize("age, answer", [(0, 200), (60, 200), (61, 401), (-10, 200), (-11, 401)])
def test_a_request_is_good_for_a_minute(market, clock, age, answer):
    clock[0] = NOW + age
    status, detail = send(market, time=NOW)
    assert status == answer and (answer == 200 or detail == "request_expired")


def test_a_request_is_good_once_even_after_a_restart(settings, clock):
    headers = sign(b"{}")
    with TestClient(market_app(settings)) as c:
        assert send(c, headers=headers) == (200, "{}")
        assert send(c, headers=headers) == (409, "request_used")
    with TestClient(market_app(settings)) as c:
        assert send(c, headers=headers) == (409, "request_used")
        assert send(c) == (200, "{}")


def test_a_refused_request_is_used_up_as_well(market, clock):
    """A clock that is wrong signs a request for later. Whoever kept a copy can't send it when its time has come."""
    headers = sign(b"{}", time=NOW + 7200)
    assert send(market, headers=headers) == (401, "request_expired")
    clock[0] = NOW + 7200
    assert send(market, headers=headers) == (409, "request_used")


def test_ids_are_forgotten_when_nobody_can_use_them_again(market, clock):
    def kept():
        with market.app.state.db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM market_requests").fetchone()[0]
    send(market)
    send(market)
    assert kept() == 2
    send(market, headers={**sign(b"{}"), "X-FV-Key": "2"})                    # a wrong signature leaves nothing behind
    assert kept() == 2
    clock[0] = NOW + 60 + 3600 + 1
    assert send(market, time=clock[0])[0] == 200 and kept() == 1


# ---------- limits ----------

def test_a_wrong_signature_costs_its_sender(market, monkeypatch):
    monkeypatch.setenv("FV_RATE_LIMIT_PER_MIN", "3")
    wrong = [send(market, seed=OTHER_SEED) for _ in range(4)]
    assert wrong == [(401, "signature_invalid")] * 3 + [(429, "rate_limited")]
    assert send(market) == (200, "{}")                                        # the marketplace isn't held up by that


def test_each_key_has_a_limit_of_its_own(market, monkeypatch):
    monkeypatch.setattr(fv.market, "PER_MIN", 2)
    monkeypatch.setenv("FV_RATE_LIMIT_PER_MIN", "1")
    assert [send(market) for _ in range(3)] == [(200, "{}")] * 2 + [(429, "rate_limited")]
    assert send(market, key=2, seed=SECOND_SEED) == (200, "{}")
    r = market.post(PATH, content=b"{}", headers=sign(b"{}"))
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


# ---------- the keys ----------

def test_without_a_key_sealing_is_off(settings, clock):
    with TestClient(market_app(settings, keys="")) as c:
        assert send(c) == (503, "sealing_off")


def test_a_key_that_was_taken_out_opens_nothing(settings, clock):
    with TestClient(market_app(settings, keys=f"2:{proof.public_key(SECOND_SEED).hex()}")) as c:
        assert send(c) == (401, "signature_invalid") and send(c, key=2, seed=SECOND_SEED) == (200, "{}")


@pytest.mark.parametrize("value, problem", [
    ("ab" * 32, "must be <number>"), ("1:" + "ab" * 31, "must be <number>"), ("0:" + "ab" * 32, "must be <number>"),
    ("1=" + "ab" * 32, "must be <number>"), (f"{KEYS};2:" + "ab" * 32, "must be <number>"),
    (f"{KEYS},{KEYS}", "names key 1 twice"),
    ("1:" + "00" * 32, "not an Ed25519 public key"), ("1:01" + "00" * 31, "not an Ed25519 public key"),
    ("1:" + SEED.hex(), "is it the private one?"),
    (f"{TWO_KEYS},3:{proof.public_key(OTHER_SEED).hex()}", "more than two"),
])
def test_a_broken_list_of_keys_stops_the_start(settings, value, problem):
    settings.market_keys = value
    settings.__post_init__()
    with pytest.raises(RuntimeError, match=re.escape(problem)) as e:
        settings.check_startup()
    assert not re.search(r"[0-9a-f]{40}", str(e.value))                       # it may be the private key: never repeat it
    assert parse_market_keys(value)[0] == {} and value not in repr(settings)


def test_none_of_our_own_keys_may_be_in_the_list(settings):
    for keys, what in ((f"1:{proof.public_key(bytes.fromhex(TEST_SEED_HEX)).hex()}", "FV_SERVER_ED25519_SEED"),
                       (f"{KEYS},2:{proof.public_key(SEED).hex()}", r"FV_MARKET_KEYS \(1\)")):
        settings.market_keys = keys
        settings.__post_init__()
        with pytest.raises(RuntimeError, match=f"FV_MARKET_KEYS .* and {what} are the same key"):
            settings.check_startup()


def test_the_list_from_the_environment(monkeypatch):
    from fv.config import settings_from_env
    monkeypatch.setenv("FV_SERVER_ED25519_SEED", TEST_SEED_HEX)
    monkeypatch.setenv("FV_MARKET_KEYS", TWO_KEYS.upper())
    assert settings_from_env().market_public_keys == {1: proof.public_key(SEED), 2: proof.public_key(SECOND_SEED)}
    monkeypatch.delenv("FV_MARKET_KEYS")
    assert settings_from_env().market_public_keys == {} and Settings(server_seed_hex=TEST_SEED_HEX).market_public_keys == {}
