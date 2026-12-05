#!/usr/bin/env python3
"""topic_watch: a cheap, LLM-free precheck that decides whether an LLM/agent run is worth starting.

Sources (all public and read-only; each is optional, and a dead source is recorded, never a reason to wake by itself):
  YouTube  search-results page filtered to "today" for each term in config.json (video titles + channels)
  YouTube  one "watch channel" (e.g. a vendor/publisher channel), newest N videos via yt-dlp (announcements show up here first)
  X        twitterapi.io advanced_search (only if TWITTERAPI_IO_KEY is set; HTTP 401/402/403 -> source marked unavailable)
  Reddit   one subreddit's /new RSS, then JSON fallback (often blocked from datacenter IPs; marked unavailable on failure)
Diff against the most recent earlier snapshot (state/snap_YYYY-MM-DD.json):
  NEW TOPIC       a two-word phrase in >= min_titles of today's titles from >= min_channels channels that was in <= max_prev_titles
                  titles in the previous snapshot (heuristic)
  ANNOUNCEMENT    a watch-channel video not seen before whose title matches the announcement regex (patch / update / hotfix ...)
Counts that merely go up or down never wake.
First run = baseline (quiet). Exit: 0 quiet, 10 wake, 1 every source failed.

Usage: topic_watch.py [--config config.json] [--state-dir D] [--offline-fixture F.json]
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
QUIET, WAKE, ERROR = 0, 10, 1
DEFAULT_CFG = {
    "terms": ["example topic", "example topic update"],
    "watch_channel_url": "https://www.youtube.com/@ExampleChannel/videos",
    "watch_channel_label": "watch_channel",
    "subreddit": "example",
    "x_query_term": "example topic",
    "min_titles": 3, "min_channels": 2, "max_prev_titles": 1,
    "announcement_regex": r"(?i)\bpatch(?: notes)?\b|title update|hotfix|\bupdate\s*\d|\bv?\d\.\d{2,3}\b.*update",
    "extra_stopwords": [],
}
STOP = set("the a an and or of to in on for is are was were be it its this that with as at by from you your we our i my me how what why when who will can new now just not no yes all more most out up so but if than then they their them vs official video trailer".split())


def now() -> datetime:
    return datetime.now().astimezone()


def jload(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def jsave(path, obj):
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp_", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, indent=2, sort_keys=True, ensure_ascii=False)
    os.replace(tmp, path)


def http(url, headers=None, timeout=25):
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US", **(headers or {})})
    return urllib.request.urlopen(r, timeout=timeout).read().decode("utf-8", "replace")


def yt_today(term):
    h = http("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(term) + "&sp=EgIIAg%253D%253D")
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", h, re.S)
    out = []
    def walk(x):
        if isinstance(x, dict):
            if "videoRenderer" in x:
                v = x["videoRenderer"]
                out.append({"id": v["videoId"], "title": "".join(r["text"] for r in v["title"]["runs"]),
                            "channel": "".join(r["text"] for r in (v.get("ownerText") or {}).get("runs", []))})
            for y in x.values(): walk(y)
        elif isinstance(x, list):
            for y in x: walk(y)
    walk(json.loads(m.group(1)))
    return out


def watch_channel_videos(url, ytdlp=None):
    p = subprocess.run([ytdlp or os.environ.get("YTDLP", "yt-dlp"), "--flat-playlist", "--no-warnings", "-J", "--playlist-end", "6", url],
                       capture_output=True, text=True, timeout=90)
    return [{"id": e["id"], "title": e.get("title") or ""} for e in json.loads(p.stdout)["entries"]]


def x_search(term):
    key = os.environ.get("TWITTERAPI_IO_KEY")
    if not key:
        raise RuntimeError("TWITTERAPI_IO_KEY not set")
    d = json.loads(http("https://api.twitterapi.io/twitter/tweet/advanced_search?queryType=Latest&query=" + urllib.parse.quote(term + " -is:retweet lang:en"), {"X-API-Key": key}))
    return d.get("tweets") or []


def reddit(sub):
    for u in (f"https://old.reddit.com/r/{sub}/new/.rss", f"https://old.reddit.com/r/{sub}/new.json?limit=25"):
        try:
            t = http(u)
            items = re.findall(r"<title>([^<]+)</title>", t)[1:26] if u.endswith(".rss") else [c["data"]["title"] for c in json.loads(t)["data"]["children"]]
            if items: return items
        except Exception: continue
    raise RuntimeError("old.reddit blocked (HTTP 403 from datacenter IPs)")


def bigrams(title, stop=STOP):
    w = [x[:-1] if x.endswith("s") and len(x) > 4 else x for x in re.findall(r"[a-z0-9']+", title.lower()) if x not in stop and len(x) > 2]
    return {f"{a} {b}" for a, b in zip(w, w[1:])}


def topic_counts(videos, stop=STOP):
    """{phrase: (n_titles, n_channels)}"""
    t, c = {}, {}
    for v in videos:
        for g in bigrams(v["title"], stop):
            t[g] = t.get(g, 0) + 1; c.setdefault(g, set()).add(v.get("channel", ""))
    return {g: (n, len(c[g])) for g, n in t.items()}


def diff(prev, cur, cfg):
    new_topics = []
    pt = prev.get("topics", {})
    for g, (n, ch) in cur["topics"].items():
        if n >= cfg["min_titles"] and ch >= cfg["min_channels"] and pt.get(g, [0, 0])[0] <= cfg["max_prev_titles"]:
            new_topics.append((g, n, ch))
    new_topics.sort(key=lambda x: -x[1])
    seen = set(prev.get("watch_ids", []))
    rx = re.compile(cfg["announcement_regex"])
    announcements = [v for v in cur["watch"] if v["id"] not in seen and rx.search(v["title"])]
    return new_topics[:8], announcements


def finish(status, summary, code):
    print(f"STATUS: {status}")
    print(summary)
    sys.exit(code)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--state-dir", default=os.path.join(HERE, "state"))
    ap.add_argument("--offline-fixture")
    a = ap.parse_args(argv)
    cfg = dict(DEFAULT_CFG, **(jload(a.config, {}) or {}))
    stop = STOP | set(cfg.get("extra_stopwords", []))
    os.makedirs(a.state_dir, exist_ok=True)
    src = {}; vids = []; counts = {}
    if a.offline_fixture:
        fx = json.load(open(a.offline_fixture)); vids, ws = fx["videos"], fx["watch"]; src = {"fixture": "ok"}
        counts = {cfg["terms"][0]: len(vids)}
    else:
        for t in cfg["terms"]:
            try:
                r = yt_today(t)
                if not r:  # YouTube sometimes returns an empty shell page; one polite retry
                    time.sleep(3); r = yt_today(t)
                counts[t] = len(r); vids += r; src["youtube:" + t] = "ok" if r else "ok (0 results)"
                time.sleep(1.5)
            except Exception as e: src["youtube:" + t] = f"unavailable: {str(e)[:60]}"
        try: ws = watch_channel_videos(cfg["watch_channel_url"]); src[cfg["watch_channel_label"]] = "ok"
        except Exception as e: ws = []; src[cfg["watch_channel_label"]] = f"unavailable: {str(e)[:60]}"
        try: counts["x:" + cfg["x_query_term"]] = len(x_search(cfg["x_query_term"])); src["x"] = "ok"
        except urllib.error.HTTPError as e: src["x"] = f"unavailable: HTTP {e.code}"
        except Exception as e: src["x"] = f"unavailable: {str(e)[:60]}"
        try: counts["reddit:r/" + cfg["subreddit"]] = len(reddit(cfg["subreddit"])); src["reddit"] = "ok"
        except Exception as e: src["reddit"] = f"unavailable: {str(e)[:60]}"
    if not any(v == "ok" for v in src.values()): finish("ERROR", "every source failed: " + json.dumps(src), ERROR)
    uniq = list({v["id"]: v for v in vids}.values())
    cur = {"date": now().date().isoformat(), "ts": now().isoformat(timespec="seconds"), "counts": counts,
           "topics": {g: list(x) for g, x in topic_counts(uniq, stop).items() if x[0] >= 2},
           "watch": ws, "watch_ids": [v["id"] for v in ws], "sources": src, "n_videos": len(uniq)}
    snaps = sorted(f for f in os.listdir(a.state_dir) if re.fullmatch(r"snap_\d{4}-\d\d-\d\d\.json", f))
    prev = None
    for f in reversed(snaps):
        if f != f"snap_{cur['date']}.json": prev = jload(os.path.join(a.state_dir, f)); break
    jsave(os.path.join(a.state_dir, f"snap_{cur['date']}.json"), cur)
    print("sources:", json.dumps(src)); print("counts:", json.dumps(counts), "unique videos today:", len(uniq))
    if not prev: finish("QUIET", "baseline snapshot saved (no earlier snapshot to diff)", QUIET)
    topics, ann = diff(prev, cur, cfg)
    if topics or ann:
        items = [f"NEW TOPIC '{g}': {n} titles / {ch} channels" for g, n, ch in topics] + [f"ANNOUNCEMENT? {v['title']} https://youtu.be/{v['id']}" for v in ann]
        for i in items: print("  ", i)
        finish("WAKE", f"{len(topics)} new topic(s), {len(ann)} possible announcement(s)", WAKE)
    finish("QUIET", "no new topic, no announcement", QUIET)


if __name__ == "__main__":
    main()
