"""The daily copy of the database (fv.backup), and what is done with it when something was lost (fv.repair)."""
import base64
import gzip
import json
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pyrage
import pytest
from fastapi.testclient import TestClient

import fv.backup
import fv.repair
from fv.backup import signed
from fv.config import Settings
from fv.db import Database
from fv.main import create_app
from tests.conftest import TEST_SEED_HEX
from tests.test_chip_keys import SECOND, THIRD
from tests.test_market_requests import NOW
from tests.test_own_record import PHONE, land, tap_params
from tests.test_prod_keypath import encrypted_sun
from tests.test_sealing import BOTTLE, CHIP, JONAS, MINUTE, Counter, Desk, clock, desk, ids, production  # noqa: F401 — fixtures

HOUR = 60 * MINUTE
OFFICE, HOME = pyrage.x25519.Identity.generate(), pyrage.x25519.Identity.generate()
SET = {"backup_url": "https://s3.eu-central-003.example.com/copies", "backup_key_id": "id-1", "backup_key": "secret/",
       "backup_recipients": f"{OFFICE.to_public()}, {HOME.to_public()}"}


class Storage:
    """A bucket: keeps what it is sent, unless it is told to refuse."""

    def __init__(self):
        self.files, self.requests, self.answer = {}, [], httpx.Response(200)

    def put(self, url, *, content, headers, timeout):
        self.requests.append((url, headers))
        if self.answer.status_code == 200:
            self.files[url.rsplit("/", 1)[1]] = content
        return self.answer


@pytest.fixture()
def storage(monkeypatch):
    s = Storage()
    monkeypatch.setattr(fv.backup.httpx, "put", s.put)
    return s


@pytest.fixture()
def shop(desk, clock, storage, monkeypatch):  # noqa: F811
    """A counter whose service has a backup. `backup()` is what its loop does every minute."""
    settings = desk.c.app.state.settings
    for name, value in SET.items():
        setattr(settings, name, value)
    settings.__post_init__()
    for module in (fv.backup, fv.repair):
        monkeypatch.setattr(module, "now", lambda: clock[0])
    desk.backup = lambda: fv.backup.run(desk.c.app.state.db, settings)
    desk.health = lambda: desk.c.get("/health").json()["backup"]
    return desk


@pytest.fixture()
def key(tmp_path):
    """What age-keygen writes."""
    f = tmp_path / "home.txt"
    f.write_text(f"# created: 2026-12-23\n# public key: {HOME.to_public()}\n{HOME}\n")
    return f


def copied(storage, tmp_path) -> Path:
    """The newest copy, as a file."""
    copy = tmp_path / "copy.age"
    copy.write_bytes(storage.files[max(storage.files)])
    return copy


def back(shop, storage, tmp_path, key, name="back.db") -> Desk:
    """The newest copy as a database of its own, with a service in front of it (not started)."""
    fv.repair.restore(copied(storage, tmp_path), key, tmp_path / name)
    old = shop.c.app.state.settings
    return Settings(**{**{k: getattr(old, k) for k in ("server_seed_hex", "media_dir", "dev_simulator", "seed_path", "web_url", "verifier_host",
                                                      "admin_token", "reconcile_interval_s", "market_keys")}, "db_path": tmp_path / name})


def passes(desk) -> list:  # noqa: F811
    return desk.ask("list", after=None)["passes"]


# ---------- making a copy ----------

def test_the_signature_of_the_storage_interface():
    """The PUT example of Amazon's own description of Signature Version 4."""
    h = signed("PUT", "https://examplebucket.s3.amazonaws.com/test%24file.text",
               {"date": "Fri, 24 May 2013 00:00:00 GMT", "x-amz-date": "20130524T000000Z", "x-amz-storage-class": "REDUCED_REDUNDANCY",
                "x-amz-content-sha256": "44ce7dd67c959e0d3524ffac1771dfbba87d2b6b4b4e99e42034a8b803f8b072"},
               key_id="AKIAIOSFODNN7EXAMPLE", secret="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", region="us-east-1")
    assert h["authorization"] == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request,"
        "SignedHeaders=date;host;x-amz-content-sha256;x-amz-date;x-amz-storage-class,"
        "Signature=98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd")


