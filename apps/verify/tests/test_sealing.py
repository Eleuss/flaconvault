"""Sealing a bottle with two taps of its new seal and signed requests of the marketplace (fv.sealing, docs/sealing-api.md)."""
import json
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import fv.market
import fv.routes_sealing
import fv.routes_tag
import fv.sealing
from fv import proof
from fv.config import REPO_DIR, Settings
from fv.db import Database, get_tap, insert_own_pass
from fv.main import create_app
from tests.conftest import TEST_SEED_HEX
from tests.test_chip_keys import FIRST, SECOND
from tests.test_market_requests import KEYS, NOW, OTHER_SEED, sign
from tests.test_own_record import JSON, PHONE, land, tap_params
from tests.test_prod_keypath import encrypted_sun

MIRA, JONAS = "11" * 8, "22" * 8
ONE, TWO = "a1" * 16, "b2" * 16
BOTTLE = {"brand": "Creed", "name": "Aventus", "concentration": "EDP", "volumeMl": 100, "batch": "C4224S01"}
WANTED = {"place": "neck", "photo": "ab" * 32, "bottle": BOTTLE}
MINUTE = 60


class Desk:
    """The marketplace and the person at the counter: signs requests, holds a phone to a chip."""

    def __init__(self, c, clock):
        self.c, self.clock = c, clock

    def ask(self, what: str, **body):
        raw, path = json.dumps(body).encode(), f"/api/sealing/{what}"
        r = self.c.post(path, content=raw, headers=sign(raw, path=path, time=self.clock[0]))
        return r.json() if r.status_code == 200 else (r.status_code, r.json()["detail"])

    def chip(self) -> str:
        return self.c.post("/api/dev/tag", json={}).json()["uid"]

    def tap(self, chip: str) -> dict:
        j = land(self.c, tap_params(self.c, chip))
        return {"tap": j["tapId"], "k": j["tapToken"]}

    def look(self, tap: dict, staff: str = MIRA):
        return self.ask("look", staff=staff, **tap)

    def start(self, tap: dict, sealing: str = ONE, staff: str = MIRA):
        return self.ask("start", staff=staff, sealing=sealing, **tap)

    def finish(self, tap: dict, sealing: str = ONE, staff: str = MIRA, **change):
        return self.ask("finish", staff=staff, sealing=sealing, **tap, **{**WANTED, **change})

    def seal(self, chip: str, sealing: str = ONE, **change) -> str:
        """Both taps; the number of the new pass."""
        assert self.start(self.tap(chip), sealing)["state"] == "open"
        done = self.finish(self.tap(chip), sealing, **change)
        assert done["state"] == "done", done
        return done["serial"]

    def rows(self, sql: str, *args) -> list[dict]:
        with self.c.app.state.db.connect() as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def everything(self) -> dict:
        """What a sealing may write, to see that something else wrote nothing."""
        return {t: self.rows(f"SELECT * FROM {t}") for t in ("passports", "seals", "events", "sealings", "pass_log")}


@pytest.fixture()
def clock(monkeypatch):
    at = [NOW]
    for module in (fv.market, fv.routes_sealing, fv.routes_tag):
        monkeypatch.setattr(module, "now", lambda: at[0])
    return at


class NoNetwork:
    def __getattr__(self, name):
        pytest.fail(f"sealing asked a network ({name})")


@pytest.fixture()
def desk(settings, clock):
    settings.market_keys = KEYS
    settings.__post_init__()
    app = create_app(settings)
    app.state.rpc = app.state.relay_rpc = NoNetwork()
    with TestClient(app) as c:
        yield Desk(c, clock)


# ---------- the way through ----------

