"""Live, competition-specific Elo rankings, independent of private predictions."""
import asyncio
import logging
import os
import time
from datetime import date, datetime
from itertools import groupby

import personal_picks as picks
import season_replay
from history_data import club_key, LEAGUES
from research import elo_change

LOG = logging.getLogger(__name__)
results = {}
checked = {}


def initialize():
    for report in season_replay.read():
        results[report["league"]] = {
            (date.fromisoformat(row["day"]), club_key(row["home"]), club_key(row["away"])):row["actual"]
            for row in report["rows"]}
    try:
        with picks.connect() as con:
            for row in con.execute("SELECT league,day,home,away,actual FROM public.v77_elo_results"):
                results.setdefault(row["league"], {})[row["day"],row["home"],row["away"]] = row["actual"]
    except Exception:
        LOG.warning("Elo cache unavailable; using replay results")


def refresh(league):
    now = datetime.now(picks.TAIPEI)
    year = now.year - (now.month < 7)
    feed = picks.outcomes(league,year,int(time.time()//900))
    previous = results.get(league,{})
    # The frozen replay includes official corrections to earlier provider records.
    start = season_replay.STOP if previous and min(k[0] for k in previous)<season_replay.STOP else season_replay.START
    changes = {k:v for k,v in feed.items() if start<=k[0]<=now.date()
               and v in picks.OPTIONS and previous.get(k)!=v}
    if changes:
        with picks.connect() as con, con.cursor() as cur:
            cur.executemany("""INSERT INTO public.v77_elo_results(league,day,home,away,actual)
                VALUES (%s,%s,%s,%s,%s) ON CONFLICT (league,day,home,away)
                DO UPDATE SET actual=excluded.actual""",
                [(league,*key,v) for key,v in changes.items()])
        results[league] = {**previous, **changes}
    if feed:
        checked[league] = now.isoformat(timespec="minutes")


async def synchronize():
    if not os.getenv("V77_COUNTER_URL"):
        return
    while True:
        for league in LEAGUES:
            try:
                await asyncio.to_thread(refresh,league)
            except Exception as exc:
                LOG.warning("Elo refresh %s failed: %s",league,type(exc).__name__)
        await asyncio.sleep(900)


def rank(teams,ratings):
    scores = {t:round(float(ratings[t]),1) for t in teams if t in ratings}
    order = sorted(scores, key=lambda t:(-scores[t],t.casefold()))
    ranks = {}
    for i,t in enumerate(order):
        if i==0 or scores[t]!=scores[order[i-1]]:
            place = i+1
        ranks[t] = (place, "SABCDE"[min(5,(place-1)*6//len(order))])
    return ranks


def board(league,artifact):
    teams = artifact["teams"]
    state = artifact["state"]
    names = {club_key(t):t for t in [*state["elo"],*teams]}
    games = {(day,club_key(h),club_key(a)):picks.OPTIONS[0 if hg>ag else 2 if hg<ag else 1]
             for day,h,a,hg,ag in artifact["rows"] if day>=season_replay.START}
    games.update(results.get(league,{}))
    ratings = {}
    latest = {}
    for t,trend in state["trends"].items():
        for day,points in reversed(trend):
            if day<season_replay.START:
                ratings[names[club_key(t)]]=points
                break
    end = None
    for day,batch in groupby(sorted(games),key=lambda k:k[0]):
        before = rank(teams,ratings)
        for key in batch:
            _,hk,ak = key
            h,a = names.get(hk,hk),names.get(ak,ak)
            rh,ra = ratings.get(h,1500),ratings.get(a,1500)
            outcome = (1,.5,0)[picks.OPTIONS.index(games[key])]
            delta = elo_change(rh,ra,outcome)
            ratings[h],ratings[a] = rh+delta,ra-delta
            for team,opp,old,score in [(h,a,rh,outcome),(a,h,ra,1-outcome)]:
                latest[team] = dict(day=str(day),opponent=opp,result={1:"勝",.5:"和",0:"負"}[score],
                                    change=round(ratings[team]-old,1),previous_rank=before.get(team,(None,None))[0])
            end = day
    after = rank(teams,ratings)
    rows = []
    for t in teams:
        place,tier = after.get(t,(None,None))
        last = latest.get(t)
        prev = last["previous_rank"] if last else None
        rows.append(dict(team=t,elo=round(float(ratings[t]),1) if t in ratings else None,
                         rank=place,tier=tier,last=last,rank_change=prev-place if prev and place else None))
    rows.sort(key=lambda x:(x["rank"] or 999,x["team"].casefold()))
    return dict(elo_rankings=rows,elo_date=str(end or artifact["report"]["serving_data_end"]),
                elo_checked=checked.get(league),elo_games=len(games))