def test_a_copy_is_one_encrypted_file(shop, storage):
    serial = shop.seal(shop.chip())
    assert shop.backup() is True
    [(name, body)] = storage.files.items()
    assert re.fullmatch(r"flaconvault-\d{8}T\d{6}Z\.db\.gz\.age", name) and body.startswith(b"age-encryption.org/v1")
    assert serial.encode() not in body
    [(url, headers)] = storage.requests
    assert url == f"{SET['backup_url']}/{name}"
    assert "/eu-central-003/s3/aws4_request" in headers["authorization"] and headers["host"] == "s3.eu-central-003.example.com"
    assert headers["content-md5"] and "secret" not in str(headers)
    assert shop.health() == {"enabled": True, "ok": True, "lastAt": NOW}


def test_when_a_copy_is_due(shop, storage, clock):  # noqa: F811
    assert [shop.backup(), shop.backup()] == [True, False]
    clock[0] += 23 * HOUR
    assert shop.backup() is False                              # nothing has happened since
    clock[0] += HOUR
    assert shop.backup() is True
    clock[0] += 5 * MINUTE
    shop.seal(shop.chip())
    assert shop.backup() is False                              # not every five minutes while bottles are being sealed
    clock[0] += 10 * MINUTE
    assert [shop.backup(), shop.backup()] == [True, False]
    clock[0] += 16 * MINUTE
    assert shop.backup() is False                              # that pass is in the last copy
    assert len(storage.files) == 3


def test_a_refused_copy_is_tried_again_after_a_pause(shop, storage, clock):  # noqa: F811
    assert shop.backup() is True
    clock[0] += 24 * HOUR
    storage.answer = httpx.Response(403, text="<Error><Code>AccessDenied</Code><Message>id-1</Message></Error>")
    with pytest.raises(RuntimeError, match="^the storage refused the copy: HTTP 403 AccessDenied$"):
        shop.backup()
    assert shop.backup() is False
    assert shop.health() == {"enabled": True, "ok": True, "lastAt": NOW}, "a day old is fine"
    clock[0] += 24 * HOUR + 1
    assert shop.health() == {"enabled": True, "ok": False, "lastAt": NOW}
    storage.answer = httpx.Response(200)
    assert shop.backup() is True and shop.health()["ok"] is True


def test_a_damaged_database_is_no_copy(shop, storage, monkeypatch):
    monkeypatch.setattr(fv.backup, "check", lambda path: (_ for _ in ()).throw(RuntimeError("the database is damaged")))
    with pytest.raises(RuntimeError, match="damaged"):
        shop.backup()
    assert storage.requests == [] and shop.health()["ok"] is False


@pytest.mark.parametrize("change, said", [
    ({}, None),
    ({k: "" for k in SET}, "FV_BACKUP_URL, FV_BACKUP_KEY_ID, FV_BACKUP_KEY, FV_BACKUP_RECIPIENTS not set"),
    ({"backup_key": " "}, "FV_BACKUP_KEY not set"),
    ({"backup_url": "http://s3.eu-central-003.example.com/copies"}, "FV_BACKUP_URL must be"),
    ({"backup_url": "https://s3.eu-central-003.example.com"}, "FV_BACKUP_URL must be"),
    ({"backup_url": "https://s3.eu-central-003.example.com/copies/more"}, "FV_BACKUP_URL must be"),
    ({"backup_recipients": str(HOME.to_public())}, "FV_BACKUP_RECIPIENTS needs two different keys"),
    ({"backup_recipients": f"{HOME.to_public()},{HOME.to_public()}"}, "FV_BACKUP_RECIPIENTS needs two different keys"),
    ({"backup_recipients": f"{HOME.to_public()},{OFFICE}"}, "FV_BACKUP_RECIPIENTS must be age public keys"),
])
def test_a_wrong_setting_stops_the_copies_and_nothing_else(tmp_path, caplog, change, said):
    s = production(tmp_path, **{**SET, **change})
    problem = fv.backup.problem(s)
    assert (problem is None) if said is None else problem.startswith(said)
    assert str(OFFICE) not in f"{problem}{s!r}" and "secret/" not in f"{s!r}"
    with TestClient(create_app(s)) as c:
        assert c.get("/health").json()["ok"] is True
        assert c.get("/health").json()["backup"] == {"enabled": said is None, "ok": False, "lastAt": None}
    assert ("no backup of the database" in caplog.text) is (said is not None)


