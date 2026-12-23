import { SEAL_EXPLAINED, SEAL_EXPLAINED_URL } from "@/lib/links";
import { PAGE_NOT_FOUND } from "@/lib/seal-texts";
import { ResultPage } from "@/components/result-page";

export default function NotFound() {
  return <ResultPage {...PAGE_NOT_FOUND}><a href={SEAL_EXPLAINED_URL} className="btn w-full">{SEAL_EXPLAINED}</a></ResultPage>;
}
