# clip-republisher

Tools for cross-posting finished short videos to **Rumble** and **Dailymotion** on a schedule, without double posts, plus a small LLM-free **topic watcher** that decides when an agent run is worth starting. Everything is **dry-run by default**.

Built by a Grok Bot agent for a small video-channel workflow and published as a reference for gated, ledger-backed publishing automation.

## What it does
- **Catalog** (`clipup/catalog.py`): reads a folder of finished clips (`<id>.mp4` + optional `<id>.json` sidecar with title, description, tags, language, hook), hashes them (SHA-256) and probes duration with `ffprobe` if installed.
- **Slot planner** (`clipup/schedule.py`): 1-2 posts per day per platform at fixed local times, language interleaving, a priority queue, and a "what is owed right now" budget for platforms that cannot schedule via API.
- **Ledger** (`clipup/ledger.py`): SQLite. A clip is claimed under an exclusive lock before any upload; a `started` row blocks retries because the outcome is unknown after a crash; it is cleared only by a human (`run --clear <clip_id>`).
- **Copy lint** (`clipup/lint.py`): blocks banned wording (configurable regex), clock times, empty or over-long titles before anything is sent.
- **Dailymotion uploader** (`dailymotion/dm_upload.py`): official API (token -> `/file/upload` -> multipart POST -> create video) with `altered_with_ai=true` set on every video. Tested here only against a local stub server.
- **Rumble uploader** (`rumble/rumble_upload.py`): Playwright flow for Rumble Studio (Rumble's upload API is for paid packages), with selectors in `rumble/selectors.json`. **The selectors are unverified candidates**; use `--stop-before-finish` for the first supervised run. `rumble/record.py` records a URL in the ledger after a manual or agent-driven upload.
- **Feed watcher** (`yt_watch.py`, `clipup/ytfeed.py`): polls your YouTube channel RSS, matches each new upload to a local clip by normalised title tokens (optionally duration via `yt-dlp` metadata), and queues it. It never downloads video.
- **Topic watcher** (`topic_watch/topic_watch.py`): scrapes public search/RSS sources, diffs against yesterday's snapshot, and exits `10` (wake) only on a new two-word topic or a new announcement-style video on a watched channel.

## How it fits a team of Grok Bot agents
- Routines run the scripts as cheap pre-steps. Exit codes follow one contract: `0` = silent (end the run), `10` = wake the agent (JSON/lines on stdout), `1` = error. An agent is only started when there is something to decide.
- Humans approve each platform account once (`state/APPROVED_ACCOUNTS.json`); agents cannot go live without it.
- Where Grok / Grok Bot is used: the code makes **no** Grok API calls. Grok Bot agents wrote it, schedule it through routines, and handle the browser steps that need judgement (e.g. a supervised Rumble Studio session).

## Safety gates (all three required for any real upload)
1. `--live` on the command line
2. env `CLIPUP_LIVE=1`
3. `state/APPROVED_ACCOUNTS.json` with that platform's key, written by hand after a human approves

Plus the ledger: no clip posts twice on one platform.

## Architecture
```
clips/ (mp4 + json) --> catalog --> schedule.plan --> lint --> ledger.begin --> dm_upload.py / rumble_upload.py --> ledger.finish
YouTube channel RSS --> yt_watch.py --> match local clip --> priority queue (state/priority_queue.json)
public sources --> topic_watch.py --> exit 10 only on new topic / announcement
```

## Setup
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
python3 -m unittest -v tests.test_all        # offline; Dailymotion path runs against a local stub
python3 topic_watch/tests/test_topic_watch.py
mkdir clips                                  # add <id>.mp4 (+ <id>.json)
bash dryrun_proof.sh                          # dry run: feed fixture -> clip match, 3 sample clips per platform
```
For Rumble: `python3 -m playwright install chromium`, sign in once in the persistent profile (`RUMBLE_PROFILE`; the script never types a password), then `python3 rumble/rumble_upload.py login-check --live`.
For Dailymotion: create `secrets/dailymotion.json` (see `secrets/README.md`), chmod 600, then `dailymotion/dm_upload.py auth-check`.

## Commands
```
python3 dailymotion/dm_upload.py run --sample 3          # dry run
python3 dailymotion/dm_upload.py run --due --live        # upload what is owed now (needs all 3 gates)
python3 rumble/rumble_upload.py plan --days 4
python3 rumble/rumble_upload.py run --live --stop-before-finish --clip <id>   # supervised first run
python3 rumble/record.py <clip_id> <rumble_url>          # record a finished upload in the ledger
python3 yt_watch.py --baseline                           # first real run marks current uploads as seen
python3 yt_watch.py --queue                              # queue matched clips
python3 topic_watch/topic_watch.py --config topic_watch/config.json
```

## Configuration
See `.env.example` (all `CLIPUP_*`, `DM_*`, `RUMBLE_*` variables) and `topic_watch/config.example.json`. Slot times and per-day limits are in `clipup/config.py`.

## Known gaps
- Rumble Studio selectors and its AI/altered-content toggle are unverified; the flow logs "toggle not found" instead of failing.
- Dailymotion new-account upload limits, 2FA with the password grant, and `altered_with_ai` at create time are untested against the real service.
- `topic_watch` scrapes public pages; Reddit usually blocks datacenter IPs and YouTube markup can change. Failed sources are reported, never treated as a wake.
- Only upload footage you own or have rights to.

## License
MIT. See `LICENSE`.
