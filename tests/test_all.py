"""Offline tests. Dailymotion live path runs against a LOCAL stub server (no internet, no real account). Run: python3 -m unittest -v tests.test_all"""
import json, os, sys, tempfile, threading, unittest, importlib, io, contextlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Synthetic clips + isolated state, created BEFORE clipup.config is imported.
_TMP = Path(tempfile.mkdtemp())
(_TMP / "clips").mkdir()
for _i in range(24):
    (_TMP / "clips" / f"sample_clip_{_i:02d}_en.mp4").write_bytes(b"fake-video-%d" % _i)
(_TMP / "clips" / "alarm_and_coffee_en.mp4").write_bytes(b"fake-alarm")
(_TMP / "clips" / "impound_sneak_en.mp4").write_bytes(b"fake-impound")
(_TMP / "clips" / "impound_sneak_en.json").write_text(json.dumps({"title": "Police Impound Explained In 60 Seconds", "description": "d", "tags": ["impound"], "hook": "impound"}))
os.environ.update(CLIPUP_CLIPS_DIR=str(_TMP / "clips"), CLIPUP_STATE=str(_TMP / "state"), CLIPUP_LOGS=str(_TMP / "logs"))
from clipup import config as C, ledger, lint, schedule, ytfeed, catalog

REQS = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _body(self):
        n = int(self.headers.get("Content-Length") or 0); return self.rfile.read(n)
    def _send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        REQS.append(("GET", self.path, "", self.headers.get("Authorization")))
        if self.path.startswith("/file/upload"): self._send(200, {"upload_url": f"http://127.0.0.1:{self.server.server_port}/upload?uuid=x", "progress_url": "x"})
        else: self._send(404, {})
    def do_POST(self):
        body = self._body(); REQS.append(("POST", self.path, body[:4000] if "upload" not in self.path else b"<multipart>", self.headers.get("Authorization")))
        if self.path.startswith("/oauth/token"): self._send(200, {"access_token": "TOK", "refresh_token": "REF", "expires_in": 36000})
        elif self.path.startswith("/upload"): self._send(200, {"url": "http://127.0.0.1/files/F1", "name": "x"})
        elif self.path.startswith("/user/me/videos"): self._send(200, {"id": "x1abc", "title": "t"})
        else: self._send(404, {})

class DMStub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.tmp = Path(tempfile.mkdtemp())
        sec = cls.tmp / "dm.json"; sec.write_text(json.dumps({"api_key": "k", "api_secret": "s", "username": "u", "password": "p"})); sec.chmod(0o600)
        os.environ.update(DM_API_BASE=f"http://127.0.0.1:{cls.srv.server_port}", DM_SECRETS=str(sec), CLIPUP_LIVE="1")
        (cls.tmp / "appr.json").write_text(json.dumps({"dailymotion": "test", "rumble": "test"}))
        C.APPROVAL_FILE = cls.tmp / "appr.json"
        sys.path.insert(0, str(ROOT / "dailymotion"))
        import dm_upload; importlib.reload(dm_upload); cls.dm = dm_upload; dm_upload.TOKEN_CACHE = cls.tmp / "tok.json"
        cls.db = str(cls.tmp / "l.sqlite3")

    def run_dm(self, *args):
        buf = io.StringIO(); sys.argv = ["dm"] + list(args)
        with contextlib.redirect_stdout(buf): rc = self.dm.main()
        return rc, buf.getvalue()

    def test_1_live_upload_once_then_blocked(self):
        REQS.clear()
        rc, out = self.run_dm("run", "--live", "--sample", "1", "--clip", "alarm_and_coffee_en", "--ledger-db", self.db, "--log", str(self.tmp / "x.log"))
        self.assertEqual(rc, 0, out); self.assertIn("UPLOADED https://www.dailymotion.com/video/x1abc", out)
        create = [r for r in REQS if r[1].startswith("/user/me/videos")][0]
        body = create[2].decode()
        for must in ("altered_with_ai=true", "published=true", "is_created_for_kids=false", "private=false"): self.assertIn(must, body)
        self.assertNotIn("ai_metadata_generation", body)
        tok = [r for r in REQS if r[1].startswith("/oauth/token")][0][2].decode(); self.assertIn("grant_type=password", tok); self.assertIn("manage_videos", tok)
        self.assertEqual(create[3], "Bearer TOK")
        # second run: ledger blocks any double post
        REQS.clear()
        rc, out = self.run_dm("run", "--live", "--sample", "1", "--clip", "alarm_and_coffee_en", "--ledger-db", self.db, "--log", str(self.tmp / "x.log"))
        self.assertEqual([r for r in REQS if r[1].startswith("/user/me/videos")], [])
        self.assertTrue(ledger.already_posted("dailymotion", [c for c in catalog.build() if c["id"] == "alarm_and_coffee_en"][0]["sha256"], self.db))

    def test_2_dry_run_makes_no_network_calls(self):
        REQS.clear()
        rc, out = self.run_dm("run", "--sample", "3", "--ledger-db", str(self.tmp / "dry.sqlite3"), "--log", str(self.tmp / "d.log"))
        self.assertEqual(rc, 0); self.assertIn("DRY-RUN", out); self.assertEqual(REQS, [])

    def test_3_live_refused_without_approval(self):
        saved = C.APPROVAL_FILE; C.APPROVAL_FILE = self.tmp / "nope.json"
        try:
            ok, why = C.live_allowed("dailymotion", True); self.assertFalse(ok); self.assertIn("approved", why)
        finally: C.APPROVAL_FILE = saved

