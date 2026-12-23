/** The pages a visitor sees after a tap, drawn the way the server draws them, with the switch for the expert pages off. */
import "@/test/program-id";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { createElement, type ReactNode } from "react";
import { EventType } from "@flaconvault/proof";
import type { Passport } from "@/lib/api";
import { LoadAgain } from "@/components/result-page";
import { FreshUntil } from "@/components/fresh-until";
import { GatePage, TapGate } from "@/components/tap-gate";
import { CONTACT_URL, SEAL_EXPLAINED_URL } from "@/lib/links";
import { BUSY, DOWN, NOT_LOADED, PASS_NOT_LOADED, SAVED_TODAY, TAP_TWICE } from "@/lib/seal-texts";
import { OLD_RECORD, SERIAL, TAPPED_AT, daysLater, event, pass, tap } from "@/test/samples";
import { asElement, draw, verifier } from "@/test/render";
import HomePage from "./page";
import NotFound from "./not-found";
import PassNotFound from "./p/[serial]/not-found";
import PassPage from "./p/[serial]/page";
import PrivacyPage from "./privacy/page";
import SealCheckPage from "./t/page";

const PASS_PATH = `/api/passport/${SERIAL}`;
const sealCheck = (q: Record<string, string | string[]>) => SealCheckPage({ searchParams: Promise.resolve(q) });
const passPage = (serial = SERIAL) => PassPage({ params: Promise.resolve({ serial }) });
/** Nothing here may need or name a chain: these pages work without one. */
const CHAIN = /solana|blockchain|on[- ]chain|wallet|\btokens?\b|\bNFTs?\b|crypto|devnet|relay|public record/i;
const at = (ts: number) => ({ apis: ["Date" as const], now: ts * 1000 });

