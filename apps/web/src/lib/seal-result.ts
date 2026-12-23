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
import { TEST_PHASE, type Fact, type Message } from "./seal-texts";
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

/** Size as on the bottle, so that both can be compared. */
export const size = (pass: Passport): string | null => (pass.volumeMl ? `${pass.volumeMl} ml` : null);
const bottle = (pass: Passport | null): string | null =>
  (pass ? [pass.brand, pass.name, pass.concentration, size(pass)] : []).map((w) => (w ?? "").trim()).filter(Boolean).join(", ") || null;
const facts = (...rows: Array<[string, string | null | undefined]>): Fact[] =>
  rows.flatMap(([label, value]) => (value ? [{ label, value }] : []));

/** A link in the form of a seal's link that no chip of ours worked out: a forged seal, or a link that was cut or changed. */
export const NOT_RECOGNISED: SealResult = {
  facts: [], saved: false, freshFor: null, state: "not_recognised", title: "Seal not recognised",
  text: "We can't match this link to a FlaconVault seal. Hold your phone to the seal again. If this page comes back, don't rely on the seal.",
  button: "How the seal works", leadsTo: "explanation",
};

/**
 * `pass` is null when it didn't load. Null, the page then offers to load the result again, for a result word this page
 * doesn't know, which must never look like a verdict, and for a genuine tap without its pass: the pass may be closed.
 */
export function sealResult({ tap, pass, nowS }: { tap: TapView; pass: Passport | null; nowS: number }): SealResult | null {
  const age = nowS - tap.ts;
  const fresh = age <= FRESH_S;
  const ask = "If the bottle is being offered to you, ask the seller why before you pay.";
  const plain = { facts: [], saved: false, freshFor: null };
  const phase = pass?.testPhase ? ` ${TEST_PHASE}` : "";
  const earlier = {
    state: "earlier" as const, title: `Result from ${longDateTime(tap.ts)}`,
    text: "This page shows an earlier check, not a new one. Hold your phone to the seal to check it now.",
  };
  switch (effectiveVerdict(tap)) {
    case "NO_RESPONSE": {
      // the entry of this very seal: a bottle can have two, taken out of use on different days
      const since = pass?.events.filter((e) => e.type === EventType.SEAL_DEAD && e.status === "confirmed" && (!e.sealUidHash || e.sealUidHash === tap.uidHash)).at(-1)?.ts;
      return {
        ...plain, state: "dead", title: "This seal is out of use",
        text: `We took it out of use and closed the bottle's pass. ${ask}`,
        facts: facts(["Belonged on", bottle(pass)], ["Out of use since", since == null ? null : longDate(since)], ["Pass number", tap.serial]),
        button: "See the closed pass", leadsTo: "pass",
      };
    }
    case "VALID": {
      if (!pass) return null;
      const now = { saved: fresh && savedInHistory(tap.record), freshFor: fresh ? FRESH_S - age : null };
      if (pass.void) {
        return {
          ...now, state: "closed", title: "This bottle's pass is closed",
          text: `${fresh ? "The seal answers, but its pass is no longer in use." : "Its pass is no longer in use."} ${ask}`,
          facts: facts(["Belongs on", bottle(pass)], ["Pass number", tap.serial]),
          button: "See the closed pass", leadsTo: "pass",
        };
      }
      if (!fresh) {
        return {
          ...now, ...earlier, text: earlier.text + phase,
          facts: facts(["Result then", "Seal genuine"], ["Belongs on", bottle(pass)], ["Pass number", tap.serial]),
          button: "See the bottle's pass", leadsTo: "pass",
        };
      }
      const attached = pass.seals.find((s) => s.uidHash === tap.uidHash)?.attachedAt;
      const place = [sealPlace(tap.sealKind), attached == null ? null : longDate(attached)].filter(Boolean).join(", ");
      return {
        ...now, state: "genuine", title: "Seal genuine",
        text: `If you have just held your phone to this seal, it is one of ours. That doesn't show what is in the bottle or whether it has been opened.${phase}`,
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
    case "INVALID": return NOT_RECOGNISED;
    case "UNREGISTERED": {
      const contact = { button: "Contact FlaconVault", leadsTo: "contact" as const };
      // no way to the pass from here: this tap was made before there was one
      if (tap.sealing === "done") return {
        ...plain, state: "pass_since", title: "This seal has a pass now", text: "Hold your phone to the seal again to check it.",
        button: "How the seal works", leadsTo: "explanation",
      };
      if (!fresh) return { ...plain, ...earlier, ...contact, facts: facts(["Result then", "This seal had no pass"]) };
      const now = { ...plain, ...contact, freshFor: FRESH_S - age };
      return tap.sealing === "open" ? {
        ...now, state: "sealing", title: "Sealing not finished",
        text: "This seal is being put on a bottle and has no pass yet. Until that is done, it says nothing about the bottle.",
      } : {
        ...now, state: "no_pass", title: "This seal has no pass",
        text: "The chip answers, but no bottle is recorded for it. Without a pass, the seal says nothing about the bottle.",
      };
    }
    default: return null;
  }
}
