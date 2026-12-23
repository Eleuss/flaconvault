import type { Metadata } from "next";
import Link from "next/link";
import { getHealth, getPassport, getTap, type Passport } from "@/lib/api";
import { DEV_SIMULATOR, EXPERT_PAGES } from "@/lib/config";
import { conditionCheckHref, effectiveVerdict, passportHref } from "@/lib/format";
import { CONTACT_URL, SEAL_EXPLAINED, SEAL_EXPLAINED_URL } from "@/lib/links";
import { FRESH_S, NOT_RECOGNISED, sealResult, type SealResult } from "@/lib/seal-result";
import { BUSY, FAILED, HOW_CHECKED, NOT_LOADED, NO_TAP, SAVED_TODAY, WHAT_IS_STORED, howChecked } from "@/lib/seal-texts";
import type { TapView } from "@/lib/verify-api";
import { FreshUntil } from "@/components/fresh-until";
import { LocalTime } from "@/components/local-time";
import { Fold, HowToTap, LoadAgain, ResultPage } from "@/components/result-page";
import { RememberTap, TapGate } from "@/components/tap-gate";

export const dynamic = "force-dynamic";
/** One title for every state: it is written before the result is known. Results belong to one person, not to a search engine. */
export const metadata: Metadata = { title: "Seal check", robots: { index: false, follow: false } };

type Search = Record<string, string | string[] | undefined>;
/** The parameters a seal's link carries. */
const TAP_PARAMS = ["uid", "ctr", "cmac", "picc_data", "enc"] as const;

/**
 * Where a seal's link leads (`?uid&ctr&cmac` or `?picc_data&cmac`), and where the verifier sends the phone back to: with
 * the result (`?tap=<id>&k=<token>`), or with `?error=busy` (the tap is unused and its parameters come along),
 * `?error=failed`, or `?error=not_recognised` (no chip of ours made this link, so there is nothing stored to show).
 */
export default async function SealCheckPage({ searchParams }: { searchParams: Promise<Search> }) {
  const raw = await searchParams;
  const q = (name: string): string | undefined => { const v = raw[name]; return (Array.isArray(v) ? v[0] : v) || undefined; };

  const error = q("error");
  if (error === "busy") {
    const again = new URLSearchParams(TAP_PARAMS.flatMap((name) => { const v = q(name); return v ? [[name, v]] : []; })).toString();
    if (again) return <LoadAgain message={BUSY} href={`/t?${again}`} />;
  }
  if (error === "failed") return <ResultPage {...FAILED}><HowToTap /></ResultPage>;
  if (error === "not_recognised") return <Result tap={null} result={NOT_RECOGNISED} conditionHref={null} />;

  const tap = q("tap"), k = q("k");
  if (!tap) {
    let uid = q("uid"), ctr = q("ctr"), cmac = q("cmac");
    const piccData = q("picc_data");
    // NXP TagWriter writes its SDM mirrors as uid=<UID>x<CTR>x<MAC>
    const tagWriter = /^([0-9a-f]{14})x([0-9a-f]{6})x([0-9a-f]{16})$/i.exec(uid ?? "");
    if (tagWriter) [, uid, ctr, cmac] = tagWriter;
    if (piccData && cmac) return <TapGate params={{ uid: "", ctr: "", cmac, piccData, enc: q("enc") }} handOver={EXPERT_PAGES} />;
    if (uid && ctr && cmac) return <TapGate params={{ uid, ctr, cmac }} handOver={EXPERT_PAGES} />;
    return <NoTap />;
  }

  const res = await getTap(tap);
  if (res.status === "missing") return <NoTap />;
  // the tap is used by now, so the retry loads the same result, with its token for the condition check
  const retry = `/t?tap=${encodeURIComponent(tap)}${k ? `&k=${encodeURIComponent(k)}` : ""}`;
  if (res.status === "error") return <LoadAgain message={NOT_LOADED} href={retry} />;

  const t = res.data;
  // the pass only for a seal of ours: a repeated link must not lead to one
  const known = ["VALID", "NO_RESPONSE"].includes(effectiveVerdict(t));
  const found = known && t.serial ? await getPassport(t.serial) : null;
  const pass: Passport | null = found?.status === "ok" ? found.data : null;
  const result = sealResult({ tap: t, pass, nowS: Math.floor(Date.now() / 1000) });
  if (!result) return <LoadAgain message={NOT_LOADED} href={retry} />;

  const show = (r: SealResult) => <Result tap={t} result={r} conditionHref={EXPERT_PAGES && !pass?.void ? conditionCheckHref(t, tap, k) : null} />;
  const later = result.freshFor == null ? null : sealResult({ tap: t, pass, nowS: t.ts + FRESH_S + 1 });
  return (
    <>
      {EXPERT_PAGES && <RememberTap uid={t.uid ?? null} serial={t.serial} counter={t.counter} />}
      {later ? <FreshUntil id={String(t.tapId)} seconds={result.freshFor ?? 0} now={show(result)} later={show(later)} /> : show(result)}
    </>
  );
}

function Result({ tap, result: r, conditionHref }: { tap: TapView | null; result: SealResult; conditionHref: string | null }) {
  const href = r.leadsTo === "pass" && tap?.serial ? passportHref(tap.serial) : r.leadsTo === "contact" ? CONTACT_URL : SEAL_EXPLAINED_URL;
  return (
    <ResultPage state={r.state} text={r.text} facts={r.facts} title={r.state === "earlier" && tap ? <>Result from <LocalTime ts={tap.ts} /></> : r.title}>
      <Link href={href} className="btn w-full">{r.button}</Link>
      {conditionHref && r.state === "genuine" && <Link href={conditionHref} className="btn-outline mt-3 w-full">Check the bottle&apos;s condition</Link>}
      {r.saved && <p className="mt-4 text-sm text-muted">{SAVED_TODAY} <Link href="/privacy" className="link">{WHAT_IS_STORED}</Link></p>}
      <Fold title={HOW_CHECKED} className="mt-10">
        {/* an unrecognised link carries whatever number somebody typed into it */}
        {howChecked(r.state === "not_recognised" || !tap ? null : tap.counter).map((line) => <p key={line}>{line}</p>)}
      </Fold>
    </ResultPage>
  );
}

async function NoTap() {
  // the link to the simulator only where the verifier really runs one (never in production)
  const health = DEV_SIMULATOR ? await getHealth() : null;
  return (
    <ResultPage {...NO_TAP}>
      <HowToTap />
      <p className="mt-4 text-sm text-muted">Old or incomplete links also lead here.</p>
      <a href={SEAL_EXPLAINED_URL} className="btn mt-6 w-full">{SEAL_EXPLAINED}</a>
      {health?.status === "ok" && health.data.simulator && <Link href="/dev" className="btn-outline mt-3 w-full">Open the simulator</Link>}
    </ResultPage>
  );
}
