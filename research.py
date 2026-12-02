"""Chronological football research pipeline. Never uses the result of the match being predicted."""
from __future__ import annotations
import csv, json, argparse, os, tempfile
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
from scipy.optimize import minimize
from scipy.special import gammaln, softmax
import joblib
from history_data import LEAGUES, atomic_write, club_key, club_name, download, valid_score
from openliga import overlay as overlay_openliga
from wiki_results import overlay as overlay_wikimedia

ROOT=Path(__file__).resolve().parent
DATA=Path(os.getenv('MATCHDAY_DATA_DIR', ROOT/'data'))
MODELS=Path(os.getenv('MATCHDAY_MODEL_DIR', ROOT/'models'))
VERSION='7.5.9'
TIMEZONE=ZoneInfo(os.getenv('MATCHDAY_TIMEZONE', 'Asia/Taipei'))
FEATURES=['home_elo','away_elo','home_gf','home_ga','away_gf','away_ga','home_ppg','away_ppg','home_venue_gf','home_venue_ga','away_venue_gf','away_venue_ga','home_rest','away_rest','home_14d','away_14d','home_n','away_n']

def parse_date(s):
    for fmt in ('%d/%m/%Y','%d/%m/%y','%Y-%m-%d'):
        try: return datetime.strptime(s.strip(),fmt).date()
        except ValueError: pass
    raise ValueError('bad date: '+str(s))

def read_competition(league, as_of, first_year=None, include_local=False):
    folder = DATA / league
    rows, pending, names, sources = {}, set(), {}, []
    rejected = 0

    def add(d, home, away, score):
        nonlocal rejected
        h, a = club_key(home), club_key(away)
        if not h or not a or h == a:
            rejected += 1
            return
        names[h], names[a] = club_name(home), club_name(away)
        key = d, h, a
        if score is None or d >= as_of:
            if d >= as_of:
                pending.add(key)
            return
        if not valid_score(score):
            rejected += 1
            return
        score = tuple(score)
        if key in rows and rows[key] != score:
            raise ValueError(f'{league}: conflicting final scores for {key}')
        rows[key] = score

    for path in sorted(folder.glob('[0-9][0-9][0-9][0-9].json')):
        year = int(path.stem)
        if first_year is not None and year < first_year:
            continue
        if year > as_of.year - (as_of.month < 7):
            continue
        snapshot = json.loads(path.read_text(encoding='utf-8'))
        missing = 0
        for d, home, away, score in snapshot['matches']:
            match_date = date.fromisoformat(d)
            missing += score is None and match_date < as_of
            add(match_date, home, away, score)
        sources.append({'season': year, 'url': snapshot['source'], 'sha256': snapshot['raw_sha256'],
                        'license': snapshot['license'], 'unscored_past_fixtures': missing,
                        'supplements': snapshot.get('supplements', [])})

    columns = ('Date', 'HomeTeam', 'AwayTeam', 'FTHG', 'FTAG')
    if include_local:
        for path in sorted(folder.glob('*.csv')):
            with path.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.DictReader(stream)
                if not set(columns).issubset(reader.fieldnames or []):
                    raise ValueError(f'{path}: missing required CSV fields')
                for row in reader:
                    try:
                        d = parse_date(row['Date'])
                        score = ((int(row['FTHG']), int(row['FTAG']))
                                 if row['FTHG'] or row['FTAG'] else None)
                        if not isinstance(row['HomeTeam'], str) or not isinstance(row['AwayTeam'], str):
                            raise ValueError('missing team')
                    except (ValueError, AttributeError, TypeError):
                        rejected += 1
                        continue
                    if first_year is None or d >= date(first_year, 7, 1):
                        add(d, row['HomeTeam'], row['AwayTeam'], score)
            sources.append({'file': path.name, 'license': 'operator-authorized CSV'})

    return {
        'rows': [(d, names[h], names[a], *rows[d, h, a]) for d, h, a in sorted(rows)],
        'fixtures': [(d, names[h], names[a]) for d, h, a in sorted(pending)],
        'rejected': rejected, 'sources': sources,
    }


def calendar_from(competitions):
    dates = defaultdict(set)
    for matches in competitions.values():
        for d, h, a, *_ in matches['rows']:
            dates[club_key(h)].add(d)
            dates[club_key(a)].add(d)
    return {team: sorted(days) for team, days in dates.items()}

