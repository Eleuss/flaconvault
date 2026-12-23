import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError, CODES, friendly } from "./errors";
import { NOT_SAVED, PLACE_NOTE, RECORD_ERRORS, SAVED, SAVE_BUTTON, savedInHistory } from "./public-record";
import { ADVANCED_INTRO, WALLET_PLACE_NOTE } from "./scan-steps";
import { OLD_RECORD } from "@/test/samples";

test("saved means that the verifier names an entry of its own database, whatever else happened to it", () => {
  assert.equal(savedInHistory({ state: "saved", eventId: 9, purpose: "TAP" }), true);
  // the older service sent the state of the Solana copy: the entry stands in our database in every one of them
  for (const state of ["pending", "recorded", "over_cap", "failed"]) assert.equal(savedInHistory({ ...OLD_RECORD, state }), true, state);
  for (const none of [null, undefined, "saved", 9, {}, { state: "saved" }, { state: "saved", eventId: null }, { state: "saved", eventId: "9" }]) {
    assert.equal(savedInHistory(none), false, JSON.stringify(none));
  }
});

test("the words around saving say what is public", () => {
  assert.equal(SAVE_BUTTON, "Save to the bottle's history");
  assert.match(SAVED, /The date, your readings and the country, if you gave one, are public\.$/);
  assert.match(NOT_SAVED, /wasn't saved/);
  assert.match(PLACE_NOTE, /Only the country is public; the place stays in FlaconVault's own database\./);
  // the wallet flow publishes more, and its own note says so
  assert.match(WALLET_PLACE_NOTE, /part of the public scan record and its permanent archive/);
  assert.match(ADVANCED_INTRO, /your own wallet/);
});

test("the verifier's codes of this path have their messages in lib/errors.ts", () => {
  for (const [code, text] of Object.entries(RECORD_ERRORS)) {
    assert.equal(CODES[code], text, code);
    assert.doesNotMatch(text, /\b[a-z]+_[a-z_]+\b/, `${code}: no raw code in the message`);
  }
  // 409 on /api/verify reads as "other passport" only without a code: wallet_anchor_not_allowed keeps its own text
  assert.equal(friendly(new ApiError("/api/verify", 409, "wallet_anchor_not_allowed", "wallet_anchor_not_allowed")), RECORD_ERRORS.wallet_anchor_not_allowed);
  assert.equal(friendly(new ApiError("/api/verify", 422, "relay_not_for_certified", "relay_not_for_certified")), RECORD_ERRORS.relay_not_for_certified);
});
