/**
 * A tap or a condition check in the bottle's history: whether our own record has it, and the words the condition check
 * page uses for saving. "Saved" means that the entry stands in FlaconVault's database, nothing else. Whether a pass also
 * has a copy on Solana is a separate matter, which no text here depends on.
 */

/** `record` as the verifier sends it for a tap or a check that stands in its database. */
export interface SavedRecord { state: string; eventId: number; purpose: string }

/**
 * The verifier has an entry for this tap or check: its `record` names one. Null (or no record at all) means there is
 * none. The older verifier sent the state of the Solana copy here instead; it named the entry just the same.
 */
export const savedInHistory = (record: unknown): boolean =>
  !!record && typeof record === "object" && typeof (record as { eventId?: unknown }).eventId === "number";

export const SAVE_BUTTON = "Save to the bottle's history";
export const SAVING = "Saving…";
export const SAVED = "Your check is saved in the bottle's history. The date, your readings and the country, if you gave one, are public.";
export const NOT_SAVED = "Your check wasn't saved. Start a new one.";

export const ADVANCED = "Advanced";
/** Seller and buyer: an order's shipping or receipt scan is the one signed under Advanced (the order needs it). */
export const ORDER_SCAN_NOTE = "Shipping or receipt scan for an order? Use Advanced: the order needs a scan you sign yourself.";
/** The place field: only the country is public. */
export const PLACE_NOTE = "Optional. No GPS. Only the country is public; the place stays in FlaconVault's own database.";

/** Verifier codes of this path (lib/errors.ts CODES takes them over). */
export const RECORD_ERRORS = {
  purpose_invalid: "This kind of scan is not available here. Reload the page and start the scan again.",
  ticket_invalid: "This kind of scan needs a FlaconVault account. It is not available yet.",
  ticket_required: "This kind of scan needs a FlaconVault account. It is not available yet.",
  relay_not_for_certified: "Certified scans are signed by the partner (Advanced).",
  wallet_anchor_not_allowed: `This pass is held in a FlaconVault account. Use "${SAVE_BUTTON}".`,
  record_not_found: "There is no saved entry for this scan.",
  // the readings break a rule (e.g. a reading on a plain tap); the tap is not used
  scan_fields_invalid: "This check can't be saved with these readings. Start a new one.",
} as const;
