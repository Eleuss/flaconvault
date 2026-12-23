import { Grade, GradeName, Indicator, Role } from "@flaconvault/proof";
import { CLUSTER, SOLANA_RPC, type ClusterName } from "./config";

const dateFmt = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "2-digit", year: "numeric" });
export const fmtDate = (ts: number) => dateFmt.format(new Date(ts * 1000));
export const short = (s: string | null | undefined, n = 4) => (s ? `${s.slice(0, n)}…${s.slice(-n)}` : "–");
/** Explorer query for a cluster: none on mainnet (the explorer's default), the RPC itself for a local validator. */
export function explorerQuery(cluster: ClusterName, rpc: string = SOLANA_RPC): string {
  if (cluster === "mainnet") return "";
  if (cluster === "localnet") return `?cluster=custom&customUrl=${encodeURIComponent(rpc)}`;
  return "?cluster=devnet";
}
export const txUrl = (sig: string, cluster: ClusterName = CLUSTER) => `https://explorer.solana.com/tx/${sig}${explorerQuery(cluster)}`;
export const addrUrl = (a: string, cluster: ClusterName = CLUSTER) => `https://explorer.solana.com/address/${a}${explorerQuery(cluster)}`;

/** Test passports (brand "Test", any case) stay reachable by URL but are not offered on the market page. */
export const isTestPassport = (p: { brand?: string | null }) => (p.brand ?? "").trim().toLowerCase() === "test";

export const gradeLetter = (g: number | null | undefined) => (g == null ? "–" : GradeName[g] ?? "?");
export const gradeTone = (g: number | null | undefined): "ok" | "warn" | "bad" | "none" =>
  g === Grade.A || g === Grade.B ? "ok" : g === Grade.C || g === Grade.D ? "warn" : g === Grade.VOID ? "bad" : "none";
export const gradeSentence = (g: number) =>
  g === Grade.C || g === Grade.D ? "The indicator documents the handling, not the condition of the contents." : null;

export const roleLabel: Record<number, string> = { [Role.OWNER]: "Owner", [Role.SELLER]: "Seller", [Role.BUYER]: "Buyer", [Role.VAULT]: "Vault", [Role.PARTNER]: "Partner" };

/** Link to a passport page; the serial is always URL-encoded ('#', '%', '/' or spaces must not break the path). */
export const passportHref = (serial: string) => `/p/${encodeURIComponent(serial)}`;

/** UI wording, briefing §16 — never "beschädigt", "zerstört", "NFT". */
export function indicatorText(kind: "heat" | "humidity" | "uv", code: number): { label: string; detail: string | null; tone: "ok" | "warn" | "bad" | "none" } {
  if (kind === "uv") {
    switch (code) {
      case Indicator.INTACT: return { label: "Light", detail: "no UV exposure recorded", tone: "ok" };
      case Indicator.TRIGGERED: return { label: "Light", detail: "UV exposure recorded — fragrance compounds age under light", tone: "warn" };
      case Indicator.UNREADABLE: return { label: "Light", detail: "unreadable — review recommended", tone: "none" };
      default: return { label: "Light", detail: "no reading yet", tone: "none" };
    }
  }
  const name = kind === "heat" ? "Heat" : "Humidity";
  switch (code) {
    case Indicator.INTACT: return { label: name, detail: kind === "heat" ? "below 40 °C" : "below 60 % RH", tone: "ok" };
    case Indicator.TRIGGERED: return kind === "heat"
      ? { label: name, detail: "above 40 °C recorded — the temperature at which cosmetics and pharma test for accelerated ageing", tone: "warn" }
      : { label: name, detail: "above 60 % RH recorded — the limit for carton and label", tone: "warn" };
    case Indicator.UNREADABLE: return { label: name, detail: "unreadable — review recommended", tone: "none" };
    default: return { label: name, detail: "no reading yet", tone: "none" };
  }
}
/** A VALID tap on a seal that is recorded as dead counts as a seal that does not respond — never "Seal genuine". */
export const effectiveVerdict = (t: { verdict: string; sealDead?: boolean | null }): string => (t.verdict === "VALID" && t.sealDead ? "NO_RESPONSE" : t.verdict);

/**
 * The /t result page for a tap the verifier consumed: the verdict it shows (effectiveVerdict, so a dead seal is "not
 * responding") and the "Check condition" link, offered only for a genuine tap on a live seal. With the adoption token
 * `k` the link adopts this very tap into a scan; without it a new scan starts.
 */