def new_state(): return {'elo':{},'games':{},'trends':{},'calendar':{}}
def history(st,t): return st['games'].get(t,[])

def congestion(st, team, d):
    dates = st['calendar'].get(club_key(team)) or [g[0] for g in history(st, team)]
    previous = bisect_left(dates, d)
    return ((d-dates[previous-1]).days if previous else None,
            previous-bisect_left(dates, d-timedelta(days=14)))

def features(st,h,a,d):
    def profile(t,venue):
        games=[g for g in history(st,t) if g[0]<d]; last=games[-10:]; specific=[g for g in games if g[3]==venue][-10:]
        def rate(gs,i,base=1.35): return (sum(g[i] for g in gs)+3*base)/(len(gs)+3)
        rest, matches_14d = congestion(st, t, d)
        return [st['elo'].get(t,1500),rate(last,1),rate(last,2),(sum(3 if g[1]>g[2] else 1 if g[1]==g[2] else 0 for g in last)+4.05)/(len(last)+3),rate(specific,1),rate(specific,2),min(30,rest) if rest is not None else 7,matches_14d,len(last)]
    H,A=profile(h,'H'),profile(a,'A')
    return np.array([H[0],A[0],H[1],H[2],A[1],A[2],H[3],A[3],H[4],H[5],A[4],A[5],H[6],A[6],H[7],A[7],H[8],A[8]],dtype=float)
def update(st,row):
    d,h,a,hg,ag=row; rh=st['elo'].get(h,1500);ra=st['elo'].get(a,1500)
    e=1/(1+10**((ra-rh-55)/400)); actual=1 if hg>ag else .5 if hg==ag else 0; delta=20*(actual-e)
    st['elo'][h]=rh+delta; st['elo'][a]=ra-delta
    for t,other,gf,ga,v in [(h,a,hg,ag,'H'),(a,h,ag,hg,'A')]:
        st['games'].setdefault(t,[]).append((d,gf,ga,v,other));st['trends'].setdefault(t,[]).append((d,st['elo'][t]))
def dataset(rows, calendar=None, min_history=5):
    st=new_state(); st['calendar']=calendar or {}; X=[]; Y=[]; dates=[]; i=0
    while i<len(rows):
        d=rows[i][0];j=i
        while j<len(rows) and rows[j][0]==d: j+=1
        # Same-day games are all predicted before any same-day results are added.
        for row in rows[i:j]:
            _,h,a,hg,ag=row
            x=features(st,h,a,d)
            if min(x[-2:])>=min_history: X.append(x);Y.append((hg,ag));dates.append(d)
        for row in rows[i:j]: update(st,row)
        i=j
    return np.asarray(X),np.asarray(Y),np.asarray(dates),st

def base(X):
    X=np.atleast_2d(X); d=np.clip((X[:,0]-X[:,1])/400,-1.2,1.2)
    h=(.65*X[:,2]+.35*X[:,8])*(.65*X[:,5]+.35*X[:,11])/1.35*1.10*np.exp(.28*d)
    a=(.65*X[:,4]+.35*X[:,10])*(.65*X[:,3]+.35*X[:,9])/1.35/1.10*np.exp(-.28*d)
    return np.clip(np.column_stack([h,a]),.15,5)
def dc_rho(lam,rho):
    h,a=np.asarray(lam).T
    return np.clip(rho,np.maximum(-.95/h,-.95/a),np.minimum(.95,.95/(h*a)))
def dc_tau(h,a,rho,yh,ya):
    return np.select([(yh==0)&(ya==0),(yh==0)&(ya==1),(yh==1)&(ya==0),(yh==1)&(ya==1)],[1-h*a*rho,1+h*rho,1+a*rho,1-rho],default=1.)
def fit_goal_scales(X,Y,correlated):
    l=base(X); yh,ya=Y.T
    def loss(p):
        lam=np.clip(l*np.exp(p[:2]),.15,5); h,a=lam.T;r=dc_rho(lam,p[2] if correlated else 0); tau=dc_tau(h,a,r,yh,ya)
        return float(np.mean(np.sum(lam-Y*np.log(lam)+gammaln(Y+1),axis=1)-np.log(tau)))
    bounds=[(-.7,.7),(-.7,.7)]+([(-.25,.25)] if correlated else [])
    fit=minimize(loss,np.zeros(len(bounds)),method='L-BFGS-B',bounds=bounds)
    if not fit.success: raise RuntimeError('goal model optimization failed: '+fit.message)
    return fit.x

