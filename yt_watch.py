#!/usr/bin/env python3
"""yt_watch: poll your YouTube channel RSS; map each NEW upload to its local finished file; queue it for Rumble/Dailymotion.

  yt_watch.py                      # real feed, only items not seen before; DRY (reports; changes nothing but the seen-set when --commit)
  yt_watch.py --baseline           # first run: mark everything currently on the feed as seen (so only future uploads trigger)
  yt_watch.py --replay 3           # DEMO: treat the newest N feed items as new (ignores the seen-set, never writes it)
  yt_watch.py --feed FILE.xml      # offline / test feed
  yt_watch.py --queue              # actually add matched clips to state/priority_queue.json (still never uploads)
  yt_watch.py --inbox DIR          # also write yt_<id>.json (for another tool
  yt_watch.py --duration           # confirm with yt-dlp metadata duration (no download)
Wake contract (like the shared review step tools): first stdout line 'SILENT: ...' exit 0 = nothing new; 'WAKE: ...' exit 10 + JSON = new upload(s).
Never uploads, never downloads video.  Exit 1 = error.
"""
import argparse, json, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clipup import config as C, catalog, ytfeed, schedule

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed", default=C.YT_FEED_URL); ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--replay", type=int, default=0); ap.add_argument("--queue", action="store_true")
    ap.add_argument("--inbox"); ap.add_argument("--duration", action="store_true"); ap.add_argument("--no-commit", action="store_true")
    ap.add_argument("--state", default=str(C.FEED_STATE)); ap.add_argument("--log", default="")
    a = ap.parse_args()
    try:
        entries = ytfeed.fetch_entries(a.feed)
    except Exception as e:
        print(f"ERROR: feed fetch failed: {e}"); return 1
    if a.replay:
        fresh = entries[:a.replay]; commit = False
    else:
        fresh = ytfeed.new_entries(entries, a.state, baseline=a.baseline, commit=not a.no_commit); commit = True
    if not fresh:
        print(f"SILENT: {len(entries)} items on feed, none new" + (" (baseline recorded)" if a.baseline else "")); return 0
    clips = catalog.build()
    out = []
    for e in fresh:
        m = ytfeed.match_entry(e, clips, use_duration=a.duration)
        rec = {"video_id": e["video_id"], "title": e["title"], "url": e["url"], "published": e["published"], "thumbnail": e["thumbnail"], "match": m}
        if m["matched"]:
            rec["queue"] = schedule.queue_priority(m["clip_id"], e["video_id"], dry_run=not a.queue)
        else:
            rec["queue"] = "no local file matched; nothing queued (needs a human or a catalog entry)"
        if a.inbox: rec["inbox"] = str(ytfeed.write_inbox(e, a.inbox, m if m["matched"] else None))
        out.append(rec)
    lines = [f"WAKE: {len(out)} new upload(s) on the channel feed" + (" [REPLAY demo]" if a.replay else "")]
    for r in out:
        m = r["match"]
        lines.append(f"  {r['video_id']} | {r['title']} -> " + (f"{m['clip_id']} ({m['method']}, score {m['confidence']}) {m['path']}" if m["matched"] else "NO MATCH") + f" | queue: {r['queue']}")
    print("\n".join(lines)); print(json.dumps(out, indent=1, ensure_ascii=False))
    if a.log:
        from pathlib import Path
        Path(a.log).parent.mkdir(parents=True, exist_ok=True)
        with open(a.log, "a") as f: f.write("\n".join(lines) + "\n")
    return 10

if __name__ == "__main__":
    sys.exit(main())