def test_the_key_for_the_storage_keeps_its_last_character(tmp_path):
    assert production(tmp_path, **SET).backup_key == "secret/"


# ---------- after a loss ----------

def test_the_usual_tools_open_a_copy(shop, storage, tmp_path, key):
    """Either key does, and nothing of this service is needed: age, gunzip, sqlite3."""
    serial = shop.seal(shop.chip())
    shop.backup()
    for who in (OFFICE, HOME):
        (tmp_path / "plain.db").write_bytes(gzip.decompress(pyrage.decrypt(storage.files[max(storage.files)], [who])))
        assert sqlite3.connect(tmp_path / "plain.db").execute("SELECT brand FROM passports WHERE serial=?", (serial,)).fetchone() == ("Creed",)


def test_a_restored_service_has_everything_again(shop, storage, tmp_path, key, clock):  # noqa: F811
    serial = shop.seal(shop.chip())
    shop.backup()
    settings = back(shop, storage, tmp_path, key)
    assert [f.name for f in tmp_path.glob("back.db*")] == ["back.db"], "one file, ready to be moved"
    with TestClient(create_app(settings)) as c:
        again = Desk(c, clock)
        assert passes(again) == passes(shop)
        same = lambda d: d.c.get(f"/api/passport/{serial}").json()  # noqa: E731
        assert same(again) == same(shop)
        assert again.c.get("/health").json()["backup"]["lastAt"] is None, "the copy it came from isn't confirmed in the copy"


def test_the_first_tap_after_a_restore_says_nothing(shop, storage, tmp_path, key, clock):  # noqa: F811
    """An old link that was opened after the copy was made would otherwise count as a new tap."""
    chip = shop.chip()
    shop.seal(chip)
    shop.backup()
    old = [tap_params(shop.c, chip) for _ in range(2)]
    assert [land(shop.c, link)["verdict"] for link in old] == ["VALID", "VALID"]
    settings = back(shop, storage, tmp_path, key)
    with TestClient(create_app(settings)) as c:
        entries = lambda: len(c.app.state.db.connect().execute("SELECT 1 FROM events").fetchall())  # noqa: E731
        before = entries()
        r = c.get("/t", params=old[0], headers=PHONE, follow_redirects=False)
        assert r.headers["location"] == "http://web.test/t?error=failed", "asks for another tap, warns of nothing"
        assert land(c, old[0])["verdict"] == "REPLAY"
        assert entries() == before
        assert land(c, tap_params(shop.c, chip))["verdict"] == "VALID"


def test_new_keys_open_our_copies(shop, storage, tmp_path, capsys):
    files = [tmp_path / "one.txt", tmp_path / "two.txt"]
    keys = []
    for f in files:
        assert fv.repair.main(["new-key", str(f)]) == 0
        keys.append(capsys.readouterr().out.strip())
        assert keys[-1] in f.read_text() and f.stat().st_mode & 0o777 == 0o600
    before = files[0].read_text()
    with pytest.raises(SystemExit, match="is there already, so nothing was written"):
        fv.repair.main(["new-key", str(files[0])])
    assert files[0].read_text() == before
    settings = shop.c.app.state.settings
    settings.backup_recipients = ",".join(keys)
    assert fv.backup.problem(settings) is None and shop.backup() is True
    for f in files:
        assert fv.repair.restore(copied(storage, tmp_path), f, tmp_path / f"{f.stem}.db")["made_at"] == NOW


def test_a_copy_of_the_marketplace_opens_here(tmp_path):
    """The marketplace encrypts its own list to the same keys, with code of its own."""
    sample = json.loads((Path(__file__).parent / "data" / "age-sample.json").read_text(encoding="utf-8"))
    copy = tmp_path / "list.age"
    copy.write_bytes(base64.b64decode(sample["file"]))
    for i, pair in enumerate(sample["keys"]):
        (tmp_path / f"{i}.txt").write_text(pair["secret"])
        command = ["decrypt", str(copy), "--key", str(tmp_path / f"{i}.txt"), "--to", str(tmp_path / f"{i}.json")]
        assert fv.repair.main(command) == 0
        assert (tmp_path / f"{i}.json").read_text(encoding="utf-8") == sample["text"]
        with pytest.raises(SystemExit, match="is there already, so nothing was written"):
            fv.repair.main(command)


