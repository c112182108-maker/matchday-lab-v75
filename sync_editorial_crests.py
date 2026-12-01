"""Refresh the pinned, attributed PNGs used for non-commercial club identification."""
import gzip
import hashlib
import io
import json
import re
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree

import httpx

from crests import EDITORIAL_MANIFEST, FOOTBALL_LOGOS, FOOTBALL_LOGOS_LICENSE, MANIFEST, USER_MANIFEST
from history_data import club_key

# The source paths are checked club by club. In particular, /deportivo/ is
# Alavés, and /deportivo-la-coruna/ is the separately listed Galician club.
CLUB_PATHS = {
    'Aston Villa FC': 'england/aston-villa',
    'Brentford FC': 'england/brentford',
    'Brighton & Hove Albion FC': 'england/brighton',
    'Chelsea FC': 'england/chelsea',
    'Coventry City FC': 'england/coventry-city',
    'Crystal Palace FC': 'england/crystal-palace',
    'Everton FC': 'england/everton',
    'Fulham FC': 'england/fulham',
    'Hull City AFC': 'england/hull-city',
    'Ipswich Town FC': 'england/ipswich',
    'Leeds United FC': 'england/leeds-united',
    'Manchester City FC': 'england/manchester-city',
    'Manchester United FC': 'england/manchester-united',
    'Newcastle United FC': 'england/newcastle',
    'Nottingham Forest FC': 'england/nottingham-forest',
    'Sunderland AFC': 'england/sunderland',
    'Tottenham Hotspur FC': 'england/tottenham',
    'Athletic Club': 'spain/athletic-club',
    'Atlético Madrid': 'spain/atletico-madrid',
    'CA Osasuna': 'spain/osasuna',
    'Deportivo Alavés': 'spain/deportivo',
    'Elche CF': 'spain/elche',
    'FC Barcelona': 'spain/barcelona',
    'Levante UD': 'spain/levante',
    'Málaga CF': 'spain/malaga',
    'RC Deportivo La Coruña': 'spain/deportivo-la-coruna',
    'RCD Espanyol': 'spain/espanyol',
    'Rayo Vallecano de Madrid': 'spain/rayo-vallecano',
    'Real Betis': 'spain/real-betis',
    'Real Racing Club de Santander': 'spain/racing',
    'Real Sociedad': 'spain/real-sociedad',
    'Sevilla FC': 'spain/sevilla',
    'Valencia CF': 'spain/valencia',
    'Villarreal CF': 'spain/villarreal',
    'Atalanta BC': 'italy/atalanta',
    'Cagliari Calcio': 'italy/cagliari',
    'Frosinone Calcio': 'italy/frosinone',
    'Genoa CFC': 'italy/genoa',
    'SS Lazio': 'italy/lazio',
    'Torino FC': 'italy/torino',
    'US Lecce': 'italy/lecce',
    'US Sassuolo Calcio': 'italy/sassuolo',
    'Venezia FC': 'italy/venezia',
    '1. FC Union Berlin': 'germany/union-berlin',
    'Bayer 04 Leverkusen': 'germany/bayer-leverkusen',
    'Borussia Mönchengladbach': 'germany/borussia-monchengladbach',
    'Eintracht Frankfurt': 'germany/eintracht-frankfurt',
    'FC Augsburg': 'germany/augsburg',
    'RB Leipzig': 'germany/rb-leipzig',
    'SC Freiburg': 'germany/freiburg',
    'SV 07 Elversberg': 'germany/sv-elversberg',
    'VfB Stuttgart': 'germany/vfb-stuttgart',
    'AJ Auxerre': 'france/auxerre',
    'AS Monaco FC': 'france/as-monaco',
    'ES Troyes AC': 'france/troyes',
    'FC Lorient': 'france/lorient',
    'Le Havre AC': 'france/le-havre-ac',
    'Le Mans FC': 'france/le-mans',
    'Lille OSC': 'france/lille',
    'OGC Nice': 'france/nice',
    'Olympique Lyonnais': 'france/lyon',
    'Paris FC': 'france/paris-fc',
    'Paris Saint-Germain FC': 'france/paris-saint-germain',
    'RC Strasbourg Alsace': 'france/rc-strasbourg-alsace',
    'Racing Club de Lens': 'france/rc-lens',
    'Stade Brestois 29': 'france/brest',
    'Stade Rennais FC 1901': 'france/rennes',
    'Toulouse FC': 'france/toulouse',
    'AEK Athen': 'greece/aek-athens',
    'Club Brugge KV': 'belgium/club-brugge',
    'FC Porto': 'portugal/fc-porto',
    'FC Shakhtar Donetsk': 'ukraine/shakhtar',
    'FK Bodø/Glimt': 'norway/bodo-glimt',
    'Fenerbahçe SK': 'turkey/fenerbahce',
    'Feyenoord': 'netherlands/feyenoord',
    'Galatasaray SK': 'turkey/galatasaray',
    'PSV': 'netherlands/psv',
    'SK Slavia Praha': 'czech-republic/slavia-praha',
    'Sabah': 'azerbaijan/sabah',
    'Sporting Clube de Portugal': 'portugal/sporting-cp',
    'Viking': 'norway/viking',
}

