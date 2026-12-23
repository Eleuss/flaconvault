import { test } from "node:test";
import assert from "node:assert/strict";
import { Grade } from "@flaconvault/proof";
import { PASSPORT_DISCRIMINATOR, addrUrl, decodePassportAccount, effectiveVerdict, explorerQuery, isTestPassport, liveCheckVerdict, passportHref, tapLanding, txUrl } from "./format";

test("a VALID tap on a dead seal counts as not responding (contract C3)", () => {
  assert.equal(effectiveVerdict({ verdict: "VALID", sealDead: true }), "NO_RESPONSE");
  assert.equal(effectiveVerdict({ verdict: "VALID", sealDead: false }), "VALID");
  assert.equal(effectiveVerdict({ verdict: "VALID", sealDead: null }), "VALID");
  assert.equal(effectiveVerdict({ verdict: "REPLAY", sealDead: true }), "REPLAY");
});

test("/t: a dead seal's VALID tap shows 'not responding' and offers no condition check (contract C3)", () => {
  assert.deepEqual(tapLanding({ verdict: "VALID", sealDead: true }, "12", "tok"), { verdict: "NO_RESPONSE", conditionHref: null });
  assert.deepEqual(tapLanding({ verdict: "REPLAY", sealDead: false }, "12", "tok"), { verdict: "REPLAY", conditionHref: null });
  assert.deepEqual(tapLanding({ verdict: "UNREGISTERED", sealDead: null }, "12", "tok"), { verdict: "UNREGISTERED", conditionHref: null });
  // a live seal: adopt this tap with its token, or start a fresh scan without one
  assert.deepEqual(tapLanding({ verdict: "VALID", sealDead: false }, "12", "a b"), { verdict: "VALID", conditionHref: "/scan?adopt=12&k=a%20b" });
  assert.deepEqual(tapLanding({ verdict: "VALID", sealDead: false }, "12", null), { verdict: "VALID", conditionHref: "/scan" });
});

test("passport links encode the serial", () => {
  assert.equal(passportHref("SN-2026-000001"), "/p/SN-2026-000001");
  assert.equal(passportHref("LOT#7 50%/a"), "/p/LOT%237%2050%25%2Fa");
});

function passportBytes(o: { grade: number; scanCount: number; sealCount: number; void: boolean }): Uint8Array {
  const b = new Uint8Array(8 + 128 + 1 + 4 + 1 + 1 + 8 + 1);
  b.set(PASSPORT_DISCRIMINATOR, 0);
  const dv = new DataView(b.buffer);
  let off = 8 + 128;
  dv.setUint8(off, o.grade); off += 1;
  dv.setUint32(off, o.scanCount, true); off += 4;
  dv.setUint8(off, o.sealCount); off += 1;
  dv.setUint8(off, o.void ? 1 : 0); off += 1;
  dv.setBigInt64(off, BigInt(1700000000), true);
  return b;
}

test("passport account decoding checks the discriminator", () => {
  assert.deepEqual(decodePassportAccount(passportBytes({ grade: 1, scanCount: 7, sealCount: 2, void: false })), { grade: 1, scanCount: 7, sealCount: 2, void: false, createdAt: 1700000000 });
  const wrong = passportBytes({ grade: 0, scanCount: 0, sealCount: 0, void: false }); wrong[0] ^= 1;
  assert.equal(decodePassportAccount(wrong), null);
  assert.equal(decodePassportAccount(new Uint8Array(0)), null);
});

test("the copy on Solana is compared with the scans we copied, not with all scans (contract C2)", () => {
  const chain = { grade: Grade.A, scanCount: 13, sealCount: 1, void: false, createdAt: 0 };
  assert.equal(liveCheckVerdict(chain, { grade: Grade.A, onChainScanCount: 13 }).matches, true);
  const off = liveCheckVerdict(chain, { grade: Grade.A, onChainScanCount: 12 });
  assert.equal(off.matches, false);
  assert.match(off.text, /^The copy differs from our record: .*13 copied scans in the copy, 12 in our record\.$/);
  // a void chain passport is VOID whatever its stored grade
  assert.equal(liveCheckVerdict({ ...chain, void: true }, { grade: Grade.VOID, onChainScanCount: 13 }).matches, true);
  assert.equal(liveCheckVerdict(chain, { grade: Grade.C, onChainScanCount: 13 }).matches, false);
  // an older verifier without the count: compare the grade only, and say so
  const g = liveCheckVerdict(chain, { grade: Grade.A });
  assert.equal(g.matches, true);
  assert.equal(g.text, "The copy matches our record.");
});

test("explorer links carry the cluster: none on mainnet, devnet by name, a local validator by its RPC", () => {
  assert.equal(explorerQuery("mainnet"), "");
  assert.equal(explorerQuery("devnet"), "?cluster=devnet");
  assert.equal(explorerQuery("localnet", "http://127.0.0.1:8899"), "?cluster=custom&customUrl=http%3A%2F%2F127.0.0.1%3A8899");
  assert.equal(txUrl("Sig1", "mainnet"), "https://explorer.solana.com/tx/Sig1");
  assert.equal(txUrl("Sig1", "devnet"), "https://explorer.solana.com/tx/Sig1?cluster=devnet");
  assert.equal(addrUrl("Addr1", "mainnet"), "https://explorer.solana.com/address/Addr1");
  // the default is the configured cluster (devnet when NEXT_PUBLIC_SOLANA_CLUSTER is unset)
  assert.equal(txUrl("Sig1"), "https://explorer.solana.com/tx/Sig1?cluster=devnet");
});

test("test passports are kept off the market page", () => {
  for (const brand of ["Test", " test ", "TEST"]) assert.equal(isTestPassport({ brand }), true, brand);
  for (const brand of ["Testa", "", null, undefined]) assert.equal(isTestPassport({ brand }), false, String(brand));
});
