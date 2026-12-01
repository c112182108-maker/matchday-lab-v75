"""Download licensed result snapshots and normalize club identities."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import hashlib
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
import unicodedata

import httpx

LEAGUES = {
    'EPL': ('en.1', '英超'), 'LaLiga': ('es.1', '西甲'), 'SerieA': ('it.1', '義甲'),
    'Bundesliga': ('de.1', '德甲'), 'Ligue1': ('fr.1', '法甲'), 'UCL': (None, '歐冠'),
}
DOMESTIC_REV = 'e6744429ee395bc86f247348c6184bb08d4eb361'
UCL_REV = 'abfaeddc2ee3d14f99ecc163c9ddb46cb4d67cef'
UCL_FIRST, UCL_LAST = 2011, 2025
RAW = 'https://raw.githubusercontent.com/openfootball'
SUPPLEMENTS = {
    ('LaLiga', 2024): f'{RAW}/espana/80035a93dd4920985af52aa097a54a6fb888563b/2024-25/1-liga.txt',
    ('SerieA', 2024): f'{RAW}/italy/48954d163c312aa705efacb64f771267031fe6eb/2024-25/1-seriea.txt',
}


def name_key(name):
    name = re.sub(r'\s+\([A-Z]{3}\)$', '', name.strip())
    name = unicodedata.normalize('NFKD', name.casefold())
    words = re.findall(r'[a-z0-9]+', ''.join(c for c in name if not unicodedata.combining(c)))
    return ' '.join(word for word in words if word not in {'fc', 'cf', 'afc', 'sad'})


_ALIASES = json.loads(Path(__file__).with_name('club_aliases.json').read_text(encoding='utf-8'))
ALIASES = {name_key(alias): club for club, names in _ALIASES.items() for alias in [club, *names]}


def club_name(name):
    name = re.sub(r'\s+\([A-Z]{3}\)$', '', name.strip())
    return ALIASES.get(name_key(name), name)


def club_key(name):
    return name_key(club_name(name))


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(content)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def valid_score(score):
    return isinstance(score, (list, tuple)) and len(score) == 2 and all(type(n) is int and n >= 0 for n in score)


def domestic_matches(raw):
    matches = json.loads(raw)['matches']
    if not isinstance(matches, list) or not matches:
        raise ValueError('empty match list')
    for m in matches:
        scores = m.get('score') or {}
        ft = scores if isinstance(scores, list) else scores.get('ft')
        if ft is not None and not valid_score(ft):
            raise ValueError('invalid full-time score')
        # Exclude entries with no confirmed date (upstream placeholders).
        if m.get('date'):
            yield date.fromisoformat(m['date']), m['team1'], m['team2'], ft


_DAY = re.compile(r'^\s*(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+([A-Za-z]{3})\s+(\d{1,2})(?:\s+(\d{4}))?\s*$')
_MATCH = re.compile(r'^\s*(?:\d{1,2}:\d{2}\s+)?(.+?)\s+v\s+(.+?)\s{2,}(\d+-\d+)(.*)$')
_SCORE = r'(\d+)-(\d+)'
_MONTHS = {name: i for i, name in enumerate('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(), 1)}


def football_txt_matches(raw, season, first_month=9):
    match_date = None
    for line in raw.decode('utf-8-sig').splitlines():
        day = _DAY.fullmatch(line)
        if day:
            _, month_name, dom, explicit_year = day.groups()
            month = _MONTHS[month_name]
            year = int(explicit_year) if explicit_year else season + (month < first_month)
            match_date = date(year, month, int(dom))
            if not (date(season, first_month, 1) <= match_date < date(season + 1, first_month, 1)):
                raise ValueError(f'date outside season: {line.strip()}')
            continue
        if line.lstrip().startswith(('▪', '=')):
            match_date = None
        row = _MATCH.fullmatch(line)
        if not row:
            if re.search(r'\s+v\s+.+\s+\d+-\d+', line) and not line.lstrip().startswith('#'):
                raise ValueError(f'unrecognized football.txt result: {line.strip()}')
            continue
        if match_date is None:
            raise ValueError(f'result without a date: {line.strip()}')
        home, away, result, suffix = row.groups()
        if 'a.e.t.' in suffix or 'pen.' in suffix:
            # football.txt stores regulation first inside the score parentheses.
            reg = re.search(r'\(' + _SCORE + r',\s*' + _SCORE + r'\)', suffix)
            if reg is None:
                raise ValueError(f'regulation score unavailable: {line.strip()}')
            result = '-'.join(reg.group(1, 2))
        yield match_date, home, away, tuple(map(int, result.split('-')))


def snapshot_url(league, season):
    tag = f'{season}-{(season + 1) % 100:02d}'
    if league == 'UCL':
        return f'{RAW}/champions-league/{UCL_REV}/{tag}/cl.txt'
    return f'{RAW}/football.json/{DOMESTIC_REV}/{tag}/{LEAGUES[league][0]}.json'


def download(data, leagues, completed, as_of):
    current = as_of.year - (as_of.month < 7)
    jobs = [(league, season) for league in leagues for season in range(current-completed, current+1)
            if league != 'UCL' or UCL_FIRST <= season <= UCL_LAST]

    def fetch(job):
        league, season = job
        url = snapshot_url(league, season)
        dest = data / league / f'{season}.json'
        try:
            raw = client.get(url).raise_for_status().content
            matches = list(football_txt_matches(raw, season) if league == 'UCL' else domestic_matches(raw))
            extra = []
            if job in SUPPLEMENTS:
                supplement = SUPPLEMENTS[job]
                supplemental_raw = client.get(supplement).raise_for_status().content
                results = {(d, club_key(h), club_key(a)): score
                           for d,h,a,score in football_txt_matches(supplemental_raw, season, first_month=7)}
                filled = sum(s is None and (d, club_key(h), club_key(a)) in results for d,h,a,s in matches)
                if filled != 10:
                    raise ValueError(f'expected ten supplemental results, found {filled}')
                matches = [(d,h,a,s if s is not None else results.get((d,club_key(h),club_key(a)))) for d,h,a,s in matches]
                extra.append({'url': supplement, 'sha256': hashlib.sha256(supplemental_raw).hexdigest(), 'filled': filled})
            scored = sum(score is not None for _, _, _, score in matches)
            if season < current and scored < (119 if league == 'UCL' else 270):
                raise ValueError(f'incomplete historical season ({scored} results)')
            snapshot = {'source': url, 'license': 'CC0-1.0', 'raw_sha256': hashlib.sha256(raw).hexdigest(), 'supplements': extra,
                        'matches': [[d.isoformat(), h, a, s] for d, h, a, s in matches]}
            atomic_write(dest, json.dumps(snapshot, ensure_ascii=False).encode())
            return f'{league} {season}: {scored}/{len(matches)} results', True
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404 and season == current:
                return f'{league} {season}: no current season at pinned source', True
            return f'{league} {season}: HTTP {exc.response.status_code}', False
        except (ValueError, KeyError, TypeError, OSError, httpx.RequestError) as exc:
            return f'{league} {season}: {exc}', False

    failures = []
    with httpx.Client(timeout=25, follow_redirects=True) as client, ThreadPoolExecutor(max_workers=6) as pool:
        for job, (message, ok) in zip(jobs, pool.map(fetch, jobs)):
            print(message, flush=True)
            if not ok:
                failures.append(job)
    if 'UCL' in leagues and current > UCL_LAST:
        print(f'UCL: pinned source ends in {UCL_LAST}/{UCL_LAST+1}', flush=True)
    if failures:
        raise ValueError(f'{len(failures)} requested source downloads failed; existing files kept')
