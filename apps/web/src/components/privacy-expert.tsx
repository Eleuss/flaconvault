import { SAVE_BUTTON } from "@/lib/public-record";
import { PrivacySection } from "./privacy-section";

/** Every key the expert pages write in the browser (app/privacy/storage-keys.test.ts compares them with the code). */
const STORAGE: Array<[string, string]> = [
  ["fv.scanSession", "The condition check running in this browser (session code, expiry, page address), so a tap on the seal page can be handed to it. Cleared when the check ends; useless after 90 seconds."],
  ["fv.tapHandoff, fv.tapHandoffClaim", "A seal tap handed from the seal page to the condition check (the parameters of the seal's link). Taken within seconds; ignored after 3 minutes."],
  ["fv.pendingEvent.<order>", "An escrow transaction that landed while the server's confirmation failed (its signature, your wallet and the planned history entry), so the confirmation can be retried; removed once the server confirms it."],
  ["fv.lastTap", "The last chip without a pass (its number, pass number and reading number), for the certify page. Ignored after one hour."],
  ["fv.scanOwner (sessionStorage)", "Which browser tab started the condition check. Only in this tab; gone when the tab is closed."],
  ["walletName", "The wallet you picked, so it reconnects on your next visit."],
  ["SolanaMobileWalletAdapterDefaultAuthorizationCache", "Android only: the wallet app's authorization (wallet address and an access token from the wallet app)."],
  ["wc@2:…, @appkit/… (also IndexedDB)", "Only when you use WalletConnect: the WalletConnect session with your wallet app."],
  ["fv.demo, fv.devwallet.a, fv.devwallet.b", "Only in demo mode on development setups: the demo switch and the keys of the two demo wallets (in plain text in this browser)."],
];

/** The part of the privacy page about the expert pages (NEXT_PUBLIC_EXPERT_PAGES): condition checks and wallets. */
export function PrivacyExpert() {
  return (
    <>
      <PrivacySection title="When you check a bottle's condition">
        <p>
          A check saved with &ldquo;{SAVE_BUTTON}&rdquo; needs no wallet and no account. We store the tap, the readings of the card
          (heat, humidity, light), the fill level, your role in the check, the photos of the card, the country and place if you
          typed them, and whether you used Android, an iPhone or a computer. No GPS. The bottle&apos;s public data shows the readings, the fill
          level, the role, the country and the time. The photos, the place and the kind of device stay on our server.
        </p>
        <p>Keep faces, documents and anything personal out of the photos. They leave your browser only when you save the check or press &ldquo;Get signature&rdquo;.</p>
        <p>
          Photos and reports that a seal doesn&apos;t answer are limited per person. For that, your IP address stays in our service&apos;s
          memory for up to a day after an upload and up to an hour after a report.
        </p>
      </PrivacySection>

      <PrivacySection title="When you use your own wallet">
        <p>
          A check that you sign with your own wallet, a pass, a seal and an escrow order are entries on Solana. They are public,
          every node holds a copy, and <strong>nobody can change or delete them</strong>. They show wallet addresses, times, reading numbers,
          readings, the fill level, a fingerprint of the photos and of the record, and for an order its price and state. The place
          is never part of a transaction.
        </p>
        <p>
          While archiving is switched on, the full record of such a check, with the country and place you typed, the kind of device and
          the photos, also goes to Arweave through the Irys network. <strong>What is in that archive can never be deleted.</strong>
        </p>
        <p>
          Our server also keeps the wallet&apos;s address with its statistics (number of checks, agreement with other checks), public
          labels of partners, and reports that a seal doesn&apos;t answer, with the wallet address if one was connected.
        </p>
      </PrivacySection>

      <PrivacySection title="In your browser">
        <p>The condition check and the wallet pages use the browser&apos;s own storage, never cookies:</p>
        <dl className="divide-y divide-line border-y border-line text-sm">
          {STORAGE.map(([k, v]) => (
            <div key={k} className="grid gap-1 py-2 sm:grid-cols-[minmax(0,14rem)_1fr] sm:gap-4">
              <dt className="mono break-all text-ink">{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <p>You can remove all of it at any time in the browser&apos;s site settings.</p>
      </PrivacySection>

      <PrivacySection title="Services your browser talks to">
        <p>
          The wallet pages, and a pass that you compare with its copy, ask a Solana server. It sees your IP address and what you look up,
          with a wallet connected also the wallet&apos;s address. Then there is your wallet app, and the WalletConnect and Reown relay if you
          connect that way. &ldquo;Continue in Phantom&rdquo; and &ldquo;Continue in Solflare&rdquo; open this site in the wallet
          app with a one-time reference to your signed check. The Solana explorer and the Arweave gateway open only when you follow a
          link to them.
        </p>
      </PrivacySection>
    </>
  );
}
