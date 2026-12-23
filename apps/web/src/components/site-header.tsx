import { SEAL_EXPLAINED, SEAL_EXPLAINED_URL } from "@/lib/links";
import { Logo } from "./logo";

/** The way home and one explanation. No menu, no wallet, no sign-in: whoever comes here has just tapped a seal. */
export function SiteHeader() {
  return (
    <header className="border-b border-line">
      <div className="container-wide flex h-[76px] items-center justify-between gap-4">
        <Logo />
        <a href={SEAL_EXPLAINED_URL} className="text-right text-sm font-medium leading-tight hover:text-link sm:text-base">{SEAL_EXPLAINED}</a>
      </div>
    </header>
  );
}
