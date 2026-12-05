"""clipup: shared pieces for the Rumble / Dailymotion uploaders and the YouTube feed watcher.
Everything here is no-op by default: nothing uploads unless live mode is on (see config.live_allowed)."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
