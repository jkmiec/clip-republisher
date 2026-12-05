#!/usr/bin/env python3
"""Rumble Studio uploader (Playwright browser flow, in the style of github.com/djkenada/Rumble-Upload). DRY RUN BY DEFAULT.

Why a browser: Rumble's Upload API is for Rumble PRO packages only (paid) and the token is issued by hand
(https://www.rumbleplayer.com/developers/Upload.html). Free accounts upload through Rumble Studio, which has Public / Scheduled visibility.

  rumble_upload.py plan [--days 4]                    # slot plan (no network, no browser)
  rumble_upload.py run --sample 3                     # DRY RUN: validates copy + ledger, prints every Studio step with the exact values; STOPS BEFORE THE BROWSER
  rumble_upload.py run --ahead-days 3 --live          # LIVE: schedules the next clips (1-2/day) inside Studio. Needs all 3 gates + a logged-in profile
  rumble_upload.py run --live --stop-before-finish --clip ID   # first supervised run: fills everything, does NOT click Finish
  rumble_upload.py login-check --live                 # opens the saved profile, only checks whether Studio shows a logged-in state
  rumble_upload.py ledger

Login: the persistent Chromium profile in state/rumble_profile is logged in ONCE by a human (sign-in handled outside this script; it never types a password).
Selectors live in rumble/selectors.json; they are UNVERIFIED until the first logged-in supervised run (the you must verify against your own account).
"""
import argparse, json, os, re, sys, time
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipup import config as C, catalog, ledger, schedule
from clipup.lint import check_meta

PLATFORM = "rumble"
HERE = Path(__file__).resolve().parent
PROFILE = Path(os.environ.get("RUMBLE_PROFILE", C.STATE / "rumble_profile"))
STUDIO = "https://studio.rumble.com/"
SEL = json.loads((HERE / "selectors.json").read_text())

def round5(dt: datetime) -> datetime:
    """Studio schedules in 5-minute steps (djkenada README)."""
    m = int(round(dt.minute / 5.0) * 5)
    base = dt.replace(second=0, microsecond=0, minute=0)
    from datetime import timedelta
    return base + timedelta(minutes=m)

def studio_values(clip, slot_iso):
    when = round5(datetime.fromisoformat(slot_iso))
    return {"file": clip["path"], "title": clip["title"][:100], "description": clip["description"], "tags": ", ".join(clip["tags"]),
            "category": SEL["category_text"], "visibility": "Scheduled",
            "schedule_date": when.strftime("%m/%d/%Y"), "schedule_time": when.strftime("%I:%M %p"), "tz": "browser/computer time zone (set TZ to match CLIPUP_TZ)",
            "ai_toggle": "ON if Studio shows one (label matches /AI|altered|synthetic|generated/i); logged either way",
            "license/monetization": "Studio default; the account owner picks (Exclusive / Non-Exclusive / Rumble Only / Personal Use)",
            "push_notification": "OFF", "terms_checkboxes": "tick all"}

STEPS = [
    "open persistent profile -> https://studio.rumble.com/  (abort NEEDS_LOGIN if no 'Create' button)",
    "Create -> Upload video",
    "set file input = the finished mp4; wait until the upload bar finishes and Rumble's checks pass",
    "fill title, description, category, tags (thumbnail left to Rumble's frame pick)",
    "Step 2: Visibility = Scheduled; date + time (5-min step, in the future); AI/altered toggle ON if present; tick terms; push notification OFF",
    "click Finish (skipped with --stop-before-finish); read back the video link from the Content tab; write it to the ledger",
]

def log(msg, logf):
    print(msg)
    if logf:
        with open(logf, "a") as f: f.write(msg + "\n")

