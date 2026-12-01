"""V5.5 descriptive match analysis, independent of V7.5 model features.

Use the same reconciled 90-minute results as the deployed model. No external
request, no retraining and no changes to predicted probabilities.
"""
from collections import defaultdict, deque
from datetime import date
from functools import lru_cache
from history_data import club_key


@lru_cache(maxsize=6)
def context_index(rows, cutoff):
    """Record each opponent's Elo *before* the result of their match is known."""
    ratings = {}
    opponents = defaultdict(lambda: deque(maxlen=10))
    head_to_head = defaultdict(lambda: deque(maxlen=5))
    season_stats = defaultdict(lambda: dict(played=0,wins=0,draws=0,losses=0,gf=0,ga=0,points=0))
    season = cutoff.year - (cutoff.month < 7)
    start = date(season, 7, 1)
    i = 0
    while i < len(rows):
        day = rows[i][0]
        if day >= cutoff:
            break
        j = i
        while j < len(rows) and rows[j][0] == day:
            j += 1
        for d,h,a,hg,ag in rows[i:j]:
            hk,ak = club_key(h),club_key(a)
            rh,ra = ratings.get(hk,1500.),ratings.get(ak,1500.)
            opponents[hk].append((d,a,ra))
            opponents[ak].append((d,h,rh))
            head_to_head[tuple(sorted((hk,ak)))].append((d,h,a,hg,ag))
            if d >= start:
                for t,gf,ga in ((hk,hg,ag),(ak,ag,hg)):
                    s=season_stats[t]
                    s['played']+=1
                    s['wins']+=int(gf>ga)
                    s['draws']+=int(gf==ga)
                    s['losses']+=int(gf<ga)
                    s['gf']+=gf
                    s['ga']+=ga
                    s['points']+=3 if gf>ga else int(gf==ga)
        # Same Elo parameters and update order as the research model. Ratings
        # shown for the opponents above use the start-of-day values.
        for d,h,a,hg,ag in rows[i:j]:
            hk,ak=club_key(h),club_key(a)
            rh,ra=ratings.get(hk,1500.),ratings.get(ak,1500.)
            expected=1/(1+10**((ra-rh-55)/400))
            delta=20*((1 if hg>ag else .5 if hg==ag else 0)-expected)
            ratings[hk],ratings[ak]=rh+delta,ra-delta
        i=j
    return opponents,head_to_head,season_stats


def match_context(rows, home, away, cutoff):
    opp,h2h,season=context_index(tuple(rows),cutoff)
    hk,ak=club_key(home),club_key(away)
    def profile(key):
        recent=opp.get(key,())
        s=dict(season.get(key,dict(played=0,wins=0,draws=0,losses=0,gf=0,ga=0,points=0)))
        n=s['played']
        return {'opponent_elo_mean':round(sum(v[2] for v in recent)/len(recent),1) if recent else None,
                'opponent_sample':len(recent),
                'opponents':[{'date':d,'team':t,'pre_match_elo':round(r,1)} for d,t,r in reversed(recent)],
                'season':{**s,'ppg':round(s['points']/n,2) if n else None,
                          'gf_per_game':round(s['gf']/n,2) if n else None,
                          'ga_per_game':round(s['ga']/n,2) if n else None}}
    meetings=[]
    summary={'home_wins':0,'draws':0,'away_wins':0}
    for d,h,a,hg,ag in reversed(h2h.get(tuple(sorted((hk,ak))),())):
        x,y=(hg,ag) if club_key(h)==hk else (ag,hg)
        summary['home_wins' if x>y else 'away_wins' if x<y else 'draws']+=1
        meetings.append({'date':d,'home':h,'away':a,'home_goals':hg,'away_goals':ag})
    year=cutoff.year-(cutoff.month<7)
    return {'home':profile(hk),'away':profile(ak),'h2h':meetings,'h2h_summary':summary,
            'season':f'{year}/{year+1}','scope':'所選賽事；僅收錄的90分鐘完賽比分，賽季積分未計扣分。對手Elo為賽前值；不改變預測模型。'}
