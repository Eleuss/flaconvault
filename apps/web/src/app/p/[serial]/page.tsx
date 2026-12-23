import type { Metadata } from "next";
import { cache } from "react";
import { notFound } from "next/navigation";
import { Info, ShieldCheck, ShieldOff, type LucideIcon } from "lucide-react";
import { Grade } from "@flaconvault/proof";
import { getPassport, type Passport } from "@/lib/api";
import { EXPERT_PAGES, PROGRAM_ID } from "@/lib/config";
import { longDate } from "@/lib/dates";
import { hasOpenReport, lastChecked, passHistory, sealedBy } from "@/lib/pass-history";
import { sealPlace, size } from "@/lib/seal-result";
import { PASS_NOT_LOADED, TEST_PHASE, type Fact } from "@/lib/seal-texts";
import { ChainCopy } from "@/components/chain-copy";
import { Facts, Fold, LoadAgain } from "@/components/result-page";

export const dynamic = "force-dynamic";

/** A malformed escape (a lone "%") must not crash the page. */
const safeDecode = (s: string) => { try { return decodeURIComponent(s); } catch { return s; } };
/** One request to the verifier per page, shared by the metadata and the page. */
const loadPass = cache((serial: string) => getPassport(serial));

type Props = { params: Promise<{ serial: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const serial = safeDecode((await params).serial);
  const res = await loadPass(serial);
  return {
    title: `Pass ${serial}`,
    description: res.status === "ok" ? `The FlaconVault pass of ${res.data.brand}, ${res.data.name}: who sealed the bottle and when its seal was checked.` : undefined,
    robots: { index: false, follow: false },
  };
}

const IN_USE = "Seal in use";
/** What the pass says about its seal, and about nothing else: never green, because this page checks no seal. */
function status(p: Passport): { icon: LucideIcon; look: string; label: string } {
  if (p.void) return { icon: ShieldOff, look: "border-bad/20 bg-bad-tint text-bad", label: p.sealStatus === "NO_RESPONSE" ? "Seal out of use, pass closed" : "Pass closed" };
  if (p.seals.length === 0) return { icon: Info, look: "border-line bg-none-tint text-none", label: "No seal attached yet" };
  return { icon: ShieldCheck, look: "border-line bg-none-tint text-none", label: IN_USE };
}

export default async function PassPage({ params }: Props) {
  const serial = safeDecode((await params).serial);
  const res = await loadPass(serial);
  // only a 404 means "does not exist"; an unreachable verifier must never make a real pass look made up
  if (res.status === "missing") notFound();
  if (res.status === "error") return <LoadAgain message={PASS_NOT_LOADED} href={`/p/${encodeURIComponent(serial)}`} />;
  const p = res.data;
  const { icon: Icon, look, label } = status(p);
  const { lines, olderReports } = passHistory(p.events, p.correctedAt);
  const checked = lastChecked(p.events);
  const firstSeal = p.seals.reduce<number | null>((min, s) => (min == null || s.attachedAt < min ? s.attachedAt : min), null);
  const rows: Array<[string, string | null]> = [
    ["Sealed by", sealedBy(p.events)],
    ["Sealed on", firstSeal == null ? null : longDate(firstSeal)],
    ["Concentration", p.concentration || null],
    ["Size", size(p)],
    ["Batch code", p.batch || null],
    ["Seal last checked", checked == null ? "Not yet" : longDate(checked)],
  ];
  const facts: Fact[] = rows.flatMap(([l, value]) => (value ? [{ label: l, value }] : []));

  return (
    <div className="page-in container-narrow py-10 sm:py-16">
      <p className="text-sm text-muted">Pass {p.serial}</p>
      <p className="mt-6 text-muted">{p.brand}</p>
      <h1 className="headline mt-1 break-words text-[40px] leading-[44px]">{p.name}</h1>
      <p className="mt-4"><span className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium ${look}`}><Icon className="h-3.5 w-3.5" aria-hidden />{label}</span></p>
      <p className="mt-3 text-muted">
        {p.example ? "This is an example pass, not a real bottle. " : p.testPhase && `${TEST_PHASE} `}
        This page doesn&apos;t show whether the bottle has been opened.
        {label === IN_USE && !p.example && " It doesn't check the seal either. Hold your phone to the seal: the page that opens must say \"Seal genuine\"."}
        {hasOpenReport(p.events) && " There is an unchecked report about this seal."}
      </p>
      <Facts rows={facts} className="mt-6" />

      <section className="mt-12">
        <h2 className="headline text-2xl">History</h2>
        <p className="mt-1 text-muted">What happened to the bottle&apos;s seal, newest first. Dates are in German time.</p>
        <ol className="card mt-4 divide-y divide-line">
          {lines.map((l) => (
            <li key={l.key} className="px-4 py-3 text-sm">
              <p className="font-medium">{l.title}</p>
              <p className="mt-0.5 text-muted">{l.date}{l.note && `. ${l.note}.`}</p>
            </li>
          ))}
          {lines.length === 0 && <li className="px-4 py-3 text-sm text-muted">Nothing has been recorded yet.</li>}
        </ol>
        {olderReports > 0 && <p className="mt-3 text-sm text-muted">{olderReports === 1 ? "One older report like this is" : `${olderReports} older reports like this are`} not listed.</p>}
      </section>

      {p.seals.length > 1 && (
        <section className="mt-12">
          <h2 className="headline text-2xl">Seals on this bottle</h2>
          <Facts className="mt-4" rows={p.seals.map((s) => ({ label: sealPlace(s.kind) ?? "Seal", value: `Attached ${longDate(s.attachedAt)}, ${s.dead ? "out of use" : "in use"}` }))} />
        </section>
      )}

      <Fold title="How this record is kept" className="mt-12">
        <p>FlaconVault keeps this record. The seal is checked with a key only we hold, so nobody else can repeat that step.</p>
        {EXPERT_PAGES && p.asset && PROGRAM_ID && <ChainCopy serialHash={p.serialHash} grade={p.void ? Grade.VOID : p.grade} copiedScans={p.stats.onChainScanCount} />}
      </Fold>
      <p className="mt-6 text-sm text-muted">Anyone can read this page. It doesn&apos;t name the owner.</p>
    </div>
  );
}
