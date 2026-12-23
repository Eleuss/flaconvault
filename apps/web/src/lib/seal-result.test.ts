import { test } from "node:test";
import assert from "node:assert/strict";
import { EventType, SealKind } from "@flaconvault/proof";
import { FRESH_S, NOT_RECOGNISED, sealPlace, sealResult, type SealResult } from "./seal-result";
import { OLD_RECORD, SERIAL, TAPPED_AT, daysLater, event, pass, tap } from "@/test/samples";

const result = (o: Partial<Parameters<typeof sealResult>[0]> = {}): SealResult => {
  const r = sealResult({ tap: tap(), pass: pass(), nowS: TAPPED_AT + 4, ...o });
  assert.ok(r);
  return r;
};
const fact = (r: SealResult, label: string) => r.facts.find((f) => f.label === label)?.value;

test("a genuine seal, just tapped: the bottle, where the seal sits, the pass number, the way to the pass", () => {
  const r = result();
  assert.equal(r.state, "genuine");
  assert.equal(r.title, "Seal genuine");
  assert.deepEqual(r.facts, [
    { label: "Belongs on", value: "Tom Ford, Rose d'Amalfi 100 ml" },
    { label: "Attached", value: "Neck of the bottle, 6 October 2026" },
    { label: "Pass number", value: SERIAL },
  ]);
  assert.equal(r.button, "See the bottle's pass");
  assert.equal(r.leadsTo, "pass");
  assert.equal(r.saved, true);
  assert.equal(r.freshFor, FRESH_S - 4);
  // what the seal doesn't show stands right next to the good news
  assert.match(r.text, /doesn't show what is in the bottle or whether it has been opened/);
});

test("the same page opened later no longer says that the seal is genuine now", () => {
  assert.equal(FRESH_S, 180, "three minutes: README.md and docs/deploy.md say so too");
  assert.equal(result({ nowS: TAPPED_AT + FRESH_S }).state, "genuine");
  const r = result({ nowS: TAPPED_AT + FRESH_S + 1 });
  assert.equal(r.state, "earlier");
  assert.equal(r.title, "Result from 23 December 2026, 14:02");
  assert.equal(fact(r, "Result then"), "Seal genuine");
  assert.match(r.text, /earlier check, not a new one/);
  assert.equal(r.saved, false, "'checked today' would be wrong on another day");
  assert.equal(r.freshFor, null);
  assert.equal(result({ nowS: daysLater(400) }).state, "earlier");
});

test("a pass that is closed never gets the green result, however genuine the tap", () => {
  for (const nowS of [TAPPED_AT + 4, daysLater(3)]) {
    const r = result({ pass: pass({ void: true }), nowS });
    assert.equal(r.state, "closed");
    assert.equal(r.title, "This bottle's pass is closed");
    assert.match(r.text, /ask the seller why before you pay/);
    assert.equal(r.button, "See the closed pass");
  }
  assert.match(result({ pass: pass({ void: true }) }).text, /^The seal answers, but/);
  assert.doesNotMatch(result({ pass: pass({ void: true }), nowS: daysLater(3) }).text, /The seal answers/, "days later we don't know whether it still answers");
});

test("a seal out of use says so and since when, also when its chip still answers", () => {
  const dead = pass({ void: true, sealStatus: "NO_RESPONSE", events: [event({ id: 40, type: EventType.SEAL_DEAD, ts: daysLater(-10) }), event({ id: 41, type: EventType.SEAL_DEAD, status: "reported", ts: daysLater(-1) })] });
  for (const t of [tap({ verdict: "NO_RESPONSE", counter: null, record: null }), tap({ sealDead: true, record: null })]) {
    const r = result({ tap: t, pass: dead });
    assert.equal(r.state, "dead");
    assert.equal(fact(r, "Out of use since"), "13 December 2026", "our own entry counts, not somebody's report");
    assert.equal(fact(r, "Belonged on"), "Tom Ford, Rose d'Amalfi 100 ml");
    assert.equal(r.saved, false);
  }
});

test("of two seals out of use, each has its own date", () => {
  const other = "0x" + "33".repeat(32);
  const both = pass({ void: true, events: [event({ id: 40, type: EventType.SEAL_DEAD, ts: daysLater(-10) }), event({ id: 41, type: EventType.SEAL_DEAD, ts: daysLater(-1), sealUidHash: other })] });
  const since = (uidHash: string) => fact(result({ tap: tap({ verdict: "NO_RESPONSE", record: null, uidHash }), pass: both }), "Out of use since");
  assert.equal(since(tap().uidHash ?? ""), "13 December 2026");
  assert.equal(since(other), "22 December 2026");
});

test("a repeated, a foreign and an unknown link never lead to a pass and never name a bottle", () => {
  const rows = [["REPLAY", "not_new", "This is not a new tap", "explanation"], ["INVALID", "not_recognised", "Seal not recognised", "explanation"], ["UNREGISTERED", "no_pass", "This seal has no pass", "contact"]] as const;
  for (const [verdict, state, title, leadsTo] of rows) {
    const r = result({ tap: tap({ verdict, record: null }) });
    assert.deepEqual([r.state, r.title, r.leadsTo], [state, title, leadsTo]);
    assert.deepEqual(r.facts, [], verdict);
    assert.equal(r.saved, false);
    assert.equal(r.freshFor, verdict === "UNREGISTERED" ? FRESH_S - 4 : null);
  }
  assert.equal(sealResult({ tap: tap({ verdict: "INVALID" }), pass: null, nowS: TAPPED_AT }), NOT_RECOGNISED);
});

test("a seal without a pass may get one later: an old page says when it had none", () => {
  const r = result({ tap: tap({ verdict: "UNREGISTERED", serial: null, record: null }), pass: null, nowS: TAPPED_AT + FRESH_S + 1 });
  assert.deepEqual([r.state, r.title, r.leadsTo, r.freshFor], ["earlier", "Result from 23 December 2026, 14:02", "contact", null]);
  assert.deepEqual(r.facts, [{ label: "Result then", value: "This seal had no pass" }]);
});

test("while a bottle is being sealed, its seal says nothing yet, and afterwards it asks for a new tap", () => {
  const free = (o: Parameters<typeof tap>[0], nowS = TAPPED_AT + 4) => result({ tap: tap({ verdict: "UNREGISTERED", serial: null, record: null, ...o }), pass: null, nowS });
  const open = free({ sealing: "open" });
  assert.deepEqual([open.state, open.title, open.leadsTo, open.freshFor], ["sealing", "Sealing not finished", "contact", FRESH_S - 4]);
  assert.match(open.text, /says nothing about the bottle\.$/);
  // the page is still about its own tap: at that moment there was no pass
  const old = free({ sealing: "open" }, daysLater(1));
  assert.deepEqual([old.state, old.facts], ["earlier", [{ label: "Result then", value: "This seal had no pass" }]]);
  for (const nowS of [TAPPED_AT + 4, daysLater(1)]) {
    const done = free({ sealing: "done" }, nowS);
    assert.deepEqual([done.state, done.title, done.facts, done.leadsTo, done.freshFor], ["pass_since", "This seal has a pass now", [], "explanation", null]);
    assert.match(done.text, /^Hold your phone to the seal again/);
  }
  for (const sealing of [null, undefined]) assert.equal(free({ sealing }).state, "no_pass", "the older service doesn't say");
});

test("size and concentration stand next to the name, so the bottle in the hand can be compared", () => {
  const on = (o: Parameters<typeof pass>[0]) => fact(result({ pass: pass({ brand: "Creed", name: "Aventus", ...o }) }), "Belongs on");
  assert.equal(on({ concentration: "EDP", volumeMl: 100 }), "Creed, Aventus, EDP, 100 ml");
  assert.equal(on({ concentration: null, volumeMl: 50 }), "Creed, Aventus, 50 ml");
  assert.equal(on({ concentration: null, volumeMl: null }), "Creed, Aventus");
});

test("a pass from the test phase says so wherever its seal is called genuine", () => {
  const said = (o: Parameters<typeof pass>[0], nowS = TAPPED_AT + 4) => /This pass is from our test phase\.$/.test(result({ pass: pass(o), nowS }).text);
  assert.deepEqual([said({ testPhase: true }), said({ testPhase: true }, daysLater(3))], [true, true]);
  assert.deepEqual([said({ testPhase: false }), said({})], [false, false]);
});

test("no green result while the pass is unknown: it may be closed", () => {
  for (const nowS of [TAPPED_AT + 4, daysLater(3)]) assert.equal(sealResult({ tap: tap(), pass: null, nowS }), null);
  // a seal out of use is out of use whatever its pass says; only the names are missing then
  const dead = result({ tap: tap({ verdict: "NO_RESPONSE", record: null }), pass: null });
  assert.deepEqual([dead.state, dead.facts], ["dead", [{ label: "Pass number", value: SERIAL }]]);
});

test("blank fields of a pass leave no stray comma", () => {
  assert.equal(fact(result({ pass: pass({ brand: " ", name: "No. 1" }) }), "Belongs on"), "No. 1");
});

test("'saved' needs an entry in the history; the older service names it too", () => {
  assert.equal(result({ tap: tap({ record: null }) }).saved, false);
  assert.equal(result({ tap: tap({ record: undefined }) }).saved, false);
  assert.equal(result({ tap: tap({ record: OLD_RECORD }) }).saved, true);
});

test("a result word this page doesn't know is no result", () => {
  for (const verdict of ["", "valid", "NONCE_INVALID", "SOMETHING_NEW"]) assert.equal(sealResult({ tap: tap({ verdict }), pass: pass(), nowS: TAPPED_AT }), null, verdict);
});

test("a phone clock never decides: a tap that seems to lie in the future still counts as just now", () => {
  const r = result({ nowS: TAPPED_AT - 5 });
  assert.equal(r.state, "genuine");
  assert.equal(r.freshFor, FRESH_S + 5);
});

test("the places a seal can sit", () => {
  assert.equal(sealPlace(SealKind.BOX), "Carton");
  assert.equal(sealPlace(SealKind.NECK), "Neck of the bottle");
  for (const v of [null, undefined, 7]) assert.equal(sealPlace(v), null);
});
