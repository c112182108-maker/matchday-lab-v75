"""Fetch licensed, dated current-season scorecards from Wikipedia revisions."""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re

import httpx

from history_data import atomic_write, club_key, valid_score

SNAPSHOTS = Path(__file__).resolve().parent / 'snapshots' / 'wikimedia'
LICENSE_URL = 'https://creativecommons.org/licenses/by-sa/4.0/'
PAGES = {
    'LaLiga': ('es', 'Primera División de España 2026-27'),
    'SerieA': ('it', 'Serie A 2026-2027'),
    'Ligue1': ('it', 'Ligue 1 2026-2027'),
}
AGENT = 'MatchdayLabResearch/7.5 (+https://github.com/c112182108-maker/matchday-lab-v75/issues)'
MONTHS = {
    'es': 'enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre'.split(),
    'it': 'gen feb mar apr mag giu lug ago set ott nov dic'.split(),
}
ALIASES = {
    'Deportivo de A Coruña': 'RC Deportivo La Coruña', 'Racing de Santander': 'Real Racing Club de Santander',
    'Rayo Vallecano': 'Rayo Vallecano de Madrid', 'Alavés': 'Deportivo Alavés',
    'Udinese': 'Udinese Calcio', 'Como': 'Como 1907', 'Parma': 'Parma Calcio 1913',
    'Bologna': 'Bologna FC 1909', 'Cagliari': 'Cagliari Calcio', 'Cremonese': 'US Cremonese',
    'Sassuolo': 'US Sassuolo Calcio', 'Pisa': 'Pisa Sporting Club', 'Frosinone': 'Frosinone Calcio',
    'Lecce': 'US Lecce', 'Monza': 'AC Monza',
    'Olympique Marsiglia': 'Olympique de Marseille', 'Strasburgo': 'RC Strasbourg Alsace',
    'Auxerre': 'AJ Auxerre', 'Le Mans': 'Le Mans FC', 'Nizza': 'OGC Nice',
    'Tolosa': 'Toulouse FC', 'Olympique Lione': 'Olympique Lyonnais', 'Troyes': 'ES Troyes AC',
    'Angers': 'Angers SCO', 'Lilla': 'Lille OSC', 'Le Havre': 'Le Havre AC', 'Lorient': 'FC Lorient',
    'Lens': 'Racing Club de Lens', 'Rennes': 'Stade Rennais FC 1901',
}
SCORE = re.compile(r'^(\d+)\s*[-–—:]\s*(\d+)$')


def expanded_rows(table):
    """Expand the ordered cells of nested, rowspan-heavy season tables."""
    carried = {}
    for tag in table.find_all('tr'):
        if tag.find_parent('table') is not table:
            continue
        values = {}
        for col, (left, value) in list(carried.items()):
            values[col] = value
            if left == 1:
                del carried[col]
            else:
                carried[col] = left-1, value
        col = 0
        for cell in tag.find_all(['th', 'td'], recursive=False):
            while col in values:
                col += 1
            width, height = int(cell.get('colspan', 1)), int(cell.get('rowspan', 1))
            value = cell.get_text(' ', strip=True)
            for i in range(col, col+width):
                values[i] = value
                if height > 1:
                    carried[i] = height-1, value
            col += width
        yield [values.get(i, '') for i in range(max(values, default=-1)+1)]


def parse_day(label, lang, season):
    pattern = r'(\d{1,2}) de ([a-z]+)' if lang == 'es' else r'(\d{1,2})[°º]?\s+([a-z]{3})\.'
    found = re.search(pattern, label.casefold())
    if not found or found[2] not in MONTHS[lang]:
        raise ValueError(f'no confirmed date alongside score: {label}')
    month = MONTHS[lang].index(found[2])+1
    return date(season + (month < 7), month, int(found[1]))


def clean_name(name):
    name = re.sub(r'\b(?:[A-Z]\s*\.\s*){2,}', lambda m: m[0].replace('.', '').replace(' ', '')+' ', name).strip()
    return ALIASES.get(name, name)


def italian_round(rows):
    for row in rows[2:]:
        if len(row) == 3 and '-' in row[1]:
            home, away = row[1].split('-', 1)
            yield home, row[2], away, row[0]