def test_restore_never_writes_over_a_file_and_needs_the_right_key(shop, storage, tmp_path, key, capsys):
    shop.seal(shop.chip())
    shop.backup()
    copy, to = copied(storage, tmp_path), tmp_path / "there.db"
    to.write_text("something")
    with pytest.raises(SystemExit, match="is there already, so nothing was written"):
        fv.repair.main(["restore", str(copy), "--key", str(key), "--to", str(to)])
    assert to.read_text() == "something"
    stranger = tmp_path / "stranger.txt"
    for text, said in ((str(pyrage.x25519.Identity.generate()), "doesn't open"), ("AGE-SECRET-KEY-1TYPO", "doesn't open"),
                       (str(HOME.to_public()), "holds no age secret key")):
        stranger.write_text(text)
        with pytest.raises(SystemExit, match=said):
            fv.repair.main(["restore", str(copy), "--key", str(stranger), "--to", str(tmp_path / "new.db")])
    assert not (tmp_path / "new.db").exists()
    # The marketplace's files lie in the same storage and open with the same keys: its list, a photo, the test file.
    other = tmp_path / "other.age"
    for data in (gzip.compress(b'{"people": []}'), b"\xff\xd8\xff\xe0 a photo", b"A test\n", b""):
        other.write_bytes(pyrage.encrypt(data, [HOME.to_public()]))
        with pytest.raises(SystemExit, match="is not a copy of the service's database, so nothing was written"):
            fv.repair.main(["restore", str(other), "--key", str(key), "--to", str(tmp_path / "new.db")])
        assert not (tmp_path / "new.db").exists(), "so the same command works with the right file"
    # A database, but not one that fv.backup has copied: it is looked into, and then it goes again.
    with closing(sqlite3.connect(tmp_path / "strange.db")) as strange:
        strange.execute("CREATE TABLE notes (text)")
    other.write_bytes(pyrage.encrypt(gzip.compress((tmp_path / "strange.db").read_bytes()), [HOME.to_public()]))
    with pytest.raises(SystemExit, match="doesn't come from a copy of fv.backup"):
        fv.repair.main(["restore", str(other), "--key", str(key), "--to", str(tmp_path / "new.db")])
    assert not list(tmp_path.glob("new.db*"))
    assert fv.repair.main(["restore", str(copy), "--key", str(key), "--to", str(tmp_path / "new.db")]) == 0
    assert "\nsealed bottles: 1 (passes in all: 4, " in capsys.readouterr().out, "the three examples aren't in the marketplace's list"


# ---------- what the copy doesn't know yet ----------

def told(tmp_path, listed: list):
    f = tmp_path / "list.json"
    f.write_text(json.dumps({"passes": listed}))
    return str(f)


