"""Locally stored club identification marks and their source credits."""
from functools import lru_cache
import json
from pathlib import Path
from history_data import club_key

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / 'static' / 'crests' / 'manifest.json'
USER_MANIFEST = MANIFEST.with_name('user_crests.json')
EDITORIAL_MANIFEST = MANIFEST.with_name('editorial_crests.json')
FOOTBALL_LOGOS = 'https://football-logos.cc/'
FOOTBALL_LOGOS_LICENSE = FOOTBALL_LOGOS + 'license/'
FILES = {
    "Liverpool FC": "Logo Liverpool FC (2024).png",
    "FC Bayern München": "FC Bayern München logo (2024).svg",
    "Borussia Dortmund": "Borussia Dortmund logo.svg",
    "Juventus FC": "Juventus FC - logo black (Italy, 2020).svg",
    "FC Internazionale Milano": "FC Internazionale Milano Logo + Stars.svg",
    "AC Milan": "Logo of AC Milan.svg",
    "VfB Stuttgart": "VfB Stuttgart Logo.svg",
    "Olympique de Marseille": "Olympique de Marseille 2026 logo.svg",
    "Real Madrid CF": "Logo Real Madrid (España).jpg"
}

@lru_cache(maxsize=1)
def manifest():
    try:
        return json.loads(MANIFEST.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'clubs': {}, 'total': 0, 'missing': []}

def crest_for(team):
    return combined_manifest()['clubs'].get(club_key(team))

@lru_cache(maxsize=1)
def combined_manifest():
    base = manifest()
    clubs = dict(base['clubs'])
    missing = {club_key(team): team for team in base['missing']}
    counts = {'commons_count': len(clubs)}
    for path, count in [(USER_MANIFEST, 'user_supplied_count'),
                        (EDITORIAL_MANIFEST, 'editorial_count')]:
        previous = len(clubs)
        for record in json.loads(path.read_text(encoding='utf-8')):
            key = club_key(record['team'])
            if key in missing:
                clubs[key] = record
                del missing[key]
        counts[count] = len(clubs) - previous
    return {**base, **counts, 'clubs': clubs, 'missing': list(missing.values())}

