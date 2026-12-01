"""Create attributed current-season snapshots from the OpenLigaDB API."""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from zoneinfo import ZoneInfo

import httpx

from history_data import atomic_write, club_key, club_name, valid_score

ROOT = Path(__file__).resolve().parent
SNAPSHOTS = ROOT / 'snapshots' / 'openligadb'
BASE_URL = 'https://api.openligadb.de'
LICENCE = 'https://www.openligadb.de/en/license'
LEAGUES = {'EPL': ('pl', 'Europe/London'), 'Bundesliga': ('bl1', 'Europe/Berlin'), 'UCL': ('ucl', 'Europe/Zurich')}
USER_AGENT = 'MatchdayLabResearch/7.5 (+https://github.com/c112182108-maker/matchday-lab-v75/issues)'
PROVIDER_ALIASES = {
    'Brentford F.C.': 'Brentford FC', 'TSG Hoffenheim': 'TSG 1899 Hoffenheim',
    'FC Brügge': 'Club Brugge KV', 'Inter Mailand': 'FC Internazionale Milano',
    'Paris St. Germain': 'Paris Saint-Germain FC', 'Slovan Bratislava': 'ŠK Slovan Bratislava',
    'Galatasaray Istanbul': 'Galatasaray SK', 'FK Bodö/Glimt': 'FK Bodø/Glimt',
    'Slavia Prag': 'SK Slavia Praha', 'AS Rom': 'AS Roma', 'RC Lens': 'Racing Club de Lens',
}
VERIFIED_DISAGREEMENTS = {
    ('EPL', 86558): ((2, 2), (2, 1),
                    'https://www.premierleague.com/en/news/4715192/bournemouth-2-brentford-2-schades-brace-secures-draw-on-south-coast'),
}


def source_url(league, season):
    return f'{BASE_URL}/getmatchdata/{LEAGUES[league][0]}/{season}'


def normalize(payload, league, season):
    if not isinstance(payload, list) or not payload:
        raise ValueError('provider returned no fixtures')
    tz = ZoneInfo(LEAGUES[league][1])
    ids, fixtures = set(), []
    for row in payload:
        key = row['matchID']
        h, a = row['team1']['teamName'], row['team2']['teamName']
        if not isinstance(key, int) or key <= 0 or key in ids:
            raise ValueError('duplicate or invalid provider match ID')
        if not club_key(h) or not club_key(a) or club_key(h) == club_key(a):
            raise ValueError(f'invalid club identity on match {key}')
        ids.add(key)
        kickoff = datetime.fromisoformat(row['matchDateTimeUTC'])
        if kickoff.tzinfo is None:
            raise ValueError(f'match {key} has no time zone')
        day = kickoff.astimezone(tz).date()
        if not (season <= day.year <= season + 1):
            raise ValueError(f'match {key} outside the requested season')
        score = None
        if row['matchIsFinished']:
            regulations = [item for item in row['matchResults'] if item.get('resultTypeKind') == 'After90Minutes']
            if len(regulations) != 1:
                raise ValueError(f'finished match {key} lacks an unambiguous regulation score')
            final = regulations[0]
            score = [final['pointsTeam1'], final['pointsTeam2']]
            if not valid_score(score):
                raise ValueError(f'invalid regulation score on match {key}')
        fixtures.append({'id': key, 'date': day.isoformat(), 'home': h, 'away': a, 'score': score})
    if not any(f['score'] is not None for f in fixtures):
        raise ValueError('provider has no completed matches in this competition')
    return sorted(fixtures, key=lambda f: (f['date'], f['id']))


def fetch(client, league, season):
    url = source_url(league, season)
    for attempt in range(3):
        response = client.get(url)
        if attempt == 2 or response.status_code != 429 and response.status_code < 500:
            break
        retry_after = response.headers.get('Retry-After', '')
        if retry_after and (not retry_after.isdecimal() or int(retry_after) > 10):
            break  # Let the operator retry later instead of probing during a long rate limit.
        time.sleep(max(2 ** (attempt + 1), int(retry_after or 0)))
    response.raise_for_status()
    return {
        'competition': league, 'season': season, 'source': url, 'provider': 'OpenLigaDB',
        'license': 'ODbL-1.0', 'license_url': LICENCE, 'retrieved_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'raw_sha256': hashlib.sha256(response.content).hexdigest(), 'matches': normalize(response.json(), league, season),
    }


def refresh(league_ids, season, output):
    # Explicit operator refreshes only. Browser clients always read the committed cache.
    with httpx.Client(timeout=20, headers={'User-Agent': USER_AGENT}, follow_redirects=True) as client:
        for league in league_ids:
            snapshot = fetch(client, league, season)
            path = output / str(season) / f'{league}.json'
            if path.is_file():
                previous = json.loads(path.read_text(encoding='utf-8'))
                if snapshot['matches'] == previous['matches']:
                    print(f'{league}: cached match data unchanged')
                    continue
            atomic_write(path, (json.dumps(snapshot, indent=2, ensure_ascii=False) + '\n').encode())
            completed = sum(m['score'] is not None for m in snapshot['matches'])
            print(f"{league} {season}: {completed}/{len(snapshot['matches'])} matches with regulation scores")


