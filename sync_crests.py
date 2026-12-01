"""Build-time Wikimedia crest discovery for every current model team.
Exact club article identity -> Wikidata P154 -> Commons license -> local raster.
No scraping official club sites, fair-use uploads, paid API, or arbitrary search hits.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from urllib.parse import urlsplit
import re
import sys
import subprocess
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import httpx
import joblib
from history_data import club_key, name_key, atomic_write
from wiki_squads import title_candidates
from research import LEAGUES, MODELS
from crests import MANIFEST, FILES

WIKI = 'https://en.wikipedia.org/w/api.php'
DATA = 'https://www.wikidata.org/w/api.php'
COMMONS = 'https://commons.wikimedia.org/w/api.php'
AGENT = 'MatchdayLabResearch/7.5.9 (https://github.com/c112182108-maker/matchday-lab-v75/issues)'
ALLOWED = {'Public domain', 'CC0', 'CC0 1.0', 'CC BY 2.0', 'CC BY 2.5', 'CC BY 3.0', 'CC BY 4.0',
           'CC BY-SA 2.0', 'CC BY-SA 2.5', 'CC BY-SA 3.0', 'CC BY-SA 4.0'}
MAX_BYTES = 512 * 1024
# Additional reviewed Commons candidates; they still require live metadata validation.
# Keep separate from FILES so the expansion gate compares against the original baseline.
REVIEWED = {
    '1. FSV Mainz 05': '1. FSV Mainz 05 logo.svg',
    'VfL Wolfsburg': 'VfL Wolfsburg logo 2026.svg',
}

def chunks(items, n):
    for start in range(0, len(items), n):
        yield items[start:start+n]

def query(client, url, **params):
    res = client.get(url, params={'format':'json', 'formatversion':2, 'maxlag':5, **params})
    res.raise_for_status()
    data = res.json()
    if 'error' in data:
        raise ValueError(str(data['error'].get('code', 'API error')))
    return data

def text_value(metadata, name):
    raw = str(metadata.get(name, {}).get('value', ''))
    return BeautifulSoup(raw, 'html.parser').get_text(' ', strip=True) if '<' in raw else raw.strip()

def get_logos(entity):
    # Preferred current logo first; reject statements explicitly ended or deprecated.
    claims = [c for c in entity.get('claims', {}).get('P154', [])
              if c.get('rank') != 'deprecated' and not c.get('qualifiers', {}).get('P582')]
    claims.sort(key=lambda c: c.get('rank') != 'preferred')
    return [c['mainsnak']['datavalue']['value'] for c in claims
            if c.get('mainsnak', {}).get('datatype') == 'commonsMedia'
            and isinstance(c.get('mainsnak', {}).get('datavalue', {}).get('value'), str)]


def rasterize_svg(data):
    # Never pass external resources, scripts, DTDs or entity declarations to a renderer.
    if re.search(rb'<!\s*(?:DOCTYPE|ENTITY)', data, re.I):
        raise ValueError('SVG document type or entity declaration')
    root = ET.fromstring(data)
    if root.tag != '{http://www.w3.org/2000/svg}svg':
        raise ValueError('not an SVG document')
    for node in root.iter():
        tag = node.tag.rsplit('}', 1)[-1].lower()
        if tag in {'script','foreignobject','image','feimage','iframe','object','embed','a'}:
            raise ValueError('SVG includes active or external resource element')
        for key, val in node.attrib.items():
            attr = key.rsplit('}', 1)[-1].lower()
            if attr.startswith('on') or attr == 'base' or (attr == 'href' and not val.strip().startswith('#')):
                raise ValueError('SVG includes external or active reference')
            if re.search(r'@import|\\|url\s*\(\s*[\'"]?\s*(?!#)[^\'")\s]', val, re.I):
                raise ValueError('SVG includes external CSS resource')
        if tag == 'style' and re.search(r'@import|\\|url\s*\(\s*[\'"]?\s*(?!#)[^\'")\s]', node.text or '', re.I):
            raise ValueError('SVG includes external CSS resource')
    output = subprocess.run(['rsvg-convert','--width','250','--height','250','--keep-aspect-ratio'],
                            input=ET.tostring(root, encoding='utf-8'), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=10, check=True).stdout
    if len(output) > MAX_BYTES or not output.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('SVG conversion did not produce a bounded PNG')
    return output

def image_record(client, info, file, key):
    meta = info.get('extmetadata', {})
    license_name = text_value(meta, 'LicenseShortName')
    if license_name not in ALLOWED or 'non-free' in text_value(meta,'UsageTerms').casefold():
        print(f'{file}: rejected license {license_name!r}', flush=True)
        return None
    if (license_name.startswith('CC BY') or text_value(meta, 'AttributionRequired').casefold() == 'true') and (not text_value(meta, 'Artist') or not text_value(meta, 'LicenseUrl')):
        print(f'{file}: missing required attribution or license link', flush=True)
        return None
    restrictions = text_value(meta, 'Restrictions')
    if re.search(r'noncommercial|non-commercial|fair use|no derivatives|permission required', restrictions, re.I):
        print(f'{file}: incompatible restrictions {restrictions!r}', flush=True)
        return None
    # Only raster content served on our origin; never serve third-party SVG as active content.
    source = info.get('descriptionurl') or ''
    if source.startswith('//'):
        source = 'https:' + source
    parsed = urlsplit(source)
    if parsed.scheme != 'https' or parsed.hostname != 'commons.wikimedia.org' or not parsed.path.startswith('/wiki/File:'):
        print(f'{file}: rejected source URL {source!r}', flush=True)
        return None
    urls = [info.get('thumburl')]
    if info.get('mime') in ('image/png', 'image/jpeg', 'image/svg+xml'):
        urls.append(info.get('url'))
    for url in dict.fromkeys(urls):
        if not url:
            continue
        if url.startswith('//'):
            url = 'https:' + url
        if urlsplit(url).scheme != 'https' or urlsplit(url).hostname != 'upload.wikimedia.org':
            continue
        try:
            with client.stream('GET', url, follow_redirects=False, headers={'Accept':'image/png,image/jpeg,image/svg+xml'}) as res:
                res.raise_for_status()
                mime = res.headers.get('content-type', '').split(';')[0].strip().lower()
                if mime not in ('image/png', 'image/jpeg', 'image/svg+xml'):
                    print(f'{file}: unsupported response MIME {mime!r}', flush=True)
                    continue
                buf = bytearray()
                for part in res.iter_bytes():
                    buf.extend(part)
                    if len(buf) > MAX_BYTES:
                        break
            if len(buf) > MAX_BYTES:
                print(f'{file}: raster exceeds byte limit', flush=True)
                continue
            if mime == 'image/svg+xml' and url == info.get('url'):
                try:
                    buf = rasterize_svg(bytes(buf))
                    ext = 'png'
                    print(f'{file}: locally rasterized licensed SVG', flush=True)
                    break
                except (ValueError, ET.ParseError, subprocess.SubprocessError, OSError) as exc:
                    print(f'{file}: SVG conversion rejected: {type(exc).__name__}: {exc}', flush=True)
                    continue
            if mime == 'image/png' and buf.startswith(b'\x89PNG\r\n\x1a\n'):
                ext = 'png'
            elif mime == 'image/jpeg' and buf.startswith(b'\xff\xd8\xff'):
                ext = 'jpg'
            else:
                print(f'{file}: invalid raster signature', flush=True)
                continue
            break
        except httpx.HTTPError as exc:
            print(f'{file}: download failed: {exc}', flush=True)
    else:
        print(f'{file}: no acceptable raster', flush=True)
        return None
    filename = hashlib.sha256(buf).hexdigest()[:24] + '.' + ext
    atomic_write(MANIFEST.parent / filename, bytes(buf))
    return {'url': '/crests/'+filename, 'source': source, 'file': file,
            'license': license_name, 'license_url': text_value(meta,'LicenseUrl'),
            'artist': text_value(meta,'Artist'), 'credit': text_value(meta,'Credit'),
            'restrictions': restrictions, 'note': 'Team identification; trademark rights may apply.'}

def build():
    teams = {}
    for league in LEAGUES:
        artifact = joblib.load(MODELS / (league+'.joblib'))
        for team in artifact['teams']:
            teams.setdefault(club_key(team), team)
        del artifact
    print(f'Checking {len(teams)} unique model clubs', flush=True)
    # Only exact reviewed club titles or redirects whose final title is an exact club alias.
    # No broad search or approximate-name matching.
    candidates = {}
    for key, team in teams.items():
        # Avoid aliases such as "Inter" pointing to a city/other entity.
        names = title_candidates(team)
        candidates[key] = list(dict.fromkeys(names[:4]))
    titles = list(dict.fromkeys(t for names in candidates.values() for t in names))
    pages = []
    with httpx.Client(timeout=httpx.Timeout(9, connect=5), headers={'User-Agent':AGENT}) as client:
        for batch in chunks(titles, 40):
            try:
                response = query(client, WIKI, action='query', titles='|'.join(batch),
                                 redirects=1, prop='pageprops', ppprop='wikibase_item|disambiguation')
                pages.extend(response.get('query', {}).get('pages', []))
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                print('Article batch failed:', type(exc).__name__, flush=True)
        ids = {}
        for key, names in candidates.items():
            allowed = {name_key(t) for t in names}
            choices = [p for p in pages if not p.get('missing') and 'disambiguation' not in p.get('pageprops',{})
                       and (club_key(p['title']) == key or name_key(p['title']) in allowed)
                       and re.fullmatch(r'Q[0-9]+', p.get('pageprops', {}).get('wikibase_item',''))]
            # Exact candidate title order; only accept an unambiguous QID.
            unique = {p['pageprops']['wikibase_item'] for p in choices}
            if len(unique) == 1:
                ids[key] = unique.pop()
        entities = {}
        for batch in chunks(list(dict.fromkeys(ids.values())), 40):
            try:
                entities.update(query(client, DATA, action='wbgetentities', ids='|'.join(batch),
                                      props='claims|sitelinks', sitefilter='enwiki').get('entities', {}))
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                print('Wikidata batch failed:', type(exc).__name__, str(exc), flush=True)
        known = {club_key(team): file for team,file in FILES.items()}
        reviewed = {club_key(team): file for team,file in REVIEWED.items()}
        print(f'Resolved {len(ids)} exact club IDs and {len(entities)} entities', flush=True)
        files = {}
        for key, team in teams.items():
            entity = entities.get(ids.get(key), {})
            title = entity.get('sitelinks',{}).get('enwiki',{}).get('title','')
            # Reject unrelated pages even when an abbreviation redirects to them.
            accepted = bool(title) and (club_key(title)==key or name_key(title) in {name_key(t) for t in candidates[key]})
            # P31=association football club Q476028 and/or P641=association football Q2736.
            claims=entity.get('claims',{})
            def claim_ids(prop):
                return {c.get('mainsnak',{}).get('datavalue',{}).get('value',{}).get('id')
                        for c in claims.get(prop,[]) if isinstance(c.get('mainsnak',{}).get('datavalue',{}).get('value'),dict)}
            valid_club = 'Q476028' in claim_ids('P31') or 'Q2736' in claim_ids('P641')
            choices = get_logos(entity) if accepted and valid_club else []
            if key in known:
                choices.append(known[key])
            if key in reviewed:
                choices.append(reviewed[key])
            files[key] = list(dict.fromkeys(choices))
        names = list(dict.fromkeys('File:'+file.replace('_',' ') for v in files.values() for file in v))
        infos = {}
        for batch in chunks(names, 20):
            try:
                response = query(client, COMMONS, action='query', titles='|'.join(batch),
                                 prop='imageinfo', iiprop='url|mime|extmetadata', iiurlwidth=250,
                                 redirects=1)
                q = response.get('query',{})
                aliases = {x['from']:x['to'] for x in q.get('normalized',[])+q.get('redirects',[])}
                by_title = {p['title']: p['imageinfo'][0] for p in q.get('pages',[]) if p.get('imageinfo')}
                for name in batch:
                    resolved = aliases.get(name,name)
                    resolved = aliases.get(resolved,resolved)
                    if resolved in by_title:
                        infos[name] = by_title[resolved]
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                print('Commons batch failed:', type(exc).__name__, flush=True)
        print(f'Commons returned metadata for {len(infos)}/{len(names)} requested files', flush=True)
        def fetch(key):
            for file in files[key]:
                info = infos.get('File:'+file.replace('_',' '))
                if not info:
                    print(f'{teams[key]}: no Commons metadata for {file}', flush=True)
                    continue
                try:
                    record = image_record(client, info, file, key)
                    if record:
                        record.update(team=teams[key], wikidata_id=ids.get(key))
                        return key, record
                except (httpx.HTTPError, ValueError, OSError) as exc:
                    print(f'{teams[key]}: {type(exc).__name__}', flush=True)
            return key, None
        with ThreadPoolExecutor(max_workers=3) as pool:
            clubs = {k:v for k,v in pool.map(fetch, teams) if v}
    result={'generated_at':datetime.now(timezone.utc).isoformat(), 'total':len(teams), 'clubs':clubs,
            'missing':[team for k,team in teams.items() if k not in clubs]}
    atomic_write(MANIFEST,json.dumps(result,ensure_ascii=False,indent=2).encode())
    print(f'Verified cached crest coverage: {len(clubs)}/{len(teams)}; new clubs: {len(set(clubs)-set(known))}', flush=True)
    if len(clubs) < 5 or not set(clubs)-set(known):
        raise RuntimeError('Crest expansion did not meet the minimum verified asset gate; retain prior deployment.')

if __name__ == '__main__':
    build()
