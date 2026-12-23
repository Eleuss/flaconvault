# @flaconvault/web

Next.js 15 App Router with React 19, mobile first. These are the pages a FlaconVault seal opens: the seal check and the
bottle's pass. The marketplace (https://flaconvault.com) is a separate application.

```bash
cp apps/web/.env.example apps/web/.env.local      # local values; never put a secret in a NEXT_PUBLIC_* variable
npm run dev -w @flaconvault/web                  # http://localhost:3000 (copies OpenCV.js and the card files into public/)
npm run test -w @flaconvault/web                 # unit tests (node:test via tsx, tsconfig.test.json)
npm run web:typecheck && npm run web:lint      # what CI runs (tsc --noEmit, then next lint inside apps/web)
```

`next lint` is deprecated in Next 15.5 and is removed in Next 16; before that upgrade the `lint` script has to move to
the ESLint CLI.

The seal check and the pass pages read from the verification server alone (`NEXT_PUBLIC_VERIFY_URL`, default
`http://localhost:8787`). They need no wallet, no Solana RPC and no program id.

## Two kinds of pages

**For everybody:** `/t` (what a seal's link opens), `/p/[serial]` (the bottle's pass), `/`, `/privacy`. They look and
speak like the marketplace and load no wallet code (`src/app/expert-switch.test.ts` checks the imports). They name a chain
in one place: `/privacy` says that the copies from the test phase can't be deleted (`src/lib/wording.test.ts`).

**For partners and people with their own wallet:** everything under `src/app/(expert)` and the Solana Action endpoints.
They answer "not found" unless `NEXT_PUBLIC_EXPERT_PAGES=true`, and no public page links to them otherwise; the verifier
needs `FV_EXPERT_API=true` for them. These pages use Solana: `NEXT_PUBLIC_SOLANA_RPC`, `NEXT_PUBLIC_PROGRAM_ID`,
`NEXT_PUBLIC_ESCROW_PROGRAM_ID` and `NEXT_PUBLIC_SOLANA_CLUSTER` (`devnet`, `mainnet` or `localnet`; default `devnet`;
explorer links follow it).

## After a tap

1. The seal's link opens `/t` with the chip's parameters. `TapGate` first asks `{NEXT_PUBLIC_VERIFY_URL}/health` (2 s).
   Without an `ok` answer the page says that the check isn't available; the tap is unused, so its button checks the same
   tap again.
2. Otherwise the phone goes to the verifier's `/t`, which checks the tap, saves it in the bottle's history and sends the
   phone back to `/t?tap=<id>&k=<token>`. Refused for too many requests it comes back as `/t?error=busy` with the tap's
   parameters (still unused), after an unexpected error as `/t?error=failed`, and with a link that no chip of ours made as
   `/t?error=not_recognised`, which warns the visitor.
3. `src/lib/seal-result.ts` turns the stored tap and the pass into the page: every state, its words and its one button.
   "Seal genuine" is said for 3 minutes. After that, also on a page left open, it says when the check was. A repeated or
   unknown link never leads to a pass. A pass that is closed never gets the green result, so there is no result while the
   pass can't be loaded: the page offers to load it again.
4. A chip without a pass gets "This seal has no pass", and "Sealing not finished" while its bottle is being sealed. With
   `STAFF_URL` set, both have a button for our staff that takes the tap to the marketplace, where the bottle is sealed
   (`docs/sealing-api.md`).

The tap is saved in FlaconVault's own database at that moment, and nothing waits for a network. `record` in the
verifier's answer names the entry (`src/lib/public-record.ts`). New checks are copied to Solana only for passes that
somebody has switched to it (`passports.chain_copy` on the verifier, 0 for every pass). Passes made so far have an older
copy; their page names it only with the expert pages on.

The words live in `src/lib/seal-texts.ts` and `src/lib/seal-result.ts`, the lines of the history in
`src/lib/pass-history.ts`.

## Routes

| Route | Purpose |
|---|---|
| `/` | how to tap, for somebody who has no tap |
| `/t` | the seal check, see above |
| `/p/[serial]` | the bottle's pass: who sealed it and when, concentration, size, batch code, when its seal was last checked, its history. With the expert pages on, a pass can be compared with its copy on Solana under "How this record is kept" |
| `/privacy` | what is stored where; the part about wallets and archives only with the expert pages on |
| `/dev` | simulator console (only with `NEXT_PUBLIC_DEV_SIMULATOR=true`; `/dev?demo=1` / `?demo=0` switches demo mode for this browser; Reset + Seed asks for the verifier's `FV_ADMIN_TOKEN`, keeps it in page memory only, and is refused while the verifier has none set) |
| `/dev/vision` | the card-reader lab (with the simulator or the expert pages on) |

With `NEXT_PUBLIC_EXPERT_PAGES=true` also:

| Route | Purpose |
|---|---|
| `/scan` | condition check: session, tap (a VALID tap from `/t` can be adopted within 180 s), photos of the indicator card (5 frames, majority vote), then "Save to the bottle's history" (no wallet) or, under "Advanced" and for certified scans, server signature and `record_scan` with the wallet. An order's shipping and receipt scans take the wallet way directly (`/scan?role=1` or `2` with `&flow=wallet`). `/scan?resume=<eventId>.<token>` reloads a pending signed scan inside a wallet app's browser |
| `/certify` | partner console: Metaplex Core asset (`uri` = the verifier's `/api/passport/<serial>/metadata.json`), `mint_passport` (with `init_holding_v1` in the same transaction once the cluster has a HolderConfig; an existing passport of the wallet without its Holding gets `init_holding_v1` alone), `attach_seal`, printable card |
| `/market`, `/market/[serial]`, `/market/o/[order]` | escrow market: listings, the orders of one passport, one order by its PDA (reserve with the agreed price, ship, receipt scan, release, timeouts, disputes, admin resolve) |
| `/wallet/[pubkey]` | attester page (scans, partner badge from the on-chain registry, escrow counters) |
| `/actions.json`, `/api/actions/verify-buy` | Solana Action (Blink) for buying a listed bottle: `?order=<pda>&price=<base units>`; the chained `/confirm` callback posts the RESERVE event |

## Demo mode

Dev wallets, the burner wallet, airdrop buttons, test images and the virtual-tap card exist for local development and
the demo video. They appear only when `NEXT_PUBLIC_DEV_SIMULATOR=true` **and** the page runs on localhost or demo mode
was switched on in that browser (`src/lib/demo.ts`). Production sets `NEXT_PUBLIC_DEV_SIMULATOR=false`, which also
removes `/dev`.
