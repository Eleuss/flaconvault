import { HOME_URL } from "@/lib/links";

/** The bottle mark and the wordmark, as on flaconvault.com. The logo is the way home: it leads to the marketplace. */
export function Logo({ height = 26 }: { height?: number }) {
  return (
    <a href={HOME_URL} className="inline-flex shrink-0 items-center gap-2.5 rounded-full" aria-label="FlaconVault home">
      <LogoMark height={height} />
      <span className="headline leading-none" style={{ fontSize: Math.round(height * 0.88) }}>FlaconVault</span>
    </a>
  );
}

/**
 * The path of public/logo-mark.svg, drawn into the page so that it can take the mode's colour (--mark in globals.css).
 * One flat colour; the keyhole is a hole, so the ground shows through.
 */
function LogoMark({ height }: { height: number }) {
  return (
    <svg viewBox="0 0 47 75" width={Math.round((height * 47) / 75)} height={height} aria-hidden="true" className="shrink-0 text-mark">
      <path
        fill="currentColor"
        fillRule="evenodd"
        clipRule="evenodd"
        d="M36.6552 13.4547C36.6552 14.9807 36.4018 16.4474 35.9348 17.8147C35.4815 19.1419 36.3694 20.7305 37.7718 20.7305L41.7372 20.7305C44.489 20.7305 46.6593 23.0714 46.4514 25.8153L43.0627 70.5466C42.8759 73.012 40.821 74.9171 38.3485 74.9171L8.11671 74.9171C5.64421 74.9171 3.58929 73.012 3.40251 70.5466L0.0137868 25.8153C-0.194083 23.0714 1.97622 20.7305 4.72799 20.7305L8.69386 20.7305C10.0963 20.7305 10.9842 19.1419 10.5309 17.8147C10.0639 16.4474 9.81046 14.9807 9.81046 13.4547C9.81046 6.02387 15.8199 0 23.2328 0C30.6458 0 36.6552 6.02388 36.6552 13.4547Z M28.2166 39.8241C28.2166 40.9605 27.8446 42.009 27.2171 42.8514C26.787 43.4288 26.542 44.1622 26.7589 44.8488C27.1503 46.0876 27.5417 47.3259 27.933 48.5637C28.4932 50.336 29.052 52.1037 29.6107 53.8732C29.7309 54.254 29.4487 54.642 29.0493 54.642L17.2108 54.642C16.8114 54.642 16.5292 54.254 16.6494 53.8732C17.2092 52.1003 17.769 50.3294 18.3287 48.5584C18.7429 47.2482 19.1567 45.9389 19.5706 44.6289C19.778 43.9723 19.5624 43.2696 19.1713 42.7028C18.6085 41.8871 18.2783 40.8946 18.2783 39.8241C18.2783 37.045 20.5031 34.7921 23.2475 34.7921C25.9919 34.7921 28.2166 37.045 28.2166 39.8241Z"
      />
    </svg>
  );
}
