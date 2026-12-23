import { HOME_URL } from "@/lib/links";

/** The bottle mark and the wordmark, as on flaconvault.com. The logo is the way home: it leads to the marketplace. */
export function Logo({ height = 26 }: { height?: number }) {
  return (
    <a href={HOME_URL} className="inline-flex shrink-0 items-center gap-2.5 rounded-full" aria-label="FlaconVault home">
      {/* eslint-disable-next-line @next/next/no-img-element -- a small SVG, nothing for the image optimiser to do */}
      <img src="/logo-mark.svg" alt="" width={Math.round((height * 47) / 75)} height={height} />
      <span className="headline leading-none" style={{ fontSize: Math.round(height * 0.88) }}>FlaconVault</span>
    </a>
  );
}