PNG_HEADER = b'\x89PNG\r\n\x1a\n'
EDITORIAL_USE = 'Non-commercial research and editorial use with attribution'
MAX_ORIGINAL_BYTES = 512 * 1024
MAX_CREST_BYTES = 96 * 1024
MAX_CREST_EDGE = 128
SITEMAP_PATH = 'image-sitemap.xml.gz'
NS = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9',
      'i': 'http://www.google.com/schemas/sitemap-image/1.1'}


def read_bounded(client, url, limit):
    output = bytearray()
    with client.stream('GET', url) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            output.extend(chunk)
            if len(output) > limit:
                raise ValueError(f'Response exceeds size limit for {url}')
    return bytes(output)


def png_dimensions(data):
    if not data.startswith(PNG_HEADER) or len(data) < 33 or data[12:16] != b'IHDR':
        raise ValueError('Expected a PNG with an IHDR chunk')
    return struct.unpack_from('>II', data, 16)


def source_images(client):
    compressed = read_bounded(client, FOOTBALL_LOGOS + SITEMAP_PATH, 4 * 1024 * 1024)
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as archive:
        xml = archive.read(16 * 1024 * 1024 + 1)
    if len(xml) > 16 * 1024 * 1024:
        raise ValueError('Source image sitemap exceeds size limit')
    return {node.findtext('s:loc', namespaces=NS): node.findall('i:image', NS)
            for node in ElementTree.fromstring(xml).findall('s:url', NS)}


def source_asset_pattern(path):
    country, slug = path.split('/')
    return (rf'https://assets\.football-logos\.cc/logos/{re.escape(country)}/700x700/'
            rf'{re.escape(slug)}\.[0-9a-f]{{8}}\.png')


def obtain(client, sources, team, path):
    source = FOOTBALL_LOGOS + path + '/'
    pattern = source_asset_pattern(path)
    # Select the current/default mark, excluding historical and colour variants.
    matches = [(url, entry.findtext('i:title', namespaces=NS)) for entry in sources[source]
               if (url := entry.findtext('i:loc', namespaces=NS)) and re.fullmatch(pattern, url)]
    if len(matches) != 1 or not matches[0][1]:
        raise ValueError(f'Expected exactly one named primary crest for {team}: {source}')
    url, name = matches[0]
    raw = read_bounded(client, url, MAX_ORIGINAL_BYTES)
    if png_dimensions(raw) != (700, 700):
        raise ValueError(f'Unexpected original dimensions for {team}')
    size = f'{MAX_CREST_EDGE}x{MAX_CREST_EDGE}>'
    local = subprocess.run(
        ['convert', '-limit', 'memory', '24MiB', '-limit', 'map', '0', '-limit', 'disk', '0',
         'png:-', '-trim', '+repage', '-resize', size, '-strip', 'PNG32:-'],
        input=raw, capture_output=True, check=True, timeout=15,
    ).stdout
    width, height = png_dimensions(local)
    if len(local) > MAX_CREST_BYTES or not (1 <= min(width, height) <= max(width, height) <= MAX_CREST_EDGE):
        raise ValueError(f'Unexpected resized crest for {team}')
    filename = hashlib.sha256(local).hexdigest()[:24] + '.png'
    print(f'{team} <- {name} ({path})', flush=True)
    return {'team': team, 'url': '/crests/' + filename, 'source': source,
            'source_image': url, 'source_title': name, 'provider': 'football-logos.cc',
            'license': EDITORIAL_USE, 'license_url': FOOTBALL_LOGOS_LICENSE,
            'changes': 'Transparent margins trimmed; resized to fit 128 × 128 pixels.'}, local


def main():
    user_keys = {club_key(record['team']) for record in json.loads(USER_MANIFEST.read_text())}
    wanted = {team for team in json.loads(MANIFEST.read_text())['missing'] if club_key(team) not in user_keys}
    if wanted != CLUB_PATHS.keys() or len(set(CLUB_PATHS.values())) != len(wanted):
        raise ValueError('Review source paths for changed team list: ' + repr(wanted ^ CLUB_PATHS.keys()))
    headers = {'User-Agent': 'MatchdayLabResearch (+https://github.com/c112182108-maker/matchday-lab-v75)'}
    with httpx.Client(headers=headers, timeout=15) as client:
        sources = source_images(client)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda item: obtain(client, sources, *item), CLUB_PATHS.items()))
    if len({record['url'] for record, _ in results}) != len(wanted):
        raise ValueError('Multiple clubs have the same crest asset')
    for record, local in results:
        (EDITORIAL_MANIFEST.parent / Path(record['url']).name).write_bytes(local)
    temporary = EDITORIAL_MANIFEST.with_suffix('.tmp')
    temporary.write_text(json.dumps([record for record, _ in results], ensure_ascii=False, indent=2) + '\n',
                         encoding='utf-8')
    temporary.replace(EDITORIAL_MANIFEST)
    print(f'Pinned {len(results)} editorial crests', flush=True)


if __name__ == '__main__':
    main()
