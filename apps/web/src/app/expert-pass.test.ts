/** The pass page with NEXT_PUBLIC_EXPERT_PAGES on: the copy that a pass from the test phase has on Solana. */
import "@/test/expert-on";
import "@/test/program-id";
import { test } from "node:test";
import assert from "node:assert/strict";
import { SERIAL, pass } from "@/test/samples";
import { draw, verifier } from "@/test/render";
import PassPage from "./p/[serial]/page";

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
