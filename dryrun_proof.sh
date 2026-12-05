#!/usr/bin/env bash
# One command that proves the whole thing in dry-run: 3 sample clips on each platform + a feed item mapped to its local file.
# Uses a throwaway ledger so the real ledger (state/ledger.sqlite3) stays empty. Nothing is uploaded; no browser; no network.
set -u
cd "$(dirname "$0")"
mkdir -p logs; LOG=logs/dry_run_proof_$(date +%F).log; TMP=$(mktemp -d); : > "$LOG"
{
echo "##### 1) YouTube RSS -> local file (REPLAY of newest feed item; read-only) $(date '+%F %T %Z')"
python3 yt_watch.py --feed fixtures/yt_feed_sample.xml --replay 3 --log /dev/null | awk '/^\[/{exit} {print}' | cut -c1-260
echo; echo "##### 2) Rumble dry run, 3 sample clips"
python3 rumble/rumble_upload.py run --sample 3 --ledger-db $TMP/l.db --log /dev/null | cut -c1-200
echo; echo "##### 3) Dailymotion dry run, 3 sample clips"
python3 dailymotion/dm_upload.py run --sample 3 --ledger-db $TMP/l.db --log /dev/null | cut -c1-260
echo; echo "##### 4) Dailymotion auth-check (no secrets file in a fresh checkout)"
python3 dailymotion/dm_upload.py auth-check
echo; echo "##### 5) Rumble login-check (dry)"
python3 rumble/rumble_upload.py login-check
} 2>&1 | tee -a "$LOG"
rm -rf "$TMP"; echo "log: $LOG"
