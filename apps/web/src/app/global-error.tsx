"use client";
import { useEffect } from "react";
import "./globals.css";
import { PAGE_NOT_LOADED } from "@/lib/seal-texts";
import { ResultPage } from "@/components/result-page";

/** Last-resort boundary: replaces the root layout when the layout itself fails, so it renders its own html/body. */
export default function GlobalError({ error }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => { console.error("[global error]", error); }, [error]);
  return (
    <html lang="en">
      <body className="min-h-dvh font-sans text-[15px] leading-relaxed">
        <ResultPage {...PAGE_NOT_LOADED} role="alert">
          {/* a full page load: the root layout or the router may be what failed, and reset() alone would draw the cached
              payload that holds the error again */}
          <button onClick={() => window.location.reload()} className="btn w-full">{PAGE_NOT_LOADED.button}</button>
          {error.digest && <p className="mt-4 text-sm text-muted">Reference {error.digest}</p>}
        </ResultPage>
      </body>
    </html>
  );
}