GOALS=np.arange(24)
LOG_FACTORIAL=gammaln(GOALS+1)
OUTCOME=np.where(GOALS[:,None]>GOALS,0,np.where(GOALS[:,None]==GOALS,1,2))
OUTCOME_MASKS=[OUTCOME==k for k in range(3)]


def score_matrices(lams,rho=0):
    lams=np.clip(np.atleast_2d(lams),.15,5)
    probs=np.exp(-lams[...,None]+GOALS*np.log(lams[...,None])-LOG_FACTORIAL)
    p=probs[:,0,:,None]*probs[:,1,None,:]
    h,a=lams.T
    r=dc_rho(lams,rho)
    p[:,0,0]*=1-h*a*r
    p[:,0,1]*=1+h*r
    p[:,1,0]*=1+a*r
    p[:,1,1]*=1-r
    return p/p.sum(axis=(1,2),keepdims=True)


def matrix(lam,rho=0):
    return score_matrices(lam,rho)[0]


def outcomes(p):
    return np.stack([p[..., mask].sum(axis=-1) for mask in OUTCOME_MASKS], axis=-1)


def elo_logits(params, X):
    home, slope, draw = params
    delta = home + slope*(X[:,0]-X[:,1])/400
    return np.column_stack([delta, np.full(len(X), draw), -delta])


def fit_elo(X, Y):
    target = np.where(Y[:,0]>Y[:,1], 0, np.where(Y[:,0]==Y[:,1], 1, 2))
    idx = np.arange(len(Y))

    def loss(params):
        return -np.log(softmax(elo_logits(params, X), axis=1)[idx, target]).mean()

    fit = minimize(loss, [0.15, 1, 0], bounds=[(-2,2), (0,5), (-3,3)], method='L-BFGS-B')
    if not fit.success:
        raise RuntimeError('Elo outcome calibration failed: '+fit.message)
    return fit.x, Y.mean(axis=0)


def predict_lambdas(models,X):
    X=np.atleast_2d(X); b=base(X); out={'Poisson':(b*np.exp(models['Poisson']),0.)}
    if 'Dixon-Coles' in models:
        p=models['Dixon-Coles'];out['Dixon-Coles']=(np.clip(b*np.exp(p[:2]),.15,5),float(p[2]))
    for name in ('XGBoost','LightGBM'):
        if name in models:
            out[name]=(np.column_stack([m.booster_.predict(X, num_threads=1) if name=='LightGBM' else m.predict(X)
                                        for m in models[name]]),0.)
    return out

def distributions(models,X):
    X=np.atleast_2d(X)
    out={n:score_matrices(ls,r) for n,(ls,r) in predict_lambdas(models,X).items()}
    params, mean_goals=models['Elo']
    prior=matrix(mean_goals)
    wdl=softmax(elo_logits(params,X),axis=1)
    # Elo determines W/D/L; use the training-only Poisson profile within each outcome.
    out['Elo']=prior[None,:,:]*(wdl/outcomes(prior))[:,OUTCOME]
    ensemble=np.zeros_like(out['Elo'])
    for p in out.values():
        ensemble+=p/len(out)
    out['Ensemble']=ensemble
    return out


def ranked_scores(p):
    return np.argsort(-p.reshape(*p.shape[:-2], -1), axis=-1, kind='stable')[..., :5]


def summarize(p):
    flat=p.ravel(); ids=ranked_scores(p);top=[{'score':f'{i//p.shape[1]} : {i%p.shape[1]}','probability':float(flat[i])} for i in ids]
    h,d,a=map(float,outcomes(p))
    # Keep the legacy score and top-five ranking for historical exact-score evaluation.
    # Select a display score from the entire distribution, not the truncated heatmap/top five.
    # Ties use the existing outcome order (home, draw, away) and row-major score order.
    outcome_index = int(np.argmax([h, d, a]))
    candidates = np.flatnonzero(OUTCOME_MASKS[outcome_index].ravel())
    primary_id = int(candidates[np.argmax(flat[candidates])])
    primary = {'score': f'{primary_id//p.shape[1]} : {primary_id%p.shape[1]}',
               'probability': float(flat[primary_id])}
    return {'home_win':h,'draw':d,'away_win':a,'top_scores':top,'score':top[0]['score'],
            'primary_outcome': ('home_win', 'draw', 'away_win')[outcome_index],
            'primary_score': primary['score'], 'primary_score_probability': primary['probability'],
            'global_best_score': top[0]['score'], 'global_best_score_probability': top[0]['probability'],
            'expected_goals':[float((p*GOALS[:,None]).sum()),float((p*GOALS).sum())],'heatmap':p[:6,:6].tolist()}
