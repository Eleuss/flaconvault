/** Sample answers of the verifier for tests: one bottle with its pass, and taps on its seal. */
import { EventType, SealKind } from "@flaconvault/proof";
import type { Passport, PassportEvent } from "@/lib/api";
import type { TapView } from "@/lib/verify-api";

const DAY = 86_400;
/** 6 October 2026, 14:00 in Berlin: the day the sample bottle was sealed. */
export const SEALED_AT = Date.UTC(2026, 9, 6, 12) / 1000;
/** 23 December 2026, 14:02 in Berlin. */
export const TAPPED_AT = Date.UTC(2026, 11, 23, 13, 2) / 1000;
export const SERIAL = "SN-2026-000006";
const SEAL = "0x" + "22".repeat(32);

export const event = (o: Partial<PassportEvent>): PassportEvent => ({
  id: 1, type: EventType.SCAN, ts: TAPPED_AT, actor: null, actorLabel: null, txSig: null, status: "confirmed", sealUidHash: SEAL,
  payload: { tier: 0, counter: 18, anchor: "relay", purpose: "TAP" }, arBundle: null, arMedia: null, gradeAfter: null, location: null,
  scanBy: "VISITOR", purpose: "TAP", ...o,
});
export const sealed = event({ id: 1, type: EventType.SEAL_ATTACH, ts: SEALED_AT, actorLabel: "FlaconVault", payload: { kind: SealKind.NECK }, purpose: null });
export const created = event({ id: 2, type: EventType.MINT, ts: SEALED_AT - 60, payload: {}, sealUidHash: null, purpose: null });

export const pass = (o: Partial<Passport> = {}): Passport => ({
  serial: SERIAL, serialHash: "0x" + "11".repeat(32), brand: "Tom Ford", name: "Rose d'Amalfi 100 ml", batch: "19C01",
  asset: null, issuer: null, issuerLabel: "FlaconVault", grade: 0, void: false, createdAt: SEALED_AT - 60,
  seals: [{ uidHash: SEAL, kind: SealKind.NECK, lastCounter: 18, dead: false, attachedAt: SEALED_AT }], sealStatus: "INTACT",
  stats: { scanCount: 1, attesterCount: 0, certifiedCount: 0, counter: 18, onChainScanCount: 0 }, latest: null,
  events: [created, sealed, event({ id: 9 })], ...o,
});

export const tap = (o: Partial<TapView> = {}): TapView => ({
  tapId: 31, ts: TAPPED_AT, verdict: "VALID", counter: 18, serial: SERIAL, serialHash: "0x" + "11".repeat(32), uidHash: SEAL,
  sealKind: SealKind.NECK, sealDead: false, uid: null, message: "Seal genuine", record: { state: "saved", eventId: 9, purpose: "TAP" }, ...o,
});
/** What the verifier before this one sent as `record`: the state of the Solana copy. */
export const OLD_RECORD = { state: "pending", purpose: "TAP", eventId: 9, dueAt: TAPPED_AT + 185, txSig: null, reason: null, cluster: "DEVNET" };
export const daysLater = (n: number) => TAPPED_AT + n * DAY;
