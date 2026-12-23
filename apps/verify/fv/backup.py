"""
A copy of the database outside this service, which the service makes by itself (docs/deploy.md, "Backup").

A copy is one file: the SQLite database, packed with gzip and encrypted with age to two public keys. The usual tools open
it without this code: `age -d -i <key file> <copy> | gunzip > flaconvault.db`. The service holds no key that opens a copy,
and its key for the storage should only be able to add files.

One is made every day, and within a quarter of an hour after a pass was sealed, corrected or closed. A copy that fails
stops nothing: the log says why, and GET /health says how old the last good one is.

Not in it: the photos of condition checks (FV_MEDIA_DIR). The photo of a sealing is kept by the marketplace.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pyrage

from fv.config import Settings
from fv.db import Database, now

EVERY_S = 24 * 3600
PAUSE_S = 15 * 60                    # between two attempts, whatever happens
LATE_S = 48 * 3600                   # GET /health isn't ok any more once the last good copy is older
_URL = re.compile(r"https://s3\.([a-z0-9-]+)\.[a-z0-9.-]+/[a-z0-9][a-z0-9.-]+")   # the region is part of the signature


def problem(settings: Settings) -> str | None:
    """Why there are no copies; None when everything is set. Quotes no value: somebody may have mixed them up."""
    missing = [name for name in ("backup_url", "backup_key_id", "backup_key", "backup_recipients") if not getattr(settings, name)]
    if missing:
        return ", ".join(f"FV_{name.upper()}" for name in missing) + " not set"
    if not _URL.fullmatch(settings.backup_url):
        return "FV_BACKUP_URL must be https://s3.<region>.<provider>/<bucket>"
    try:
        keys = {str(k) for k in _recipients(settings)}
    except pyrage.RecipientError:
        return "FV_BACKUP_RECIPIENTS must be age public keys (age1…), separated by a comma"
    return None if len(keys) >= 2 else "FV_BACKUP_RECIPIENTS needs two different keys, so that no copy depends on a single one"


def _recipients(settings: Settings) -> list:
    return [pyrage.x25519.Recipient.from_str(k.strip()) for k in settings.backup_recipients.split(",") if k.strip()]


def health(conn, settings: Settings) -> dict:
    last = conn.execute("SELECT MAX(made_at) FROM backup_log WHERE sent_at IS NOT NULL").fetchone()[0]
    enabled = problem(settings) is None
    return {"enabled": enabled, "ok": enabled and last is not None and now() - last <= LATE_S, "lastAt": last}


def due(conn, ts: int) -> bool:
    tried, sent = conn.execute("SELECT MAX(made_at), MAX(CASE WHEN sent_at IS NOT NULL THEN made_at END) FROM backup_log").fetchone()
    if tried is not None and ts - tried < PAUSE_S:
        return False
    return sent is None or ts - sent >= EVERY_S or conn.execute("SELECT 1 FROM pass_log WHERE ts>=? LIMIT 1", (sent,)).fetchone() is not None


def run(db: Database, settings: Settings) -> bool:
    """Makes and stores a copy if one is due. False: none is."""
    ts = now()
    with closing(db.connect()) as conn:
        if not due(conn, ts):
            return False
        name = time.strftime("flaconvault-%Y%m%dT%H%M%SZ.db.gz.age", time.gmtime(ts))
        conn.execute("INSERT INTO backup_log(name, made_at) VALUES(?,?)", (name, ts))   # so the copy itself says when it was made
        body = pyrage.encrypt(gzip.compress(_snapshot(conn)), _recipients(settings))
        _upload(settings, name, body)
        conn.execute("UPDATE backup_log SET sent_at=?, bytes=? WHERE name=?", (now(), len(body), name))
    return True


def _snapshot(conn) -> bytes:
    """The whole database at one moment, while it stays in use, and checked."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "copy.db"
        conn.execute("VACUUM INTO ?", (str(path),))
        check(path)
        return path.read_bytes()


def check(path: Path) -> None:
    with closing(sqlite3.connect(path)) as copy:
        said = copy.execute("PRAGMA integrity_check").fetchone()[0]
        if said != "ok":
            raise RuntimeError(f"the database is damaged: {said}")
        if copy.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("the database has rows that belong to nothing")


# ---------- the storage (S3 interface) ----------

def _upload(settings: Settings, name: str, body: bytes) -> None:
    url = f"{settings.backup_url}/{name}"
    headers = {"content-type": "application/octet-stream",
               "content-md5": base64.b64encode(hashlib.md5(body).digest()).decode(),       # a storage with an object lock insists on it
               "x-amz-content-sha256": hashlib.sha256(body).hexdigest(),
               "x-amz-date": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now()))}
    headers = signed("PUT", url, headers, key_id=settings.backup_key_id, secret=settings.backup_key, region=_URL.fullmatch(settings.backup_url)[1])
    r = httpx.put(url, content=body, headers=headers, timeout=httpx.Timeout(60, write=300))
    if r.status_code != 200:
        said = re.search(r"<Code>(\w+)</Code>", r.text)
        raise RuntimeError(f"the storage refused the copy: HTTP {r.status_code} {said[1] if said else ''}".rstrip())


def signed(method: str, url: str, headers: dict[str, str], *, key_id: str, secret: str, region: str) -> dict[str, str]:
    """The headers (lower case) with an AWS Signature Version 4 over all of them, which every S3 storage understands."""
    u = urlsplit(url)
    headers = dict(sorted({**headers, "host": u.netloc}.items()))
    names, when = ";".join(headers), headers["x-amz-date"]
    scope = [when[:8], region, "s3", "aws4_request"]
    request = "\n".join([method, u.path, u.query, *(f"{k}:{v}" for k, v in headers.items()), "", names, headers["x-amz-content-sha256"]])
    text = "\n".join(["AWS4-HMAC-SHA256", when, "/".join(scope), hashlib.sha256(request.encode()).hexdigest()])
    key = f"AWS4{secret}".encode()
    for part in scope:
        key = hmac.digest(key, part.encode(), "sha256")
    signature = hmac.digest(key, text.encode(), "sha256").hex()
    return {**headers, "authorization": f"AWS4-HMAC-SHA256 Credential={'/'.join([key_id, *scope])},SignedHeaders={names},Signature={signature}"}
