"""On-demand, source-attributed first-team rosters from English Wikipedia.

This is a roster fallback, not a verified injury feed or training input.
"""
from datetime import date, datetime
from functools import lru_cache
import re
from threading import Lock
import time

from bs4 import BeautifulSoup
import httpx

from history_data import club_key, club_name, _ALIASES, name_key
from squad_data import Player, Squad

API = 'https://en.wikipedia.org/w/api.php'
AGENT = 'MatchdayLabResearch/7.5.4 (+https://github.com/c112182108-maker/matchday-lab-v75/issues)'
LICENSE = 'https://creativecommons.org/licenses/by-sa/4.0/'
POSITIONS = {'GK': 'gk', 'DF': 'def', 'MF': 'mid', 'FW': 'attack'}
TITLES = {
    'FC Bayern München': 'FC Bayern Munich', 'Paris Saint-Germain FC': 'Paris Saint-Germain FC',
    'FC Internazionale Milano': 'Inter Milan', 'Juventus FC': 'Juventus FC',
    'Atlético Madrid': 'Atlético Madrid', 'Athletic Club': 'Athletic Bilbao',
    'Sport Lisboa e Benfica': 'S.L. Benfica', 'Sporting Clube de Portugal': 'Sporting CP',
    'FC Porto': 'FC Porto', 'AFC Ajax': 'AFC Ajax', 'Celtic FC': 'Celtic F.C.',
    'FC København': 'F.C. Copenhagen', 'FC Shakhtar Donetsk': 'FC Shakhtar Donetsk',
    'FC Dynamo Kyiv': 'FC Dynamo Kyiv', 'FK Crvena Zvezda': 'Red Star Belgrade',
    'FK Bodø/Glimt': 'FK Bodø/Glimt', 'FC Red Bull Salzburg': 'FC Red Bull Salzburg',
    'Qarabağ Ağdam FK': 'Qarabağ FK', 'SSC Napoli': 'SSC Napoli',
    'AS Roma': 'AS Roma', 'AC Milan': 'AC Milan', 'SS Lazio': 'SS Lazio',
}
LOCK = Lock()


def title_candidates(club):
    canonical = club_name(club)
    aliases = [canonical, *_ALIASES.get(canonical, []), club]
    choices = [TITLES[canonical]] if canonical in TITLES else []
    for name in aliases[:6]:
        name = re.sub(r'\s+\([A-Z]{3}\)$', '', name).strip()
        choices.append(name)
        choices.append(re.sub(r'\bFC\b', 'F.C.', name))
    return list(dict.fromkeys(choices))[:14]


def parse_players(html):
    """Read standard first-team rows: number, position, nation, player."""
    soup = BeautifulSoup(html, 'html.parser')
    for node in soup.select('sup.reference, .mw-editsection'):
        node.decompose()
    players = {}
    for node in soup.find_all(['h2', 'h3', 'h4', 'h5', 'h6', 'tr']):
        if node.name != 'tr':
            heading = node.get_text(' ', strip=True).casefold()
            if any(word in heading for word in ('loan', 'reserve', 'academy', 'under-', 'youth', 'staff', 'women')):
                break
            continue
        cells = node.find_all(['td', 'th'], recursive=False)
        if len(cells) < 4:
            continue
        values = [cell.get_text(' ', strip=True) for cell in cells]
        if values[1] not in POSITIONS or not re.fullmatch(r'\d{1,3}|[-–—]|', values[0]):
            continue
        # The fourth cell is the player, not the nationality flag/link.
        label = values[3]
        label = re.sub(r'\s*\([^)]*\)\s*$', '', label).strip()
        if not label or len(label) > 100 or 'on loan' in values[3].casefold():
            continue
        jersey = int(values[0]) if values[0].isdigit() else None
        players.setdefault(label.casefold(), Player(name=label, position=POSITIONS[values[1]], jersey=jersey))
    return list(players.values())


def request(client, **params):
    response = client.get(API, params={'format': 'json', 'formatversion': 2, 'maxlag': 5, **params})
    response.raise_for_status()
    payload = response.json()
    if 'error' in payload:
        raise ValueError('Wikipedia API unavailable')
    return payload


def roster_date(html, fetched):
    # Prefer the date actually attached to the roster where present.
    text = BeautifulSoup(html, 'html.parser').get_text(' ', strip=True)
    found = re.search(r'\bAs of\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})\b', text[:600], re.I)
    if found:
        for fmt in ('%d %B %Y', '%d %b %Y'):
            try:
                return min(datetime.strptime(found[1], fmt).date(), fetched)
            except ValueError:
                pass
    return fetched


@lru_cache(maxsize=256)
def _fetch(club, fetched, hour):
    candidates = title_candidates(club)
    with httpx.Client(timeout=5.0, headers={'User-Agent': AGENT}) as client:
        try:
            query = request(client, action='query', titles='|'.join(candidates),
                            redirects=1, prop='pageprops', ppprop='disambiguation')['query']
            # Use only exact club names or explicitly reviewed title aliases.
            allowed = {name_key(t) for t in candidates}
            pages = [p for p in query['pages'] if 'missing' not in p
                     and 'disambiguation' not in p.get('pageprops', {})
                     and (name_key(p['title']) in allowed or club_key(p['title']) == club_key(club))]
            pages.sort(key=lambda p: (club_key(p['title']) != club_key(club), p['title']))
            for page in pages[:2]:
                parsed = request(client, action='parse', pageid=page['pageid'], prop='sections|revid')['parse']
                sections = parsed.get('sections', [])
                ranks = {'first team squad': 0, 'first team': 1, 'current squad': 2, 'squad': 3}
                options = []
                for section in sections:
                    line = BeautifulSoup(section['line'], 'html.parser').get_text(' ', strip=True)
                    key = re.sub(r'[-–]', ' ', line.casefold()).strip()
                    if key in ranks:
                        options.append((ranks[key], section['index']))
                if not options:
                    continue
                section = min(options)[1]
                rev = parsed['revid']
                html = request(client, action='parse', oldid=rev, section=section, prop='text')['parse']['text']
                players = parse_players(html)
                # Reject tiny/ambiguous tables rather than present them as a roster.
                if len(players) < 11 or not any(p.position == 'gk' for p in players):
                    continue
                return Squad(club=club, as_of=roster_date(html, fetched), provider='Wikipedia',
                             source_url=f'https://en.wikipedia.org/w/index.php?oldid={rev}',
                             players=players)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
    return None


def current_roster(club, fixture_date, today):
    if fixture_date < today:
        return None  # Never treat today's roster as a historical squad.
    # Serialize requests; cache successes and failures for an hour to limit traffic.
    with LOCK:
        return _fetch(club_name(club), today, int(time.time() // 3600))
