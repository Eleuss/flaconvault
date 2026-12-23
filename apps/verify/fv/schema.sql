-- FlaconVault verify — SQLite schema (briefing §10 plus what the server needs).
-- Hashes are stored as lowercase hex WITHOUT 0x. Timestamps are unix seconds (int).

CREATE TABLE IF NOT EXISTS passports (
  serial        TEXT PRIMARY KEY,
  serial_hash   TEXT NOT NULL UNIQUE,
  brand         TEXT NOT NULL,
  name          TEXT NOT NULL,
  batch         TEXT,
  asset         TEXT,                 -- Metaplex Core asset pubkey (base58) or NULL
  issuer        TEXT,                 -- partner pubkey (base58) or NULL
  issuer_label  TEXT,
  grade         INTEGER NOT NULL DEFAULT 0,
  void          INTEGER NOT NULL DEFAULT 0,
  created_at    INTEGER NOT NULL,
  chain_copy    INTEGER NOT NULL DEFAULT 0,  -- 1: scans of this pass are also copied to Solana (fv.relayer), 0: they are not
  origin        TEXT NOT NULL DEFAULT 'chain',  -- 'chain': came with a mint transaction (or the demo seed); 'own': sealed by us, nothing on a network changes it
  concentration TEXT,                 -- what the bottle says (EDP, EDT, Parfum …) or NULL
  volume_ml     INTEGER               -- size of the bottle, or NULL
);

CREATE TABLE IF NOT EXISTS seals (
  uid_hash      TEXT PRIMARY KEY,
  uid_hex       TEXT NOT NULL UNIQUE, -- 14 hex chars, uppercase
  serial        TEXT NOT NULL REFERENCES passports(serial) ON DELETE CASCADE,
  kind          INTEGER NOT NULL,     -- seal_kind enum (0 BOX, 1 NECK)
  last_counter  INTEGER NOT NULL DEFAULT 0,
  dead          INTEGER NOT NULL DEFAULT 0,
  attached_at   INTEGER NOT NULL,
  key_no        INTEGER NOT NULL DEFAULT 1,  -- the chip key it was made with (Settings.chip_keys); it answers to no other
  key_check     TEXT,                        -- tells that key from another one under the same number (fv.service.key_check); set by the seal's taps
  recheck       INTEGER NOT NULL DEFAULT 0   -- 1 after a restore (fv.repair): last_counter may be too low, so the next tap only sets it
);
CREATE INDEX IF NOT EXISTS seals_serial ON seals(serial);

CREATE TABLE IF NOT EXISTS events (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  serial        TEXT NOT NULL REFERENCES passports(serial) ON DELETE CASCADE,
  type          INTEGER NOT NULL,     -- event enum
  ts            INTEGER NOT NULL,
  actor_pubkey  TEXT,
  actor_label   TEXT,
  tx_sig        TEXT,
  status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','failed','reported')),  -- reported: unverified SEAL_DEAD report (no effect)
  seal_uid_hash TEXT,
  payload_json  TEXT NOT NULL DEFAULT '{}',
  ar_bundle     TEXT,
  ar_media      TEXT,
  grade_after   INTEGER,
  country       TEXT,
  city          TEXT,
  resume_hash   TEXT                  -- sha256 hex of the one-time resume token of a pending signed scan (GET /api/verify/{id})
);
CREATE INDEX IF NOT EXISTS events_serial_ts ON events(serial, ts);
CREATE INDEX IF NOT EXISTS events_actor ON events(actor_pubkey);