def metrics(P,Y):
    h,a=Y.T
    w=np.where(h>a,0,np.where(h==a,1,2))
    wdl=outcomes(P)
    top=ranked_scores(P)
    n=len(GOALS)
    valid=(h<n)&(a<n)
    actual=np.where(valid,h*n+a,-1)
    mass=np.zeros(len(Y))
    mass[valid]=P[np.flatnonzero(valid),h[valid],a[valid]]
    def log_loss(prob): return float(-np.log(np.maximum(1e-12,prob)).mean())
    return {'n':len(Y),'outcome':float((wdl.argmax(axis=1)==w).mean()),
            'exact':float((top[:,0]==actual).mean()),'top5':float((top==actual[:,None]).any(axis=1).mean()),
            'score_log_loss':log_loss(mass),'wdl_log_loss':log_loss(wdl[np.arange(len(Y)),w])}

def fit_models(X,Y):
    from xgboost import XGBRegressor
    from lightgbm import LGBMRegressor
    models={'Poisson':fit_goal_scales(X,Y,False),'Dixon-Coles':fit_goal_scales(X,Y,True),'Elo':fit_elo(X,Y)}
    for name,cls,opts in [('XGBoost',XGBRegressor,dict(objective='count:poisson',n_estimators=160,max_depth=3,learning_rate=.045,n_jobs=2,random_state=42)),('LightGBM',LGBMRegressor,dict(objective='poisson',n_estimators=160,num_leaves=15,learning_rate=.045,n_jobs=2,random_state=42,verbosity=-1))]:
        pair=[]
        for col in range(2):
            m=cls(**opts);m.fit(X,Y[:,col]);pair.append(m)
        models[name]=pair
    return models

