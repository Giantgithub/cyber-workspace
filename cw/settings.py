"""All runtime state belongs to this checkout unless CW_HOME is set explicitly."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("CW_HOME") or ROOT / ".cwdata").expanduser().resolve()
TZ_NAME = os.environ.get("CW_TIMEZONE", "UTC")
LOCAL_TZ = ZoneInfo(TZ_NAME)
DB = DATA / "workspaces.sqlite3"
