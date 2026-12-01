"""On-demand, source-attributed first-team rosters from English Wikipedia.

This is a roster fallback, not a verified injury feed or training input.
"""
from datetime import date, datetime
from functools import lru_cache
import re
import logging
from urllib.parse import quote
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
LOG = logging.getLogger(__name__)
ROSTER_HEADINGS = {'first team squad', 'first team', 'current squad', 'squad', 'senior squad', 'first team players'}


def heading_key(value):
    return re.sub(r'[^a-z0-9]+', ' ', value.casefold()).strip()


def title_candidates(club):
    canonical = club_name(club)
    aliases = [canonical, *_ALIASES.get(canonical, []), club]
    choices = [TITLES[canonical]] if canonical in TITLES else []
    for name in aliases[:6]:
        name = re.sub(r'\s+\([A-Z]{3}\)$', '', name).strip()
        choices.append(name)
        choices.append(re.sub(r'\bFC\b', 'F.C.', name))
    return list(dict.fromkeys(choices))[:14]


def parse_players(html, full_article=False):
    """Read standard first-team rows: number, position, nation, player."""
    soup = BeautifulSoup(html, 'html.parser')
    for node in soup.select('sup.reference, .mw-editsection'):
        node.decompose()
    players = {}
    active = not full_article
    section_level = None
    for node in soup.find_all(['h2', 'h3', 'h4', 'h5', 'h6', 'tr']):
        if node.name != 'tr':
            heading = heading_key(node.get_text(' ', strip=True))
            level = int(node.name[1])
            if not active:
                if heading in ROSTER_HEADINGS:
                    active, section_level = True, level
                continue
            if (section_level is not None and level <= section_level and players) or any(word in heading for word in ('loan', 'reserve', 'academy', 'under 21', 'under 19', 'youth', 'staff', 'women')):
                if players:
                    break
                if full_article:
                    active = False
            continue
        if not active:
            continue
        cells = node.find_all(['td', 'th'], recursive=False)
        if len(cells) < 4:
            continue
        values = [cell.get_text(' ', strip=True) for cell in cells]
        position = values[1].split()[0].upper() if values[1].split() else ''
        if position not in POSITIONS or not re.fullmatch(r'\d{1,3}|[-–—]|', values[0]):
            continue
        # The fourth cell is the player, not the nationality flag/link.
        label = values[3]
        label = re.sub(r'\s*\([^)]*\)\s*$', '', label).strip()
        if not label or len(label) > 100 or 'on loan' in values[3].casefold():
            continue
        jersey = int(values[0]) if values[0].isdigit() else None
        players.setdefault(label.casefold(), Player(name=label, position=POSITIONS[position], jersey=jersey))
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


def make_squad(club, players, source, as_of):
    if len(players) < 11 or not any(p.position == 'gk' for p in players):
        return None
    return Squad(club=club, as_of=as_of, provider='Wikipedia', source_url=source, players=players)


@lru_cache(maxsize=256)
def _fetch(club, fetched, hour):
    candidates = title_candidates(club)
    allowed = {name_key(t) for t in candidates}
    with httpx.Client(timeout=httpx.Timeout(7.0, connect=4.0), follow_redirects=True,
                      headers={'User-Agent': AGENT}) as client:
        try:
            query = request(client, action='query', titles='|'.join(candidates),
                            redirects=1, prop='info|pageprops', ppprop='disambiguation')['query']
            pages = [p for p in query['pages'] if 'missing' not in p
                     and 'disambiguation' not in p.get('pageprops', {})
                     and (name_key(p['title']) in allowed or club_key(p['title']) == club_key(club))]
            # Preserve reviewed title preference; a short club alias can name a different article.
            pages.sort(key=lambda p: (name_key(p['title']) not in allowed,
                       next((i for i,t in enumerate(candidates) if name_key(t) == name_key(p['title'])), 999)))
            for page in pages[:3]:
                rev = page.get('lastrevid')
                if not rev:
                    continue
                source = f'https://en.wikipedia.org/w/index.php?oldid={rev}'
                try:
                    parsed = request(client, action='parse', oldid=rev, prop='sections')['parse']
                    options = []
                    ranks = {'first team squad': 0, 'first team': 1, 'current squad': 2, 'senior squad': 3, 'squad': 4, 'first team players': 5}
                    for section in parsed.get('sections', []):
                        key = heading_key(BeautifulSoup(section['line'], 'html.parser').get_text(' ', strip=True))
                        if key in ranks:
                            options.append((ranks[key], section['index']))
                    for _, section in sorted(options)[:2]:
                        html = request(client, action='parse', oldid=rev, section=section, prop='text')['parse']['text']
                        squad = make_squad(club, parse_players(html), source, roster_date(html, fetched))
                        if squad:
                            LOG.info('Roster loaded: %s (%s players, revision %s)', club, len(squad.players), rev)
                            return squad
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    LOG.warning('Roster section API unavailable for %s: %s', club, type(exc).__name__)
                # HTML fallback from the same verified revision, scoped to the squad heading.
                try:
                    html = client.get(source).raise_for_status().text
                    squad = make_squad(club, parse_players(html, full_article=True), source, fetched)
                    if squad:
                        LOG.info('Roster HTML loaded: %s (%s players, revision %s)', club, len(squad.players), rev)
                        return squad
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    LOG.warning('Roster HTML unavailable for %s: %s', club, type(exc).__name__)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            LOG.warning('Roster title API unavailable for %s: %s', club, type(exc).__name__)
        # If the API itself is unavailable, use explicit title candidates (never broad search).
        for title in candidates[:3]:
            try:
                url = 'https://en.wikipedia.org/wiki/' + quote(title.replace(' ', '_'), safe='')
                response = client.get(url).raise_for_status()
                if response.url.host != 'en.wikipedia.org':
                    continue
                soup = BeautifulSoup(response.text, 'html.parser')
                heading = soup.select_one('#firstHeading')
                if not heading or (name_key(heading.get_text(' ', strip=True)) not in allowed and club_key(heading.get_text(' ', strip=True)) != club_key(club)):
                    continue
                # Standard article permanent link is preferable; do not invent a revision.
                permanent = soup.select_one('#t-permalink a')
                link = response.url.join(permanent.get('href')).__str__() if permanent and permanent.get('href') else str(response.url)
                squad = make_squad(club, parse_players(response.text, full_article=True), link, fetched)
                if squad:
                    LOG.info('Roster direct article loaded: %s (%s players)', club, len(squad.players))
                    return squad
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                LOG.warning('Roster direct article unavailable for %s: %s', club, type(exc).__name__)
    LOG.warning('No verified roster found for %s', club)
    return None


def current_roster(club, fixture_date, today):
    if fixture_date < today:
        return None  # Never treat today's roster as a historical squad.
    # Cache each club independently so simultaneous match changes do not block unrelated teams.
    return _fetch(club_name(club), today, int(time.time() // 900))
