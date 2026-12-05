"""Slot planner: 1-2 posts/day/platform at fixed local times (CLIPUP_TZ); skips clips already in the ledger for that platform."""
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from . import config as C, ledger

def plan(platform, clips, start=None, days=14, per_day=None, ledger_path=None):
    tz = ZoneInfo(C.TZ); start = start or datetime.now(tz)
    per_day = per_day or C.PER_DAY[platform]; times = C.SLOTS[platform][:per_day]
    todo = [c for c in clips if not ledger.already_posted(platform, c["sha256"], ledger_path)]
    pri = priority_ids()   # clips the YouTube-feed trigger queued go first
    todo.sort(key=lambda c: (0, pri.index(c["id"])) if c["id"] in pri else (1, 0))
    used = {r["slot"] for r in ledger.rows(platform, ledger_path) if r["status"] in ("started", "uploaded") and r["slot"]}
    out, i = [], 0
    for d in range(days + 1):
        day = (start + timedelta(days=d)).date()
        for t in times:
            hh, mm = map(int, t.split(":"))
            when = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if when <= start + timedelta(minutes=15): continue   # Rumble needs a future time; keep a margin
            if when.isoformat() in used: continue
            if i >= len(todo): return out
            out.append({"slot": when.isoformat(), "clip_id": todo[i]["id"], "sha256": todo[i]["sha256"]}); i += 1
    return out

def due(slots, now=None):
    tz = ZoneInfo(C.TZ); now = now or datetime.now(tz)
    return [s for s in slots if datetime.fromisoformat(s["slot"]) <= now]


PRIORITY = C.STATE / "priority_queue.json"

def priority_ids() -> list:
    try: return [q["clip_id"] for q in json.loads(PRIORITY.read_text())]
    except Exception: return []

def queue_priority(clip_id, video_id, reason="yt_feed_new_upload", dry_run=True):
    """Put a clip at the front of the plan (idempotent). dry_run only reports."""
    cur = []
    try: cur = json.loads(PRIORITY.read_text())
    except Exception: pass
    if any(q["clip_id"] == clip_id for q in cur): return "already queued"
    if dry_run: return "would queue"
    cur.append({"clip_id": clip_id, "video_id": video_id, "reason": reason, "at": datetime.now().isoformat(timespec="seconds")})
    PRIORITY.parent.mkdir(parents=True, exist_ok=True); PRIORITY.write_text(json.dumps(cur, indent=1)); return "queued"


def due_budget(platform, now=None, ledger_path=None) -> int:
    """Live 'publish now' mode (Dailymotion): how many uploads are owed right now = slot times already passed today (local)
    minus uploads recorded today. Never more than PER_DAY."""
    tz = ZoneInfo(C.TZ); now = now or datetime.now(tz)
    times = C.SLOTS[platform][:C.PER_DAY[platform]]
    passed = sum(1 for t in times if now >= now.replace(hour=int(t[:2]), minute=int(t[3:]), second=0, microsecond=0))
    today = now.date().isoformat()
    done = sum(1 for r in ledger.rows(platform, ledger_path) if r["status"] in ("started", "uploaded") and (r["updated_at"] or "").startswith(today))
    return max(0, passed - done)