def test_two_taps_make_a_pass(desk, clock):
    chip = desk.chip()
    before = desk.everything()
    first = desk.tap(chip)
    free = desk.look(first)
    assert free == {"chip": chip, "state": "free", "problem": None, "limitUntil": None, "sealing": None, "serial": None}
    begun = desk.start(first)
    assert begun == {"id": ONE, "state": "open", "chip": chip, "chipKey": 1, "startedAt": NOW, "endsAt": NOW + 30 * MINUTE,
                     "sealedAt": None, "serial": None, "content": None}
    now = desk.everything()
    assert {t: now[t] for t in ("passports", "seals", "events", "pass_log")} == {t: before[t] for t in ("passports", "seals", "events", "pass_log")}

    clock[0] += 4 * MINUTE
    second = desk.tap(chip)
    ready = desk.look(second)
    assert (ready["state"], ready["problem"], ready["sealing"]["id"], ready["sealing"]["mine"]) == ("open", None, ONE, True)
    done = desk.finish(second)
    assert done == {**begun, "state": "done", "sealedAt": clock[0], "serial": done["serial"], "content": WANTED}
    assert re.fullmatch(r"SN-2026-[BCDFGHJKLMNPQRSTVWXZ2-9]{8}", done["serial"])

    p = desk.c.get(f"/api/passport/{done['serial']}").json()
    assert (p["brand"], p["name"], p["concentration"], p["volumeMl"], p["batch"]) == ("Creed", "Aventus", "EDP", 100, "C4224S01")
    assert (p["issuerLabel"], p["issuer"], p["asset"], p["void"], p["createdAt"]) == ("FlaconVault", None, None, False, clock[0])
    assert (p["testPhase"], p["example"], desk.c.get("/api/passport/SN-2026-000001").json()["testPhase"]) == (False, False, True)
    assert [(s["kind"], s["dead"]) for s in p["seals"]] == [(1, False)]
    history = [(e["type"], e["status"], e["actorLabel"], e["txSig"]) for e in p["events"]]
    assert sorted(history) == [(t, "confirmed", "FlaconVault", None) for t in (0, 1, 2)]
    third = land(desk.c, tap_params(desk.c, chip))
    assert (third["verdict"], third["serial"], third["record"]["state"]) == ("VALID", done["serial"], "saved")


def test_the_first_entries_of_the_history(desk):
    serial = desk.seal(desk.chip())
    mint, attach, birth = [json.loads(e["payload_json"]) for e in desk.rows("SELECT * FROM events WHERE serial=? ORDER BY id", serial)]
    assert mint == {}                                          # a perfume named here would survive its correction
    assert (attach["kind"], attach["kindName"], attach["uidTail"][0]) == (1, "NECK", "…") and set(attach) == {"uidHash", "uidTail", "kind", "kindName"}
    assert (birth["purpose"], birth["tier"], birth["verdict"], birth["counter"]) == ("BIRTH", 0, "VALID", 2)
    assert desk.rows("SELECT serial, staff, action, market_key, before_json, after_json FROM pass_log") == [{
        "serial": serial, "staff": MIRA, "action": "seal", "market_key": 1, "before_json": None,
        "after_json": json.dumps({"place": "neck", "bottle": BOTTLE}, ensure_ascii=False, sort_keys=True)}]


def test_a_bottle_with_little_known_about_it(desk):
    serial = desk.seal(desk.chip(), place="carton", bottle={**BOTTLE, "concentration": None, "batch": None, "name": "L’Eau d’Été 100 %"})
    p = desk.c.get(f"/api/passport/{serial}").json()
    assert (p["name"], p["concentration"], p["batch"], p["seals"][0]["kind"]) == ("L’Eau d’Été 100 %", None, None, 0)


def test_what_visitors_see_in_the_meantime(desk, clock):
    chip = desk.chip()
    before = land(desk.c, tap_params(desk.c, chip))
    assert (before["verdict"], before["sealing"]) == ("UNREGISTERED", None)
    desk.start(desk.tap(chip))
    during = land(desk.c, tap_params(desk.c, chip))
    assert (during["verdict"], during["sealing"], during["serial"]) == ("UNREGISTERED", "open", None)
    assert desk.c.get(f"/api/tap/{before['tapId']}").json()["sealing"] == "open"
    serial = desk.finish(desk.tap(chip))["serial"]
    for tap_id in (before["tapId"], during["tapId"]):
        shown = desk.c.get(f"/api/tap/{tap_id}").json()
        assert (shown["verdict"], shown["sealing"], shown["serial"], shown["uid"]) == ("UNREGISTERED", "done", None, None)
    genuine = land(desk.c, tap_params(desk.c, chip))
    assert (genuine["verdict"], genuine["serial"], genuine["sealing"]) == ("VALID", serial, None)
    assert ONE not in json.dumps([shown, genuine, desk.c.get(f"/api/passport/{serial}").json()])


def test_every_link_from_before_the_pass_is_dead(desk):
    chip = desk.chip()
    old = [tap_params(desk.c, chip) for _ in range(4)]          # read from the chip, never opened
    desk.seal(chip)
    assert [land(desk.c, link)["verdict"] for link in old] == ["REPLAY"] * 4


# ---------- a lost answer: the same request again ----------

def test_every_request_can_be_sent_again(desk, clock):
    chip = desk.chip()
    first = desk.tap(chip)
    assert desk.start(first) == desk.start(first)
    second = desk.tap(chip)
    done = desk.finish(second)
    after = desk.everything()
    clock[0] += 3 * 24 * 60 * MINUTE
    assert desk.finish(second) == done
    assert desk.start(first) == done                             # it went on in the meantime
    assert desk.ask("state", sealing=ONE) == done
    assert desk.ask("cancel", staff=MIRA, sealing=ONE) == done   # too late, and the answer says so
    assert desk.everything() == after


