"""Separate migration baseline for new installations only."""
from .settings import *

MIGRATION_MODULES = {app: f"{app}.baseline" for app in ("chat", "catalog2", "main")}
DATABASES["default"]["NAME"] = BASE_DIR / "fresh.sqlite3"
DATABASES["default"]["OPTIONS"] = {"transaction_mode": "IMMEDIATE", "timeout": 10}
