/**
 * What a stored tap means for the person who tapped: which page they get and its words. Pure, so the tests can read every
 * sentence. The rules: "genuine" is said about the seal only, never about the perfume, and only for a tap that has just
 * happened, on a seal in use, of a pass that is open.
 */
import { EventType, SealKind } from "@flaconvault/proof";
import type { Passport } from "./api";
import { longDate, longDateTime } from "./dates";
import { effectiveVerdict } from "./format";
import { savedInHistory } from "./public-record";
import type { Fact, Message } from "./seal-texts";
import type { TapView } from "./verify-api";

/**
 * How long a result counts as "just now". A result page keeps its address, so somebody can open or forward it days
 * later; after this time it says when the check was, and no longer "Seal genuine".
 */
export const FRESH_S = 180;

export interface SealResult extends Message {
  facts: Fact[];
  /** where the button leads: the pass, or what helps when there is none to show */
  leadsTo: "pass" | "explanation" | "contact";
  /** the tap stands in the bottle's public history, and this page is still about that tap */
  saved: boolean;
  /** seconds until the result is no longer "just now"; null when nothing on the page depends on it */
  freshFor: number | null;
}

/** Where the seal sits, in the same words on every page. */
export const sealPlace = (kind: number | null | undefined): string | null =>
  kind === SealKind.BOX ? "Carton" : kind === SealKind.NECK ? "Neck of the bottle" : null;

const bottle = (pass: Passport | null): string | null =>
  (pass ? [pass.brand, pass.name] : []).map((w) => (w ?? "").trim()).filter(Boolean).join(", ") || null;
const facts = (...rows: Array<[string, string | null | undefined]>): Fact[] =>
  rows.flatMap(([label, value]) => (value ? [{ label, value }] : []));

/**
 * `pass` is null when it didn't load: the result then stands without the bottle's name. Null for a result word this page
 * doesn't know, which must never look like a verdict.
 */
export function sealResult({ tap, pass, nowS }: { tap: TapView; pass: Passport | null; nowS: number }): SealResult | null {
  const age = nowS - tap.ts;
  const fresh = age <= FRESH_S;
  const ask = "If the bottle is being offered to you, ask the seller why before you pay.";
  const plain = { facts: [], saved: false, freshFor: null };
  switch (effectiveVerdict(tap)) {
    case "NO_RESPONSE": {
      const since = pass?.events.filter((e) => e.type === EventType.SEAL_DEAD && e.status === "confirmed").at(-1)?.ts;
      return {
        ...plain, state: "dead", title: "This seal is out of use",
        text: `We took it out of use and closed the bottle's pass. ${ask}`,
        facts: facts(["Belonged on", bottle(pass)], ["Out of use since", since == null ? null : longDate(since)], ["Pass number", tap.serial]),
        button: "See the closed pass", leadsTo: "pass",
      };
    }
    case "VALID": {
      const now = { saved: fresh && savedInHistory(tap.record), freshFor: fresh ? FRESH_S - age : null };
      if (pass?.void) {
        return {
          ...now, state: "closed", title: "This bottle's pass is closed",
          text: `${fresh ? "The seal answers, but its pass is no longer in use." : "Its pass is no longer in use."} ${ask}`,
          facts: facts(["Belongs on", bottle(pass)], ["Pass number", tap.serial]),
          button: "See the closed pass", leadsTo: "pass",
        };
      }
      if (!fresh) {
        return {
          ...now, state: "earlier", title: `Result from ${longDateTime(tap.ts)}`,
          text: "This page shows an earlier check, not a new one. Hold your phone to the seal to check it now.",
          facts: facts(["Result then", "Seal genuine"], ["Belongs on", bottle(pass)], ["Pass number", tap.serial]),
          button: "See the bottle's pass", leadsTo: "pass",
        };
      }
      const attached = pass?.seals.find((s) => s.uidHash === tap.uidHash)?.attachedAt;
      const place = [sealPlace(tap.sealKind), attached == null ? null : longDate(attached)].filter(Boolean).join(", ");
      return {
        ...now, state: "genuine", title: "Seal genuine",
        text: "If you have just held your phone to this seal, it is one of ours. That doesn't show what is in the bottle or whether it has been opened.",
        facts: facts(["Belongs on", bottle(pass)], ["Attached", place], ["Pass number", tap.serial]),
        button: "See the bottle's pass", leadsTo: "pass",
      };
    }
    // the same link again, or an older tap opened after a newer one. No way to the pass: a copied link must not lead there
    case "REPLAY": return {
      ...plain, state: "not_new", title: "This is not a new tap",
      text: "The link comes from an earlier tap. Hold your phone to the seal again. If this page comes back, the seal may be a copy.",
      button: "How the seal works", leadsTo: "explanation",
    };
    case "INVALID": return {
      ...plain, state: "not_recognised", title: "Seal not recognised",
      text: "We can't match this link to a FlaconVault seal. Hold your phone to the seal again. If this page comes back, don't rely on the seal.",
      button: "How the seal works", leadsTo: "explanation",
    };
    case "UNREGISTERED": return {
      ...plain, state: "no_pass", title: "This seal has no pass",
      text: "The chip answers, but no bottle is recorded for it. Without a pass, the seal says nothing about the bottle.",
      button: "Contact FlaconVault", leadsTo: "contact",
    };
    default: return null;
  }
}