def test_a_finished_sealing_keeps_what_was_confirmed(desk):
    chip = desk.chip()
    desk.seal(chip)
    after = desk.everything()
    for change in ({"place": "carton"}, {"photo": "cd" * 32}, {"bottle": {**BOTTLE, "batch": None}}):
        assert desk.finish({"tap": 1, "k": "x"}, **change) == (409, "sealing_done")
    assert desk.everything() == after


def test_an_id_belongs_to_one_person_and_one_tap(desk):
    first, other = desk.tap(desk.chip()), desk.tap(desk.chip())
    desk.start(first)
    assert desk.start(other) == (409, "sealing_conflict")
    assert desk.start(first, staff=JONAS) == (409, "sealing_conflict")


# ---------- taps that are good for nothing ----------

def test_the_tap_must_be_ones_own(desk):
    tap, other = desk.tap(desk.chip()), desk.tap(desk.chip())
    for wrong in ({**tap, "k": other["k"]}, {**tap, "k": "x"}, {**tap, "tap": tap["tap"] + 1}):
        assert desk.look(wrong) == desk.start(wrong) == (409, "tap_invalid")
    desk.start(tap)
    assert desk.finish({**other, "k": tap["k"]}) == (409, "tap_invalid")


def test_the_tap_of_a_pass_starts_nothing(desk):
    chip = desk.chip()
    desk.seal(chip)
    assert desk.look(desk.tap(chip)) == (409, "tap_invalid")


def test_a_tap_works_once(desk):
    chip = desk.chip()
    first = desk.tap(chip)
    desk.start(first)
    assert desk.look(first)["problem"] == "tap_used"
    assert desk.finish(first) == (409, "tap_used")
    desk.ask("cancel", staff=MIRA, sealing=ONE)
    assert desk.look(first)["problem"] == "tap_used"
    assert desk.start(first, TWO) == (409, "tap_used")


def test_a_tap_is_good_for_five_minutes(desk, clock):
    chip = desk.chip()
    first = desk.tap(chip)
    clock[0] += 5 * MINUTE + 1
    assert desk.look(first)["problem"] == "tap_too_old" and desk.start(first) == (409, "tap_too_old")
    first = desk.tap(chip)
    clock[0] += 5 * MINUTE
    assert desk.start(first)["state"] == "open"
    second = desk.tap(chip)
    clock[0] += 5 * MINUTE + 1
    assert desk.look(second)["problem"] == "tap_too_old" and desk.finish(second) == (409, "tap_too_old")
    assert desk.finish(desk.tap(chip))["state"] == "done"


def test_the_second_tap_comes_after_the_first(desk):
    """A link read from the chip before the start and opened only after it says nothing about where the seal is now."""
    chip = desk.chip()
    early, first = tap_params(desk.c, chip), tap_params(desk.c, chip)
    j = land(desk.c, early)
    kept = {"tap": j["tapId"], "k": j["tapToken"]}
    j = land(desk.c, first)
    desk.start({"tap": j["tapId"], "k": j["tapToken"]})
    assert desk.look(kept)["problem"] == "tap_too_old" and desk.finish(kept) == (409, "tap_too_old")


def test_the_second_tap_of_another_seal(desk):
    one, two = desk.chip(), desk.chip()
    desk.start(desk.tap(one))
    wrong = desk.tap(two)
    assert desk.look(wrong)["state"] == "free"                   # the page can say so before anything is sent
    assert desk.finish(wrong) == (409, "tap_other_chip")
    assert desk.finish(desk.tap(one))["state"] == "done"


# ---------- whose, and until when ----------

def test_only_the_person_who_started_it(desk):
    chip = desk.chip()
    desk.start(desk.tap(chip))
    second = desk.tap(chip)
    seen = desk.look(second, staff=JONAS)
    assert (seen["state"], seen["problem"], seen["sealing"]["mine"]) == ("open", "other_staff", False)
    assert desk.finish(second, staff=JONAS) == (403, "other_staff")
    assert desk.ask("cancel", staff=JONAS, sealing=ONE) == (403, "other_staff")
    assert desk.start(second, TWO, staff=JONAS) == (409, "chip_open")
    assert desk.finish(second)["state"] == "done"


