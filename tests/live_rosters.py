"""Verify actual upstream roster retrieval; no synthetic player records."""
from datetime import datetime
from pathlib import Path
import sys
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wiki_squads import current_roster

today = datetime.now(ZoneInfo('Asia/Taipei')).date()
for club in ('Arsenal FC', 'Chelsea FC'):
    roster = current_roster(club, today, today)
    assert roster is not None, f'Actual roster unavailable: {club}'
    assert len(roster.players) >= 11 and any(p.position == 'gk' for p in roster.players), club
    print(f'{club}: {len(roster.players)} players; {roster.source_url}')
