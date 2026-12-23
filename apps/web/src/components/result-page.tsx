import type { ReactNode } from "react";
import {
  ChevronDown, Clock, CloudOff, History, Loader2, SearchX, ShieldAlert, ShieldCheck, ShieldEllipsis, ShieldOff, ShieldQuestion, ShieldX,
  Smartphone, type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/cn";
import { HOW_TO_TAP, type Fact, type Message, type PageState } from "@/lib/seal-texts";

/** Green only for a seal that has just answered; colour never stands alone, the icon and the title say the same. */
const LOOK: Record<PageState, [LucideIcon, string]> = {
  genuine: [ShieldCheck, "bg-ok-tint text-ok"],
  closed: [ShieldAlert, "bg-warn-tint text-warn"],
  not_new: [History, "bg-warn-tint text-warn"],
  no_pass: [ShieldQuestion, "bg-warn-tint text-warn"],
  sealing: [ShieldEllipsis, "bg-warn-tint text-warn"],
  pass_since: [Smartphone, "bg-none-tint text-none"],
  dead: [ShieldOff, "bg-bad-tint text-bad"],
  not_recognised: [ShieldX, "bg-bad-tint text-bad"],
  earlier: [Clock, "bg-none-tint text-none"],
  busy: [Clock, "bg-none-tint text-none"],
  checking: [Loader2, "bg-none-tint text-none"],
  not_loaded: [CloudOff, "bg-none-tint text-none"],
  down: [CloudOff, "bg-none-tint text-none"],
  failed: [CloudOff, "bg-none-tint text-none"],
  no_tap: [Smartphone, "bg-none-tint text-none"],
  handed_back: [Smartphone, "bg-none-tint text-none"],
  handed_away: [Smartphone, "bg-none-tint text-none"],
  not_found: [SearchX, "bg-none-tint text-none"],
};

/** One message in the middle of a phone: an icon, a headline, one explanation, the facts, one thing to do. */
export function ResultPage({ state, title, text, facts = [], children, role }: {
  state: PageState; title: ReactNode; text: string; facts?: readonly Fact[]; children?: ReactNode; role?: "alert" | "status";
}) {
  const [Icon, look] = LOOK[state];
  return (
    <div className="page-in container-narrow py-10 sm:py-16" role={role}>
      <div className={cn("flex h-12 w-12 items-center justify-center rounded-full", look)}>
        <Icon className={cn("h-6 w-6", state === "checking" && "motion-safe:animate-spin")} aria-hidden />
      </div>
      <h1 className="headline mt-5 text-[32px] leading-[38px]">{title}</h1>
      <p className="mt-3 text-muted">{text}</p>
      {facts.length > 0 && <Facts rows={facts} className="mt-6" />}
      {children && <div className="mt-6">{children}</div>}
    </div>
  );
}

/**
 * Something didn't load. The button is a plain link on purpose: a full page load always asks the server and never brings
 * back a copy of this page that the browser still holds.
 */
export function LoadAgain({ message, href }: { message: Message; href: string }) {
  return <ResultPage {...message}><a href={href} className="btn w-full">{message.button}</a></ResultPage>;
}

/** What is known, as rows: the label on the left, the value on the right. */
export function Facts({ rows, className }: { rows: readonly Fact[]; className?: string }) {
  return (
    <dl className={cn("card divide-y divide-line", className)}>
      {rows.map(({ label, value }) => (
        <div key={label} className="flex justify-between gap-4 px-4 py-3 text-sm">
          <dt className="shrink-0 text-muted">{label}</dt>
          <dd className="min-w-0 break-words text-right font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Where to hold the phone, for everybody who isn't here because of a tap. */
export function HowToTap({ className }: { className?: string }) {
  return (
    <dl className={cn("card divide-y divide-line", className)}>
      {HOW_TO_TAP.map(({ label, value }) => (
        <div key={label} className="px-4 py-3 text-sm">
          <dt className="font-medium">{label}</dt>
          <dd className="mt-0.5 text-muted">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Closed by default: what only some people want to know. */
export function Fold({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  return (
    <details className={cn("group border-t border-line pt-4 text-sm", className)}>
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded font-medium [&::-webkit-details-marker]:hidden">
        {title}
        <ChevronDown className="h-4 w-4 shrink-0 text-muted transition-transform group-open:rotate-180" aria-hidden />
      </summary>
      <div className="mt-3 space-y-3 text-muted">{children}</div>
    </details>
  );
}
