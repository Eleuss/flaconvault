"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { retryBoundary } from "@/lib/retry";
import { PAGE_NOT_LOADED } from "@/lib/seal-texts";
import { ResultPage } from "@/components/result-page";

/** Error boundary for every page below the root layout (header and footer stay). */
export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const router = useRouter();
  useEffect(() => { console.error("[page error]", error); }, [error]);
  return (
    <ResultPage {...PAGE_NOT_LOADED} role="alert">
      <button onClick={() => retryBoundary(router, reset)} className="btn w-full">{PAGE_NOT_LOADED.button}</button>
      {error.digest && <p className="mt-4 text-sm text-muted">Reference {error.digest}</p>}
    </ResultPage>
  );
}
