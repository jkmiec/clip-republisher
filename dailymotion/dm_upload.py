#!/usr/bin/env python3
"""Dailymotion uploader (official Partner/Public API v0). DRY RUN BY DEFAULT.

  dm_upload.py plan [--days 14]                 # show the slot plan (no network)
  dm_upload.py run --sample 3                   # DRY RUN on the next 3 clips: validates copy, ledger, prints the exact API calls (secrets redacted)
  dm_upload.py run --due --live                 # LIVE: upload what is owed right now (slot times passed today, minus uploads today). Needs all 3 gates (see README)
  dm_upload.py auth-check [--live]              # dry: reports secrets-file state. --live: password/refresh grant only, uploads nothing
  dm_upload.py ledger                           # ledger rows for this platform

Flow (https://developers.dailymotion.com/v0/docs/upload-videos.md): token -> GET /file/upload -> POST file (multipart) -> POST /user/<id>/videos
Scheduling: the API's publish_date is partner-only, so slots are enforced by THIS script (run on a timer/routine; publishes at upload time).
AI toggle: field altered_with_ai=true on every video (https://developers.dailymotion.com/v0/reference/video-fields). We never use ai_metadata_generation.
"""
import argparse, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import requests
from clipup import config as C, catalog, ledger, schedule
from clipup.lint import check_meta

PLATFORM = "dailymotion"
API = os.environ.get("DM_API_BASE", "https://api.dailymotion.com")
SECRETS_FILE = Path(os.environ.get("DM_SECRETS", C.SECRETS / "dailymotion.json"))
TOKEN_CACHE = C.STATE / "dm_token.json"
CATEGORY = os.environ.get("DM_CATEGORY", "videogames")         # Dailymotion channel (category) id for gaming
REQUIRED = ["api_key", "api_secret", "username", "password"]   # + optional channel_id (default "me")

def redact(d):
    return {k: ("***" if k in ("password", "client_secret", "access_token", "refresh_token", "api_secret") else v) for k, v in d.items()}

def load_secrets():
    if not SECRETS_FILE.exists():
        raise SystemExit(f"secrets file missing: {SECRETS_FILE} (see secrets/README.md). Expected keys: {REQUIRED}")
    mode = SECRETS_FILE.stat().st_mode & 0o077
    if mode: raise SystemExit(f"{SECRETS_FILE} must be chmod 600 (group/other bits set)")
    s = json.loads(SECRETS_FILE.read_text()); miss = [k for k in REQUIRED if not s.get(k)]
    if miss: raise SystemExit(f"secrets file lacks keys: {miss}")
    return s

