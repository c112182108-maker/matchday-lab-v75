"""Serve the real fixture snapshot at a fixed date for repeatable browser tests."""
from datetime import datetime, timezone
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
server = importlib.import_module('app')
server.clock = lambda: datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
app = server.app
