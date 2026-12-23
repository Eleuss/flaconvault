import Link from "next/link";
import { CONTACT_URL, SEAL_EXPLAINED, SEAL_EXPLAINED_URL } from "@/lib/links";

export function SiteFooter() {
  return (
    <footer className="mt-20 bg-surface">
      <div className="container-wide flex flex-col gap-4 py-10 text-sm text-muted sm:flex-row sm:items-center sm:justify-between">
        <nav aria-label="Footer" className="flex flex-wrap gap-x-6 gap-y-3">
          <a href={SEAL_EXPLAINED_URL} className="hover:text-ink">{SEAL_EXPLAINED}</a>
          <Link href="/privacy" className="hover:text-ink">Privacy</Link>
          <a href={CONTACT_URL} className="hover:text-ink">Contact</a>
        </nav>
        <p>© {new Date().getFullYear()} FlaconVault</p>
      </div>
    </footer>
  );
}
