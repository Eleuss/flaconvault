"use client";
import { useState } from "react";
import { CLUSTER } from "@/lib/config";
import { addrUrl, liveCheckVerdict } from "@/lib/format";

/**
 * About the copy that a pass from the test phase has on Solana, and a button that compares its grade and the number of
 * copied checks with our record. The button makes the visitor's browser ask a Solana server, so this is a part of the
 * expert pages (NEXT_PUBLIC_EXPERT_PAGES).
 */
export function ChainCopy({ serialHash, grade, copiedScans }: { serialHash: string; grade: number; copiedScans?: number | null }) {
  const [state, setState] = useState<"idle" | "loading" | "failed" | { address: string; text: string }>("idle");
  const compare = async () => {
    setState("loading");
    try {
      const { readChainCopy } = await import("@/lib/chain-copy");
      const { address, copy } = await readChainCopy(serialHash);
      setState({ address, text: copy ? liveCheckVerdict(copy, { grade, onChainScanCount: copiedScans }).text : "There is no copy at the address of this pass." });
    } catch (e) {
      console.error("[chain copy]", e);
      setState("failed");
    }
  };
  return (
    <div>
      <p>A copy of this pass was made on {CLUSTER === "mainnet" ? "Solana" : "Solana's test network"}. New checks are no longer copied.</p>
      <button onClick={compare} disabled={state === "loading"} className="btn-outline btn-sm mt-3">{state === "loading" ? "Comparing…" : "Compare the copy with our record"}</button>
      <p className="mt-2" role="status">
        {state === "failed" && "The copy didn't load. Try again in a moment."}
        {typeof state === "object" && <>{state.text} <a href={addrUrl(state.address)} target="_blank" rel="noreferrer" className="link">See it in the Solana explorer</a></>}
      </p>
    </div>
  );
}
