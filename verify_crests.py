"""Verify the pinned CI snapshot without external image downloads."""
import hashlib
import json
import re
from urllib.parse import urlsplit
import joblib
from history_data import club_key
from research import LEAGUES, MODELS
from crests import MANIFEST, FILES
from sync_crests import ALLOWED, MAX_BYTES

def verify():
    data=json.loads(MANIFEST.read_text(encoding='utf-8'))
    teams={}
    for league in LEAGUES:
        artifact=joblib.load(MODELS/(league+'.joblib'))
        for team in artifact['teams']:
            teams.setdefault(club_key(team),team)
        del artifact
    clubs=data['clubs']
    known={club_key(t) for t in FILES}
    assert data['total']==len(teams), 'snapshot team count changed'
    assert len(clubs)>=5 and set(clubs)-known, 'crest expansion gate failed'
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
        m=re.fullmatch(r'/crests/([0-9a-f]{24})\.(png|jpg)',r['url'])
        assert m
        image=(MANIFEST.parent/(m[1]+'.'+m[2])).read_bytes()
        assert 0<len(image)<=MAX_BYTES
        assert hashlib.sha256(image).hexdigest()[:24]==m[1], 'image digest mismatch'
        assert image.startswith(b'\x89PNG\r\n\x1a\n' if m[2]=='png' else b'\xff\xd8\xff')
    print(f'Verified pinned crest coverage: {len(clubs)}/{len(teams)}; new clubs: {len(set(clubs)-known)}',flush=True)

if __name__=='__main__':
    verify()