def test_what_happened_after_the_copy_is_written_again(shop, storage, tmp_path, key, clock, monkeypatch, capsys):  # noqa: F811
    shop.c.app.state.settings.changes_per_day = 9
    sealed = [shop.seal(shop.chip(), i) for i in ids(3)]
    chip = shop.chip()
    shop.start(shop.tap(chip), ids(4)[3])                      # begun before the copy, finished after it
    shop.backup()
    clock[0] += 10 * MINUTE
    shop.finish(shop.tap(chip), ids(4)[3], bottle={**BOTTLE, "batch": None})
    shop.ask("correct", staff=JONAS, serial=sealed[0], place="carton", bottle={**BOTTLE, "volumeMl": 50})
    shop.ask("close", staff=JONAS, serial=sealed[1])
    for volume in (50, 100):                                   # there and back: the page shows the day all the same
        shop.ask("correct", staff=JONAS, serial=sealed[2], place="neck", bottle={**BOTTLE, "volumeMl": volume})
    last = shop.seal(shop.chip(), ids(5)[4])
    shop.ask("correct", staff=JONAS, serial=last, place="neck", bottle={**BOTTLE, "name": "Viking"})
    shop.ask("close", staff=JONAS, serial=last)
    back(shop, storage, tmp_path, key)
    listed = passes(shop)
    command = ["compare", told(tmp_path, listed), "--db", str(tmp_path / "back.db")]

    assert fv.repair.main(command) == 1
    assert "5 passes compared, 5 still different" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda _: "")        # only a yes is a yes
    assert fv.repair.main([*command, "--apply"]) == 1
    assert "5 still different" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert fv.repair.main([*command, "--apply"]) == 0
    assert fv.repair.main(command) == 0
    assert "5 passes compared, nothing is different" in capsys.readouterr().out

    settings = shop.c.app.state.settings
    settings.db_path = tmp_path / "back.db"
    with TestClient(create_app(settings)) as c:
        again = Desk(c, clock)
        assert passes(again) == listed
        page = lambda d, serial: d.c.get(f"/api/passport/{serial}").json()  # noqa: E731
        for serial in [p["serial"] for p in listed]:
            ours, theirs = page(again, serial), page(shop, serial)
            for p in (ours, theirs):                           # numbers of entries and counters of chips are not the marketplace's to know
                p["events"] = [(e["type"], e["ts"], e["status"], e["sealUidHash"], e["payload"].get("kindName"), e["payload"].get("purpose")) for e in p["events"]]
                p["stats"].pop("counter")
                [s.pop("lastCounter") for s in p["seals"]]
            assert ours == theirs
        assert {r["market_key"] for r in again.rows("SELECT * FROM pass_log WHERE staff=?", fv.repair.BY_HAND)} == {None}
        assert land(c, tap_params(c, chip))["verdict"] == "REPLAY"
        assert land(c, tap_params(c, chip))["verdict"] == "VALID", "the bottle sealed after the copy reads as before"


def test_a_seal_with_two_passes_in_the_list(shop, storage, tmp_path, key, clock, monkeypatch, capsys):  # noqa: F811
    """Its bottle was sealed once more while the service had lost its database. One pass can have it, and the rest goes on."""
    chip = shop.chip()
    first = shop.seal(chip, ids(1)[0])
    shop.backup()
    clock[0] += HOUR
    last = shop.seal(shop.chip(), ids(2)[1])
    back(shop, storage, tmp_path, key)
    listed = {p["serial"]: p for p in passes(shop)}
    again = {**listed[first], "serial": "SN-2026-BCDFGHJK", "sealing": "ee" * 16, "sealedAt": clock[0]}
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert fv.repair.main(["compare", told(tmp_path, [listed[first], again, listed[last]]), "--db", str(tmp_path / "back.db"), "--apply"]) == 1
    said = capsys.readouterr().out
    assert re.search(rf"^SN-2026-BCDFGHJK is missing here .*, and its seal belongs to {first}\. Not something to repair here$", said, re.M), said
    assert f"{last} is missing here" in said and "3 passes compared, 1 still different" in said


def test_an_older_difference_is_only_shown(shop, storage, tmp_path, key, clock, monkeypatch, capsys):  # noqa: F811
    first, second, third, fourth, fifth = (shop.seal(shop.chip(), i) for i in ids(5))
    shop.ask("close", staff=JONAS, serial=fifth)
    clock[0] += HOUR
    shop.backup()
    back(shop, storage, tmp_path, key)
    listed = {p["serial"]: p for p in passes(shop)}
    listed[first]["bottle"]["name"] = "Viking"
    listed[second] = {**listed[second], "closed": True, "closedAt": NOW + 1}
    del listed[third]
    listed[fourth]["chip"] = "04" + "AB" * 6
    listed[fifth] = {**listed[fifth], "closed": False, "closedAt": None}
    lost = {**listed[first], "serial": "SN-2026-BCDFGHJK", "sealing": "ee" * 16, "chip": "04" + "CD" * 6}
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("nothing here can be repaired"))
    before = (tmp_path / "back.db").read_bytes()
    assert fv.repair.main(["compare", told(tmp_path, [*listed.values(), lost]), "--db", str(tmp_path / "back.db"), "--apply"]) == 1
    said = capsys.readouterr().out
    for serial, text in ((first, "says something else here"), (second, "is open here"), (third, "is not in the marketplace's list"),
                         (fourth, "is another sealing here"), (fifth, "is closed here"), (lost["serial"], "is missing here")):
        assert re.search(rf"^{serial} {text}.*Not something to repair here$", said, re.M), text
    assert "5 passes compared, 6 still different" in said
    shutil.copy(tmp_path / "back.db", tmp_path / "same.db")
    assert Database(tmp_path / "same.db").connect().execute("SELECT COUNT(*) FROM pass_log WHERE market_key IS NULL").fetchone()[0] == 0
    assert before[:16] == b"SQLite format 3\0"


