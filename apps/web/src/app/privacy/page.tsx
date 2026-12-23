import type { Metadata } from "next";
import { EXPERT_PAGES } from "@/lib/config";
import { CONTACT_URL, HOME_URL } from "@/lib/links";
import { PrivacyExpert } from "@/components/privacy-expert";
import { PrivacySection } from "@/components/privacy-section";

export const metadata: Metadata = {
  title: "Privacy",
  description: "What FlaconVault stores when you hold your phone to a seal, where it is kept and how to have it deleted.",
};

/** From here on no check is copied to Solana any more. Set it to the month in which this version goes live. */
const COPIES_ENDED = "December 2026";

export default function PrivacyPage() {
  return (
    <div className="page-in container-page py-10 sm:py-16">
      <div className="max-w-[40rem]">
        <h1 className="headline text-[40px] leading-[44px]">Privacy</h1>
        <p className="mt-4 text-muted">
          No account, no cookies, no analytics and no advertising. A seal check stores that a seal was read, and when. It
          doesn&apos;t store who read it.
        </p>

        <PrivacySection title="When you hold your phone to a seal">
          <p>
            The seal&apos;s link carries the chip&apos;s number, a reading number and a one-time code. Our service checks them and
            stores them with the result, the pass number and the time. It doesn&apos;t ask where you are and doesn&apos;t store what
            phone you have.
          </p>
          <p>
            The bottle&apos;s public pass then shows that its seal was checked, and on which day. The public data behind that page
            also has the exact time and the reading number. None of it says who you are.
          </p>
          <p>
            We keep this for as long as the bottle has a pass, because the history is what the pass is for. A link we don&apos;t
            recognise is deleted after about a day.
          </p>
        </PrivacySection>

        <PrivacySection title="Checks from our test phase">
          <p>
            Until {COPIES_ENDED}, some checks were also copied to Solana&apos;s test network, a public blockchain. A copy has the time,
            the reading number and a fingerprint of the pass number and of the chip&apos;s number, nothing about you. We no longer
            make these copies. Nobody can delete the ones made before, and neither can we.
          </p>
          <p>
            A few people also saved a condition check: readings of the card on the bottle, the fill level, photos of that card and,
            if they typed it in, a country and a place. The country can be worked out from the copy. Checks signed with a wallet
            were copied together with the wallet&apos;s address, and their full record, photos included, may also be in Arweave, an
            archive that never deletes. We can delete what is on our own server, but not those copies.
          </p>
        </PrivacySection>

        {EXPERT_PAGES && <PrivacyExpert />}

        <PrivacySection title="Where it is kept">
          <p>
            The service that checks the seals runs at Railway, this website at Vercel. Both write server logs: the IP address, the
            time, the address that was opened (after a tap, that is the seal&apos;s link) and the browser. The logs serve to keep the
            service running and to stop abuse, and the two companies delete them after their usual period.
          </p>
          <p>
            In case our database breaks, an encrypted copy of it can also be stored at Backblaze, in Amsterdam. Only we can open
            it. It is deleted after 70 days.
          </p>
          <p>
            To hold back floods of requests, our service also keeps IP addresses in its memory for a few minutes. It doesn&apos;t
            write them to its database.
          </p>
          {!EXPERT_PAGES && <p>In your browser we store nothing.</p>}
        </PrivacySection>

        <PrivacySection title="Your rights">
          <p>
            You can ask what we hold about you and ask us to correct or delete it: <a href={CONTACT_URL} className="link">contact FlaconVault</a>.
            A seal check has nothing in it that names you, so tell us the pass number and the time if you mean a particular one.
          </p>
          <p>
            FlaconVault is responsible for your data. <a href={`${HOME_URL}/privacy`} className="link">Our main privacy page</a> explains
            your right to complain to a data protection authority. Before the store opens, it will also have our address.
          </p>
        </PrivacySection>

        <p className="mt-12 text-sm text-muted">Last updated {COPIES_ENDED}.</p>
      </div>
    </div>
  );
}
