"""Only locally cached, source-attributed club marks with checked Commons metadata."""
from functools import lru_cache
import json
from pathlib import Path
from history_data import club_key

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / 'static' / 'crests' / 'manifest.json'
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
    base=manifest()
    clubs=dict(base['clubs'])
    missing=list(base['missing'])
    # User-provided assets are identified separately from Commons licensing.
    assets=json.loads((MANIFEST.parent/'user_crests.json').read_text(encoding='utf-8'))
    for record in assets:
        key=club_key(record['team'])
        if key in {club_key(t) for t in missing}:
            clubs[key]=record
            missing=[t for t in missing if club_key(t)!=key]
    return {**base,'clubs':clubs,'missing':missing,'commons_count':len(base['clubs']),
            'user_supplied_count':len(clubs)-len(base['clubs'])}

