"use client";
import { useState } from "react";
import { addrUrl, liveCheckVerdict } from "@/lib/format";

/** For people who want to see for themselves: compares the copy of a pass on Solana with what this page shows. */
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
      <button onClick={compare} disabled={state === "loading"} className="btn-outline btn-sm">{state === "loading" ? "Comparing…" : "Compare the copy with this page"}</button>
      <p className="mt-2" role="status">
        {state === "failed" && "The copy didn't load. Try again in a moment."}
        {typeof state === "object" && <>{state.text} <a href={addrUrl(state.address)} target="_blank" rel="noreferrer" className="link">See it in the Solana explorer</a></>}
      </p>
    </div>
  );
}