test("a fresh genuine tap: seal genuine, what it is on, the pass as the one button, and that it was saved", async (t) => {
  t.mock.timers.enable(at(TAPPED_AT + 3));
  verifier(t, { "/api/tap/31": tap(), [PASS_PATH]: pass() });
  const page = await sealCheck({ tap: "31", k: "tok" });
  const { text, links } = draw(page);
  assert.match(text, /^Seal genuine If you have just held your phone to this seal, it is one of ours\. That doesn't show what is in the bottle or whether it has been opened\./);
  assert.match(text, /Belongs on Tom Ford, Rose d'Amalfi 100 ml Attached Neck of the bottle, 6 October 2026 Pass number SN-2026-000006/);
  assert.ok(text.includes(TAP_TWICE), "what a second tap can show");
  assert.doesNotMatch(TAP_TWICE, /to be sure/i, "and it promises no more than that");
  assert.ok(text.includes(SAVED_TODAY));
  assert.match(text, /How this was checked .*Reading number 18\./);
  assert.deepEqual(links, { "See the bottle's pass": `/p/${SERIAL}`, "What is stored": "/privacy" }, "no way to the pages that are switched off");
  assert.doesNotMatch(text, CHAIN);
  // the page changes by itself after three minutes, and it writes nothing into the browser
  const [remembered, shown] = asElement(page).props.children as ReactNode[];
  assert.equal(remembered, false);
  assert.equal(asElement(shown).type, FreshUntil);
  assert.equal(asElement(shown).props.seconds, 177);
  assert.match(draw(asElement(shown).props.later as ReactNode).text, /^Result from 23 December 2026, 14:02 .*Result then Seal genuine/);
});

test("the older service's answer works too: during a release both versions meet", async (t) => {
  t.mock.timers.enable(at(TAPPED_AT + 3));
  verifier(t, { "/api/tap/31": tap({ record: OLD_RECORD }), [PASS_PATH]: pass() });
  const { text } = draw(await sealCheck({ tap: "31" }));
  assert.ok(text.startsWith("Seal genuine") && text.includes(SAVED_TODAY));
  assert.doesNotMatch(text, CHAIN);
});

test("nothing saved, nothing claimed", async (t) => {
  t.mock.timers.enable(at(TAPPED_AT + 3));
  verifier(t, { "/api/tap/31": tap({ record: null }), [PASS_PATH]: pass() });
  const { text } = draw(await sealCheck({ tap: "31" }));
  assert.ok(text.startsWith("Seal genuine") && !text.includes("history"));
});

test("a result opened days later says when the check was", async (t) => {
  t.mock.timers.enable(at(daysLater(5)));
  verifier(t, { "/api/tap/31": tap(), [PASS_PATH]: pass() });
  const { text, html } = draw(await sealCheck({ tap: "31" }));
  assert.match(text, /^Result from 23 December 2026, 14:02 This page shows an earlier check, not a new one\./);
  assert.match(text, /Result then Seal genuine/);
  assert.match(html, /<time dateTime="2026-12-23T13:02:00\.000Z">/);
  assert.ok(!text.includes(SAVED_TODAY) && !text.includes(TAP_TWICE));
});

test("a repeated or foreign link: no pass is looked up, no bottle named, no way to a pass", async (t) => {
  t.mock.timers.enable(at(TAPPED_AT + 3));
  for (const [verdict, title, link] of [
    ["REPLAY", "This is not a new tap", { "How the seal works": SEAL_EXPLAINED_URL }],
    ["INVALID", "Seal not recognised", { "How the seal works": SEAL_EXPLAINED_URL }],
    ["UNREGISTERED", "This seal has no pass", { "Contact FlaconVault": CONTACT_URL }],
  ] as const) {
    const asked = verifier(t, { "/api/tap/31": tap({ verdict, record: null, uid: verdict === "UNREGISTERED" ? "04AABBCCDDEEFF" : null }), [PASS_PATH]: pass() });
    const { text, links } = draw(await sealCheck({ tap: "31" }));
    assert.ok(text.startsWith(title), text);
    assert.deepEqual(links, link);
    assert.deepEqual(asked, ["/api/tap/31"], `${verdict}: only the tap itself`);
    assert.doesNotMatch(text, /Tom Ford|SN-2026|04AABB/, "neither the bottle nor the chip's number");
    assert.doesNotMatch(text, CHAIN);
    t.mock.restoreAll();
  }
});

test("a bottle that is being sealed, and one that has its pass by now: nothing about the bottle, the chip or the staff", async (t) => {
  t.mock.timers.enable(at(TAPPED_AT + 3));
  for (const [sealing, title, link] of [
    ["open", "Sealing not finished This seal is being put on a bottle and has no pass yet.", { "Contact FlaconVault": CONTACT_URL }],
    ["done", "This seal has a pass now Hold your phone to the seal again to check it.", { "How the seal works": SEAL_EXPLAINED_URL }],
  ] as const) {
    const asked = verifier(t, { "/api/tap/31": tap({ verdict: "UNREGISTERED", serial: null, record: null, sealing }), [PASS_PATH]: pass() });
    // without STAFF_URL there is no way in for the staff, although the address has the tap's token (app/staff-link.test.ts)
    const { text, links, html } = draw(await sealCheck({ tap: "31", k: "tok" }));
    assert.ok(text.startsWith(title), text);
    assert.deepEqual([links, asked], [link, ["/api/tap/31"]]);
    assert.doesNotMatch(html, /staff|bg-ok|text-ok/i);
    assert.doesNotMatch(text, CHAIN);
    t.mock.restoreAll();
  }
});

test("a link that no chip of ours made: the warning, although nothing is stored that could be shown", async (t) => {
  const asked = verifier(t, {});
  const { text, links } = draw(await sealCheck({ error: "not_recognised", picc_data: "AA", uid: "1234567" }));
  assert.match(text, /^Seal not recognised We can't match this link to a FlaconVault seal\. .*If this page comes back, don't rely on the seal\./);
  assert.deepEqual(links, { "How the seal works": SEAL_EXPLAINED_URL });
  assert.doesNotMatch(text, /1234567|null|undefined/);
  assert.deepEqual(asked, []);
});

test("a closed pass that doesn't load must not look like an open one: no verdict, and the same result again", async (t) => {
  t.mock.timers.enable(at(TAPPED_AT + 3));
  for (const missing of [{ [PASS_PATH]: null }, {}]) {
    verifier(t, { "/api/tap/31": tap(), ...missing });
    const page = asElement(await sealCheck({ tap: "31", k: "tok" }));
    assert.equal(page.type, LoadAgain);
    assert.deepEqual([page.props.message, page.props.href], [NOT_LOADED, "/t?tap=31&k=tok"]);
    t.mock.restoreAll();
  }
});

test("a number somebody typed into an unrecognised link is not repeated on our page", async (t) => {
  verifier(t, { "/api/tap/31": tap({ verdict: "INVALID", counter: 1234567, record: null, serial: null }) });
  assert.doesNotMatch(draw(await sealCheck({ tap: "31" })).text, /1234567/);
});

test("too many checks: the tap is unused, so the same link is offered again, with the seal's parameters only", async () => {
  const again = asElement(await sealCheck({ error: "busy", uid: "04A1", ctr: "00000F", cmac: "5B5B", next: "https://evil.example", tap: "9" }));
  assert.equal(again.type, LoadAgain);
  assert.equal(again.props.message, BUSY);
  assert.equal(again.props.href, "/t?uid=04A1&ctr=00000F&cmac=5B5B");
  const encrypted = asElement(await sealCheck({ error: "busy", picc_data: "AA+/", cmac: "BB", enc: "CC" }));
  assert.equal(encrypted.props.href, "/t?cmac=BB&picc_data=AA%2B%2F&enc=CC");
});

test("a check that broke off asks for a new tap, because this one may be used", async () => {
  const { text, links } = draw(await sealCheck({ error: "failed", uid: "04A1", ctr: "00000F", cmac: "5B5B" }));
  assert.match(text, /^The check didn't finish This says nothing about the bottle\. Hold your phone to the seal again\./);
  assert.deepEqual(links, {}, "no link that would check the used tap again");
});

test("the service can't be reached: nothing is said about the bottle, and the button loads the same result", async (t) => {
  verifier(t, { "/api/tap/12": null });
  const page = asElement(await sealCheck({ tap: "12", k: "a b" }));
  assert.equal(page.type, LoadAgain);
  assert.equal(page.props.message, NOT_LOADED);
  assert.equal(page.props.href, "/t?tap=12&k=a%20b");
  assert.match(NOT_LOADED.text, /^This says nothing about the bottle\./);
});

test("a result word this page doesn't know is shown as 'didn't load', never as a verdict", async (t) => {
  verifier(t, { "/api/tap/31": tap({ verdict: "SOMETHING_NEW" }) });
  assert.equal(asElement(await sealCheck({ tap: "31" })).props.message, NOT_LOADED);
});

test("no tap, an unknown tap, half a link: the page explains how to tap", async (t) => {
  verifier(t, {});
  for (const q of [{}, { tap: "999" }, { uid: "04A1", ctr: "00000F" }, { error: "busy" }] as Array<Record<string, string>>) {
    const page = asElement(await sealCheck(q));
    // the explanation is an async server component of its own
    const { text } = draw(await (page.type as () => Promise<ReactNode>)());
    assert.match(text, /^Hold your phone to the seal .*iPhone XS or newer.*Android.*Old or incomplete links also lead here\./, JSON.stringify(q));
  }
});

test("a parameter given twice counts once", async (t) => {
  t.mock.timers.enable(at(TAPPED_AT + 3));
  const asked = verifier(t, { "/api/tap/31": tap(), [PASS_PATH]: pass() });
  assert.ok(draw(await sealCheck({ tap: ["31", "32"] })).text.startsWith("Seal genuine"));
  assert.equal(asked[0], "/api/tap/31");
  const gate = asElement(await sealCheck({ uid: ["04a1", "x"], ctr: "00002a", cmac: "0011" }));
  assert.equal(gate.type, TapGate);
  assert.deepEqual(gate.props.params, { uid: "04a1", ctr: "00002a", cmac: "0011" });
  const encrypted = asElement(await sealCheck({ picc_data: "AA", cmac: "BB" }));
  assert.deepEqual([gate.props.handOver, encrypted.props.handOver], [false, false], "no condition check can take the tap: that page is switched off");
});

test("while the seal is checked, and when the service is down before the check", () => {
  // the first paint, as the server sends it
  const { text } = draw(createElement(TapGate, { params: { uid: "04a1", ctr: "00002a", cmac: "0011" }, handOver: false }));
  assert.match(text, /^Checking the seal This takes a few seconds\./);
  const down = draw(createElement(GatePage, { state: "down" }));
  assert.ok(down.text.startsWith(`${DOWN.title} This says nothing about the bottle. Your tap hasn't been used yet, so you can try again from this page.`), down.text);
  assert.ok(down.text.endsWith("Check the seal again") && down.html.includes('role="alert"'));
  // which of the two follows is decided in the browser, so that is read on the source: only an answer lets the tap go on
  assert.match(readFileSync(resolve(__dirname, "../components/tap-gate.tsx"), "utf8"),
    /verifierReady\(PUBLIC_VERIFY_URL\)\.then\(\(ok\) => \{\s*if \(!alive\) return;\s*if \(ok\) window\.location\.replace\(action\.url\);\s*else setState\("down"\);\s*\}\);/);
});

// ---- the pass ----------------------------------------------------------------------------------------------------

test("the pass: who sealed the bottle, when, what happened since; no chain, no owner, no promise about the perfume", async (t) => {
  verifier(t, { [PASS_PATH]: pass() });
  const { text, links } = draw(await passPage());
  assert.match(text, /^Pass SN-2026-000006 Tom Ford Rose d'Amalfi 100 ml Seal in use This page doesn't show whether the bottle has been opened\. It doesn't check the seal either\. Hold your phone to the seal: the page that opens must say "Seal genuine"\. Sealed by/);
  assert.match(text, /Sealed by FlaconVault Sealed on 6 October 2026 Batch code 19C01 Seal last checked 23 December 2026/);
  assert.match(text, /History .*Seal checked 23 December 2026 Seal attached to the neck of the bottle 6 October 2026 Pass created 6 October 2026/);
  assert.match(text, /Anyone can read this page\. It doesn't name the owner\.$/);
  assert.deepEqual(links, {});
  assert.doesNotMatch(text, CHAIN);
  assert.doesNotMatch(text, /example/i);
});

test("a pass made by sealing: concentration and size, and the day of a correction", async (t) => {
  verifier(t, { [PASS_PATH]: pass({ name: "Rose d'Amalfi", concentration: "EDP", volumeMl: 100, batch: null, correctedAt: daysLater(-1), testPhase: false }) });
  const { text } = draw(await passPage());
  assert.match(text, /Sealed on 6 October 2026 Concentration EDP Size 100 ml Seal last checked/);
  assert.match(text, /Seal checked 23 December 2026 Details corrected 22 December 2026 Seal attached/);
  assert.doesNotMatch(text, /Batch code|test phase/);
});

test("a pass that has a copy on Solana doesn't mention it here: that belongs to the expert pages", async (t) => {
  verifier(t, { [PASS_PATH]: pass({ asset: "11111111111111111111111111111111" }) });
  const { text, html } = draw(await passPage());
  assert.match(text, /How this record is kept FlaconVault keeps this record\. The seal is checked with a key only we hold, so nobody else can repeat that step\. Anyone can read this page\./);
  assert.doesNotMatch(html, CHAIN);
  assert.doesNotMatch(html, /Compare/);
});

test("the pass never shows green: this page has checked no seal", async (t) => {
  verifier(t, { [PASS_PATH]: pass() });
  assert.doesNotMatch(draw(await passPage()).html, /bg-ok|text-ok/);
});

test("a closed pass, a pass without a seal, a sample, an open report each say so", async (t) => {
  const page = async (o: Partial<Passport>) => { t.mock.restoreAll(); verifier(t, { [PASS_PATH]: pass(o) }); return draw(await passPage()).text; };
  assert.match(await page({ void: true }), /Pass closed/);
  for (const o of [{ void: true }, { seals: [] }, { example: true }]) assert.doesNotMatch(await page(o), /Seal genuine/, "no seal to hold a phone to, or not one that should answer");
  assert.match(await page({ void: true, sealStatus: "NO_RESPONSE" }), /Seal out of use, pass closed/);
  const bare = await page({ seals: [], events: [] });
  assert.match(bare, /No seal attached yet/);
  assert.match(bare, /Seal last checked Not yet/);
  assert.match(bare, /Nothing has been recorded yet\./);
  assert.match(await page({ testPhase: true }), /This pass is from our test phase\. This page doesn't show/);
  assert.match(await page({ example: true, testPhase: true }), /Seal in use This is an example pass, not a real bottle\. This page doesn't show/);
  assert.match(await page({ events: [event({ type: EventType.SEAL_DEAD, status: "reported" })] }), /There is an unchecked report about this seal\./);
  // an entry whose maker our record doesn't name gives no "Sealed by" row, never the issuer's label in its place
  assert.doesNotMatch(await page({ events: [event({})], issuerLabel: "Some Shop" }), /Sealed by|Some Shop/);
});

test("two seals on one bottle are listed one by one", async (t) => {
  const neck = pass().seals[0];
  verifier(t, { [PASS_PATH]: pass({ seals: [neck, { ...neck, uidHash: "0x" + "44".repeat(32), kind: 0, dead: true }] }) });
  assert.match(draw(await passPage()).text, /Seals on this bottle Neck of the bottle Attached 6 October 2026, in use Carton Attached 6 October 2026, out of use/);
});

test("a pass that can't be loaded is not a pass that doesn't exist", async (t) => {
  verifier(t, { [PASS_PATH]: null });
  const page = asElement(await passPage());
  assert.equal(page.type, LoadAgain);
  assert.equal(page.props.message, PASS_NOT_LOADED);
  assert.equal(page.props.href, `/p/${SERIAL}`);
  t.mock.restoreAll();
  verifier(t, {});
  await assert.rejects(passPage(), (e: { digest?: string }) => e.digest === "NEXT_HTTP_ERROR_FALLBACK;404");
});

// ---- the pages around them ---------------------------------------------------------------------------------------

test("home and 'not found' help somebody who has no tap", () => {
  for (const page of [HomePage(), NotFound(), PassNotFound()]) {
    const { text, links } = draw(page);
    assert.match(text, /seal/);
    assert.deepEqual(links, { "How the seal works": SEAL_EXPLAINED_URL });
    assert.doesNotMatch(text, CHAIN);
  }
});

test("privacy: what a tap stores, and that the copies from the test phase can't be deleted", () => {
  const { text, links } = draw(PrivacyPage());
  assert.match(text, /No account, no cookies, no analytics and no advertising\. A seal check stores that a seal was read, and when\. It doesn't store who read it\./);
  assert.match(text, /The seal's link carries the chip's number, a reading number and a one-time code\. Our service checks them and stores them with the result, the pass number and the time\./);
  assert.match(text, /The public data behind that page also has the exact time and the reading number\./);
  assert.match(text, /some checks were also copied to Solana's test network, a public blockchain\./);
  assert.match(text, /We no longer make these copies\. Nobody can delete the ones made before, and neither can we\./);
  assert.match(text, /The country can be worked out from the copy\./);
  assert.match(text, /In your browser we store nothing\./);
  assert.match(text, /an encrypted copy of it can also be stored at Backblaze, in Amsterdam\. Only we can open it\. It is deleted after 70 days\./);
  assert.equal(links["Our main privacy page"], "https://flaconvault.com/privacy");
  assert.match(text, /FlaconVault is responsible for your data\. .* Before the store opens, it will also have our address\./);
  assert.equal(links["contact FlaconVault"], CONTACT_URL);
  // the expert part is about pages that are switched off here
  assert.doesNotMatch(text, /Arweave through the Irys network|WalletConnect|fv\./);
});

test("privacy says only what the service's code does (drift guard over apps/verify/fv)", () => {
  const fv = (file: string) => readFileSync(resolve(__dirname, "../../../verify/fv", file), "utf8");
  // "A link we don't recognise is deleted after about a day."
  assert.match(fv("routes_tag.py"), /^INVALID_TAP_RETENTION_S = 24 \* 3600$/m);
  assert.match(fv("db.py"), /DELETE FROM taps WHERE verdict='INVALID' AND ts<\?/);
  // "We no longer make these copies": a scan is copied only for a pass that somebody has switched to it
  assert.match(fv("schema.sql"), /chain_copy\s+INTEGER NOT NULL DEFAULT 0/);
  assert.match(fv("relayer.py"), /return bool\(p\) and bool\(p\["chain_copy"\]\) and /);
  // every cycle of the loop forgets the addresses that nothing is held back for any more
  assert.match(draw(PrivacyPage()).text, /keeps IP addresses in its memory for a few minutes\. It doesn't write them to its database\./);
  assert.match(fv("main.py"), /while True:\s*forget_idle\(app\)/);
  assert.match(fv("config.py"), /reconcile_interval_s: int = 60\b/);
});
