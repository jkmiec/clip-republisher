"""Reusable YouTube channel RSS watcher + local-file matcher (no API key, no downloads).

  from clipup.ytfeed import fetch_entries, new_entries, match_entry, write_inbox
Used by yt_watch.py (this project) and importable by another tool's new-upload watcher
(it only needs fetch_entries/new_entries/write_inbox; the matcher is optional).

Matching a feed item to a LOCAL finished file (never re-downloads, never uses a watermarked copy):
  1. title: normalised token overlap against the clip's title / hook / slug words (series "#N:" numbers stripped)
  2. duration (optional, --duration): `yt-dlp --skip-download --print duration` reads metadata only; local clips must be within +-4 s
  3. hash: a YouTube-served file can't be hashed without downloading it, so hash is only used for ledger dedupe of the LOCAL file.
"""
import json, re, subprocess, urllib.request, xml.etree.ElementTree as ET, time
from pathlib import Path
from . import config as C

NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015", "m": "http://search.yahoo.com/mrss/"}
STOP = {"the", "a", "an", "in", "of", "to", "and", "for", "on", "is", "it", "you", "your",
        "de", "la", "el", "en", "que", "un", "una", "los", "las", "out", "now"}

def fetch_xml(src: str, timeout=20) -> bytes:
    if src.startswith("http"):
        req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0 (rss-watch)"})
        return urllib.request.urlopen(req, timeout=timeout).read()
    return Path(src).read_bytes()

def parse_entries(xml: bytes) -> list[dict]:
    root = ET.fromstring(xml); out = []
    for e in root.findall("a:entry", NS):
        g = lambda path, attr=None: (lambda x: (x.get(attr) if attr else (x.text or "")) if x is not None else "")(e.find(path, NS))
        vid = g("yt:videoId")
        out.append({"video_id": vid, "title": g("a:title").strip(), "url": g("a:link", "href"), "published": g("a:published"),
                    "updated": g("a:updated"), "thumbnail": g("m:group/m:thumbnail", "url"),
                    "description": g("m:group/m:description").strip(), "is_short": "/shorts/" in g("a:link", "href")})
    return out

def fetch_entries(src: str = C.YT_FEED_URL) -> list[dict]:
    return parse_entries(fetch_xml(src))

def _load(p=C.FEED_STATE):
    try: return json.loads(Path(p).read_text())
    except Exception: return {"seen": [], "baselined": False}

def new_entries(entries, state_path=C.FEED_STATE, baseline=False, commit=True):
    """Entries whose video_id isn't in the seen-set. First ever run with baseline=True marks everything seen and returns []."""
    st = _load(state_path); seen = set(st["seen"])
    fresh = [e for e in entries if e["video_id"] not in seen]
    if baseline and not st.get("baselined"):
        fresh_out = []; st["baselined"] = True
    else:
        fresh_out = fresh
    if commit:
        st["seen"] = sorted(seen | {e["video_id"] for e in entries}); st["checked"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        Path(state_path).parent.mkdir(parents=True, exist_ok=True); Path(state_path).write_text(json.dumps(st, indent=1))
    return fresh_out

def norm_tokens(s: str) -> set:
    s = re.sub(r"#\d+:?", " ", s.lower()); s = s.replace("_", " ")
    s = re.sub(r"[^\w\s]", " ", s, flags=re.U)
    return {w for w in s.split() if w not in STOP and len(w) > 1}

def yt_duration(video_id: str, timeout=60):
    try:
        o = subprocess.run(["yt-dlp", "--skip-download", "--no-warnings", "--print", "duration", f"https://www.youtube.com/watch?v={video_id}"],
                           capture_output=True, text=True, timeout=timeout).stdout.strip().splitlines()
        return float(o[-1]) if o else None
    except Exception:
        return None

def match_entry(entry: dict, clips: list[dict], use_duration=False, min_score=0.6, dur_tol=4.0) -> dict:
    et = norm_tokens(entry["title"]); best = None
    for c in clips:
        cands = [c["title"], c.get("hook") or "", c["id"]]
        sc = 0.0
        for cand in cands:
            ct = norm_tokens(cand)
            if not ct or not et: continue
            j = len(et & ct) / len(et | ct); cov = len(et & ct) / min(len(et), len(ct))
            sc = max(sc, 0.5 * j + 0.5 * cov)
        if best is None or sc > best[0]: best = (sc, c)
    if not best: return {"matched": False, "reason": "empty catalog"}
    sc, c = best; res = {"score": round(sc, 3), "clip_id": c["id"], "path": c["path"], "sha256": c["sha256"], "clip_title": c["title"], "method": "title"}
    # a Spanish feed title must not map to the English twin and vice versa
    if use_duration:
        d = yt_duration(entry["video_id"]); res["yt_duration"] = d; res["local_duration"] = c.get("duration")
        if d is not None and c.get("duration") is not None:
            ok = abs(d - c["duration"]) <= dur_tol; res["duration_ok"] = ok
            if ok: res["method"] = "title+duration"; sc += 0.15
            else: sc -= 0.25
    res["matched"] = sc >= min_score
    res["confidence"] = round(min(sc, 1.0), 3)
    return res

def write_inbox(entry: dict, inbox_dir, match=None) -> Path:
    """yt_<id>.json for another bot's routine (another tool wants ./inbox/yt_<id>.json)."""
    d = Path(inbox_dir); d.mkdir(parents=True, exist_ok=True)
    p = d / f"yt_{entry['video_id']}.json"
    p.write_text(json.dumps({**entry, "local_match": match}, indent=1, ensure_ascii=False)); return p
