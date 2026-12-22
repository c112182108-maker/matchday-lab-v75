"""Private browser histories. Only the three-way outcome is persisted."""
import asyncio
import hashlib
import logging
import os
import re
import secrets
import time
from datetime import date, datetime, timedelta
from functools import lru_cache
from threading import Lock
from zoneinfo import ZoneInfo

import httpx
import openliga
import wiki_results
from history_data import (LEAGUES, club_key, domestic_matches, football_txt_matches,
                          snapshot_url, DOMESTIC_REV, UCL_REV)

LOG = logging.getLogger(__name__)
COOKIE = "v77_history"
OPTIONS = ("主勝", "和局", "客勝")
TAIPEI = ZoneInfo("Asia/Taipei")
lock = Lock()


def identity(request, response):
    key = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        key = secrets.token_hex(32)
    response.set_cookie(COOKIE, key, max_age=34560000, httponly=True,
                        secure=True, samesite="lax", path="/api")
    response.headers["Cache-Control"] = "private, no-store"
    return hashlib.sha256(key.encode()).hexdigest()


def connect():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(os.environ["V77_COUNTER_URL"], row_factory=dict_row,
                           connect_timeout=5)


def remember(owner, league, day, home, away, result):
    probs = [result[k] for k in ("home_win", "draw", "away_win")]
    pick = OPTIONS[probs.index(max(probs))]
    try:
        with connect() as con:
            con.execute("""INSERT INTO public.v77_picks
                (owner_hash,league,game_day,home,away,pick)
                VALUES (%s,%s,%s,%s,%s,%s)""", (owner, league, day, home, away, pick))
        return pick
    except Exception as exc:
        LOG.warning("Personal history unavailable: %s", type(exc).__name__)
        return None


def history(owner, before):
    with connect() as con:
        stats = con.execute("""SELECT count(*) AS total, count(actual) AS settled,
            count(*) FILTER (WHERE pick=actual) AS wins FROM public.v77_picks
            WHERE owner_hash=%s""", (owner,)).fetchone()
        rows = con.execute("""SELECT id, league, game_day, home, away, pick, actual,
            verdict, created FROM public.v77_picks WHERE owner_hash=%s AND id < %s
            ORDER BY id DESC LIMIT 31""", (owner, before)).fetchall()
    for row in rows:
        row["league"] = LEAGUES[row["league"]][1]
    return dict(**stats, rows=rows[:30], more=len(rows)>30)


@lru_cache(maxsize=36)
def outcomes(league, season, bucket):
    try:
        if league in openliga.LEAGUES:
            source = openliga.source_url(league, season)
            response = httpx.get(source, timeout=7, headers={"User-Agent": openliga.USER_AGENT})
            rows = openliga.normalize(response.raise_for_status().json(), league, season)
            aliases = openliga.PROVIDER_ALIASES
            return index_results((date.fromisoformat(r["date"]), aliases.get(r["home"], r["home"]),
                                  aliases.get(r["away"], r["away"]), r["score"]) for r in rows)
        if league in wiki_results.PAGES and season == 2026:
            cutoff = datetime.now(ZoneInfo("Europe/Paris")).date()
            rows = wiki_results.fetch(league, cutoff)["matches"]
            return index_results((date.fromisoformat(d), h, a, score) for d, h, a, score in rows)
    except Exception as exc:
        LOG.warning("Using alternate results for %s: %s", league, type(exc).__name__)
    url = snapshot_url(league, season).replace(DOMESTIC_REV, "master").replace(UCL_REV, "master")
    raw = httpx.get(url, timeout=6, follow_redirects=True).raise_for_status().content
    matches = football_txt_matches(raw, season) if league == "UCL" else domestic_matches(raw)
    return index_results(matches)


def index_results(matches):
    results = {}
    for day, home, away, ft in matches:
        if ft is None:
            continue
        key = (day, club_key(home), club_key(away))
        result = OPTIONS[0 if ft[0] > ft[1] else 2 if ft[0] < ft[1] else 1]
        results[key] = result if key not in results or results[key] == result else None
    return results


