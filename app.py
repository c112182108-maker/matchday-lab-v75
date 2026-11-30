from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3, json, math
from functools import lru_cache
import joblib
import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from research import ROOT, MODELS, LEAGUES, features, distributions, summarize, history

app=FastAPI(title='Matchday Lab Research',version='7.5.0')
DB=ROOT/'data'/'predictions.sqlite3'
def db():
    DB.parent.mkdir(parents=True,exist_ok=True)
    con=sqlite3.connect(DB);con.row_factory=sqlite3.Row
    con.execute('CREATE TABLE IF NOT EXISTS predictions (id INTEGER PRIMARY KEY, league TEXT, home TEXT, away TEXT, match_date TEXT, created TEXT, model TEXT, score TEXT, payload TEXT, UNIQUE(league,home,away,match_date,model))')
    return con
@lru_cache(maxsize=6)
def cached(league,stamp):return joblib.load(MODELS/f'{league}.joblib')
def model(league):
    if league not in LEAGUES:raise HTTPException(400,'不支援聯賽')
    p=MODELS/f'{league}.joblib'
    if not p.exists():raise HTTPException(503,'尚未使用真實歷史資料完成模型訓練。請先執行 research.py all。')
    return cached(league,p.stat().st_mtime_ns)
@app.get('/api/health')
def health():return {'version':'7.5.0','trained':[l for l in LEAGUES if (MODELS/f'{l}.joblib').exists()]}
@app.get('/api/leagues')
def leagues():return [{'id':k,'name':v[1],'ready':(MODELS/f'{k}.joblib').exists()} for k,v in LEAGUES.items()]
@app.get('/api/teams')
def teams(league:str):
    a=model(league);return {'teams':a['teams'],'report':a['report']}
@app.get('/api/backtest')
def backtest(league:str):return model(league)['report']
class Absence(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    side:str
    position:str
    importance:float=Field(ge=0,le=.18)
    availability:float=Field(ge=0,le=1,description='absence fraction')
class Request(BaseModel):
    league:str;home:str;away:str;match_date:date
    absences:list[Absence]=Field(default_factory=list,max_length=20)
    save:bool=False
@app.post('/api/predict')
def predict(req:Request):
    a=model(req.league);st=a['state'];report=a['report'];d=req.match_date
    if req.home==req.away or req.home not in a['teams'] or req.away not in a['teams']:raise HTTPException(400,'球隊不符或相同')
    if d<=date.fromisoformat(report['data_end']):raise HTTPException(400,'預測日期必須晚於歷史資料截止日')
    if d<date.today():raise HTTPException(400,'不能將過去比賽新增為賽前預測')
    if d>date.today().fromordinal(date.today().toordinal()+90):raise HTTPException(400,'請選擇未來 90 天內日期')
    x=features(st,req.home,req.away,d)
    if min(x[-2:])<5:raise HTTPException(400,'雙方歷史樣本不足')
    ps=distributions(a['models'],x[None,:]);ps={n:p[0] for n,p in ps.items()};ps['Ensemble']=np.mean(list(ps.values()),axis=0)
    chosen=report['selected'];p=ps[chosen];original=summarize(p)
    if req.absences:
        from research import matrix
        # This scenario is intentionally separate from trained-model output.
        eff={'home':[0.,0.],'away':[0.,0.]};seen=set()
        for q in req.absences:
            if q.side not in eff or q.position not in ('attack','mid','def','gk'):raise HTTPException(400,'球員位置或球隊不符')
            key=(q.side,q.name.strip().casefold())
            if not key[1] or key in seen:raise HTTPException(400,'缺席球員重複或空白')
            seen.add(key);w=q.importance*q.availability
            eff[q.side][0]+=w*({'attack':1,'mid':.65}.get(q.position,0));eff[q.side][1]+=w*({'def':1,'gk':1,'mid':.35}.get(q.position,0))
        h,b=original['expected_goals'];cap=lambda v:min(.45,v)
        p=matrix([h*math.exp(-cap(eff['home'][0])+cap(eff['away'][1])),b*math.exp(-cap(eff['away'][0])+cap(eff['home'][1]))]);
    result=summarize(p)
    def team(t):
        g=history(st,t);return {'name':t,'elo':round(st['elo'].get(t,1500),1),'recent':[{'date':str(r[0]),'gf':r[1],'ga':r[2],'venue':r[3],'opponent':r[4]} for r in reversed(g[-10:])],'trend':[{'date':str(r[0]),'elo':round(r[1],1)} for r in st['trends'].get(t,[])[-20:]],'rest_days':(d-g[-1][0]).days if g else None,'matches_14d':sum(0<(d-r[0]).days<=14 for r in g)}
    out={'league':req.league,'home':team(req.home),'away':team(req.away),'match_date':str(d),'data_end':report['data_end'],'model':chosen,'prediction':result,'baseline':original,'scenario':bool(req.absences),'models':{n:summarize(q) for n,q in ps.items()},'report':report,'saved':False,'warning':'日期及對戰由使用者指定，未核對官方賽程；歷史資料可能延遲。傷兵情境為未校準的獨立 Poisson 模擬。'}
    if req.save:
        if req.absences:raise HTTPException(400,'只保存基準模型預測，以免混合不同傷兵假設')
        # Only future calendar days; a date-only fixture has no verified kickoff time.
        if d<=date.today():raise HTTPException(400,'只有明日或更晚的預測可存為賽前紀錄')
        with db() as con:
            try:
                con.execute('INSERT INTO predictions(league,home,away,match_date,created,model,score,payload) VALUES(?,?,?,?,?,?,?,?)',(req.league,req.home,req.away,str(d),datetime.now(timezone.utc).isoformat(),chosen,result['score'],json.dumps(result)));out['saved']=True
            except sqlite3.IntegrityError:raise HTTPException(409,'已有相同對戰與模型的紀錄，不覆寫原始預測')
    return out
@app.get('/api/records')
def records():
    with db() as con: rows=[dict(r) for r in con.execute('SELECT * FROM predictions ORDER BY id DESC LIMIT 500')]
    by_league={};settled=correct=exact=top5=0
    for r in rows:
        try:
            if r['league'] not in by_league:by_league[r['league']]={(str(d),h,a):(hg,ag) for d,h,a,hg,ag in model(r['league'])['rows']}
            actual=by_league[r['league']].get((r['match_date'],r['home'],r['away']))
        except HTTPException:actual=None
        p=json.loads(r.pop('payload'));r['actual']=f'{actual[0]} : {actual[1]}' if actual else None;r['status']='已核對' if actual else '尚未找到對應賽果'
        if actual:
            settled+=1;exact+=r['score']==r['actual'];top5+=r['actual'] in [s['score'] for s in p['top_scores']];correct+=int(np.argmax([p['home_win'],p['draw'],p['away_win']])==(0 if actual[0]>actual[1] else 1 if actual[0]==actual[1] else 2))
    return {'records':rows,'settled':settled,'exact':exact/settled if settled else None,'top5':top5/settled if settled else None,'outcome':correct/settled if settled else None,'note':'只核對同聯賽、日期與完全相同主客隊名稱的已完賽資料；改期需人工確認。統計最多最近 500 筆。'}
app.mount('/',StaticFiles(directory=ROOT/'static',html=True),name='site')
