import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { SolanaProviders } from "@/components/solana-providers";
import { EXPERT_PAGES } from "@/lib/config";

export const metadata: Metadata = { robots: { index: false, follow: false } };

/**
 * Condition check, certify console, wallet market and wallet pages (NEXT_PUBLIC_EXPERT_PAGES). Without the switch each
 * of them is "not found". With it they work, and a genuine result on /t also leads to the condition check. The wallet code
 * loads only here.
 */
export default function ExpertLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  if (!EXPERT_PAGES) notFound();
  return <SolanaProviders>{children}</SolanaProviders>;
}