def first_visible(page, selectors, timeout=15000):
    from playwright.sync_api import TimeoutError as PWT
    last = None
    for s in selectors:
        try:
            loc = page.locator(s).first; loc.wait_for(state="visible", timeout=timeout // max(1, len(selectors))); return loc
        except PWT as e: last = e
    raise RuntimeError(f"none of the selectors matched: {selectors}") from last

def run_flow(clip, vals, stop_before_finish, logf):
    """The real browser flow. Only reached with all three live gates."""
    from playwright.sync_api import sync_playwright
    PROFILE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(PROFILE), headless=os.environ.get("RUMBLE_HEADFUL") != "1",
                                                   viewport={"width": 1400, "height": 1000}, timezone_id=C.TZ)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto(STUDIO, wait_until="domcontentloaded", timeout=60000)
            try: first_visible(page, SEL["create_button"], 20000)
            except RuntimeError: raise RuntimeError("NEEDS_LOGIN: Studio shows no Create button (profile not logged in)")
            first_visible(page, SEL["create_button"]).click()
            first_visible(page, SEL["upload_video_item"]).click()
            page.set_input_files(SEL["file_input"], vals["file"])
            first_visible(page, SEL["title_input"]).fill(vals["title"])
            first_visible(page, SEL["description_input"]).fill(vals["description"])
            try: first_visible(page, SEL["category_select"], 4000).click(); page.get_by_text(re.compile(vals["category"], re.I)).first.click()
            except Exception as e: log(f"   category not set ({type(e).__name__})", logf)
            try:
                t = first_visible(page, SEL["tags_input"], 4000)
                for tag in [x.strip() for x in vals["tags"].split(",")]: t.fill(tag); t.press("Enter")
            except Exception as e: log(f"   tags not set ({type(e).__name__})", logf)
            # wait for the file to finish uploading / processing checks
            page.wait_for_selector(SEL["upload_done"], timeout=int(os.environ.get("RUMBLE_UPLOAD_TIMEOUT_MS", 900000)))
            first_visible(page, SEL["next_button"]).click()
            first_visible(page, SEL["visibility_scheduled"]).click()
            first_visible(page, SEL["schedule_date_input"]).fill(vals["schedule_date"])
            first_visible(page, SEL["schedule_time_input"]).fill(vals["schedule_time"])
            ai = page.get_by_label(re.compile(SEL["ai_label_regex"], re.I))
            if ai.count():
                if not ai.first.is_checked(): ai.first.check()
                log("   AI/altered toggle: found and ON", logf)
            else:
                log("   AI/altered toggle: NOT FOUND in Studio UI (nothing to set; policy: platform toggles stay ON where they exist)", logf)
            for cb in page.locator(SEL["terms_checkboxes"]).all():
                if not cb.is_checked(): cb.check()
            if stop_before_finish:
                log("   --stop-before-finish: filled everything, NOT clicking Finish", logf); page.screenshot(path=str(C.LOGS / "rumble_before_finish.png")); return None
            first_visible(page, SEL["finish_button"]).click()
            page.wait_for_selector(SEL["done_marker"], timeout=120000)
            link = None
            try: link = page.locator(SEL["video_link"]).first.get_attribute("href", timeout=5000)
            except Exception: pass
            return link
        finally:
            ctx.close()

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["plan", "run", "login-check", "ledger"])
    ap.add_argument("--live", action="store_true"); ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--ahead-days", type=int, default=3); ap.add_argument("--days", type=int, default=4)
    ap.add_argument("--clip"); ap.add_argument("--stop-before-finish", action="store_true")
    ap.add_argument("--ledger-db"); ap.add_argument("--log"); ap.add_argument("--clear", help="clip id: clear a stuck/failed ledger row after a human checked the platform")
    a = ap.parse_args(); ldb = a.ledger_db
    if a.clear:
        print("cleared rows:", ledger.clear(PLATFORM, a.clear, ldb)); return 0
    if a.cmd == "ledger":
        for r in ledger.rows(PLATFORM, ldb): print(r["status"], r["slot"], r["clip_id"], r["remote_url"] or "")
        return 0
    live_ok, why = C.live_allowed(PLATFORM, a.live)
    if a.cmd == "login-check":
        print(f"live gate: {why}")
        if not live_ok: print("dry: would open the saved profile at", PROFILE, "and look for Studio's Create button"); return 0
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(str(PROFILE), headless=True); pg = ctx.new_page()
            pg.goto(STUDIO, timeout=60000)
            try: first_visible(pg, SEL["create_button"], 20000); print("LOGGED_IN")
            except RuntimeError: print("NEEDS_LOGIN")
            ctx.close()
        return 0
    clips = catalog.build(); byid = {c["id"]: c for c in clips}
    if a.clip: clips = [byid[a.clip]]
    plan = schedule.plan(PLATFORM, clips, days=(a.ahead_days if a.live else a.days), ledger_path=ldb)
    if a.cmd == "plan":
        for s in plan: print(s["slot"], s["clip_id"], "|", byid[s["clip_id"]]["title"])
        return 0
    logf = a.log or str(C.LOGS / f"rumble_{time.strftime('%Y-%m-%d')}.log")
    mode = "LIVE" if live_ok else "DRY-RUN"
    log(f"== rumble run {time.strftime('%Y-%m-%d %H:%M:%S %Z')} mode={mode} ({why})", logf)
    todo = plan[:a.sample] if a.sample else (plan if live_ok else plan[:1])
    rc = 0
    for s in todo:
        clip = byid[s["clip_id"]]
        errs = check_meta(clip["title"], clip["description"], clip["tags"], max_title=100)
        if not Path(clip["path"]).exists(): errs.append("file missing")
        if errs: log(f"SKIP {clip['id']}: {errs}", logf); rc = 1; continue
        if ledger.already_posted(PLATFORM, clip["sha256"], ldb): log(f"SKIP {clip['id']}: already in ledger", logf); continue
        vals = studio_values(clip, s["slot"])
        log(f"{mode} {clip['id']} slot={s['slot']} sha256={clip['sha256'][:12]} dur={clip['duration']}s", logf)
        if not live_ok:
            for i, st in enumerate(STEPS, 1): log(f"   step {i}: {st}", logf)
            for k, v in vals.items(): log(f"   {k}: {str(v)[:160]!r}", logf)
            log("   (stopped before the browser: dry run)", logf); continue
        if not ledger.begin(PLATFORM, clip, s["slot"], ldb): log("   ledger: claimed elsewhere, skip", logf); continue
        try:
            link = run_flow(clip, vals, a.stop_before_finish, logf)
            if a.stop_before_finish:
                ledger.fail(PLATFORM, clip["sha256"], "stopped before finish (supervised run)", ldb); continue
            ledger.finish(PLATFORM, clip["sha256"], None, link or "", ldb); log(f"   SCHEDULED on Rumble for {s['slot']} {link or ''}", logf)
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e)[:200]}"
            if "NEEDS_LOGIN" in msg: ledger.fail(PLATFORM, clip["sha256"], msg, ldb); log("   " + msg, logf); return 3
            # once the browser ran we cannot know whether Finish was clicked: leave the ledger row 'started' (blocks a retry).
            # A human checks Studio's Content tab, then runs: rumble_upload.py run --clear CLIP_ID
            log(f"   FAILED {msg}", logf); rc = 1
    return rc

if __name__ == "__main__":
    sys.exit(main())
