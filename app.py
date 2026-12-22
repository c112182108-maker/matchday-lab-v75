from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
import logging
import math
import os
from pathlib import Path
import secrets
from typing import Literal

import asyncio
from contextlib import asynccontextmanager, suppress
import personal_picks
import season_replay
from fastapi import Response, FastAPI, Header, HTTPException, Query
from fastapi.requests import Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import joblib
from pydantic import BaseModel, Field, HttpUrl

from history_data import club_key
from crests import crest_for
from prediction_counts import counts as prediction_counts
from records_store import StoreUnavailable, open_store
from research import DATA, LEAGUES, MODELS, ROOT, TIMEZONE, VERSION, congestion, distributions, features, history, matrix, summarize
from squad_data import Name, Position, load_squads, squad_view
from wiki_squads import current_roster
from standings import view as standings_view, standings_input
from match_context import match_context

@asynccontextmanager
async def lifespan(app):
    if os.getenv("V77_COUNTER_URL"):
        await asyncio.to_thread(season_replay.publish)
    task = asyncio.create_task(personal_picks.reconcile())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(lifespan=lifespan, title='Matchday Lab Research', version=VERSION)
DB = DATA / 'predictions.sqlite3'
TZ = TIMEZONE
LOG = logging.getLogger(__name__)


def today():
    return clock().astimezone(TZ).date()


def clock():
    return datetime.now(timezone.utc)


@app.exception_handler(StoreUnavailable)
def store_unavailable(request: Request, exc: StoreUnavailable):
    LOG.warning('Prediction storage unavailable for %s', request.url.path)
    return JSONResponse(status_code=503, content={'detail': '預測紀錄服務暫時無法使用。仍可進行對戰分析。'})


def writes_require_token():
    return bool(os.getenv('MATCHDAY_RECORD_TOKEN')) or os.getenv('MATCHDAY_CLOUD') == '1'


def check_write(auth):
    token = os.getenv('MATCHDAY_RECORD_TOKEN')
    if not writes_require_token():
        return
    if not token:
        raise HTTPException(503, '管理員尚未啟用紀錄寫入')
    if not secrets.compare_digest((auth or '').encode(), f'Bearer {token}'.encode()):
        raise HTTPException(401, '寫入需要有效的管理員權杖', headers={'WWW-Authenticate': 'Bearer'})


@lru_cache(maxsize=2)
def cached(league, stamp):
    return joblib.load(MODELS / f'{league}.joblib')


@lru_cache(maxsize=6)
def cached_report(league, stamp):
    return json.loads((MODELS / f'{league}.json').read_text(encoding='utf-8'))


def check_league(league):
    if league not in LEAGUES:
        raise HTTPException(400, '不支援聯賽')


def report_for(league):
    check_league(league)
    path = MODELS / f'{league}.json'
    try:
        report = cached_report(league, path.stat().st_mtime_ns)
        if report.get('version') != VERSION or not (MODELS / f'{league}.joblib').is_file():
            raise ValueError('model version or artifact missing')
        return report
    except (OSError, ValueError) as exc:
        raise HTTPException(503, '聯賽模型尚未就緒，請執行 research.py all。') from exc


def model(league):
    report_for(league)
    path = MODELS / f'{league}.joblib'
    try:
        artifact = cached(league, path.stat().st_mtime_ns)
        if artifact.get('version') != VERSION:
            raise ValueError('incompatible model artifact')
        return artifact
    except Exception as exc:
        LOG.exception('Model artifact could not be loaded for %s', league)
        raise HTTPException(503, '模型版本不符或檔案無法載入，請重新訓練。') from exc


def ready_leagues():
    trained = []
    for league in LEAGUES:
        try:
            report_for(league)
        except HTTPException:
            continue
        trained.append(league)
    return trained


@app.get('/api/health')
def health():
    now = today()
    return {'version': VERSION, 'edition': '7.7-rc1', 'trained': ready_leagues(), 'record_token_required': writes_require_token(),
            'today': now.isoformat(), 'last_predictable_date': (now + timedelta(days=90)).isoformat()}


@app.get('/api/update-status')
def update_status():
    reports = {}
    for league in ready_leagues():
        report = report_for(league)
        reports[league] = {k: report.get(k) for k in ('as_of', 'serving_data_end', 'serving_matches', 'live_source')}
    return {'edition': '7.7-rc1', 'checked_at': datetime.now(timezone.utc).isoformat(),
            'leagues': reports, 'injury_feed': 'unavailable', 'roster_policy': 'on-demand source lookup'}

@app.get('/api/ready')
def ready():
    status = health()
    return JSONResponse(status_code=200 if status['trained'] else 503, content=status)