export function tapLanding(t: { verdict: string; sealDead?: boolean | null }, tapId: string | null | undefined, k: string | null | undefined): { verdict: string; conditionHref: string | null } {
  const verdict = effectiveVerdict(t);
  if (verdict !== "VALID") return { verdict, conditionHref: null };
  return { verdict, conditionHref: k && tapId ? `/scan?adopt=${encodeURIComponent(tapId)}&k=${encodeURIComponent(k)}` : "/scan" };
}

export function verdictText(v: string, counter: number | null): { title: string; tone: "ok" | "warn" | "bad" | "none"; hint: string } {
  switch (v) {
    case "VALID": return { title: `Seal genuine · Tap ${counter ?? "?"}`, tone: "ok", hint: "The chip has authenticated itself cryptographically. The counter is the number of taps this seal has seen." };
    case "REPLAY": return { title: "Repeated tap", tone: "bad", hint: "This tap data has been submitted before. A genuine seal counts up on every tap." };
    case "INVALID": return { title: "Signature invalid", tone: "bad", hint: "The chip's checksum does not match. This is not a FlaconVault seal, or the URL was altered." };
    case "UNREGISTERED": return { title: `Chip genuine, but not assigned to a passport · Tap ${counter ?? "?"}`, tone: "warn", hint: "The chip is a valid NTAG 424 DNA, but there is no passport for it yet." };
    case "NO_RESPONSE": return { title: "Seal not responding", tone: "bad", hint: "No seal found — seal removed, antenna separated or out of range. No release without a valid scan." };
    case "NONCE_INVALID": return { title: "Session expired", tone: "warn", hint: "The scan took longer than 90 seconds. Please start again." };
    default: return { title: v, tone: "none", hint: "" };
  }
}

// ---- the copy of a pass on Solana ------------------------------------------------------------------------------

/** Anchor discriminator of flacon's Passport account (sha256("account:Passport")[0..8], as in the IDL). */
export const PASSPORT_DISCRIMINATOR = [18, 61, 245, 239, 6, 15, 18, 34];
export interface ChainPassport { grade: number; scanCount: number; sealCount: number; void: boolean; createdAt: number }

/** Passport account: 8-byte discriminator, serial_hash[32], binding_hash[32], asset[32], issuer[32], grade u8, scan_count u32, seal_count u8, void bool, created_at i64. */
export function decodePassportAccount(data: Uint8Array): ChainPassport | null {
  if (data.length < 8 + 32 * 4 + 15 || PASSPORT_DISCRIMINATOR.some((b, i) => data[i] !== b)) return null;
  const dv = new DataView(data.buffer, data.byteOffset, data.byteLength);
  let o = 8 + 32 * 4;
  const grade = dv.getUint8(o); o += 1;
  const scanCount = dv.getUint32(o, true); o += 4;
  const sealCount = dv.getUint8(o); o += 1;
  const isVoid = dv.getUint8(o) === 1; o += 1;
  const createdAt = Number(dv.getBigInt64(o, true));
  return { grade, scanCount, sealCount, void: isVoid, createdAt };
}

/**
 * The copy of a pass on Solana against our own record: the effective grade (VOID when void) and passport.scan_count
 * against our count of the scans that were copied (stats.onChainScanCount). Taps and scans that were never copied don't
 * count, so our total number of scans is not comparable.
 */
export function liveCheckVerdict(chain: ChainPassport, server: { grade: number; onChainScanCount?: number | null }): { matches: boolean; text: string } {
  const chainGrade = chain.void ? Grade.VOID : chain.grade;
  const diffs: string[] = [];
  if (chainGrade !== server.grade) diffs.push(`grade ${gradeLetter(chainGrade)} in the copy, ${gradeLetter(server.grade)} in our record`);
  if (server.onChainScanCount != null && chain.scanCount !== server.onChainScanCount) {
    diffs.push(`${chain.scanCount} copied ${chain.scanCount === 1 ? "scan" : "scans"} in the copy, ${server.onChainScanCount} in our record`);
  }
  return diffs.length
    ? { matches: false, text: `The copy differs from our record: ${diffs.join("; ")}.` }
    : { matches: true, text: "The copy matches our record." };
}