def test_a_sealing_ends_after_half_an_hour_and_frees_the_chip(desk, clock):
    chip = desk.chip()
    desk.start(desk.tap(chip))
    clock[0] += 30 * MINUTE - 1
    assert desk.ask("state", sealing=ONE)["state"] == "open"
    clock[0] += 1
    late = desk.tap(chip)
    assert desk.ask("state", sealing=ONE)["state"] == "expired"
    assert desk.finish(late) == (409, "sealing_ended")
    assert desk.look(late)["state"] == "free"
    assert land(desk.c, tap_params(desk.c, chip))["sealing"] is None
    assert desk.start(late, TWO)["state"] == "open"
    assert desk.finish(desk.tap(chip), TWO)["state"] == "done"
    assert desk.ask("cancel", staff=MIRA, sealing=ONE)["state"] == desk.ask("state", sealing=ONE)["state"] == "expired"


def test_stopping_a_sealing_frees_the_chip(desk):
    chip = desk.chip()
    desk.start(desk.tap(chip))
    assert desk.ask("cancel", staff=MIRA, sealing=ONE)["state"] == "cancelled"
    assert desk.ask("cancel", staff=MIRA, sealing=ONE)["state"] == "cancelled"
    again = desk.tap(chip)
    assert desk.finish(again) == (409, "sealing_ended")
    assert desk.start(again, TWO)["state"] == "open"


def test_what_nobody_knows(desk):
    assert desk.ask("state", sealing=ONE) == desk.ask("cancel", staff=MIRA, sealing=ONE) == (404, "sealing_unknown")
    assert desk.finish({"tap": 1, "k": "x"}) == (404, "sealing_unknown")


def test_a_chip_that_got_a_pass_another_way(desk):
    """The simulator and the partner routes can put a chip on a pass, too."""
    chip, late = desk.chip(), desk.chip()
    tap = desk.tap(chip)
    desk.start(desk.tap(late))
    second = desk.tap(late)
    for uid in (chip, late):
        desk.c.post("/api/dev/tag", json={"uid": uid, "serial": "SN-2026-000001"})
    seen = desk.look(tap)
    assert (seen["state"], seen["problem"], seen["sealing"], seen["serial"]) == ("sealed", "chip_sealed", None, "SN-2026-000001")
    assert desk.start(tap, TWO) == (409, "chip_sealed") and desk.finish(second) == (409, "chip_sealed")


def test_an_answer_that_got_lost_is_found_again(desk):
    chip = desk.chip()
    before = desk.tap(chip)
    serial = desk.seal(chip)
    seen = desk.look(before)
    assert (seen["state"], seen["serial"], seen["sealing"]["id"], seen["sealing"]["content"]) == ("sealed", serial, ONE, WANTED)


# ---------- limits ----------

def ids(n: int) -> list[str]:
    return [f"{i:032x}" for i in range(n)]


def test_the_daily_limit(desk, clock, settings):
    settings.seals_per_day = 3
    a, b, c_, d = ids(4)
    desk.seal(desk.chip(), a)
    clock[0] += 60 * MINUTE
    desk.seal(desk.chip(), b)
    desk.start(desk.tap(desk.chip()), c_)
    tap = desk.tap(desk.chip())
    seen = desk.look(tap)
    assert (seen["problem"], seen["limitUntil"]) == ("daily_limit", clock[0] + 30 * MINUTE)      # the open one may end
    assert desk.start(tap, d) == (429, "daily_limit")
    desk.ask("cancel", staff=MIRA, sealing=c_)                   # what came to nothing doesn't count
    assert desk.start(tap, d)["state"] == "open"
    settings.seals_per_day = 2
    seen = desk.look(desk.tap(desk.chip()))
    assert (seen["problem"], seen["limitUntil"]) == ("daily_limit", NOW + 24 * 60 * MINUTE)      # two of three have to go
    clock[0] = NOW + 24 * 60 * MINUTE
    assert desk.look(desk.tap(desk.chip()))["problem"] is None


def test_a_limit_of_nothing(desk, settings, clock):
    tap = desk.tap(desk.chip())
    settings.changes_per_day = 0
    for nothing in (0, -1):
        settings.seals_per_day = nothing
        assert desk.look(tap)["limitUntil"] > clock[0] and desk.start(tap) == (429, "daily_limit")
    settings.seals_per_day = 1
    serial = desk.seal(desk.chip())
    assert desk.ask("close", staff=MIRA, serial=serial) == (429, "daily_limit")


# ---------- a mistake: correcting and closing ----------

