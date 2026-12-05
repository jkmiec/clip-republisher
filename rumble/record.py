#!/usr/bin/env python3
"""Record a successful Rumble Studio upload in the shared ledger.

  python3 rumble/record.py <clip_id> <rumble_url>

Does not upload or open a browser. After you (or the box-browser agent) finish a
Studio upload, run this so rumble_upload.py plan / the next manifest skip that clip
and a later cross-check can see the public URL.

Writes ./state/ledger.sqlite3 unless --ledger-db is set.
Exit 0 on success (including a repeat of the same URL). Exit 2 on bad input.
Exit 1 if the clip is already recorded with a different URL.
"""
from __future__ import annotations
import argparse, re, sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipup import catalog, config as C, ledger

PLATFORM = "rumble"
MANIFEST = C.STATE / "rumble_manifest.json"
RUMBLE_HOST = re.compile(r"^(www\.)?rumble\.com$", re.I)


def parse_url(url: str) -> str:
    u = (url or "").strip()
    if not u.startswith("http"):
        raise ValueError("URL must start with http(s)://")
    p = urlparse(u)
    if not RUMBLE_HOST.match(p.netloc or ""):
        raise ValueError(f"URL host must be rumble.com (got {p.netloc!r})")
    if not p.path or p.path == "/":
        raise ValueError("URL is missing a video path")
    return u


def remote_id(url: str) -> str:
    # typical: /vXXXXXX-slug.html  or  /embed/XXXXXX
    m = re.search(r"/(?:embed/)?(v[0-9A-Za-z]+)", url)
    return m.group(1) if m else urlparse(url).path.strip("/")


def slot_for(clip_id: str, clips_by_id) -> str:
    import json
    try:
        data = json.loads(MANIFEST.read_text())
        for c in data.get("clips") or []:
            if c.get("clip_id") == clip_id and c.get("slot_iso"):
                return c["slot_iso"]
    except Exception:
        pass
    # fallback: whatever the planner would assign this clip right now
    from clipup import schedule
    for s in schedule.plan(PLATFORM, list(clips_by_id.values()), days=30):
        if s["clip_id"] == clip_id:
            return s["slot"]
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(C.TZ)).isoformat(timespec="seconds")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("clip_id")
    ap.add_argument("rumble_url")
    ap.add_argument("--ledger-db", default=str(C.LEDGER_DB))
    a = ap.parse_args(argv)
    try:
        url = parse_url(a.rumble_url)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    clips = {c["id"]: c for c in catalog.build()}
    clip = clips.get(a.clip_id)
    if not clip:
        print(f"error: unknown clip_id {a.clip_id!r}", file=sys.stderr)
        return 2
    if not Path(clip["path"]).exists():
        print(f"error: local file missing: {clip['path']}", file=sys.stderr)
        return 2
    db = a.ledger_db
    existing = ledger.get(PLATFORM, clip["sha256"], db)
    rid = remote_id(url)
    if existing and existing["status"] == "uploaded":
        if (existing.get("remote_url") or "").rstrip("/") == url.rstrip("/"):
            print(f"already recorded {a.clip_id} -> {url}")
            return 0
        print(f"error: {a.clip_id} already recorded as {existing.get('remote_url')} "
              f"(status={existing['status']}); not overwriting. "
              f"Clear first only after a human check: python3 rumble/rumble_upload.py run --clear {a.clip_id}",
              file=sys.stderr)
        return 1
    slot = existing.get("slot") if existing and existing.get("slot") else slot_for(a.clip_id, clips)
    if not existing or existing["status"] not in ("started",):
        # begin is a no-op overwrite from failed -> started; returns False only if started/uploaded
        if not ledger.begin(PLATFORM, clip, slot, db):
            # raced to uploaded, or already started — re-read
            existing = ledger.get(PLATFORM, clip["sha256"], db) or {}
            if existing.get("status") == "uploaded":
                print(f"error: {a.clip_id} was just recorded as {existing.get('remote_url')}", file=sys.stderr)
                return 1
    ledger.finish(PLATFORM, clip["sha256"], rid, url, db)
    row = ledger.get(PLATFORM, clip["sha256"], db)
    print(f"recorded {a.clip_id} -> {url}  (id={rid} slot={row['slot']} status={row['status']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
