import { SEAL_EXPLAINED, SEAL_EXPLAINED_URL } from "@/lib/links";
import { START } from "@/lib/seal-texts";
import { HowToTap, ResultPage } from "@/components/result-page";

/** Nobody needs this page to check a bottle: the seal's own link opens /t. It says how to tap, for those who come here first. */
export default function HomePage() {
  return (
    <ResultPage {...START}>
      <HowToTap />
      <a href={SEAL_EXPLAINED_URL} className="btn mt-6 w-full">{SEAL_EXPLAINED}</a>
    </ResultPage>
  );
}
