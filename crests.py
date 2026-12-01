"""Reviewed Wikimedia Commons club marks; no invented crest URLs or private API keys."""
from urllib.parse import quote
from history_data import club_key

# These files are marked public domain on Commons; trademark rights may still apply.
# Club marks are used solely for identification, not to imply endorsement.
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
MAPPING = {club_key(team): file for team, file in FILES.items()}

def crest_for(team):
    file = MAPPING.get(club_key(team))
    if not file:
        return None
    encoded = quote(file.replace(' ', '_'), safe='')
    return {'url': 'https://commons.wikimedia.org/wiki/Special:FilePath/' + encoded,
            'source': 'https://commons.wikimedia.org/wiki/File:' + encoded,
            'license': 'Public domain (Commons designation); trademark restrictions may apply'}
