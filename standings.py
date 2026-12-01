"""Display-only standings; ESPN access requires appropriate display rights."""
from datetime import date, datetime, timezone
from functools import lru_cache
import math
import os
import time
from urllib.parse import urlsplit
import httpx
from history_data import club_key

CODES = {'EPL':'eng.1','LaLiga':'esp.1','SerieA':'ita.1','Bundesliga':'ger.1','Ligue1':'fra.1','UCL':'uefa.champions'}
BASE = 'https://site.api.espn.com/apis'

def safe_logo(url):
    try:
        p = urlsplit(url)
        if p.scheme == 'https' and p.hostname in {'a.espncdn.com', *[f'a{i}.espncdn.com' for i in range(1,6)]} and not p.username and not p.password and p.port in (None,443) and p.path.startswith('/i/teamlogos/soccer/'):
            return url
    except (TypeError, ValueError, AttributeError):
        pass
    return None

def parse_logos(payload, teams):
    wanted={club_key(t):t for t in teams}
    out={}; ambiguous=set()
    for sport in payload.get('sports', []):
        for league in sport.get('leagues', []):
            for entry in league.get('teams', []):
                t=entry.get('team', {})
                matches={club_key(v) for v in (t.get('displayName'),t.get('shortDisplayName'),t.get('name')) if isinstance(v,str)} & wanted.keys()
                if len(matches)!=1:
                    continue
                name=wanted[next(iter(matches))]
                url=next((u for logo in t.get('logos',[]) if (u:=safe_logo(logo.get('href')))),None)
                if url:
                    if name in out and out[name]['url']!=url:
                        ambiguous.add(name)
                    out[name]={'url':url,'source':'ESPN'}
    return {k:v for k,v in out.items() if k not in ambiguous}

def parse_groups(payload):
    groups=[]
    def walk(node):
        if not isinstance(node,dict):
            return
        rows=[]
        for e in node.get('standings',{}).get('entries',[]):
            t=e.get('team',{}); name=t.get('displayName') or t.get('name')
            stats={s.get('name'):int(s['value']) for s in e.get('stats',[]) if type(s.get('value')) in (int,float) and math.isfinite(s['value']) and int(s['value'])==s['value']}
            if name and stats.get('rank',0)>0 and 'points' in stats:
                rows.append(dict(team=name,rank=stats['rank'],played=stats.get('gamesPlayed'),wins=stats.get('wins'),draws=stats.get('ties'),losses=stats.get('losses'),gf=stats.get('pointsFor'),ga=stats.get('pointsAgainst'),gd=stats.get('pointDifferential'),points=stats['points']))
        if rows:
            groups.append({'name':node.get('name') or '聯賽排名','rows':sorted(rows,key=lambda x:x['rank'])})
        for child in node.get('children',[]):
            walk(child)
    walk(payload)
    return groups

@lru_cache(maxsize=24)
def fetch_espn(league,season,teams,bucket):
    code=CODES[league]; groups=[]; logos={}; errors=[]
    with httpx.Client(timeout=httpx.Timeout(6,connect=3),follow_redirects=False) as client:
        for kind,url,params in [('standings',f'{BASE}/v2/sports/soccer/{code}/standings',{'season':season}),('logos',f'{BASE}/site/v2/sports/soccer/{code}/teams',{'limit':1000})]:
            try:
                r=client.get(url,params=params); r.raise_for_status()
                if kind=='standings':
                    groups=parse_groups(r.json())
                else:
                    logos=parse_logos(r.json(),teams)
            except (httpx.HTTPError,ValueError,TypeError,AttributeError,KeyError):
                errors.append(kind)
    return groups,logos,errors,datetime.now(timezone.utc).isoformat()

def snapshot_table(artifact,season):
    rows={t:dict(team=t,played=0,wins=0,draws=0,losses=0,gf=0,ga=0,gd=0,points=0) for t in artifact['teams']}
    start,end=date(season,7,1),date(season+1,7,1)
    for d,h,a,hg,ag in artifact['rows']:
        if not start<=d<end:
            continue
        for t,gf,ga in ((h,hg,ag),(a,ag,hg)):
            if t not in rows:
                continue
            r=rows[t];r['played']+=1;r['gf']+=gf;r['ga']+=ga
            r['wins']+=int(gf>ga);r['draws']+=int(gf==ga);r['losses']+=int(gf<ga)
    for r in rows.values():
        r['gd']=r['gf']-r['ga'];r['points']=3*r['wins']+r['draws']
    result=sorted(rows.values(),key=lambda r:(-r['points'],-r['gd'],-r['gf'],r['team']))
    if not any(r['played'] for r in result):
        return []
    for i,r in enumerate(result):
        r['rank']=i+1
    return [{'name':'依已收錄賽果計算（非官方排名）','rows':result}]

def view(league,artifact,now):
    season=now.year-(now.month<7)
    enabled=os.getenv('MATCHDAY_ESPN_DISPLAY_AUTHORIZED','0')=='1'
    groups=[];logos={};errors=[];retrieved=None
    if enabled:
        groups,logos,errors,retrieved=fetch_espn(league,season,tuple(artifact['teams']),int(time.time()//300))
    live=bool(groups)
    if not groups and league!='UCL':
        groups=snapshot_table(artifact,season)
    return dict(league=league,season=season,groups=groups,logos=logos,live=live,espn_enabled=enabled,retrieved_at=retrieved if live else None,data_end=None if live else artifact['report']['serving_data_end'],source_url=f'https://www.espn.com/soccer/standings/_/league/{CODES[league]}',source='ESPN' if live else 'result snapshot' if groups else 'unavailable',errors=errors,note='ESPN 取得時間不等於賽事更新時間。' if live else '依已收錄賽果計算，未計扣分及特殊同分規則；非即時官方排名。' if groups else '歐冠聯賽階段排名尚無可核對來源；請查閱 ESPN，不混算資格賽及淘汰賽。')
