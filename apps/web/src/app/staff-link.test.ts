/** With STAFF_URL set: how a member of our staff gets from a seal without a pass to the page where the bottle is sealed. */
import "@/test/staff-on";
import "@/test/program-id";
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import { CONTACT_URL } from "@/lib/links";
import { FRESH_S } from "@/lib/seal-result";
import { SERIAL, TAPPED_AT, daysLater, pass, tap } from "@/test/samples";
import { draw, verifier } from "@/test/render";
import SealCheckPage from "./t/page";

const START = "Seal a bottle (staff only)", GO_ON = "Carry on sealing (staff only)";
const linksOf = async (t: TestContext, o: Parameters<typeof tap>[0], { k = "a+b/c&d", now = TAPPED_AT + 3 } = {}) => {
  t.mock.restoreAll();
  t.mock.timers.reset();
  t.mock.timers.enable({ apis: ["Date"], now: now * 1000 });
  verifier(t, { "/api/tap/31": tap(o), [`/api/passport/${SERIAL}`]: pass() });
  return draw(await SealCheckPage({ searchParams: Promise.resolve(k ? { tap: "31", k } : { tap: "31" }) })).links;
};
const free = { verdict: "UNREGISTERED", serial: null, record: null };
const TO = "https://market.test/staff/seal?tap=31&k=a%2Bb%2Fc%26d";

test("a seal without a pass: the staff's button comes second, and takes the tap along unchanged", async (t) => {
  const links = await linksOf(t, free);
  assert.deepEqual(Object.entries(links), [["Contact FlaconVault", CONTACT_URL], [START, TO]]);
  assert.equal(new URL(links[START]).searchParams.get("k"), "a+b/c&d");
});

test("while the bottle is being sealed, the staff's button comes first", async (t) => {
  assert.deepEqual(Object.entries(await linksOf(t, { ...free, sealing: "open" })), [[GO_ON, TO], ["Contact FlaconVault", CONTACT_URL]]);
});

test("nowhere else: not without the tap's token, not after three minutes, not once there is a pass, not on any other result", async (t) => {
  const none = async (o: Parameters<typeof tap>[0], how = {}) => {
    const links = await linksOf(t, o, how);
    assert.ok(Object.keys(links).length > 0 && !(START in links) && !(GO_ON in links), JSON.stringify([o, how, links]));
  };
  for (const sealing of [null, "open"] as const) {
    await none({ ...free, sealing }, { k: "" });
    await none({ ...free, sealing }, { now: TAPPED_AT + FRESH_S + 1 });
    await none({ ...free, sealing }, { now: daysLater(2) });
  }
  await none({ ...free, sealing: "done" });
  for (const verdict of ["VALID", "REPLAY", "INVALID", "NO_RESPONSE"]) await none({ verdict });
});