def token(sec):
    """Refresh grant if we hold a refresh_token, else password grant. Cached in state/dm_token.json (0600)."""
    try: tc = json.loads(TOKEN_CACHE.read_text())
    except Exception: tc = {}
    if tc.get("access_token") and tc.get("expires_at", 0) > time.time() + 300:
        return tc["access_token"]
    base = {"client_id": sec["api_key"], "client_secret": sec["api_secret"]}
    rt = tc.get("refresh_token") or sec.get("refresh_token")
    data = None
    if rt:
        r = requests.post(f"{API}/oauth/token", data={**base, "grant_type": "refresh_token", "refresh_token": rt}, timeout=60)
        if r.ok: data = r.json()
    if data is None:
        r = requests.post(f"{API}/oauth/token", data={**base, "grant_type": "password", "username": sec["username"],
                          "password": sec["password"], "scope": "manage_videos"}, timeout=60)
        if not r.ok: raise RuntimeError(f"token request failed HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
    tc = {"access_token": data["access_token"], "refresh_token": data.get("refresh_token", rt),
          "expires_at": time.time() + int(data.get("expires_in", 36000))}
    TOKEN_CACHE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(TOKEN_CACHE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, json.dumps(tc).encode()); os.close(fd)
    return tc["access_token"]

def video_params(clip, upload_url=None):
    p = {"url": upload_url or "<UPLOADED_FILE_URL>", "title": clip["title"][:255], "description": clip["description"][:3000],
         "tags": ",".join(clip["tags"][:20]), "published": "true", "private": "false", "is_created_for_kids": "false",
         "channel": CATEGORY, "language": clip["lang"], "altered_with_ai": "true"}
    return p

def api_calls_preview(clip, channel="me"):
    return [f"GET  {API}/file/upload  (Bearer ***)",
            f"POST <upload_url>  multipart file=@{clip['path']} ({clip['size']/1e6:.1f} MB)",
            f"POST {API}/user/{channel}/videos  (Bearer ***)  " + json.dumps(video_params(clip), ensure_ascii=False)]

def upload_one(clip, sec):
    tok = token(sec); H = {"Authorization": f"Bearer {tok}"}; ch = sec.get("channel_id") or "me"
    r = requests.get(f"{API}/file/upload", headers=H, timeout=60); r.raise_for_status()
    up = r.json()["upload_url"]
    with open(clip["path"], "rb") as f:
        r = requests.post(up, files={"file": (Path(clip["path"]).name, f, "video/mp4")}, timeout=3600); r.raise_for_status()
    furl = r.json()["url"]
    r = requests.post(f"{API}/user/{ch}/videos", headers=H, data=video_params(clip, furl), timeout=120)
    if r.status_code == 400 and "altered_with_ai" in r.text:      # field rejected at create: create without, then set it by edit
        d = video_params(clip, furl); d.pop("altered_with_ai")
        r = requests.post(f"{API}/user/{ch}/videos", headers=H, data=d, timeout=120); r.raise_for_status()
        vid = r.json()["id"]
        requests.post(f"{API}/video/{vid}", headers=H, data={"altered_with_ai": "true"}, timeout=60).raise_for_status()
    else:
        r.raise_for_status(); vid = r.json()["id"]
    return vid, f"https://www.dailymotion.com/video/{vid}"

def log(msg, logf):
    print(msg)
    if logf:
        with open(logf, "a") as f: f.write(msg + "\n")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["plan", "run", "auth-check", "ledger"])
    ap.add_argument("--live", action="store_true"); ap.add_argument("--due", action="store_true")
    ap.add_argument("--sample", type=int, default=0); ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--clip", help="clip id"); ap.add_argument("--ledger-db"); ap.add_argument("--log"); ap.add_argument("--clear", help="clip id: clear a stuck/failed ledger row after a human checked the platform")
    a = ap.parse_args()
    ldb = a.ledger_db
    if a.clear:
        print("cleared rows:", ledger.clear(PLATFORM, a.clear, ldb)); return 0
    if a.cmd == "ledger":
        for r in ledger.rows(PLATFORM, ldb): print(r["status"], r["slot"], r["clip_id"], r["remote_url"] or "")
        return 0
    live_ok, why = C.live_allowed(PLATFORM, a.live)
    if a.cmd == "auth-check":
        print(f"live gate: {why}")
        if not SECRETS_FILE.exists(): print(f"secrets: MISSING {SECRETS_FILE}"); return 0 if not a.live else 1
        sec = load_secrets(); print("secrets: present, chmod ok, keys ok")
        if live_ok: token(sec); print("token: OK (no upload attempted)")
        return 0
    clips = catalog.build()
    byid = {c["id"]: c for c in clips}
    if a.clip: clips = [byid[a.clip]]
    plan = schedule.plan(PLATFORM, clips, days=a.days, ledger_path=ldb)
    if a.cmd == "plan":
        for s in plan: print(s["slot"], s["clip_id"], "|", byid[s["clip_id"]]["title"])
        return 0
    logf = a.log or str(C.LOGS / f"dailymotion_{time.strftime('%Y-%m-%d')}.log")
    mode = "LIVE" if live_ok else "DRY-RUN"
    log(f"== dailymotion run {time.strftime('%Y-%m-%d %H:%M:%S %Z')} mode={mode} ({why})", logf)
    if a.due and live_ok:
        n = schedule.due_budget(PLATFORM, ledger_path=ldb)
        todo = plan[:n]; log(f"due budget now: {n}", logf)
    elif a.due:
        n = schedule.due_budget(PLATFORM, ledger_path=ldb); todo = plan[:n]; log(f"due budget now: {n} (dry)", logf)
    else:
        todo = plan[:a.sample or 1]
    if not todo: log("nothing due", logf); return 0
    sec = load_secrets() if live_ok else None
    rc = 0
    for s in todo:
        clip = byid[s["clip_id"]]
        errs = check_meta(clip["title"], clip["description"], clip["tags"])
        if not Path(clip["path"]).exists(): errs.append("file missing")
        if errs: log(f"SKIP {clip['id']}: lint/file errors {errs}", logf); rc = 1; continue
        if ledger.already_posted(PLATFORM, clip["sha256"], ldb): log(f"SKIP {clip['id']}: already in ledger", logf); continue
        log(f"{mode} {clip['id']} slot={s['slot']} sha256={clip['sha256'][:12]} dur={clip['duration']}s", logf)
        log(f"   title: {clip['title']}", logf); log(f"   tags: {clip['tags']}  altered_with_ai=true  is_created_for_kids=false", logf)
        if not live_ok:
            for c in api_calls_preview(clip): log("   would: " + c, logf)
            continue
        if not ledger.begin(PLATFORM, clip, s["slot"], ldb): log("   ledger: claimed elsewhere, skip", logf); continue
        try:
            vid, url = upload_one(clip, sec)
            ledger.finish(PLATFORM, clip["sha256"], vid, url, ldb); log(f"   UPLOADED {url}", logf)
        except Exception as e:
            ledger.fail(PLATFORM, clip["sha256"], f"{type(e).__name__}: {str(e)[:200]}", ldb); log(f"   FAILED {type(e).__name__}: {e}", logf); rc = 1
    return rc

if __name__ == "__main__":
    sys.exit(main())