def train(league, as_of=None, competitions=None, *, quiet=False, serving_competitions=None):
    as_of=as_of or datetime.now(TIMEZONE).date()
    if competitions is None:
        competitions={l:read_competition(l,as_of) for l in LEAGUES}
    selected_data=competitions[league]
    rows=selected_data['rows']
    min_history=3 if league=='UCL' else 5
    evaluation_calendar=calendar_from(competitions)
    X,Y,dates,st=dataset(rows,evaluation_calendar,min_history)
    if len(X)<300: raise ValueError(f'{league}: require at least 300 eligible real matches; got {len(X)}')
    unique=sorted(set(dates));cut1=unique[int(len(unique)*.70)];cut2=unique[int(len(unique)*.85)]
    tr=dates<cut1;va=(dates>=cut1)&(dates<cut2);te=dates>=cut2
    if min(tr.sum(),va.sum(),te.sum())<30: raise ValueError('not enough chronological split samples')
    models=fit_models(X[tr],Y[tr]); pv=distributions(models,X[va])
    val={n:metrics(p,Y[va]) for n,p in pv.items()};chosen=min(val,key=lambda n:val[n]['score_log_loss'])
    del pv
    test={n:metrics(p,Y[te]) for n,p in distributions(models,X[te]).items()}
    # Supplemental data can influence serving models only after selection and testing.
    serving_competitions=serving_competitions or competitions
    serving_data=serving_competitions[league]
    serving_rows=serving_data['rows']
    serving_calendar=calendar_from(serving_competitions)
    if serving_rows != rows or serving_calendar != evaluation_calendar:
        live_X,live_Y,_,st=dataset(serving_rows,serving_calendar,min_history)
    else:
        live_X,live_Y=X,Y
    live=fit_models(live_X,live_Y)
    latest=serving_rows[-1][0]
    fixtures=serving_data['fixtures']
    current=as_of.year-(as_of.month<7)
    current_start=date(current,7,1)
    current_teams={t for d,h,a,*_ in [*serving_rows,*fixtures] if d>=current_start for t in (h,a)}
    latest_season_start=date(latest.year-(latest.month<7),7,1)
    active=sorted(current_teams or {t for d,h,a,*_ in serving_rows if d>=latest_season_start for t in (h,a)})
    # Keep only this competition's team calendars in the serving artifact.
    st['calendar']={k:v for k,v in st['calendar'].items() if k in {club_key(t) for t in st['games']}}
    report={'version':VERSION,'league':league,'matches':len(rows),'eligible':len(X),'rejected':selected_data['rejected'],
            'data_start':str(rows[0][0]),'data_end':str(rows[-1][0]),'as_of':str(as_of),'min_history':min_history,
            'serving_data_end':str(latest),'serving_matches':len(serving_rows),'live_source':serving_data.get('live_source'),
            'train_n':int(tr.sum()),'validation_n':int(va.sum()),'test_n':int(te.sum()),
            'validation_start':str(cut1),'test_start':str(cut2),'selected':chosen,'validation':val,'test':test,
            'selection_metric':'validation score log loss','sources':selected_data['sources'],
            'calendar_coverage':{l:str(c['rows'][-1][0]) for l,c in competitions.items() if c['rows']},
            'serving_calendar_coverage':{l:str(c['rows'][-1][0]) for l,c in serving_competitions.items() if c['rows']},'features':FEATURES}
    artifact={'version':VERSION,'models':live,'state':st,'report':report,'teams':active,'rows':serving_rows,'fixtures':fixtures}
    MODELS.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=MODELS,delete=False) as stream:
        tmp=Path(stream.name)
    try:
        joblib.dump(artifact,tmp,compress=3)
        tmp.replace(MODELS/f'{league}.joblib')
    finally:
        tmp.unlink(missing_ok=True)
    # Store the same reconciled serving results as a small independent table input.
    # The records directory may be replaced by a test/production storage volume.
    table_snapshot={'teams':active,'data_end':str(latest),
                    'rows':[[d.isoformat(),h,a,hg,ag] for d,h,a,hg,ag in serving_rows if d>=current_start]}
    atomic_write(MODELS/f'{league}.standings.json',json.dumps(table_snapshot,ensure_ascii=False).encode())
    atomic_write(MODELS/f'{league}.json',json.dumps(report,ensure_ascii=False,indent=2).encode())
    if not quiet:
        print(f'{league}: {len(serving_rows)} serving matches through {latest}; selected {chosen} using validation ({int(te.sum())} test matches)',flush=True)

def main():
    today=datetime.now(TIMEZONE).date()
    p=argparse.ArgumentParser();p.add_argument('command',choices=['download','train','all']);p.add_argument('--league',choices=['all',*LEAGUES],default='all')
    p.add_argument('--years',type=int,choices=range(5,11),default=8,help='completed seasons plus available current-season results')
    p.add_argument('--as-of',type=date.fromisoformat,default=today,help='exclude this day and later from all features and results')
    p.add_argument('--include-local',action='store_true',help='include operator-authorized CSVs')
    p.add_argument('--baseline-only',action='store_true',help='build without supplemental serving-season caches')
    args=p.parse_args()
    current=args.as_of.year-(args.as_of.month<7)
    leagues=list(LEAGUES) if args.league=='all' else [args.league]
    if args.as_of>today: p.error('--as-of cannot be in the future')
    if args.command in ('download','all'):
        try:
            download(DATA,leagues,args.years,args.as_of)
        except ValueError as exc:
            p.exit(1,f'{exc}\n')
    if args.command in ('train','all'):
        failed=[]
        competitions={c:read_competition(c,args.as_of,current-args.years,args.include_local) for c in LEAGUES}
        try:
            serving=competitions if args.baseline_only else {
                c:overlay_wikimedia(overlay_openliga(data,c,args.as_of),c,args.as_of) for c,data in competitions.items()
            }
        except (ValueError, OSError, KeyError) as exc:
            p.exit(1,f'{exc}\n')
        for l in leagues:
            try:
                train(l,args.as_of,competitions,serving_competitions=serving)
            except (ValueError, OSError, RuntimeError) as e:
                failed.append(l);print(f'{l}: not trained: {e}',flush=True)
        if failed: print('Not trained: '+', '.join(failed),flush=True)
        if failed: raise SystemExit(1)
if __name__=='__main__':main()
