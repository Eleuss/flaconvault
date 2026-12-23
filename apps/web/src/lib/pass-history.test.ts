import { test } from "node:test";
import assert from "node:assert/strict";
import { EventType, SealKind, Tier } from "@flaconvault/proof";
import { MAX_REPORTS_SHOWN, hasOpenReport, lastChecked, passHistory, sealedBy } from "./pass-history";
import { SEALED_AT, TAPPED_AT, created, daysLater, event, sealed } from "@/test/samples";

const titles = (events: Parameters<typeof passHistory>[0]) => passHistory(events).lines.map((l) => l.title);

test("newest first, in plain words, whatever order the entries arrive in", () => {
  assert.deepEqual(passHistory([event({ id: 9 }), created, sealed]).lines, [
    { key: "9", date: "23 December 2026", title: "Seal checked", note: null },
    { key: "1", date: "6 October 2026", title: "Seal attached to the neck of the bottle", note: null },
    { key: "2", date: "6 October 2026", title: "Pass created", note: null },
  ]);
  assert.deepEqual(titles([event({ type: EventType.SEAL_ATTACH, payload: { kind: SealKind.BOX } })]), ["Seal attached to the carton"]);
  assert.deepEqual(titles([event({ type: EventType.SEAL_ATTACH, payload: { kindName: "BOX" } })]), ["Seal attached to the carton"]);
});

test("a correction is a line of its own, on its day", () => {
  const on = (ts: number) => passHistory([event({ id: 9 }), created, sealed], ts).lines.map((l) => [l.date, l.title]);
  const [checked, attached, made] = [["23 December 2026", "Seal checked"], ["6 October 2026", "Seal attached to the neck of the bottle"], ["6 October 2026", "Pass created"]];
  assert.deepEqual(on(SEALED_AT + 3600), [checked, ["6 October 2026", "Details corrected"], attached, made]);
  assert.deepEqual(on(daysLater(1)), [["24 December 2026", "Details corrected"], checked, attached, made]);
  assert.deepEqual(passHistory([], SEALED_AT).lines, [{ key: "corrected", date: "6 October 2026", title: "Details corrected", note: null }]);
  assert.equal(passHistory([sealed], null).lines.length, 1);
});

test("equal checks of one day are one line; another day or another kind of check is its own", () => {
  const many = Array.from({ length: 4 }, (_, i) => event({ id: 20 + i, ts: TAPPED_AT + i }));
  assert.deepEqual(titles(many), ["Seal checked 4 times"]);
  assert.deepEqual(titles(many.slice(0, 2)), ["Seal checked twice"]);
  assert.deepEqual(titles([...many.slice(0, 2), event({ id: 30, ts: daysLater(-1) })]), ["Seal checked twice", "Seal checked"]);
  const card = event({ id: 31, ts: TAPPED_AT + 9, purpose: "CHECK", payload: { tier: 2, purpose: "CHECK", indicators: { heat: 0, humidity: 1 } } });
  assert.deepEqual(titles([...many, card]), ["Heat and humidity checked by a visitor", "Seal checked 4 times"]);
});

test("what a check was for", () => {
  const scan = (payload: Record<string, unknown>) => titles([event({ payload })])[0];
  assert.equal(scan({ purpose: "BIRTH" }), "First check after sealing");
  assert.equal(scan({ tier: Tier.BIRTH }), "First check after sealing");
  assert.equal(scan({ purpose: "PRE_SHIP" }), "Seal checked before shipping");
  assert.equal(scan({ kind: "receipt" }), "Seal checked on arrival");
  // a card nobody could read was not read
  assert.equal(scan({ tier: 2, indicators: { heat: 3, humidity: 2 } }), "Seal checked");
});

test("a card that has turned says so, and never reads like a good one", () => {
  const line = (indicators: Record<string, number>, o = {}) => { const [l] = passHistory([event({ payload: { tier: 2, indicators }, ...o })]).lines; return [l.title, l.note]; };
  const by = "Heat and humidity checked by a visitor";
  assert.deepEqual(line({ heat: 0, humidity: 0, uv: 0 }), [by, null]);
  assert.deepEqual(line({ heat: 1, humidity: 0, uv: 3 }), [by, "Recorded: above 40 °C"]);
  assert.deepEqual(line({ heat: 1, humidity: 1, uv: 1 }), [by, "Recorded: above 40 °C, above 60 % humidity, UV light"]);
  // a field nobody could read isn't named
  assert.deepEqual(line({ heat: 2, humidity: 1 }, { status: "pending" }), ["Humidity checked by a visitor", "Not confirmed yet. Recorded: above 60 % humidity"]);
  assert.deepEqual(line({ heat: 0, humidity: 3 }), ["Heat checked by a visitor", null]);
  // two checks of one day with different readings stay two lines
  const heat = (id: number, code: number) => event({ id, ts: TAPPED_AT + id, payload: { tier: 2, indicators: { heat: code, humidity: 0 } } });
  assert.deepEqual(passHistory([heat(1, 0), heat(2, 1), heat(3, 1)]).lines.map((l) => [l.title, l.note]), [[`${by} twice`, "Recorded: above 40 °C"], [by, null]]);
});

