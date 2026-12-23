import type { ReactNode } from "react";

export function PrivacySection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-10">
      <h2 className="headline text-2xl">{title}</h2>
      <div className="mt-3 space-y-3 text-muted [&_strong]:font-medium [&_strong]:text-ink">{children}</div>
    </section>
  );
}
