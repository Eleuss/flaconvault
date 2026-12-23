/** "Seal genuine" on a page that stays open: for three minutes by the phone's clock, counted once per result. */
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { createElement } from "react";
import { FreshUntil } from "@/components/fresh-until";
import { draw } from "@/test/render";
import { isOver, whenOver } from "./fresh";

const START = Date.UTC(2026, 11, 23, 13, 2);

/** A page to listen on and a clock. `wait`: time passes. `sleep`: time passes while the phone runs no timers. */
function phone(t: TestContext) {
  const g = globalThis as { document?: unknown; window?: unknown };
  const document = new EventTarget(), window = new EventTarget();
  Object.assign(g, { document, window });
  t.after(() => { delete g.document; delete g.window; });
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: START });
  return {
    wait: (seconds: number) => t.mock.timers.tick(seconds * 1000),
    sleep: (seconds: number) => t.mock.timers.setTime(Date.now() + seconds * 1000),
    wake: () => document.dispatchEvent(new Event("visibilitychange")),
    back: () => window.dispatchEvent(new Event("pageshow")),
  };
}

test("it ends when the time is up, not before", (t) => {
  const { wait } = phone(t);
  let over = 0;
  whenOver("a", 177, () => over++);
  assert.equal(over, 0);
  wait(176);
  assert.deepEqual([over, isOver("a")], [0, false]);
  wait(2);
  assert.deepEqual([over, isOver("a")], [1, true]);
});

test("a phone that slept through the end sees it when the page comes back", (t) => {
  const { sleep, wake, back } = phone(t);
  for (const [id, returns] of [["b", wake], ["c", back]] as const) {
    let over = 0;
    whenOver(id, 100, () => over++);
    sleep(99);
    returns();
    assert.equal(over, 0, id);
    sleep(2);
    assert.equal(over, 0, `${id}: no timer has run`);
    returns();
    assert.equal(over, 1, id);
  }
});

test("a phone whose clock is set back meanwhile still ends in time, and for good", (t) => {
  phone(t);
  t.mock.timers.reset();
  t.mock.timers.enable({ apis: ["setTimeout"] });           // timers don't follow the phone's clock
  let clock = START, over = 0;
  t.mock.method(Date, "now", () => clock);
  const pass = (seconds: number) => { clock += seconds * 1000; t.mock.timers.tick(seconds * 1000); };
  whenOver("g", 177, () => over++);
  pass(100);
  clock -= 3_600_000;
  pass(76);
  assert.equal(over, 0);
  pass(2);
  assert.deepEqual([over, isOver("g")], [1, true]);
});

test("the back button draws the page as it was at first; the time doesn't start anew", (t) => {
  const { wait } = phone(t);
  let over = 0;
  const stop = whenOver("d", 177, () => over++);
  wait(100);
  stop();                                     // the visitor goes on to the pass ...
  whenOver("d", 177, () => over++);           // ... and back again
  wait(78);
  assert.equal(over, 1);
  whenOver("d", 177, () => over++);
  assert.equal(over, 2, "opened once more after the end: over at once");
});

test("a page that was left stops listening", (t) => {
  const { wait, wake } = phone(t);
  let over = 0;
  whenOver("e", 10, () => over++)();
  wait(20);
  wake();
  assert.equal(over, 0);
});

test("the page shows the first text until then and the second from then on", (t) => {
  const { wait } = phone(t);
  const text = () => draw(createElement(FreshUntil, { id: "f", seconds: 5, now: "Seal genuine", later: "Result from" })).text;
  assert.equal(text(), "Seal genuine");
  whenOver("f", 5, () => {});
  assert.equal(text(), "Seal genuine");
  wait(6);
  assert.equal(text(), "Result from");
  // the effect runs only in a browser, so that one line is read on the source
  assert.match(readFileSync(resolve(__dirname, "../components/fresh-until.tsx"), "utf8"), /useEffect\(\(\) => whenOver\(id, seconds, \(\) => setOver\(true\)\), \[id, seconds\]\);\n  return over \? later : now;/);
});