def normalize(html, lang, season, cutoff):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, 'html.parser')
    for ref in soup.select('sup.reference'):
        ref.decompose()
    matches = {}
    for table in soup.find_all('table'):
        rows = list(expanded_rows(table))
        if lang == 'es':
            if not rows or not rows[0] or not re.fullmatch(r'Jornada \d+', rows[0][0]):
                continue
            fields = ['Local', 'Resultado', 'Visitante', 'Fecha']
            header = next((i for i,row in enumerate(rows[:3]) if all(f in row for f in fields)), None)
            if header is None:
                continue
            indices = [rows[header].index(f) for f in fields]
            candidates = ([row[i] for i in indices] for row in rows[header+1:] if len(row)>max(indices))
        else:
            if not rows or len(rows[0]) != 3 or not re.fullmatch(r'\d+ª giornata', rows[0][1]):
                continue
            candidates = italian_round(rows)
        for h,result,a,label in candidates:
            goals = SCORE.fullmatch(result)
            if goals is None:
                continue
            d = parse_day(label, lang, season)
            if d >= cutoff:
                continue
            key = d, clean_name(h), clean_name(a)
            score = [int(goals[1]), int(goals[2])]
            if key in matches and matches[key] != score:
                raise ValueError(f'conflicting score within revision: {key}')
            matches[key] = score
    if not matches:
        raise ValueError('no dated completed matches found')
    return [[d.isoformat(), h, a, score] for (d,h,a),score in sorted(matches.items())]


def fetch(league, cutoff):
    lang, title = PAGES[league]
    root = f'https://{lang}.wikipedia.org'
    with httpx.Client(base_url=root, timeout=20, headers={'User-Agent':AGENT}) as client:
        query = {'action':'query','format':'json','formatversion':2,'prop':'revisions','rvprop':'ids|timestamp','titles':title}
        rev = client.get('/w/api.php', params=query).raise_for_status().json()['query']['pages'][0]['revisions'][0]
        source = f'{root}/w/index.php?oldid={rev["revid"]}'
        html = client.get(source, follow_redirects=True).raise_for_status().content
    return {
        'provider':'Wikipedia', 'competition':league, 'season':2026, 'source':source, 'revision':rev['revid'],
        'revision_timestamp':rev['timestamp'], 'retrieved_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'license':'CC-BY-SA-4.0', 'license_url':LICENSE_URL, 'raw_sha256':hashlib.sha256(html).hexdigest(),
        'matches':normalize(html, lang, 2026, cutoff),
    }


def overlay(competition, league, as_of, snapshots=SNAPSHOTS):
    season = as_of.year - (as_of.month < 7)
    path = snapshots / str(season) / f'{league}.json'
    if league not in PAGES or not path.is_file():
        return competition
    feed = json.loads(path.read_text(encoding='utf-8'))
    lang,_ = PAGES[league]
    source = f'https://{lang}.wikipedia.org/w/index.php?oldid={feed["revision"]}'
    if (feed['source'],feed['competition'],feed['season'],feed['license']) != (source,league,season,'CC-BY-SA-4.0'):
        raise ValueError(f'{league}: invalid Wikipedia revision attribution')
    start = date(season,7,1)
    labels = {club_key(t):t for d,h,a,*_ in [*competition['rows'],*competition['fixtures']] if d>=start for t in (h,a)}
    rows = list(competition['rows'])
    same_season = {(club_key(h),club_key(a)):(d,gh,ga) for d,h,a,gh,ga in rows if d>=start}
    seen = set()
    for day, h, a, score in feed['matches']:
        d = date.fromisoformat(day)
        if not start <= d < date(season+1,7,1) or not valid_score(score):
            raise ValueError(f'{league}: invalid season or score for {day}: {h}, {a}')
        if d >= as_of:
            continue
        gh,ga = score
        pair = club_key(h),club_key(a)
        if pair in seen or pair[0] == pair[1] or any(t not in labels for t in pair):
            raise ValueError(f'{league}: unmapped or repeated fixture on {day}: {h}, {a}')
        seen.add(pair)
        if pair in same_season:
            previous = same_season[pair]
            if previous != (d,gh,ga):
                raise ValueError(f'{league}: score/date conflict for {h} vs {a}: {previous} / {(d,gh,ga)}')
        else:
            rows.append((d,labels[pair[0]],labels[pair[1]],gh,ga))
    metadata = ('provider','source','license','license_url','retrieved_at','raw_sha256','season','revision')
    return {**competition,'rows':sorted(rows),
            'fixtures':[(d,h,a) for d,h,a in competition['fixtures'] if (club_key(h),club_key(a)) not in seen],
            'live_source':{**{k:feed[k] for k in metadata},'additional_results':len(rows)-len(competition['rows'])}}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Refresh the cited Wikipedia season scorecards (requires beautifulsoup4)')
    p.add_argument('--as-of', type=date.fromisoformat, required=True)
    p.add_argument('--league', choices=['all',*PAGES], default='all')
    args = p.parse_args()
    for league in PAGES if args.league == 'all' else [args.league]:
        snapshot = fetch(league,args.as_of)
        items = [json.dumps(item,ensure_ascii=False) for item in snapshot.pop('matches')]
        content = json.dumps(snapshot,indent=2,ensure_ascii=False)[:-2] + ',\n  "matches": [\n    '+',\n    '.join(items)+'\n  ]\n}\n'
        atomic_write(SNAPSHOTS/'2026'/f'{league}.json',content.encode())
        print(f'{league}: {len(items)} completed dated matches')