CREATE TABLE IF NOT EXISTS attesters (
  pubkey            TEXT PRIMARY KEY,
  first_seen        INTEGER NOT NULL,
  scan_count        INTEGER NOT NULL DEFAULT 0,
  certified_count   INTEGER NOT NULL DEFAULT 0,
  escrows_ok        INTEGER NOT NULL DEFAULT 0,
  escrows_disputed  INTEGER NOT NULL DEFAULT 0,
  agree_count       INTEGER NOT NULL DEFAULT 0,
  compare_count     INTEGER NOT NULL DEFAULT 0,
  label             TEXT,
  is_partner        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS nonces (
  nonce_hex     TEXT PRIMARY KEY,     -- 64 hex chars
  issued_at     INTEGER NOT NULL,
  expires_at    INTEGER NOT NULL,
  used_at       INTEGER,
  media_files   INTEGER NOT NULL DEFAULT 0   -- files uploaded to /api/media under this nonce (at most 6)
);

-- Every /t hit, every /api/verify tap and every simulator no-response; the web /t page reads these by id.
CREATE TABLE IF NOT EXISTS taps (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            INTEGER NOT NULL,
  source        TEXT NOT NULL DEFAULT 't',   -- 't' | 'verify' | 'sim'
  uid_hex       TEXT,
  ctr           INTEGER,
  cmac          TEXT,
  verdict       TEXT NOT NULL,
  serial        TEXT,
  message       TEXT NOT NULL,
  adopt_hash    TEXT,                        -- sha256 hex of the one-time adoption token handed out by /t (VALID taps only)
  adopted_at    INTEGER,                     -- set when /api/verify adopted the tap (once)
  key_no        INTEGER NOT NULL DEFAULT 1   -- the chip key of a genuine tap
);
CREATE INDEX IF NOT EXISTS taps_uid ON taps(uid_hex, ctr);

-- Simulator only (FV_DEV_SIMULATOR=true).
CREATE TABLE IF NOT EXISTS sim_tags (
  uid_hex       TEXT PRIMARY KEY,
  key_hex       TEXT NOT NULL,
  counter       INTEGER NOT NULL DEFAULT 0,
  alive         INTEGER NOT NULL DEFAULT 1,
  created_at    INTEGER NOT NULL,
  serial        TEXT,
  last_url      TEXT
);

-- Uploaded seal frames: sha256 of the stored file → Arweave links (filled when FV_ARWEAVE=true).
CREATE TABLE IF NOT EXISTS media (
  sha256        TEXT PRIMARY KEY,     -- lowercase hex, no 0x
  bytes         INTEGER NOT NULL,
  files         INTEGER NOT NULL,
  content_type  TEXT,
  ar            TEXT,                 -- ar://<id> of the stored (concatenated) file
  url           TEXT,                 -- https gateway url of the same
  ar_preview    TEXT,                 -- https gateway url of a viewable image (first frame) or NULL
  created_at    INTEGER NOT NULL
);

-- Escrow Order accounts as last seen on chain by the reconcile job. One row per listing: a re-list on the same Order
-- PDA (after close_order) has a new listed_at, so finished orders keep counting for the escrow statistics.
CREATE TABLE IF NOT EXISTS escrow_orders (
  order_pda     TEXT NOT NULL,        -- escrow Order PDA (base58)
  listed_at     INTEGER NOT NULL,
  passport      TEXT NOT NULL,        -- flacon Passport PDA (base58)
  seller        TEXT NOT NULL,
  buyer         TEXT,                 -- NULL until reserved
  price         INTEGER NOT NULL,     -- USDC base units (6 dp)
  state         INTEGER NOT NULL,     -- ORDER_STATE_* (5 RELEASED, 7 DISPUTE, …)
  updated_at    INTEGER NOT NULL,
  PRIMARY KEY (order_pda, listed_at)
);
CREATE INDEX IF NOT EXISTS escrow_orders_seller ON escrow_orders(seller);
CREATE INDEX IF NOT EXISTS escrow_orders_buyer ON escrow_orders(buyer);

-- Arweave archiving queue (reconcile backfill): per confirmed SCAN, failed attempts and when to try again, so one row
-- that keeps failing (e.g. media the Irys balance cannot pay for) never blocks the bundles of the others. done = nothing
-- left to archive (bundle uploaded, media uploaded or not available). No row = never tried.
CREATE TABLE IF NOT EXISTS arweave_queue (
  event_id      INTEGER PRIMARY KEY,  -- events.id (AUTOINCREMENT: never reused)
  attempts      INTEGER NOT NULL DEFAULT 0,
  next_at       INTEGER NOT NULL DEFAULT 0,
  done          INTEGER NOT NULL DEFAULT 0,
  last_error    TEXT,                 -- error code of the last failed upload (insufficient_balance, timeout, …)
  updated_at    INTEGER NOT NULL
);

-- Decoded chain state cached by the reconcile job (key 'registry': authority, server keys, partners, sites).
CREATE TABLE IF NOT EXISTS chain_state (
  key           TEXT PRIMARY KEY,
  value_json    TEXT NOT NULL,
  updated_at    INTEGER NOT NULL
);

-- Public-record relay (docs/public-record.md §9.3): one row per FVSCAN2 the relayer may send, only for scans of passes
-- with a copy (passports.chain_copy). The message is built and signed once, when the row is created (D13). The partial
-- unique index is the idempotency guarantee: at most one live row per (seal, counter). `lamports`: while `sending` the
-- fee estimate charged to relay_budget, once terminal the fee actually paid (meta.fee). Added by CREATE TABLE IF NOT
-- EXISTS, so an older database gains the tables on start.
CREATE TABLE IF NOT EXISTS relay_tx (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  kind          TEXT NOT NULL DEFAULT 'scan',     -- 'scan' (P1); later 'holding', 'claim'
  ref           TEXT NOT NULL,                    -- idempotency key; kind 'scan': '<seal uid_hash hex>:<counter>'
  event_id      INTEGER REFERENCES events(id) ON DELETE SET NULL,   -- the SCAN event this row records
  seal_uid_hash TEXT NOT NULL,
  counter       INTEGER NOT NULL,
  purpose       INTEGER NOT NULL,                 -- purpose enum
  actor_kind    INTEGER NOT NULL,                 -- actor_kind enum
  msg_hex       TEXT,                             -- FVSCAN2 (256 bytes)
  server_sig    TEXT,                             -- hex, Ed25519 over msg
  key_id        INTEGER,
  server_pubkey TEXT,                             -- hex, the scan key that signed msg (sent in the Ed25519 instruction)
  bundle_json   TEXT,                             -- canonical v2 bundle
  due_at        INTEGER NOT NULL,
  deadline_at   INTEGER NOT NULL,                 -- msg ts + 570
  status        TEXT NOT NULL CHECK (status IN ('queued','sending','recorded','over_cap','failed','replaced')),
  reason        TEXT,                             -- §9.6
  sig           TEXT,                             -- tx signature of the current attempt; the landed one once recorded
  last_valid_height INTEGER,                      -- lastValidBlockHeight of the current attempt
  earlier_sigs  TEXT,                             -- JSON [{sig, estimate}]: attempts sent and given up on (§9.5)
  attempts      INTEGER NOT NULL DEFAULT 0,
  lamports      INTEGER NOT NULL DEFAULT 0,       -- fee actually paid (meta.fee); the charged estimate while sending
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS relay_tx_live_ref ON relay_tx(kind, ref) WHERE status IN ('queued','sending','recorded');
CREATE INDEX IF NOT EXISTS relay_tx_seal ON relay_tx(seal_uid_hash, created_at);
CREATE INDEX IF NOT EXISTS relay_tx_due ON relay_tx(status, due_at);
CREATE TABLE IF NOT EXISTS relay_budget (day TEXT PRIMARY KEY, lamports INTEGER NOT NULL DEFAULT 0);  -- 'YYYY-MM-DD' UTC

-- A bottle being sealed (fv.sealing), from the first tap of its new seal to the second. Before the second tap there is no
-- pass, no seal and no entry. Nothing in here is ever shown to a visitor.
CREATE TABLE IF NOT EXISTS sealings (
  id            TEXT PRIMARY KEY,     -- 32 hex characters, made by the marketplace before it asks
  staff         TEXT NOT NULL,        -- the marketplace's number for the person, never a name
  uid_hex       TEXT NOT NULL,        -- the chip, which belongs to this sealing until it ends
  key_no        INTEGER NOT NULL,     -- its chip key
  first_tap     INTEGER NOT NULL,     -- taps.id
  start_counter INTEGER NOT NULL,     -- the highest counter of the chip seen at the start: the second tap has a higher one
  started_at    INTEGER NOT NULL,
  ends_at       INTEGER NOT NULL,     -- an open one is over from then on, whether anything runs or not
  state         TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','done','cancelled','expired')),
  ended_at      INTEGER,
  serial        TEXT,                 -- the pass, once it is done
  content_json  TEXT                  -- what the person confirmed (place, photo, bottle), once it is done
);
CREATE UNIQUE INDEX IF NOT EXISTS sealings_open_chip ON sealings(uid_hex) WHERE state='open';
CREATE INDEX IF NOT EXISTS sealings_serial ON sealings(serial);
CREATE INDEX IF NOT EXISTS sealings_ended ON sealings(state, ended_at);

-- Who made or changed a pass of our own, and what it said before and after. A visitor learns the day of a change, no more.
CREATE TABLE IF NOT EXISTS pass_log (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            INTEGER NOT NULL,
  serial        TEXT NOT NULL,
  staff         TEXT NOT NULL,
  action        TEXT NOT NULL CHECK (action IN ('seal','correct','close','reopen')),
  market_key    INTEGER,              -- the marketplace's key that signed the request (FV_MARKET_KEYS); NULL: by hand, on the server
  before_json   TEXT,
  after_json    TEXT
);
CREATE INDEX IF NOT EXISTS pass_log_serial ON pass_log(serial, id);

-- Ids of the marketplace's signed requests (fv.market): each is good once. Kept until nobody could send it again.
CREATE TABLE IF NOT EXISTS market_requests (
  id            TEXT PRIMARY KEY,
  keep_until    INTEGER NOT NULL
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS market_requests_keep ON market_requests(keep_until);

-- Copies of this database sent to a storage outside (fv.backup). A row is written before its copy is made, so every copy says
-- when that was: its newest row is its own, still without sent_at.
CREATE TABLE IF NOT EXISTS backup_log (
  name          TEXT PRIMARY KEY,
  made_at       INTEGER NOT NULL,
  sent_at       INTEGER,              -- NULL: the storage never confirmed it
  bytes         INTEGER
);