def test_a_pass_can_be_corrected_on_its_first_day(desk, clock):
    chip = desk.chip()
    serial = desk.seal(chip)
    right = {**BOTTLE, "name": "Aventus Cologne", "volumeMl": 50}
    clock[0] += 24 * 60 * MINUTE
    p = desk.ask("correct", staff=JONAS, serial=serial, place="carton", bottle=right)
    assert (p["bottle"], p["place"], p["closed"], p["photo"], p["correctedAt"]) == (right, "carton", False, WANTED["photo"], clock[0])
    shown = desk.c.get(f"/api/passport/{serial}").json()
    assert (shown["name"], shown["volumeMl"], shown["seals"][0]["kind"], shown["correctedAt"]) == ("Aventus Cologne", 50, 0, clock[0])
    assert [e["payload"]["kindName"] for e in shown["events"] if e["type"] == 1] == ["BOX"]        # the history says the same
    assert len(shown["events"]) == 3 and "Aventus Cologne" not in json.dumps(shown["events"])
    entry = desk.rows("SELECT * FROM pass_log WHERE action='correct'")
    assert [(e["staff"], json.loads(e["before_json"]), json.loads(e["after_json"])) for e in entry] == [
        (JONAS, {"place": "neck", "bottle": BOTTLE}, {"place": "carton", "bottle": right})]
    assert land(desk.c, tap_params(desk.c, chip))["verdict"] == "VALID"

    clock[0] += 1
    before = desk.everything()
    assert desk.ask("correct", staff=JONAS, serial=serial, place="carton", bottle=right) == p       # it says so already
    assert desk.ask("correct", staff=JONAS, serial=serial, place="carton", bottle=BOTTLE) == (409, "correct_too_late")
    assert desk.everything() == before


def test_a_correction_that_was_taken_back_shows(desk, clock):
    """The marketplace compares `correctedAt` with what it asked for itself (docs/sealing-api.md)."""
    serial = desk.seal(desk.chip())
    before = desk.ask("list", after=None)["passes"][0]
    assert before["correctedAt"] is None and desk.c.get(f"/api/passport/{serial}").json()["correctedAt"] is None
    for name in ("Something dear", BOTTLE["name"]):
        clock[0] += MINUTE
        desk.ask("correct", staff=MIRA, serial=serial, place="neck", bottle={**BOTTLE, "name": name})
    assert desk.ask("list", after=None)["passes"][0] == {**before, "correctedAt": clock[0]}


def test_a_closed_pass(desk, clock):
    chip = desk.chip()
    serial = desk.seal(chip)
    clock[0] += 90 * 24 * 60 * MINUTE
    p = desk.ask("close", staff=JONAS, serial=serial)
    assert (p["closed"], p["closedAt"]) == (True, clock[0])
    dead = land(desk.c, tap_params(desk.c, chip))
    assert (dead["verdict"], dead["sealDead"], "tapToken" in dead) == ("NO_RESPONSE", True, False)
    shown = desk.c.get(f"/api/passport/{serial}").json()
    assert shown["void"] is True and [(e["status"], e["ts"], e["actorLabel"]) for e in shown["events"] if e["type"] == 9] == [
        ("confirmed", clock[0], "FlaconVault")]
    clock[0] += 100
    before = desk.everything()
    assert desk.ask("close", staff=MIRA, serial=serial) == p
    assert desk.ask("correct", staff=MIRA, serial=serial, place="neck", bottle={**BOTTLE, "batch": "X"}) == (409, "pass_closed")
    assert desk.everything() == before
    assert desk.rows("SELECT action, staff FROM pass_log ORDER BY id") == [{"action": "seal", "staff": MIRA}, {"action": "close", "staff": JONAS}]


def test_the_limit_for_changes(desk, clock, settings):
    settings.changes_per_day = 2
    serials = [desk.seal(desk.chip(), i) for i in ids(3)]
    assert desk.ask("close", staff=MIRA, serial=serials[0])["closed"]
    assert desk.ask("correct", staff=MIRA, serial=serials[1], place="carton", bottle=BOTTLE)["place"] == "carton"
    assert desk.ask("close", staff=MIRA, serial=serials[2]) == (429, "daily_limit")
    assert desk.ask("correct", staff=MIRA, serial=serials[2], place="carton", bottle=BOTTLE) == (429, "daily_limit")
    assert desk.ask("close", staff=MIRA, serial=serials[0])["closed"]          # nothing new, so nothing to count
    clock[0] += 24 * 60 * MINUTE
    assert desk.ask("close", staff=MIRA, serial=serials[2])["closed"]


