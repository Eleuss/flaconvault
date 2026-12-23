"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { PUBLIC_VERIFY_URL } from "@/lib/config";
import { scanSession, tapGateAction, tapHandoff, verifierReady } from "@/lib/handoff";
import { CHECKING, DOWN, HANDED_AWAY, HANDED_BACK, NEEDS_JAVASCRIPT } from "@/lib/seal-texts";
import type { TagParams } from "@/lib/verify-api";
import { ResultPage } from "./result-page";

/**
 * A seal's link has just been opened: send the tap to the verifier, which checks it, saves it and comes back to
 * /t?tap=<id> with the result.
 *
 * Only after the verifier's /health answered `ok` within 2 s (lib/handoff.ts verifierReady). Otherwise the page says that
 * the check isn't available, instead of leaving the phone on the host's error page. The tap has not been used then, so
 * the button loads this very address and checks the same tap.
 *
 * `handOver` (expert pages on): a condition check that runs in this browser takes the tap instead. If this tab started
 * it (iPhone Safari loads the seal's link into the same tab), go back to it with its tier, role and site. If it runs in
 * another tab (Android opens a new one), stay here and say where to go: a second /scan on the same session would only
 * fail as expired.
 */
export function TapGate({ params, handOver }: { params: TagParams; handOver: boolean }) {
  const [state, setState] = useState<GateState>("checking");
  useEffect(() => {
    let alive = true;
    const session = handOver ? scanSession.active() : null;
    const action = tapGateAction(params, session, session ? scanSession.ownedHere(session) : false, PUBLIC_VERIFY_URL);
    if (action.kind === "verify") {
      verifierReady(PUBLIC_VERIFY_URL).then((ok) => {
        if (!alive) return;
        if (ok) window.location.replace(action.url);
        else setState("down");
      });
      return () => { alive = false; };
    }
    tapHandoff.set(params);
    const { back } = action;
    setState({ back });
    if (!back) return;
    const id = setTimeout(() => window.location.replace(back), 1500);
    return () => clearTimeout(id);
  }, [params, handOver]);
  return <GatePage state={state} />;
}

type GateState = "checking" | "down" | { back: string | null };

/** What the phone shows until the tap has gone on. */
export function GatePage({ state }: { state: GateState }) {
  if (state === "down") {
    return <ResultPage {...DOWN} role="alert"><button onClick={() => window.location.reload()} className="btn w-full">{DOWN.button}</button></ResultPage>;
  }
  if (state !== "checking") {
    return state.back
      ? <ResultPage {...HANDED_BACK} role="status"><Link href={state.back} className="btn w-full">{HANDED_BACK.button}</Link></ResultPage>
      : <ResultPage {...HANDED_AWAY} role="status" />;
  }
  return <ResultPage {...CHECKING} role="status"><noscript>{NEEDS_JAVASCRIPT}</noscript></ResultPage>;
}

/** On the result page of a tap (expert pages on): remember the chip for /certify, which offers the last chip without a pass. */
export function RememberTap({ uid, serial, counter }: { uid: string | null; serial: string | null; counter: number | null }) {
  // a tap without a UID (registered seal) clears an older unregistered UID, so certify never offers a stale chip
  useEffect(() => { import("@/lib/handoff").then((m) => (uid ? m.lastTap.set({ uid: uid.toUpperCase(), serial, counter }) : m.lastTap.clear())); }, [uid, serial, counter]);
  return null;
}