ZONES = {"EPL": "Europe/London", "LaLiga": "Europe/Madrid",
         "SerieA": "Europe/Rome", "Bundesliga": "Europe/Berlin",
         "Ligue1": "Europe/Paris", "UCL": "Europe/Zurich"}


@lru_cache(maxsize=96)
def scoreboard(league, day, bucket):
    code = LEAGUES[league][0] or "uefa.champions"
    previous = day - timedelta(days=1)
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/scoreboard"
    response = httpx.get(url, params={"dates": f"{previous:%Y%m%d}-{day:%Y%m%d}",
                                     "limit": 100}, timeout=5)
    events = response.raise_for_status().json()["events"]
    matches = {}
    for event in events:
        try:
            kickoff = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
            if not kickoff.tzinfo or day not in (kickoff.astimezone(TAIPEI).date(),
                                                  kickoff.astimezone(ZoneInfo(ZONES[league])).date()):
                continue
            game = event["competitions"][0]
            sides = {c["homeAway"]: c for c in game["competitors"]}
            home, away = sides["home"], sides["away"]
            def key(side):
                name = side["team"]["displayName"]
                return club_key(wiki_results.ALIASES.get(name, name))
            pair = key(home), key(away)
            status = event["status"]["type"]
            matches[pair] = None if pair in matches else (kickoff, None)
            if matches[pair] and status.get("completed") and status.get("name") == "STATUS_FULL_TIME":
                h, a = int(home["score"]), int(away["score"])
                matches[pair] = kickoff, OPTIONS[0 if h > a else 2 if h < a else 1]
        except (KeyError, IndexError, ValueError, TypeError, AttributeError):
            continue
    return matches


def resolve(row, results, timed):
    day = row["game_day"]
    pair = club_key(row["home"]), club_key(row["away"])
    if pair in timed:
        match = timed[pair]
        if not match or row["created"] >= match[0]:
            return None
        return match[1]
    # Date-only sources report stadium dates. Taiwan can be one day ahead.
    candidates = [(d, *pair) for d in (day, day - timedelta(days=1))
                  if (d, *pair) in results]
    if len(candidates) != 1:
        return None
    if candidates[0][0] != day and row["created"].astimezone(TAIPEI).date() >= day:
        return None
    return results[candidates[0]]


def settle():
    if not os.getenv("V77_COUNTER_URL") or not lock.acquire(blocking=False):
        return
    try:
        now = datetime.now(TAIPEI)
        with connect() as con:
            pending = con.execute("""SELECT id,created,league,game_day,home,away
                FROM public.v77_picks WHERE actual IS NULL AND game_day <= %s""",
                (now.date(),)).fetchall()
        pools = {}
        boards = {}
        updates = []
        for row in pending:
            day, league = row["game_day"], row["league"]
            season = day.year - (day.month < (9 if league == "UCL" else 7))
            group = (league, season)
            if (league, day) not in boards:
                try:
                    boards[league, day] = scoreboard(league, day, int(time.time()//600))
                except Exception as exc:
                    LOG.warning("Scoreboard unavailable %s: %s", league, type(exc).__name__)
                    boards[league, day] = {}
            timed = boards[league, day]
            if (club_key(row["home"]), club_key(row["away"])) not in timed and group not in pools:
                try:
                    pools[group] = outcomes(league, season, int(time.time()//900))
                except Exception as exc:
                    LOG.warning("Pending results %s: %s", league, type(exc).__name__)
                    pools[group] = {}
            actual = resolve(row, pools.get(group, {}), timed)
            if actual:
                updates.append((actual, row["id"]))
        if updates:
            with connect() as con:
                with con.cursor() as cur:
                    cur.executemany("""UPDATE public.v77_picks SET actual=%s
                        WHERE id=%s
                        AND actual IS NULL""", updates)
    except Exception as exc:
        LOG.warning("Result check failed: %s", type(exc).__name__)
    finally:
        lock.release()


async def reconcile():
    while True:
        await asyncio.to_thread(settle)
        await asyncio.sleep(900)