@pytest.mark.parametrize("what", ["correct", "close"])
def test_only_passes_made_by_sealing_can_be_changed(desk, what):
    more = {"place": "neck", "bottle": BOTTLE} if what == "correct" else {}
    with desk.c.app.state.db.connect() as conn:                  # one of our own that no sealing made
        insert_own_pass(conn, serial="SN-LOOSE", serial_hash=proof.serial_hash("SN-LOOSE").hex(), brand="B", name="N",
                        concentration=None, volume_ml=1, batch=None, grade=0, created_at=1)
    before = desk.everything()
    assert desk.ask(what, staff=MIRA, serial="SN-2026-NOBODYYY", **more) == (404, "pass_unknown")
    for serial in ("SN-2026-000001", "SN-LOOSE"):
        assert desk.ask(what, staff=MIRA, serial=serial, **more) == (409, "pass_not_own")
    assert desk.everything() == before


def test_the_list_for_the_daily_check(desk, monkeypatch):
    assert desk.ask("list", after=None) == {"passes": [], "next": None}
    serials = sorted(desk.seal(desk.chip(), i) for i in ids(5))
    desk.ask("close", staff=MIRA, serial=serials[3])
    monkeypatch.setattr(fv.sealing, "PAGE", 2)
    seen, after = [], None
    for _ in range(4):
        page = desk.ask("list", after=after)
        seen += page["passes"]
        after = page["next"]
        if after is None:
            break
    assert [p["serial"] for p in seen] == serials and [p["closed"] for p in seen] == [False, False, False, True, False]
    assert seen[0] == {"serial": serials[0], "sealing": seen[0]["sealing"], "chip": seen[0]["chip"], "chipKey": 1, **WANTED,
                       "sealedAt": NOW, "correctedAt": None, "closed": False, "closedAt": None}


# ---------- what may stand on a pass ----------

@pytest.mark.parametrize("change", [
    {"brand": ""}, {"brand": " Creed"}, {"brand": "Creed "}, {"brand": "Jo  Malone"}, {"brand": "Jo\nMalone"}, {"brand": "x" * 81},
    {"brand": None}, {"brand": 5}, {"name": "x" * 121}, {"name": "‮Aventus"}, {"name": "Aven\u200btus"}, {"name": "Aventus\u0000"},
    {"name": "E\u0301te\u0301"}, {"concentration": ""}, {"concentration": "x" * 21}, {"batch": ""},
    {"batch": "x" * 41}, {"volumeMl": 0}, {"volumeMl": 1001}, {"volumeMl": "100"}, {"volumeMl": 7.5}, {"volumeMl": None}, {"volumeMl": True},
    {"price": 5}])
def test_a_text_that_is_not_clean_is_refused_not_changed(desk, change):
    desk.start(desk.tap(desk.chip()))
    before = desk.everything()
    assert desk.finish({"tap": 1, "k": "x"}, bottle={**BOTTLE, **change}) == (422, "content_invalid")
    assert desk.everything() == before


def test_clean_texts_are_the_same_here_and_at_the_marketplace():
    """The marketplace cleans what was typed, with the same examples in its tests: a clean text is taken, any other isn't."""
    examples = json.loads((Path(__file__).parent / "data" / "clean-text.json").read_text(encoding="utf-8"))["examples"]
    assert len(examples) > 20
    for e in examples:
        for text in (e["typed"], e["clean"]):
            taken = True
            try:
                fv.sealing.Bottle.model_validate({**BOTTLE, "name": text})
            except ValidationError:
                taken = False
            assert taken is (text == e["clean"] and text != ""), text


def test_the_longest_texts_fit(desk):
    longest = {"brand": "é" * 80, "name": "香" * 120, "concentration": "x" * 20, "volumeMl": 1000, "batch": "9" * 40}
    p = desk.c.get(f"/api/passport/{desk.seal(desk.chip(), bottle=longest)}").json()
    assert (p["brand"], p["name"], p["concentration"], p["volumeMl"], p["batch"]) == tuple(longest.values())


@pytest.mark.parametrize("what, body", [
    ("look", {}), ("look", {"staff": MIRA, "tap": "1", "k": "x"}), ("look", {"staff": "Mira", "tap": 1, "k": "x"}),
    ("look", {"staff": MIRA + "\n", "tap": 1, "k": "x"}), ("look", {"staff": MIRA, "tap": 0, "k": "x"}),
    ("look", {"staff": MIRA, "tap": 2**70, "k": "x"}), ("look", {"staff": MIRA, "tap": 1, "k": "x", "more": 1}),
    ("start", {"staff": MIRA, "tap": 1, "k": "x", "sealing": ONE.upper()}), ("start", {"staff": MIRA, "tap": 1, "k": "x"}),
    ("finish", {"staff": MIRA, "tap": 1, "k": "x", "sealing": ONE, **WANTED, "place": "cap"}),
    ("finish", {"staff": MIRA, "tap": 1, "k": "x", "sealing": ONE, **WANTED, "photo": "ab"}),
    ("cancel", {"sealing": ONE}), ("state", {"sealing": None}), ("correct", {"staff": MIRA, "serial": "SN-1"}),
    ("close", {"staff": MIRA}), ("list", {}), ("list", {"after": 5}), ("list", [])])
