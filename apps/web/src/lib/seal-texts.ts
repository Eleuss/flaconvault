/**
 * The words of the public pages outside a verdict (lib/seal-result.ts has those): checking, no answer, too many checks,
 * no tap at all, nothing at this address. Strings only, because the page that opens after a tap loads this file in the
 * browser. Two rules: a page that couldn't check says that this means nothing about the bottle, and a button says what
 * it does.
 */
export type PageState =
  | "genuine" | "earlier" | "closed" | "dead" | "not_new" | "not_recognised" | "no_pass" | "sealing" | "pass_since"
  | "checking" | "not_loaded" | "down" | "busy" | "failed" | "no_tap" | "handed_back" | "handed_away" | "not_found";
export interface Fact { label: string; value: string }
/** `button`: the label of the one thing to do there, if there is one. */
export interface Message { state: PageState; title: string; text: string; button?: string }

export const CHECKING: Message = { state: "checking", title: "Checking the seal", text: "This takes a few seconds." };
/** Without JavaScript the page can't pass the tap on. */
export const NEEDS_JAVASCRIPT = "This check needs JavaScript. Switch it on and tap again.";
/** The service didn't answer before the check, so the tap is unused and the same link works again. */
export const DOWN: Message = { state: "down", title: "The seal check isn't available right now", text: "This says nothing about the bottle. Your tap hasn't been used yet, so you can try again from this page.", button: "Check the seal again" };
/** Refused for too many requests, before the tap was used. */
export const BUSY: Message = { state: "busy", title: "Too many checks at once", text: "This says nothing about the bottle. Wait a minute, then check the seal again.", button: "Check the seal again" };
/** Broke off during the check. The tap may be used, so only a new one helps. */
export const FAILED: Message = { state: "failed", title: "The check didn't finish", text: "This says nothing about the bottle. Hold your phone to the seal again." };
/** The check is done, its result just didn't arrive. */
export const NOT_LOADED: Message = { state: "not_loaded", title: "The result didn't load", text: "This says nothing about the bottle. Load the result again in a moment.", button: "Load the result again" };
export const NO_TAP: Message = { state: "no_tap", title: "Hold your phone to the seal", text: "This page shows a result only after a tap. Open the link that appears on your phone." };
/** A condition check runs in this browser and takes the tap: in this tab, or in another one. */
export const HANDED_BACK: Message = { state: "handed_back", title: "Seal read", text: "Your condition check carries on in a moment. The result comes there.", button: "Go back to the check" };
export const HANDED_AWAY: Message = { state: "handed_away", title: "Seal read", text: "Go back to the tab where you started the condition check. You can close this one." };

/** The home page: somebody came without a tap. */
export const START: Message = { state: "no_tap", title: "Hold your phone to the seal", text: "The link that appears on your phone shows whether the seal is ours and leads to the bottle's pass." };
export const PASS_NOT_LOADED: Message = { state: "not_loaded", title: "The pass didn't load", text: "This says nothing about the bottle. Load the pass again in a moment.", button: "Load the pass again" };
export const PASS_NOT_FOUND: Message = { state: "not_found", title: "No pass at this address", text: "Check the pass number, or hold your phone to the seal and open the pass from there." };
export const PAGE_NOT_LOADED: Message = { state: "not_loaded", title: "This page didn't load", text: "This says nothing about the bottle. Try again in a moment.", button: "Load the page again" };
export const PAGE_NOT_FOUND: Message = { state: "not_found", title: "This page doesn't exist", text: "Check the address, or hold your phone to the seal. The link that appears opens the right page." };

/**
 * Where to hold the phone. iPhones before the XS read a tag only through the Control Centre. The first batch of stickers
 * opens nothing on a Google Pixel 6 (docs/hardware-day.md): a phone that stays silent must not count against a bottle.
 */
export const HOW_TO_TAP: readonly Fact[] = [
  { label: "iPhone XS or newer", value: "Hold the top edge close to the seal." },
  { label: "Android", value: "Switch on NFC, then hold the back of the phone to the seal. Some Android phones don't open our first seals. That says nothing about the bottle." },
];

/** Under a genuine tap: what a second one can show. It is one more sign, not a proof, so the sentence promises nothing else. */
export const TAP_TWICE = "Hold your phone to the seal once more. The same result should come back: a chip that only carries a copied link gives itself away there.";
/** For the people who seal bottles, on the two pages where the chip has no pass. Anybody else learns there that it isn't for them. */
export const STAFF_START = "Seal a bottle (staff only)";
export const STAFF_GO_ON = "Carry on sealing (staff only)";
export const TEST_PHASE = "This pass is from our test phase.";

/** Under a fresh result: the tap is now part of the bottle's public history. */
export const SAVED_TODAY = "Anyone can see in this bottle's history that its seal was checked today. Nothing about you is shown.";
export const WHAT_IS_STORED = "What is stored";

export const HOW_CHECKED = "How this was checked";
/** The quiet explanation under a result. `counter`: the chip's own reading number. */
export const howChecked = (counter: number | null): string[] => [
  "The chip works out a new code each time it is read. Only FlaconVault can check that code.",
  counter == null
    ? "The chip also counts its readings, and we accept only a number higher than the last."
    : `Reading number ${counter}. It goes up each time the chip is read, and we accept only a number higher than the last.`,
  "A link counts only for the person who tapped. A link somebody sends you says nothing about their bottle.",
];
