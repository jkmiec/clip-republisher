"""Catalog of finished clips available for Rumble / Dailymotion.

Reads CLIPS_DIR: every <id>.mp4 is a clip. An optional sidecar <id>.json supplies
  title, description, tags, lang ("en"/"es"/...), hook.
Without a sidecar, the title is the file name and the language comes from an _en / _es suffix (default "en").
A description footer comes from state/desc_footer_<lang>.txt, or CLIPUP_FOOTER, if present.
Only put footage you own or have rights to in CLIPS_DIR.
"""
import json, os, re, subprocess
from pathlib import Path
from . import config as C
from .ledger import sha256_file
from .lint import check_meta

HASHCACHE = C.STATE / "hashcache.json"

def _hash(p: Path) -> str:
    try: cache = json.loads(HASHCACHE.read_text())
    except Exception: cache = {}
    st = p.stat(); key = f"{p}|{st.st_size}|{int(st.st_mtime)}"
    if key not in cache:
        cache[key] = sha256_file(p)
        C.STATE.mkdir(parents=True, exist_ok=True); HASHCACHE.write_text(json.dumps(cache))
    return cache[key]

def probe(p: Path) -> dict:
    try:
        o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                            "-of", "json", str(p)], capture_output=True, text=True, timeout=30).stdout
        j = json.loads(o); s = (j.get("streams") or [{}])[0]
        return {"duration": round(float(j["format"]["duration"]), 2), "width": s.get("width"), "height": s.get("height")}
    except Exception:
        return {"duration": None, "width": None, "height": None}

def _footer(lang):
    f = C.STATE / f"desc_footer_{lang}.txt"
    if f.exists(): return f.read_text().strip()
    return os.environ.get("CLIPUP_FOOTER", "").strip()

def _mk(cid, path, lang, title, desc, tags, source, extra=None, hashed=True):
    p = Path(path)
    c = {"id": cid, "path": str(p), "lang": lang, "title": title, "description": desc, "tags": tags, "source": source,
         "sha256": _hash(p) if hashed else None, "size": p.stat().st_size}
    c.update(probe(p)); c.update(extra or {})
    c["lint"] = check_meta(title, desc, tags)
    return c

def build(hashed=True) -> list[dict]:
    clips = []
    for p in sorted(Path(C.CLIPS_DIR).glob("*.mp4")):
        meta = {}
        side = p.with_suffix(".json")
        if side.exists():
            try: meta = json.loads(side.read_text())
            except Exception: meta = {}
        m = re.search(r"_(en|es)$", p.stem)
        lang = meta.get("lang") or (m.group(1) if m else "en")
        title = (meta.get("title") or p.stem.replace("_", " ")).strip()[:100]
        desc = (meta.get("description") or title).strip()
        foot = _footer(lang)
        if foot: desc += "\n\n" + foot
        clips.append(_mk(p.stem, p, lang, title, desc, list(meta.get("tags") or []), "clips_dir",
                         {"hook": meta.get("hook")}, hashed))
    seen, out = set(), []          # de-dup identical files
    for c in clips:
        k = c["sha256"] or c["id"]
        if k in seen: continue
        seen.add(k); out.append(c)
    return order(out)

def order(clips):
    """Posting order: first-language clips first, one other-language clip every 4th post."""
    en = [c for c in clips if c["lang"] == "en"]; es = [c for c in clips if c["lang"] != "en"]
    out = []
    while en or es:
        for _ in range(3):
            if en: out.append(en.pop(0))
        if es: out.append(es.pop(0))
        if not en and es: out += es; es = []
    return out