def test_a_request_of_another_form(desk, what, body):
    raw, path = json.dumps(body).encode(), f"/api/sealing/{what}"
    r = desk.c.post(path, content=raw, headers=sign(raw, path=path))
    assert (r.status_code, r.json()) == (422, {"detail": "content_invalid"})


# ---------- who may ask ----------

WAYS = sorted(r.path for r in fv.routes_sealing.router.routes)


def test_there_are_no_other_ways():
    assert WAYS == [f"/api/sealing/{w}" for w in ("cancel", "close", "correct", "finish", "list", "look", "start", "state")]


def test_every_way_and_every_refusal_is_described():
    text = (REPO_DIR / "docs" / "sealing-api.md").read_text(encoding="utf-8")
    assert [w for w in WAYS if f"### `{w}`" not in text] == []
    assert re.findall(r"^\| (\d{3}) \| `([a-z_]+)` \|", text.split("## Refusals")[1], re.M) == [
        (str(status), code) for code, status in fv.sealing.REFUSALS.items()]


@pytest.mark.parametrize("path", WAYS)
def test_nobody_but_the_marketplace(desk, path):
    assert desk.c.get(path).status_code == 405
    assert (desk.c.post(path, json={}).status_code, desk.c.post(path, json={}).json()["detail"]) == (401, "signature_invalid")
    assert desk.c.post(path, content=b"{}", headers=sign(b"{}", path=path, seed=OTHER_SEED)).status_code == 401


@pytest.mark.parametrize("path", WAYS)
def test_off_until_a_key_is_set(client, path):
    r = client.post(path, content=b"{}", headers=sign(b"{}", path=path))
    assert (r.status_code, r.json()["detail"]) == (503, "sealing_off")


@pytest.mark.parametrize("keys, on", [("", False), (KEYS, True)])
def test_the_token_for_a_free_chip_comes_with_sealing(settings, keys, on):
    settings.market_keys = keys
    settings.__post_init__()
    with TestClient(create_app(settings)) as c:
        h = c.get("/health").json()
        assert (h["sealing"], h["marketKeys"]) == (on, [1] if on else [])
        uid = c.post("/api/dev/tag", json={}).json()["uid"]
        assert ("tapToken" in land(c, tap_params(c, uid))) is on
        to = c.get("/t", params=tap_params(c, uid), headers=PHONE, follow_redirects=False).headers["location"]
        assert ("&k=" in to) is on


def test_a_free_chip_is_still_nothing_to_check(desk):
    """Its token is for sealing only: a condition check can't adopt the tap (fv.service.adopt_tap)."""
    tap = desk.tap(desk.chip())
    nonce = desk.c.post("/api/session", json={}).json()["nonce"]
    r = desk.c.post("/api/verify", json={"tapId": tap["tap"], "tapToken": tap["k"], "nonce": nonce, "role": 0, "tier": 1,
                                         "indicators": {"heat": 0, "humidity": 0, "uv": 3}, "heatLevels": [0] * 6, "fill": 95}).json()
    assert r["verdict"] == "INVALID"
    assert desk.look(tap)["problem"] is None                                  # and it isn't used up by the attempt


# ---------- numbers, keys and older databases ----------

def test_a_number_that_is_taken(desk, monkeypatch):
    first = desk.seal(desk.chip())
    chip = desk.chip()
    desk.start(desk.tap(chip), ids(1)[0])
    tap, before = desk.tap(chip), desk.everything()
    with monkeypatch.context() as m:
        m.setattr(fv.sealing, "new_serial", lambda ts: first)
        with pytest.raises(sqlite3.IntegrityError):                           # all or nothing, the tap included
            desk.finish(tap, ids(1)[0])
    assert desk.everything()["passports"] == before["passports"]
    assert desk.finish(tap, ids(1)[0])["state"] == "done"                     # so the same request works


def production(tmp_path, **over) -> Settings:
    return Settings(**{"server_seed_hex": TEST_SEED_HEX, "key_mode": "sdmbackend", "master_key_hex": FIRST,
                       "master_keys": f"2:{SECOND}", "dev_simulator": False, "db_path": tmp_path / "keys.db",
                       "media_dir": tmp_path / "media", "web_url": "http://web.test", "reconcile_interval_s": 0,
                       "verifier_host": "https://verify.example", "market_keys": KEYS, **over})


