"""Verify the pinned CI snapshot without external image downloads."""
import hashlib
import json
import re
from urllib.parse import urlsplit
import joblib
from history_data import club_key
from research import LEAGUES, MODELS
from crests import EDITORIAL_MANIFEST, FOOTBALL_LOGOS, FOOTBALL_LOGOS_LICENSE, MANIFEST, combined_manifest
from sync_crests import ALLOWED, MAX_BYTES
from sync_editorial_crests import CLUB_PATHS, EDITORIAL_USE, MAX_CREST_BYTES, MAX_CREST_EDGE, png_dimensions, source_asset_pattern


def verify_image(record, maximum=MAX_BYTES):
    match = re.fullmatch(r'/crests/([0-9a-f]{24})\.(png|jpg)', record['url'])
    assert match, record['team']
    image = (MANIFEST.parent / (match[1] + '.' + match[2])).read_bytes()
    assert 0 < len(image) <= maximum, record['team']
    assert hashlib.sha256(image).hexdigest()[:24] == match[1], f"Image digest mismatch: {record['team']}"
    assert image.startswith(b'\x89PNG\r\n\x1a\n' if match[2] == 'png' else b'\xff\xd8\xff')
    return image

def verify():
    data=json.loads(MANIFEST.read_text(encoding='utf-8'))
    teams={}
    for league in LEAGUES:
        artifact=joblib.load(MODELS/(league+'.joblib'))
        for team in artifact['teams']:
            teams.setdefault(club_key(team),team)
        del artifact
    clubs=data['clubs']
    assert data['total']==len(teams), 'snapshot team count changed'
    assert set(clubs)<=set(teams)
    assert {club_key(t) for t in data['missing']}==set(teams)-set(clubs)
    for key,r in clubs.items():
        assert club_key(r['team'])==key
        assert r['license'] in ALLOWED
        source=urlsplit(r['source'])
        assert source.scheme=='https' and source.hostname=='commons.wikimedia.org' and source.path.startswith('/wiki/File:')
        if r['license'].startswith('CC BY'):
            assert r['artist'] and r['license_url']
        assert not re.search(r'noncommercial|non-commercial|fair use|no derivatives|permission required',r.get('restrictions',''),re.I)
    merged = combined_manifest()
    assert not merged['missing'], f"Missing club crests: {merged['missing']}"
    assert merged['clubs'].keys() == teams.keys()
    editorial = json.loads(EDITORIAL_MANIFEST.read_text(encoding='utf-8'))
    assert len(editorial) == len(CLUB_PATHS) == merged['editorial_count']
    assert len({record['source'] for record in editorial}) == len(editorial)
    assert len({record['url'] for record in editorial}) == len(editorial)
    for key, record in merged['clubs'].items():
        assert club_key(record['team']) == key
        if record.get('provider') == 'football-logos.cc':
            path = CLUB_PATHS[record['team']]
            assert record['source'] == FOOTBALL_LOGOS + path + '/'
            assert re.fullmatch(source_asset_pattern(path), record['source_image'])
            assert record['license'] == EDITORIAL_USE and record['license_url'] == FOOTBALL_LOGOS_LICENSE
            assert record['source_title'] and record['changes']
            width, height = png_dimensions(verify_image(record, MAX_CREST_BYTES))
            assert 1 <= min(width, height) <= max(width, height) <= MAX_CREST_EDGE
        else:
            verify_image(record)
    print(f"Verified pinned crest coverage: {len(merged['clubs'])}/{len(teams)} "
          f"({merged['editorial_count']} football-logos.cc, {merged['commons_count']} Commons, "
          f"{merged['user_supplied_count']} user supplied)", flush=True)

if __name__=='__main__':
    verify()