def test_closings_are_taken_back(shop, clock, monkeypatch, capsys):  # noqa: F811
    chips = [shop.chip() for _ in range(3)]
    early, wrong, other = (shop.seal(chip, i) for chip, i in zip(chips, ids(3)))
    page = lambda serial: shop.c.get(f"/api/passport/{serial}").json()  # noqa: E731
    seen = lambda p: (p["void"], p["grade"], p["sealStatus"], [s["dead"] for s in p["seals"]], p["events"])  # noqa: E731
    was = seen(page(wrong))
    shop.ask("close", staff=JONAS, serial=early)
    clock[0] += HOUR
    for serial in (wrong, other):
        shop.ask("close", staff=JONAS, serial=serial)
    assert land(shop.c, tap_params(shop.c, chips[1]))["verdict"] == "NO_RESPONSE"
    db = str(shop.c.app.state.settings.db_path)
    since = fv.repair.utc(clock[0] - MINUTE).removesuffix(" UTC")
    assert fv.repair.main(["reopen", "--since", since, "--db", db]) == 1
    said = capsys.readouterr().out
    assert wrong in said and other in said and early not in said and "2 closed since" in said
    assert page(wrong)["void"] is True, "without --apply nothing changes"
    answers = {wrong: "yes", other: "n"}
    order = iter(sorted([wrong, other], key=lambda s: said.index(s)))
    monkeypatch.setattr("builtins.input", lambda _: answers[next(order)])
    assert fv.repair.main(["reopen", "--since", since, "--db", db, "--apply"]) == 1
    assert (seen(page(wrong)), page(other)["void"], page(early)["void"]) == (was, True, True)
    assert land(shop.c, tap_params(shop.c, chips[1]))["verdict"] == "VALID"
    assert [r["action"] for r in shop.rows("SELECT action FROM pass_log WHERE serial=? ORDER BY id", wrong)] == ["seal", "close", "reopen"]
    assert [p["closed"] for p in passes(shop) if p["serial"] == wrong] == [False]


# ---------- the wrong chip key ----------

def test_a_wrong_chip_key_is_noticed_before_it_calls_a_seal_forged(tmp_path, clock, caplog):  # noqa: F811
    def health(**settings) -> tuple:
        with TestClient(create_app(production(tmp_path, **settings))) as c:
            h = c.get("/health").json()
            assert h["chipKey"] == 2, "a new seal needs the newest key"
            return h["ok"], h["wrongChipKeys"]

    with TestClient(create_app(production(tmp_path))) as c:
        counter = Counter(c, clock)
        counter.start(counter.read(SECOND, 1))
        serial = counter.finish(counter.read(SECOND, 2))["serial"]
        assert land(c, dict(zip(("picc_data", "cmac"), encrypted_sun(SECOND, CHIP, 3))))["verdict"] == "VALID"
    right, wrong = {}, {"master_keys": f"2:{THIRD}"}
    assert (health(**right), health(**wrong), health(**right)) == ((True, []), (False, [2]), (True, []))
    assert health(sdm_derive="standard") == (False, [2]), "the right key, used in another way"
    assert health(master_key_hex=THIRD) == (True, []), "no seal was made with the first key"
    assert "chip key 2 is not the one its seals were made with" in caplog.text
    assert all(k not in caplog.text for k in (SECOND, THIRD))
    with TestClient(create_app(production(tmp_path))) as c:
        assert Counter(c, clock).ask("close", staff=JONAS, serial=serial)["closed"] is True
    assert health(**wrong) == (True, []), "nobody asks about that seal any more"