def overlay(competition, league, as_of, snapshots=SNAPSHOTS):
    """Refresh the serving-season rows without changing the evaluation input."""
    season = as_of.year - (as_of.month < 7)
    path = snapshots / str(season) / f'{league}.json'
    if league not in LEAGUES or not path.is_file():
        return competition
    feed = json.loads(path.read_text(encoding='utf-8'))
    metadata = ('provider', 'source', 'license', 'license_url', 'retrieved_at', 'raw_sha256', 'season')
    source = {key: feed[key] for key in metadata}
    if (feed['competition'], feed['source'], feed['license']) != (league, source_url(league, season), 'ODbL-1.0'):
        raise ValueError(f'{league}: invalid cached OpenLigaDB provenance')

    def pair(h, a):
        return club_key(h), club_key(a)

    start = date(season, 7, 1)
    end = date(season + 1, 7, 1)
    labels = {club_key(t): t for _, h, a, *_ in [*competition['rows'], *competition['fixtures']] for t in (h, a)}
    alias = lambda t: club_name(PROVIDER_ALIASES.get(t, t))
    supplied, fixture_ids = {}, {}
    for row in feed['matches']:
        d = date.fromisoformat(row['date'])
        h, a = alias(row['home']), alias(row['away'])
        hk, ak = pair(h, a)
        score = row['score']
        if not start <= d < end or hk == ak or (score is not None and not valid_score(score)):
            raise ValueError(f'{league}: invalid cached match {row["id"]}')
        key = (d, hk, ak)
        if key in supplied:
            raise ValueError(f'{league}: duplicate cached fixture {key}')
        fixture_ids[key] = row['id']
        supplied[key] = (d, labels.get(hk, h), labels.get(ak, a), score)

    existing = {(d, *pair(h, a)): (hg, ag) for d,h,a,hg,ag in competition['rows'] if d >= start}
    reconciled = []
    for key, score in existing.items():
        current = supplied.get(key)
        if current and current[3] is not None and tuple(current[3]) != score:
            match_id = fixture_ids[key]
            verified = VERIFIED_DISAGREEMENTS.get((league, match_id))
            if not verified or verified[:2] != (score, tuple(current[3])):
                raise ValueError(f'{league}: conflicting full-time scores for {key}')
            supplied[key] = (*current[:3], score)
            reconciled.append({'match_id': match_id, 'source_url': verified[2]})
    if league != 'UCL':
        # A home/away pair is unique per domestic season, even if moved to a new date.
        current_pairs = {}
        for k, row in supplied.items():
            if k[1:] in current_pairs:
                raise ValueError(f'{league}: repeated domestic home/away pair {k[1:]}')
            current_pairs[k[1:]] = row
        for key, score in existing.items():
            other = current_pairs.get(key[1:])
            if other and other[3] is not None and (other[0], tuple(other[3])) != (key[0], score):
                raise ValueError(f'{league}: conflicting completed domestic fixture for {key}')

    updated = dict(competition)
    forecast_rows = {(d, *pair(h, a)): (d,h,a,hg,ag) for d,h,a,hg,ag in competition['rows']}
    fixtures = {(d, *pair(h, a)): (d,h,a) for d,h,a in competition['fixtures']}
    replace_pairs = {key[1:] for key in supplied} if league != 'UCL' else set()
    fixtures = {key: value for key, value in fixtures.items() if key[0] < start or key[1:] not in replace_pairs}
    for key, (d,h,a,score) in supplied.items():
        if d < as_of and score is not None:
            forecast_rows[key] = d,h,a,*score
        elif d >= as_of:
            fixtures[key] = d,h,a
    updated['rows'] = sorted(forecast_rows.values())
    updated['fixtures'] = sorted(fixtures.values())
    updated['live_source'] = {**source, 'additional_results': len(forecast_rows)-len(competition['rows']), 'reconciled': reconciled,
                              'path': f'snapshots/openligadb/{season}/{league}.json'}
    return updated


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Refresh OpenLigaDB fixtures for a reviewed, attributed snapshot')
    p.add_argument('--season', required=True, type=int)
    p.add_argument('--league', choices=['all', *LEAGUES], default='all')
    p.add_argument('--output', type=Path, default=SNAPSHOTS)
    args = p.parse_args()
    try:
        refresh(LEAGUES if args.league == 'all' else [args.league], args.season, args.output)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError) as exc:
        p.exit(1, f'OpenLigaDB refresh failed: {exc}\n')