@app.get('/api/leagues')
def leagues():
    trained = set(ready_leagues())
    return [{'id': code, 'name': data[1], 'ready': code in trained} for code, data in LEAGUES.items()]


@app.get('/api/teams')
def teams(league: str):
    artifact = model(league)
    start = today()
    fixtures = [{'date': d, 'home': h, 'away': a} for d, h, a in artifact['fixtures']
                if start <= d <= start + timedelta(days=90)]
    ratings = artifact['state']['elo']
    elo_rows = sorted([{'team': t, 'elo': round(float(ratings[t]), 1) if t in ratings else None}
                       for t in artifact['teams']],
                      key=lambda row: (row['elo'] is None, -(row['elo'] or 0), row['team'].casefold()))
    eligible = [row for row in elo_rows if row['elo'] is not None]
    previous, rank = None, 0
    for i, row in enumerate(eligible):
        if row['elo'] != previous:
            rank = i + 1
            previous = row['elo']
        row['rank'] = rank
        row['tier'] = 'SABCDE'[min(5, ((rank - 1) * 6) // len(eligible))]
    for row in elo_rows[len(eligible):]:
        row.update(rank=None, tier=None)
    return {'teams': artifact['teams'], 'fixtures': fixtures, 'report': artifact['report'], 'elo_rankings': elo_rows,
            'crests': {t: crest_for(t) for t in artifact['teams']}}


@app.get('/api/standings')
def standings(league: str):
    report = report_for(league)
    data = standings_view(league, standings_input(league, report['serving_data_end']), today())
    data['crests'] = {row['team']: crest_for(row['team']) for group in data['groups'] for row in group['rows']}
    return data


@app.get('/api/crest-credits')
def crest_credits():
    from crests import combined_manifest
    return combined_manifest()


@app.get('/api/season-replay')
def season_results():
    reports = season_replay.read()
    if not reports:
        raise HTTPException(503, '本季回測資料尚未就緒')
    return reports


@app.get('/api/backtest')
def backtest(league: str):
    return report_for(league)


def match_teams(artifact, home, away):
    roster = {club_key(t): t for t in artifact['teams']}
    h, a = roster.get(club_key(home)), roster.get(club_key(away))
    if not h or not a or h == a:
        raise HTTPException(400, '球隊不符或相同')
    return h, a


@app.get('/api/squads')
def squads(league: str, home: Name, away: Name, match_date: date):
    h, a = match_teams(model(league), home, away)
    path = Path(os.getenv('MATCHDAY_SQUADS_FILE', DATA / 'squads.json'))
    try:
        data = load_squads(path, path.stat().st_mtime_ns)
    except FileNotFoundError:
        data = {}
    except (ValueError, OSError):
        LOG.exception('Invalid squad snapshot')
        raise HTTPException(503, '名單快照無法讀取，請查閱 ESPN 或使用手動情境。')
    now = today()
    out = {}
    for side, t in [('home', h), ('away', a)]:
        squad = data.get(club_key(t))
        if (squad is None or not squad.players) and os.getenv('MATCHDAY_WIKI_SQUADS', '1') == '1':
            fallback = current_roster(t, match_date, now)
            if fallback is not None:
                squad = fallback.model_copy(update={'availability': squad.availability}) if squad else fallback
        out[side] = squad_view(squad, league, t, match_date, now)
    return out


class Absence(BaseModel):
    name: Name
    side: Literal['home', 'away']
    position: Position
    importance: float = Field(ge=0, le=.18)
    availability: float = Field(ge=0, le=1, description='absence fraction')


class PredictionRequest(BaseModel):
    league: str
    home: Name
    away: Name
    match_date: date
    absences: list[Absence] = Field(default_factory=list, max_length=20)
    save: bool = False


def apply_absences(baseline, absences):
    effects = {'home': [0., 0.], 'away': [0., 0.]}
    seen = set()
    for player in absences:
        key = player.side, player.name.casefold()
        if key in seen:
            raise HTTPException(400, '缺席球員重複')
        seen.add(key)
        weight = player.importance * player.availability
        effects[player.side][0] += weight * {'attack': 1, 'mid': .65}.get(player.position, 0)
        effects[player.side][1] += weight * {'def': 1, 'gk': 1, 'mid': .35}.get(player.position, 0)
    (ha, hd), (aa, ad) = [[min(.45, effect) for effect in side] for side in effects.values()]
    h, a = baseline['expected_goals']
    return summarize(matrix([h * math.exp(ad-ha), a * math.exp(hd-aa)]))


def team_profile(state, team, d, feature_values, home):
    games = history(state, team)
    rest, density = congestion(state, team, d)
    i = 0 if home else 1
    return {
        'name': team, 'elo': round(state['elo'].get(team, 1500), 1),
        'recent': [{'date': g[0], 'gf': g[1], 'ga': g[2], 'venue': g[3], 'opponent': g[4]} for g in reversed(games[-10:])],
        'trend': [{'date': x[0], 'elo': round(x[1], 1)} for x in state['trends'].get(team, [])[-20:]],
        'rest_days': rest, 'matches_14d': density,
        'points_per_game': round(float(feature_values[6+i]), 2),
        'venue_goals_for': round(float(feature_values[8+2*i]), 2),
        'venue_goals_against': round(float(feature_values[9+2*i]), 2),
    }


@app.post('/api/predict')
def predict(req: PredictionRequest, request: Request, response: Response, authorization: str | None = Header(None)):
    if req.save:
        check_write(authorization)
    artifact = model(req.league)
    state, report, d = artifact['state'], artifact['report'], req.match_date
    data_end = report['serving_data_end']
    home, away = match_teams(artifact, req.home, req.away)
    now = today()
    if d < now or d > now + timedelta(days=90):
        raise HTTPException(400, '請選擇今天到未來 90 天內日期')
    if d <= date.fromisoformat(data_end):
        raise HTTPException(400, '預測日期必須晚於歷史資料截止日')
    if req.save and (req.absences or d == now):
        raise HTTPException(400, '只保存明日或更晚的基準模型預測')

    x = features(state, home, away, d)
    if min(x[-2:]) < report['min_history']:
        raise HTTPException(400, f'至少需要雙方各 {report["min_history"]} 場同賽事歷史紀錄')
    models = {name: summarize(p[0]) for name, p in distributions(artifact['models'], x).items()}
    chosen = report['selected']
    baseline = models[chosen]
    result = apply_absences(baseline, req.absences) if req.absences else baseline
    fixture = (d, home, away) in artifact['fixtures']
    output = {
        'league': req.league, 'home': team_profile(state, home, d, x, True),
        'away': team_profile(state, away, d, x, False), 'match_date': d, 'data_end': data_end,
        'model': chosen, 'prediction': result, 'baseline': baseline, 'scenario': bool(req.absences),
        'models': models, 'report': report, 'saved': False, 'fixture_in_snapshot': fixture,
        'match_context': match_context(artifact['rows'], home, away, d),
        'warning': ('對戰可在來源快照中查到，開賽時間請以賽事方公告為準。' if fixture else
                    '此日期與對戰為自訂分析。') + ' 賽果可能有延遲。',
    }
    if req.save:
        payload = {**result, 'model_version': VERSION, 'data_end': data_end, 'fixture_in_snapshot': fixture}
        with open_store(DB) as store:
            cursor = store.execute('''INSERT INTO predictions(league,home,away,match_date,created,model,score,payload)
                                      VALUES(?,?,?,?,?,?,?,?) ON CONFLICT (league,home,away,match_date,model) DO NOTHING''',
                                   (req.league, home, away, d.isoformat(), clock().isoformat(),
                                    chosen, result['score'], json.dumps(payload)))
            if not cursor.rowcount:
                raise HTTPException(409, '已有相同對戰與模型的紀錄')
        output['saved'] = True
    if not req.save:
        owner = personal_picks.identity(request, response)
        output['personal_pick'] = personal_picks.remember(owner, req.league, d, home, away, result)
        output['counts'] = prediction_counts(increment=True)
    return output


@app.get('/api/my-predictions')
def my_predictions(request: Request, response: Response,
                   before: int = Query(9223372036854775807, ge=1, le=9223372036854775807)):
    owner = personal_picks.identity(request, response)
    if before == 9223372036854775807:
        personal_picks.settle()
    try:
        return personal_picks.history(owner, before)
    except Exception as exc:
        LOG.warning('Cannot read personal history: %s', type(exc).__name__)
        raise HTTPException(503, '個人紀錄暫時無法讀取，請稍後重試。') from None


@app.get('/api/prediction-counts')
def read_prediction_counts():
    data = prediction_counts()
    return JSONResponse(content=data, status_code=200 if data else 503,
                        headers={'Cache-Control': 'no-store'})


class VerifiedResult(BaseModel):
    played_on: date
    home_goals: int = Field(ge=0, le=30)
    away_goals: int = Field(ge=0, le=30)
    source_url: HttpUrl


@app.post('/api/records/{record_id}/result', status_code=201)
def verify_result(record_id: int, req: VerifiedResult, authorization: str | None = Header(None)):
    check_write(authorization)
    with open_store(DB) as store:
        found = store.execute('SELECT created,match_date FROM predictions WHERE id=?', (record_id,)).fetchone()
        if found is None:
            raise HTTPException(404, '找不到原始預測')
        created = datetime.fromisoformat(found['created']).astimezone(TZ).date()
        if not created < req.played_on < today():
            raise HTTPException(400, '實際比賽日必須晚於建立日且已結束')
        cursor = store.execute('''INSERT INTO verified_results VALUES(?,?,?,?,?,?)
                                  ON CONFLICT (prediction_id) DO NOTHING''',
                               (record_id, req.played_on.isoformat(), req.home_goals, req.away_goals,
                                str(req.source_url), clock().isoformat()))
        if not cursor.rowcount:
            raise HTTPException(409, '該筆人工核對已存在')
    return {'record_id': record_id, 'played_on': req.played_on}


@lru_cache(maxsize=6)
def final_results(league, stamp):
    a = model(league)
    return {(str(d), club_key(h), club_key(a)): (hg, ag) for d, h, a, hg, ag in a['rows']}


@app.get('/api/records')
def records(limit: int = Query(100, ge=1, le=500)):
    with open_store(DB) as store:
        rows = [dict(row) for row in store.execute('''SELECT p.*, v.played_on, v.home_goals, v.away_goals, v.source_url
                                                      FROM predictions p LEFT JOIN verified_results v ON p.id=v.prediction_id
                                                      ORDER BY p.id DESC LIMIT ?''', (limit,))]
    by_league = {}
    settled = outcome = exact = top5 = 0
    for r in rows:
        league = r['league']
        if league not in by_league:
            try:
                by_league[league] = final_results(league, (MODELS / f'{league}.joblib').stat().st_mtime_ns) if league in LEAGUES else {}
            except (OSError, HTTPException):
                by_league[league] = {}
        actual = by_league[league].get((r['match_date'], club_key(r['home']), club_key(r['away'])))
        gh, ga = r.pop('home_goals'), r.pop('away_goals')
        if r['played_on']:
            actual = (gh, ga)
        elif actual is not None:
            r['played_on'] = r['match_date']
        p = json.loads(r.pop('payload'))
        r['actual'] = f'{actual[0]} : {actual[1]}' if actual is not None else None
        r['status'] = '人工核對' if r['source_url'] else '賽果已核對' if actual is not None else '待核對'
        r['model_version'] = p.get('model_version')
        r['data_end'] = p.get('data_end')
        if actual is not None:
            settled += 1
            exact += r['score'] == r['actual']
            top5 += r['actual'] in [s['score'] for s in p['top_scores']]
            probs = [p['home_win'], p['draw'], p['away_win']]
            outcome += probs.index(max(probs)) == (0 if actual[0] > actual[1] else 1 if actual[0] == actual[1] else 2)
    return {'records': rows, 'settled': settled, 'exact': exact/settled if settled else None,
            'top5': top5/settled if settled else None, 'outcome': outcome/settled if settled else None,
            'note': f'統計最近 {limit} 筆。按聯賽、日期及主客隊核對，改期可由管理員附來源手動核對。'}


@app.get('/api/team-intelligence')
def team_intelligence(league: str, team: str, limit: int = Query(20, ge=1, le=100)):
    from team_intelligence import summarize_team
    artifact = model(league)
    roster = {club_key(t): t for t in artifact['teams']}
    canonical = roster.get(club_key(team))
    if not canonical:
        raise HTTPException(400, '找不到球隊')
    return summarize_team(artifact['rows'], canonical, limit)


from banter_store import router as banter_router
app.include_router(banter_router)
from goat_clicks import router as goat_router
app.include_router(goat_router)

@app.get('/api/preview-status')
def preview_status():
    # Configuration only: never disclose secret values or claim a DB connection has passed.
    storage = bool(os.getenv("BANTER_DATABASE_URL"))
    moderation = bool(os.getenv("BANTER_ADMIN_TOKEN") and os.getenv("BANTER_RATE_SECRET") and os.getenv("BANTER_ADMIN_TOKEN") != os.getenv("BANTER_RATE_SECRET"))
    return {"edition":"7.7-rc1","preview":True,
            "community_configured":storage and moderation and os.getenv("BANTER_SUBMISSIONS_ENABLED")=="1",
            "global_goat_configured":storage and bool(os.getenv("GOAT_RATE_SECRET")) and os.getenv("GOAT_CLICKS_ENABLED")=="1",
            "data_note":"Configuration status, not database connectivity verification"}

@app.middleware("http")
async def preview_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"]="DENY"
    if request.url.path.startswith(("/api/banter/admin","/api/preview-status")):
        response.headers["Cache-Control"]="no-store"
    return response

app.mount('/', StaticFiles(directory=ROOT / 'static', html=True), name='site')