CHIP = "04C24EDA926980"


class Counter(Desk):
    """The same, with chips as they are written for production."""

    def ask(self, what: str, **body):
        raw, path = json.dumps(body).encode(), f"/api/sealing/{what}"
        r = self.c.post(path, content=raw, headers=sign(raw, path=path, time=self.clock[0], origin="https://verify.example"))
        return r.json() if r.status_code == 200 else (r.status_code, r.json()["detail"])

    def read(self, master: str, ctr: int) -> dict:
        picc, mac = encrypted_sun(master, CHIP, ctr)
        j = self.c.get("/t", params={"picc_data": picc, "cmac": mac}, headers=JSON).json()
        return {"tap": j["tapId"], "k": j.get("tapToken")}


def test_a_new_seal_needs_the_newest_chip_key(tmp_path, clock):
    with TestClient(create_app(production(tmp_path))) as c:
        counter = Counter(c, clock)
        old = counter.read(FIRST, 900)
        assert counter.look(old)["problem"] == "chip_old_key" and counter.start(old) == (409, "chip_old_key")
        assert counter.start(counter.read(SECOND, 1))["chipKey"] == 2         # the taps with the old key don't stand in its way
        between = counter.read(FIRST, 901)
        assert counter.finish(between) == (409, "tap_other_chip")
        done = counter.finish(counter.read(SECOND, 2))
        assert (done["state"], done["chipKey"]) == ("done", 2)
        picc, mac = encrypted_sun(FIRST, CHIP, 902)
        assert c.get("/t", params={"picc_data": picc, "cmac": mac}, headers=JSON).json()["verdict"] == "INVALID"
        picc, mac = encrypted_sun(SECOND, CHIP, 3)
        assert c.get("/t", params={"picc_data": picc, "cmac": mac}, headers=JSON).json()["verdict"] == "VALID"


def test_the_first_chip_key_makes_no_seals_outside_the_simulator(tmp_path, clock):
    with TestClient(create_app(production(tmp_path, master_keys=""))) as c:
        counter = Counter(c, clock)
        assert counter.start(counter.read(FIRST, 1)) == (409, "chip_old_key")


@pytest.mark.parametrize("host, fine", [("https://verify.example", True), ("http://verify.example", False),
                                        ("https://localhost:8787", False), ("http://localhost:8787", False), ("verify.example", False)])
def test_the_address_in_the_signature_must_be_the_public_one(tmp_path, host, fine):
    s = production(tmp_path, verifier_host=host)
    if fine:
        s.check_startup()
    else:
        with pytest.raises(RuntimeError, match="FV_VERIFIER_HOST is not the public https address"):
            s.check_startup()
    production(tmp_path, verifier_host=host, market_keys="").check_startup()  # without sealing nobody signs it


def test_the_live_database_gets_what_sealing_needs(settings, clock, tmp_path):
    """The database that runs today was made by the November build (data/schema-november.sql)."""
    from pathlib import Path
    conn = sqlite3.connect(settings.db_path)
    conn.executescript((Path(__file__).parent / "data" / "schema-november.sql").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO passports(serial, serial_hash, brand, name, created_at) VALUES('SN-OLD', 'aa', 'B', 'N', 1)")
    conn.execute("INSERT INTO seals(uid_hash, uid_hex, serial, kind, last_counter, attached_at) VALUES(?,'04AABBCCDDEE11','SN-OLD',1,5,1)",
                 (proof.uid_hash(bytes.fromhex("04AABBCCDDEE11")).hex(),))
    conn.commit()
    conn.close()
    settings.market_keys = KEYS
    settings.__post_init__()
    with TestClient(create_app(settings)) as c:
        desk = Desk(c, clock)
        serial = desk.seal(desk.chip())
        assert [p["serial"] for p in desk.ask("list", after=None)["passes"]] == [serial]
        old = desk.rows("SELECT * FROM passports p JOIN seals s USING(serial) WHERE serial='SN-OLD'")[0]
        assert (old["origin"], old["key_no"], old["last_counter"], old["chain_copy"]) == ("chain", 1, 5, 0)


def test_a_wiped_database_has_no_sealings_left(tmp_path):
    db = Database(tmp_path / "w.db")
    db.init()
    with db.connect() as conn:
        conn.execute("INSERT INTO sealings(id, staff, uid_hex, key_no, first_tap, start_counter, started_at, ends_at) VALUES('a','b','c',1,1,1,1,1)")
    db.wipe()
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM sealings").fetchone()[0] == 0
        assert get_tap(conn, 1) is None
