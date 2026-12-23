import { test } from "node:test";
import assert from "node:assert/strict";
import { LoadAgain } from "@/components/result-page";
import { draw } from "@/test/render";
import { BUSY, NOT_LOADED, PASS_NOT_LOADED } from "./seal-texts";
import { retryBoundary } from "./retry";

test("'Load again' is a full page load, not a cached client navigation (S2)", () => {
  for (const [message, href] of [[PASS_NOT_LOADED, "/p/SN-2026-000001"], [NOT_LOADED, "/t?tap=12&k=abc"], [BUSY, "/t?uid=04A1&ctr=00000F&cmac=5B"]] as const) {
    const page = LoadAgain({ message, href });
    // a full page load always reaches the server; a next/link <Link> could bring back a copy of this very page
    const button = (page.props as { children: { type: unknown; props: { href: string } } }).children;
    assert.equal(button.type, "a", "a plain <a>, never next/link");
    assert.deepEqual(draw(page).links, { [message.button!]: href });
  }
});

test("an error boundary's retry refetches the server payload, then resets, in one transition", () => {
  const calls: string[] = [];
  let inTransition = false;
  const start = (fn: () => void) => { inTransition = true; fn(); inTransition = false; calls.push("transition-end"); };
  const router = { refresh: () => calls.push(`refresh${inTransition ? "@t" : ""}`) };
  retryBoundary(router, () => calls.push(`reset${inTransition ? "@t" : ""}`), start);
  assert.deepEqual(calls, ["refresh@t", "reset@t", "transition-end"]);
  // the default uses React's startTransition (runs synchronously outside a render)
  const seen: string[] = [];
  retryBoundary({ refresh: () => seen.push("refresh") }, () => seen.push("reset"));
  assert.deepEqual(seen, ["refresh", "reset"]);
});
