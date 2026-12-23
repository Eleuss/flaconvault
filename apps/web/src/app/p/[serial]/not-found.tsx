import { SEAL_EXPLAINED, SEAL_EXPLAINED_URL } from "@/lib/links";
import { PASS_NOT_FOUND } from "@/lib/seal-texts";
import { ResultPage } from "@/components/result-page";

export default function PassNotFound() {
  return <ResultPage {...PASS_NOT_FOUND}><a href={SEAL_EXPLAINED_URL} className="btn w-full">{SEAL_EXPLAINED}</a></ResultPage>;
}
