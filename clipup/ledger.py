"""Ledger: one row per (platform, sha256). A clip is posted at most once per platform.
States: planned -> started -> uploaded | failed.  'started' with no 'uploaded' blocks a retry until a human clears it
(so a crash mid-upload can never double-post).  SQLite + exclusive lock per write."""
import sqlite3, json, time, hashlib
from contextlib import contextmanager
from .config import LEDGER_DB, STATE

SCHEMA = """CREATE TABLE IF NOT EXISTS uploads(
  platform TEXT NOT NULL, sha256 TEXT NOT NULL, clip_id TEXT, path TEXT, title TEXT,
  slot TEXT, status TEXT NOT NULL, remote_id TEXT, remote_url TEXT, error TEXT,
  created_at TEXT, updated_at TEXT, PRIMARY KEY(platform, sha256));"""

def now(): return time.strftime("%Y-%m-%dT%H:%M:%S%z")

@contextmanager
def db(path=None):
    STATE.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(path or LEDGER_DB), timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute(SCHEMA)
    try:
        yield c
    finally:
        c.close()

def sha256_file(p, chunk=1 << 20) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()

def get(platform, sha, path=None):
    with db(path) as c:
        r = c.execute("SELECT * FROM uploads WHERE platform=? AND sha256=?", (platform, sha)).fetchone()
        return dict(r) if r else None

def already_posted(platform, sha, path=None) -> bool:
    r = get(platform, sha, path)
    return bool(r and r["status"] in ("started", "uploaded"))   # 'started' also blocks (unknown outcome)

def begin(platform, clip, slot, path=None) -> bool:
    """Claim the clip. Returns False if someone already has it (double-post guard)."""
    with db(path) as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT status FROM uploads WHERE platform=? AND sha256=?", (platform, clip["sha256"])).fetchone()
        if r and r["status"] in ("started", "uploaded"):
            c.execute("ROLLBACK"); return False
        c.execute("""INSERT INTO uploads(platform,sha256,clip_id,path,title,slot,status,created_at,updated_at)
                     VALUES(?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(platform,sha256) DO UPDATE SET status='started',slot=excluded.slot,error=NULL,updated_at=excluded.updated_at""",
                  (platform, clip["sha256"], clip["id"], clip["path"], clip["title"], slot, "started", now(), now()))
        c.execute("COMMIT")
        return True

def finish(platform, sha, remote_id, remote_url, path=None):
    with db(path) as c:
        c.execute("UPDATE uploads SET status='uploaded',remote_id=?,remote_url=?,error=NULL,updated_at=? WHERE platform=? AND sha256=?",
                  (remote_id, remote_url, now(), platform, sha))

def fail(platform, sha, err, path=None):
    """A failure BEFORE the remote accepted anything may be retried: status 'failed' (not blocking)."""
    with db(path) as c:
        c.execute("UPDATE uploads SET status='failed',error=?,updated_at=? WHERE platform=? AND sha256=?", (str(err)[:500], now(), platform, sha))

def rows(platform=None, path=None):
    with db(path) as c:
        q = "SELECT * FROM uploads" + (" WHERE platform=?" if platform else "") + " ORDER BY updated_at"
        return [dict(r) for r in c.execute(q, (platform,) if platform else ())]


def clear(platform, clip_id, path=None) -> int:
    """Human-only: delete a non-uploaded row (status started/failed) so it can be retried. Never clears 'uploaded'."""
    with db(path) as c:
        return c.execute("DELETE FROM uploads WHERE platform=? AND clip_id=? AND status!='uploaded'", (platform, clip_id)).rowcount
