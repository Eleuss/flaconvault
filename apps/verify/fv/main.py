"""
FlaconVault verification server — app factory.

  uv run uvicorn fv.main:app --port 8787 --reload
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from fv import arweave, backup, relayer, routes_admin, routes_api, routes_chain, routes_dev, routes_sealing, routes_tag
from fv.bodylimit import BodySizeLimit
from fv.chain import Rpc, decode_registry, pda_registry
from fv.config import Settings, settings_from_env
from fv.db import Database, get_chain_state, replace_placeholder_shop, seal_key_numbers
from fv.ratelimit import forget_idle
from fv.reconcile import reconcile_once
from fv.seed import count_seed_rows, run_seed
from fv.service import wrong_chip_keys

log = logging.getLogger("fv")
ARWEAVE_PROBE_S = 3600          # Irys balance probe interval of the background loop


def simulator_key_problem(settings: Settings, db: Database, rpc) -> str | None:
    """
    With the simulator on against a shared cluster: is FV_SERVER_ED25519_SEED a live server key of the on-chain registry?
    One registry read at startup (getAccountInfo); if the RPC cannot be read, the registry the reconcile job cached in
    chain_state for the same program. None = fine (or not checkable — logged as an error, the start is not blocked).
    """
    if not settings.dev_simulator or not settings.program_id or settings.rpc_is_local:
        return None
    keys = None
    try:
        data = rpc.get_account_info(pda_registry(settings.program_id))
        keys = decode_registry(data)["serverKeys"] if data is not None else []   # no registry there: nothing registered
    except Exception as exc:  # noqa: BLE001 — RPC down, garbage account: fall back to the cached registry
        log.warning("simulator key check: registry read failed (%s)", exc)
    if keys is None:
        with db.connect() as conn:
            st = get_chain_state(conn, "registry")
        if st and (st["value"] or {}).get("programId") == settings.program_id:
            keys = st["value"].get("serverKeys") or []
    if keys is None:
        log.error("simulator on against %s (program %s): the registry could not be read, so it is NOT checked that "
                  "FV_SERVER_ED25519_SEED is a dev-only key — never run the simulator with a registered seed",
                  settings.solana_rpc, settings.program_id)
        return None
    return settings.registered_key_problem(keys, int(time.time()))


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or settings_from_env()
    if not logging.getLogger().handlers:   # uvicorn configures only its own loggers; make fv.* visible
        logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
    db = Database(settings.db_path)

    async def reconcile_loop(app: FastAPI) -> None:
        interval = settings.reconcile_interval_s
        await asyncio.sleep(min(5, interval))
        last_probe: float | None = None
        while True:
            forget_idle(app)                                                 # addresses the rate limits no longer need
            t = asyncio.get_running_loop().time()
            archiving = settings.program_id and arweave.enabled(settings)    # reconcile_once archives only with both
            if archiving and (last_probe is None or t - last_probe >= ARWEAVE_PROBE_S):
                last_probe = t
                try:   # Irys balance (read-only) → /health, so an unfunded or drained wallet is visible before uploads fail
                    await asyncio.to_thread(arweave.probe, settings)
                except Exception:  # noqa: BLE001
                    log.exception("arweave probe failed")
            try:
                # the public-record step settles relay rows through the relay loop's own client (primary + fallback)
                summary = await asyncio.to_thread(reconcile_once, db, settings, app.state.rpc, relay_rpc=app.state.relay_rpc)
                media = summary.get("media") or {}
                if (summary["checked"] or summary["failed"] or summary["refreshed"]["passports"] or summary["refreshed"]["seals"]
                        or media.get("rows") or media.get("files")):
                    log.info("reconcile: %s", summary)
            except Exception:  # noqa: BLE001 — keep the loop alive (validator down, RPC error, …)
                log.exception("reconcile cycle failed")
            await asyncio.sleep(interval)

    async def relay_loop(app: FastAPI) -> None:
        """The public-record relay (fv.relayer): confirms what was sent (first at start), then sends what is due."""
        state: relayer.RelayState = app.state.relay
        state.bind(asyncio.get_running_loop())
        while True:
            try:
                summary = await asyncio.to_thread(relayer.relay_once, db, settings, app.state.relay_rpc, state)
                if summary.get("sent") or summary.get("expired") or any((summary.get("confirm") or {}).get(k)
                                                                          for k in ("recorded", "rejected", "requeued", "expired")):
                    log.info("relay: %s", summary)
            except Exception:  # noqa: BLE001 — keep the loop alive (RPC down, …)
                log.exception("relay cycle failed")
            await state.sleep(settings.relay_interval_s)

    async def backup_loop() -> None:
        """fv.backup decides when a copy is due. One that failed is tried again after a pause, and nothing else waits for it."""
        while True:
            await asyncio.sleep(60)
            try:
                if await asyncio.to_thread(backup.run, db, settings):
                    log.info("backup: a copy of the database is stored")
            except Exception:  # noqa: BLE001 — keep the loop alive (storage down, …)
                log.exception("backup failed")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.check_startup()      # forgeable keys (factory / all-zero master without the simulator), simulator with real keys
        if not settings.admin_token:
            log.info("FV_ADMIN_TOKEN not set: POST /api/reconcile is disabled (the background loop still runs)")
        db.init()
        with db.connect() as conn:
            missing = seal_key_numbers(conn) - set(settings.chip_keys)
        if missing:                   # every one of these seals would read as a forged one, and nothing would say why
            raise RuntimeError(f"refusing to start: the database holds seals with chip key {', '.join(map(str, sorted(missing)))}, "
                               "which FV_MASTER_KEYS does not have")
        with db.connect() as conn:
            app.state.wrong_chip_keys = wrong_chip_keys(conn, settings)
        for number in app.state.wrong_chip_keys:
            log.error("chip key %s is not the one its seals were made with, so they would all read as forged ones: GET /health is "
                      "not ok and the web sends no taps until the right key is set", number)
        if not settings.seed_enabled:
            with db.connect() as conn:
                renamed = replace_placeholder_shop(conn)
            if renamed:
                log.info("placeholder shop name replaced by our own on %s passes", renamed)
        problem = simulator_key_problem(settings, db, app.state.rpc)
        if problem:
            raise RuntimeError("refusing to start: " + problem)
        settings.media_dir.mkdir(parents=True, exist_ok=True)
        problem = arweave.config_problem(settings)
        if problem:
            log.error("arweave archiving will not work: %s", problem)
        elif arweave.enabled(settings):
            log.info("arweave archiving on (Irys %s); failures are reported by GET /api/admin/status", settings.irys_network)
        if db.is_empty() and settings.seed_path.exists():
            if settings.seed_enabled:
                counts = run_seed(db, settings)
                log.info("seeded empty database from %s (demo data, signed with a throwaway key): %s", settings.seed_path, counts)
            else:
                log.info("empty database: demo seed not loaded (FV_DEV_SIMULATOR and FV_SEED_DEMO are off)")
        elif not settings.seed_enabled and settings.seed_path.exists():
            with db.connect() as conn:
                leftover = count_seed_rows(conn, settings.seed_path)
            if leftover:
                log.warning("database holds %s events from the demo seed (fake txSigs / seed-signed scans) although this is "
                            "not a demo deployment — review POST /api/admin/purge-seed (dry run), then apply it", leftover)
        task = None
        if settings.reconcile_interval_s > 0:
            task = asyncio.create_task(reconcile_loop(app))
            if settings.program_id:
                log.info("reconcile loop every %ss: on-chain checks against %s (program %s) and the clean-up of photos "
                         "nobody references", settings.reconcile_interval_s, settings.solana_rpc, settings.program_id)
            else:
                log.info("reconcile loop every %ss: only the clean-up of photos nobody references (no FV_PROGRAM_ID, so no "
                         "on-chain checks)", settings.reconcile_interval_s)
        else:
            log.info("reconcile loop disabled (FV_RECONCILE_INTERVAL_S=0): photos nobody references are not deleted")
        relay_task = None
        if settings.relay_enabled and settings.program_id:      # check_startup refused anything incomplete
            relay_task = asyncio.create_task(relay_loop(app))
            log.info("public-record relay on (%s, program %s, fee payer %s): scans of passes with a copy are sent",
                     settings.cluster, settings.program_id, settings.relayer_pubkey)
        else:
            log.info("public-record relay off (FV_RELAY_ENABLED=false): no scan is copied, all are saved in our database")
        backup_task, problem = None, backup.problem(settings)
        if problem is None:
            backup_task = asyncio.create_task(backup_loop())
            log.info("backup on: a copy of the database goes to %s every day and after every change of a pass", settings.backup_url)
        elif not settings.dev_simulator:
            log.error("no backup of the database: %s", problem)
        try:
            yield
        finally:
            for t in (task, relay_task, backup_task):
                if t:
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):  # noqa: BLE001
                        pass

    app = FastAPI(title="FlaconVault verify", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.rpc = Rpc(settings.solana_rpc)
    # the relay sends through the primary RPC and falls back to FV_SOLANA_RPC_FALLBACK (tests inject a fake); the
    # reconcile job's relay step (loop and POST /api/reconcile) settles rows through the same client
    app.state.relay_rpc = relayer.relay_rpc_client(settings)
    app.state.relay = relayer.RelayState()
    # The body limit runs before routing and any body parsing (every route except POST /api/media); CORS is added last,
    # so it is the outermost layer and its headers reach the 413 too (otherwise a browser cannot read the error code).
    # Retry-After is not a CORS-safelisted response header: without expose_headers the web (another origin) could not
    # read it on 429 rate_limited/report_limited/media_limited or 503 busy/media_busy, and would never wait it out.
    app.add_middleware(BodySizeLimit, max_bytes=settings.max_json_body)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                       allow_methods=["*"], allow_headers=["*"], expose_headers=["Retry-After"])
    app.include_router(routes_api.router)
    app.include_router(routes_tag.router)
    app.include_router(routes_sealing.router)
    app.include_router(routes_chain.router)
    if settings.expert_api:
        app.include_router(routes_api.expert)
    app.include_router(routes_dev.router)
    app.include_router(routes_admin.router)
    return app


app = create_app()