test("a partner is named only once their own entry is confirmed; before that somebody merely claims it", () => {
  const byPartner = { scanBy: "PARTNER", actorLabel: "Atelier Nord", payload: { tier: 3, indicators: { heat: 0, humidity: 0 } } } as const;
  assert.deepEqual(titles([event({ ...byPartner })]), ["Heat and humidity checked by Atelier Nord"]);
  assert.deepEqual(titles([event({ ...byPartner, actorLabel: null })]), ["Heat and humidity checked by a partner"]);
  assert.deepEqual(passHistory([event({ ...byPartner, status: "pending" })]).lines.map((l) => [l.title, l.note]), [["Heat and humidity checked by a visitor", "Not confirmed yet"]]);
});

test("attempts that failed and the orders of the wallet market are no part of the history", () => {
  const orders = [EventType.LIST, EventType.RESERVE, EventType.SHIP, EventType.RECEIVE, EventType.RELEASE, EventType.DISPUTE];
  assert.deepEqual(titles([event({ status: "failed" }), ...orders.map((type, i) => event({ id: 50 + i, type }))]), []);
});

test("made-up entries of the demo data say so", () => {
  assert.equal(passHistory([event({ payload: { seed: true } })]).lines[0].note, "Example entry");
  assert.equal(passHistory([event({ payload: { seed: "true" } })]).lines[0].note, null);
});

test("reports anybody can send stay reports, and they can't bury the history", () => {
  const reports = Array.from({ length: 10 }, (_, i) => event({ id: 100 + i, ts: daysLater(-i), type: EventType.SEAL_DEAD, status: "reported" }));
  const { lines, olderReports } = passHistory([sealed, ...reports]);
  assert.equal(lines.filter((l) => l.title === "A visitor reported that the seal doesn't answer" && l.note === "Not checked yet").length, MAX_REPORTS_SHOWN);
  assert.equal(olderReports, 10 - MAX_REPORTS_SHOWN);
  assert.ok(lines.some((l) => l.title.startsWith("Seal attached")));
  assert.equal(passHistory([reports[0]]).olderReports, 0);
  assert.deepEqual(titles([event({ type: EventType.SEAL_DEAD })]), ["Seal taken out of use, pass closed"]);
});

test("an open report: nothing has answered from that seal since", () => {
  const report = event({ id: 60, type: EventType.SEAL_DEAD, status: "reported", ts: TAPPED_AT });
  assert.equal(hasOpenReport([report]), true);
  assert.equal(hasOpenReport([report, event({ id: 61, ts: TAPPED_AT + 60 })]), false, "the same seal answered later");
  assert.equal(hasOpenReport([report, event({ id: 61, ts: TAPPED_AT - 60 })]), true, "it answered before the report");
  assert.equal(hasOpenReport([report, event({ id: 61, ts: TAPPED_AT + 60, sealUidHash: "0x" + "33".repeat(32) })]), true, "the bottle's other seal answered");
  assert.equal(hasOpenReport([event({ id: 9 })]), false);
});

test("a report the seal has answered since says so, in the same cases", () => {
  const report = event({ id: 60, type: EventType.SEAL_DEAD, status: "reported", ts: TAPPED_AT });
  const note = (check: Parameters<typeof event>[0]) => passHistory([report, event({ id: 61, ...check })]).lines.find((l) => l.key === "60")?.note;
  assert.equal(note({ ts: TAPPED_AT + 60 }), "It has answered since");
  assert.equal(note({ ts: TAPPED_AT - 60 }), "Not checked yet");
  assert.equal(note({ ts: TAPPED_AT + 60, sealUidHash: "0x" + "33".repeat(32) }), "Not checked yet");
  assert.equal(note({ ts: TAPPED_AT + 60, status: "pending" }), "Not checked yet");
});

test("a report about a seal we have taken out of use is settled, whichever came first", () => {
  const seal = "0x" + "11".repeat(32), other = "0x" + "33".repeat(32);
  const report = event({ id: 60, type: EventType.SEAL_DEAD, status: "reported", ts: TAPPED_AT, sealUidHash: seal });
  const taken = (ts: number, o = {}) => event({ id: 61, type: EventType.SEAL_DEAD, ts, sealUidHash: seal, ...o });
  const note = (events: Parameters<typeof passHistory>[0]) => passHistory(events).lines.find((l) => l.key === "60")?.note;
  for (const ts of [TAPPED_AT + 60, TAPPED_AT - 60]) {
    assert.equal(hasOpenReport([report, taken(ts)]), false);
    assert.equal(note([report, taken(ts)]), null);
  }
  for (const still of [taken(TAPPED_AT + 60, { sealUidHash: other }), taken(TAPPED_AT + 60, { status: "pending" })]) {
    assert.equal(hasOpenReport([report, still]), true);
    assert.equal(note([report, still]), "Not checked yet");
  }
});

test("last checked: the newest confirmed check, null while there is none", () => {
  assert.equal(lastChecked([created, sealed]), null);
  assert.equal(lastChecked([event({ ts: 10 }), event({ ts: 30 }), event({ ts: 20 }), event({ ts: 90, status: "pending" })]), 30);
});

test("who sealed it comes from our own entry only", () => {
  assert.equal(sealedBy([created, sealed]), "FlaconVault");
  assert.equal(sealedBy([event({ type: EventType.SEAL_ATTACH, ts: SEALED_AT, actorLabel: "Somebody", status: "pending" })]), null);
  assert.equal(sealedBy([event({ type: EventType.SEAL_ATTACH, actorLabel: null })]), null);
  assert.equal(sealedBy([]), null);
});
