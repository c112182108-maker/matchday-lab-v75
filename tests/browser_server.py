"""Serve the real fixture snapshot at a fixed date for repeatable browser tests."""
from datetime import datetime, timezone
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from squad_data import Squad, Player
server = importlib.import_module('app')
# Synthetic roster only for UI regression; never used in the public service.
server.current_roster = lambda club, fixture, today: Squad(club=club, as_of=today, provider='Wikipedia', source_url='https://en.wikipedia.org/wiki/Association_football', players=[Player(name='Test Keeper', position='gk', jersey=1), Player(name='Test Forward', position='attack', jersey=9)])
server.clock = lambda: datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
app = server.app