class Units(unittest.TestCase):
    def test_lint(self):
        self.assertTrue(lint.check_meta("An AI clip", "x", []))
        self.assertTrue(lint.check_meta("ok", "made with IA", []))
        self.assertTrue(lint.check_meta("ok", "ok", ["AI"]))
        self.assertEqual(lint.check_meta("Said it: Wait a moment", "https://x.com/aitems", ["tips"]), [])
    def test_catalog_clean(self):
        cl = catalog.build(hashed=False); self.assertGreaterEqual(len(cl), 20)
        self.assertEqual([c["id"] for c in cl if c["lint"]], [])
        self.assertEqual(len({c["id"] for c in cl}), len(cl))
    def test_schedule_caps_and_ledger(self):
        cl = catalog.build()[:6]; tmp = tempfile.mktemp(suffix=".db")
        p = schedule.plan("rumble", cl, days=3, ledger_path=tmp)
        per_day = {}
        for s in p: per_day[s["slot"][:10]] = per_day.get(s["slot"][:10], 0) + 1
        self.assertLessEqual(max(per_day.values()), 2)
        ledger.begin("rumble", cl[0], p[0]["slot"], tmp)
        p2 = schedule.plan("rumble", cl, days=3, ledger_path=tmp)
        self.assertNotIn(cl[0]["id"], [s["clip_id"] for s in p2]); self.assertNotIn(p[0]["slot"], [s["slot"] for s in p2])
    def test_ledger_double_claim(self):
        tmp = tempfile.mktemp(suffix=".db"); c = catalog.build()[0]
        self.assertTrue(ledger.begin("dailymotion", c, "s", tmp)); self.assertFalse(ledger.begin("dailymotion", c, "s", tmp))
        self.assertTrue(ledger.begin("rumble", c, "s", tmp))      # other platform independent
    def test_feed_match_and_baseline(self):
        xml = (ROOT / "fixtures" / "yt_feed_sample.xml").read_bytes()
        es = ytfeed.parse_entries(xml); self.assertGreaterEqual(len(es), 2)
        cl = catalog.build(hashed=False)
        m = [ytfeed.match_entry(e, cl) for e in es if "Police Impound" in e["title"]][0]
        self.assertTrue(m["matched"]); self.assertEqual(m["clip_id"], "impound_sneak_en")
        sp = tempfile.mktemp(suffix=".json")
        self.assertEqual(ytfeed.new_entries(es, sp, baseline=True), [])       # first run baselines
        self.assertEqual(ytfeed.new_entries(es, sp, baseline=True), [])       # nothing new afterwards
        self.assertEqual(len(ytfeed.new_entries(es[1:] + [dict(es[0], video_id="NEW")], sp)), 1)
    def test_rumble_5min_rounding(self):
        sys.path.insert(0, str(ROOT / "rumble")); import rumble_upload as r
        from datetime import datetime
        self.assertEqual(r.round5(datetime(2026, 12, 4, 10, 7)).minute, 5); self.assertEqual(r.round5(datetime(2026, 12, 4, 10, 58)).hour, 11)

if __name__ == "__main__":
    unittest.main(verbosity=2)
