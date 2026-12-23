/** With NEXT_PUBLIC_EXPERT_PAGES on: the copy a pass from the test phase has on Solana, and the way to the condition check. */
import "@/test/expert-on";
import "@/test/program-id";
import { test } from "node:test";
import assert from "node:assert/strict";
import { SERIAL, TAPPED_AT, pass, tap } from "@/test/samples";
import { draw, verifier } from "@/test/render";
import PassPage from "./p/[serial]/page";
import SealCheckPage from "./t/page";

const textOf = async (t: Parameters<typeof verifier>[0], asset: string | null) => {
  t.mock.restoreAll();
  verifier(t, { [`/api/passport/${SERIAL}`]: pass({ asset }) });
  return draw(await PassPage({ params: Promise.resolve({ serial: SERIAL }) })).text;
};

test("the copy is named where there is one, with a button to compare it, and nowhere else", async (t) => {
  assert.match(await textOf(t, "11111111111111111111111111111111"),
    /How this record is kept FlaconVault keeps this record\. .* A copy of this pass was made on Solana's test network\. New checks are no longer copied\. Compare the copy with our record/);
  assert.doesNotMatch(await textOf(t, null), /Solana|copy/);
});

test("a genuine result leads to the condition check, except on a closed pass", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: (TAPPED_AT + 3) * 1000 });
  const wayFrom = async (o: Parameters<typeof pass>[0]) => {
    t.mock.restoreAll();
    verifier(t, { "/api/tap/31": tap(), [`/api/passport/${SERIAL}`]: pass(o) });
    return draw(await SealCheckPage({ searchParams: Promise.resolve({ tap: "31", k: "tok" }) })).links["Check the bottle's condition"];
  };
  assert.equal(await wayFrom({}), "/scan?adopt=31&k=tok");
  assert.equal(await wayFrom({ void: true }), undefined);
});
