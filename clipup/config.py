"""Paths, flags, defaults. Live mode needs ALL of: env CLIPUP_LIVE=1, --live on the CLI, and
state/APPROVED_ACCOUNTS.json (written by hand only after a human approves that platform account)."""
import json, os
from pathlib import Path
from . import ROOT

STATE = Path(os.environ.get("CLIPUP_STATE", ROOT / "state"))
LOGS = Path(os.environ.get("CLIPUP_LOGS", ROOT / "logs"))
SECRETS = Path(os.environ.get("CLIPUP_SECRETS", ROOT / "secrets"))   # never printed, never committed; chmod 600 files
LEDGER_DB = STATE / "ledger.sqlite3"
PLAN_JSON = STATE / "plan.json"
APPROVAL_FILE = STATE / "APPROVED_ACCOUNTS.json"   # {"rumble": "2026-01-01 approved by <name>", "dailymotion": "..."}
FEED_STATE = STATE / "yt_feed_seen.json"

# Folder of finished clips: <id>.mp4 plus an optional sidecar <id>.json
# {"title": "...", "description": "...", "tags": ["..."], "lang": "en", "hook": "..."}
CLIPS_DIR = Path(os.environ.get("CLIPUP_CLIPS_DIR", ROOT / "clips"))

YT_CHANNEL_ID = os.environ.get("CLIPUP_YT_CHANNEL_ID", "UCxxxxxxxxxxxxxxxxxxxxxx")   # your channel id (feed source)
YT_FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_CHANNEL_ID

TZ = os.environ.get("CLIPUP_TZ", "America/Los_Angeles")
# 1-2 per day per platform, local times in TZ; Rumble Studio schedules in 5-minute steps.
SLOTS = {"rumble": ["10:00", "17:00"], "dailymotion": ["10:30", "17:30"]}
PER_DAY = {"rumble": 2, "dailymotion": 2}

def live_allowed(platform: str, cli_live: bool) -> tuple[bool, str]:
    if not cli_live:
        return False, "no --live flag (dry run)"
    if os.environ.get("CLIPUP_LIVE") != "1":
        return False, "env CLIPUP_LIVE!=1"
    try:
        ap = json.loads(APPROVAL_FILE.read_text())
    except Exception:
        return False, f"{APPROVAL_FILE} missing (a human has not approved the {platform} account)"
    if not ap.get(platform):
        return False, f"{platform} not in {APPROVAL_FILE.name}"
    return True, "live"
