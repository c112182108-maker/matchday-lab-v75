"""Chronological football research pipeline. Never uses the result of the match being predicted."""
from __future__ import annotations
import csv, math, json, argparse, os, tempfile
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from pathlib import Path
import numpy as np
from scipy.optimize import minimize
from scipy.special import gammaln
import joblib
import httpx

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'; MODELS=ROOT/'models'
LEAGUES={'EPL':('E0','英超'),'LaLiga':('SP1','西甲'),'SerieA':('I1','義甲'),'Bundesliga':('D1','德甲'),'Ligue1':('F1','法甲'),'UCL':(None,'歐冠（自備 CSV）')}
FEATURES=['home_elo','away_elo','home_gf','home_ga','away_gf','away_ga','home_ppg','away_ppg','home_venue_gf','home_venue_ga','away_venue_gf','away_venue_ga','home_rest','away_rest','home_14d','away_14d','home_n','away_n']

def parse_date(s):
    for fmt in ('%d/%m/%Y','%d/%m/%y','%Y-%m-%d'):
        try: return datetime.strptime(s.strip(),fmt).date()
        except ValueError: pass
    raise ValueError('bad date: '+str(s))

def download(leagues,years):
    with httpx.Client(timeout=25,follow_redirects=True) as client:
        for league in leagues:
            code=LEAGUES[league][0]
            if not code: continue
            folder=DATA/league; folder.mkdir(parents=True,exist_ok=True)
            for y in years:
                tag=f'{y%100:02d}{(y+1)%100:02d}'; dest=folder/f'{tag}.csv'
                try:
                    r=client.get(f'https://www.football-data.co.uk/mmz4281/{tag}/{code}.csv'); r.raise_for_status()
                    lines=r.content.decode('utf-8-sig',errors='replace').splitlines()
                    if not {'Date','HomeTeam','AwayTeam','FTHG','FTAG'}.issubset(next(csv.reader(lines),[])): raise ValueError('CSV header invalid')
                    tmp=dest.with_suffix('.tmp');tmp.write_bytes(r.content);tmp.replace(dest)
                    print(f'{league} {tag}: OK',flush=True)
                except Exception as e: print(f'{league} {tag}: failed ({e}); existing file kept',flush=True)

def read_matches(league):
    rows={}; rejected=0; conflicts=set()
    for f in sorted((DATA/league).glob('*.csv')):
        with f.open(encoding='utf-8-sig',errors='replace',newline='') as stream:
            for r in csv.DictReader(stream):
                if not all(r.get(k) not in ('',None) for k in ('Date','HomeTeam','AwayTeam','FTHG','FTAG')): continue
                try:
                    d=parse_date(r['Date']); h=r['HomeTeam'].strip(); a=r['AwayTeam'].strip(); hg=int(r['FTHG']);ag=int(r['FTAG'])
                    if not h or not a or h==a or min(hg,ag)<0 or d>=date.today(): raise ValueError('invalid or not yet final day')
                    key=(d,h,a); val=(d,h,a,hg,ag)
                    if key in rows and rows[key]!=val: conflicts.add(key)
                    rows[key]=val
                except (ValueError,TypeError,KeyError): rejected+=1
    if conflicts: raise ValueError(f'{league}: {len(conflicts)} conflicting results; resolve CSV before training')
    return sorted(rows.values()),rejected

def new_state(): return {'elo':{},'games':{},'trends':{}}
def history(st,t): return st['games'].get(t,[])
def features(st,h,a,d):
    def profile(t,venue):
        games=[g for g in history(st,t) if g[0]<d]; last=games[-10:]; specific=[g for g in games if g[3]==venue][-10:]
        def rate(gs,i,base=1.35): return (sum(g[i] for g in gs)+3*base)/(len(gs)+3)
        rest=min(30,(d-games[-1][0]).days) if games else 7
        return [st['elo'].get(t,1500),rate(last,1),rate(last,2),(sum(3 if g[1]>g[2] else 1 if g[1]==g[2] else 0 for g in last)+4.05)/(len(last)+3),rate(specific,1),rate(specific,2),rest,sum((d-g[0]).days<=14 for g in games),len(last)]
    H,A=profile(h,'H'),profile(a,'A')
    return np.array([H[0],A[0],H[1],H[2],A[1],A[2],H[3],A[3],H[4],H[5],A[4],A[5],H[6],A[6],H[7],A[7],H[8],A[8]],dtype=float)
def update(st,row):
    d,h,a,hg,ag=row; rh=st['elo'].get(h,1500);ra=st['elo'].get(a,1500)
    e=1/(1+10**((ra-rh-55)/400)); actual=1 if hg>ag else .5 if hg==ag else 0; delta=20*(actual-e)
    st['elo'][h]=rh+delta; st['elo'][a]=ra-delta
    for t,other,gf,ga,v in [(h,a,hg,ag,'H'),(a,h,ag,hg,'A')]:
        st['games'].setdefault(t,[]).append((d,gf,ga,v,other));st['trends'].setdefault(t,[]).append((d,st['elo'][t]))
def dataset(rows):
    st=new_state(); X=[]; Y=[]; dates=[]; i=0
    while i<len(rows):
        d=rows[i][0];j=i
        while j<len(rows) and rows[j][0]==d: j+=1
        # Same-day games are all predicted before any same-day results are added.
        for row in rows[i:j]:
            _,h,a,hg,ag=row
            x=features(st,h,a,d)
            if min(x[-2:])>=5: X.append(x);Y.append((hg,ag));dates.append(d)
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
def fit_dc(X,Y):
    l=base(X); yh,ya=Y.T
    def loss(p):
        lam=np.clip(l*np.exp(p[:2]),.15,5); h,a=lam.T;r=dc_rho(lam,p[2]); tau=dc_tau(h,a,r,yh,ya)
        return float(np.mean(np.sum(lam-Y*np.log(lam)+gammaln(Y+1),axis=1)-np.log(tau)))
    fit=minimize(loss,[0.,0.,0.],method='L-BFGS-B',bounds=[(-.7,.7),(-.7,.7),(-.25,.25)])
    if not fit.success: raise RuntimeError('Dixon-Coles optimization failed: '+fit.message)
    return fit.x

def matrix(lam,rho=0):
    h,a=map(float,np.clip(lam,.15,5)); k=np.arange(24)
    hp=np.exp(-h+k*np.log(h)-gammaln(k+1));ap=np.exp(-a+k*np.log(a)-gammaln(k+1));p=np.outer(hp,ap)
    r=float(dc_rho(np.array([[h,a]]),rho)[0]);p[0,0]*=1-h*a*r;p[0,1]*=1+h*r;p[1,0]*=1+a*r;p[1,1]*=1-r
    return p/p.sum()
def predict_lambdas(models,X):
    X=np.atleast_2d(X); b=base(X); out={'Poisson':(b,0.)}
    if 'Dixon-Coles' in models:
        p=models['Dixon-Coles'];out['Dixon-Coles']=(np.clip(b*np.exp(p[:2]),.15,5),float(p[2]))
    for name in ('XGBoost','LightGBM'):
        if name in models: out[name]=(np.clip(np.column_stack([m.predict(X) for m in models[name]]),.15,5),0.)
    return out

def distributions(models,X):
    return {n:np.array([matrix(l,r) for l in ls]) for n,(ls,r) in predict_lambdas(models,X).items()}
def summarize(p):
    flat=p.ravel(); ids=np.argsort(flat)[::-1][:5];top=[{'score':f'{i//p.shape[1]} : {i%p.shape[1]}','probability':float(flat[i])} for i in ids]
    return {'home_win':float(np.tril(p,-1).sum()),'draw':float(np.trace(p)),'away_win':float(np.triu(p,1).sum()),'top_scores':top,'score':top[0]['score'],'expected_goals':[float((p*np.arange(len(p))[:,None]).sum()),float((p*np.arange(len(p))[None,:]).sum())],'heatmap':p[:6,:6].tolist()}
def metrics(P,Y):
    losses=[]; wl=[];exact=top5=outcome=0
    for p,(h,a) in zip(P,Y):
        s=summarize(p); scores=[x['score'] for x in s['top_scores']];actual=f'{h} : {a}';w=0 if h>a else 1 if h==a else 2
        wdl=[s['home_win'],s['draw'],s['away_win']];outcome+=int(np.argmax(wdl)==w);exact+=int(scores[0]==actual);top5+=int(actual in scores)
        losses.append(-math.log(max(1e-12,p[h,a] if h<len(p) and a<len(p) else 0)));wl.append(-math.log(max(1e-12,wdl[w])))
    n=len(Y);return {'n':n,'outcome':outcome/n,'exact':exact/n,'top5':top5/n,'score_log_loss':float(np.mean(losses)),'wdl_log_loss':float(np.mean(wl))}

def fit_models(X,Y):
    from xgboost import XGBRegressor
    from lightgbm import LGBMRegressor
    models={'Dixon-Coles':fit_dc(X,Y)}
    for name,cls,opts in [('XGBoost',XGBRegressor,dict(objective='count:poisson',n_estimators=160,max_depth=3,learning_rate=.045,n_jobs=2,random_state=42)),('LightGBM',LGBMRegressor,dict(objective='poisson',n_estimators=160,num_leaves=15,learning_rate=.045,n_jobs=2,random_state=42,verbosity=-1))]:
        pair=[]
        for col in range(2):
            m=cls(**opts);m.fit(X,Y[:,col]);pair.append(m)
        models[name]=pair
    return models

def train(league):
    rows,rejected=read_matches(league); X,Y,dates,st=dataset(rows)
    if len(X)<300: raise ValueError(f'{league}: require at least 300 eligible real matches; got {len(X)}')
    unique=sorted(set(dates));cut1=unique[int(len(unique)*.70)];cut2=unique[int(len(unique)*.85)]
    tr=dates<cut1;va=(dates>=cut1)&(dates<cut2);te=dates>=cut2
    if min(tr.sum(),va.sum(),te.sum())<30: raise ValueError('not enough chronological split samples')
    models=fit_models(X[tr],Y[tr]); pv=distributions(models,X[va]); pt=distributions(models,X[te]); names=list(pv)
    pv['Ensemble']=np.mean([pv[n] for n in names],axis=0);pt['Ensemble']=np.mean([pt[n] for n in names],axis=0)
    val={n:metrics(p,Y[va]) for n,p in pv.items()};chosen=min(val,key=lambda n:val[n]['score_log_loss']);test={n:metrics(p,Y[te]) for n,p in pt.items()}
    # Keep evaluation separate from refit for future predictions.
    live=fit_models(X,Y); latest=rows[-1][0]; active=sorted({t for d,h,a,*_ in rows if d>=latest-timedelta(days=180) for t in (h,a)})
    report={'league':league,'matches':len(rows),'eligible':len(X),'rejected':rejected,'data_start':str(rows[0][0]),'data_end':str(latest),'train_n':int(tr.sum()),'validation_n':int(va.sum()),'test_n':int(te.sum()),'validation_start':str(cut1),'test_start':str(cut2),'selected':chosen,'validation':val,'test':test,'selection_metric':'validation score log loss','source':'Football-Data CSV / locally supplied CSV','features':FEATURES}
    artifact={'version':'7.5.0','models':live,'state':st,'report':report,'teams':active,'rows':rows}
    MODELS.mkdir(parents=True,exist_ok=True);dest=MODELS/f'{league}.joblib';tmp=dest.with_suffix('.tmp');joblib.dump(artifact,tmp,compress=3);tmp.replace(dest)
    (MODELS/f'{league}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8'); print(json.dumps(report,ensure_ascii=False),flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['download','train','all']);p.add_argument('--league',choices=['all',*LEAGUES],default='all');p.add_argument('--years',type=int,default=8);args=p.parse_args()
    today=date.today(); current=today.year-(today.month<7); leagues=list(LEAGUES) if args.league=='all' else [args.league]
    if args.command in ('download','all'): download(leagues,range(current-args.years+1,current+1))
    if args.command in ('train','all'):
        failed=[]
        for l in leagues:
            try: train(l)
            except Exception as e: failed.append(l);print(f'{l}: not trained: {e}',flush=True)
        if failed: print('Not trained: '+', '.join(failed),flush=True)
        if len(failed)==len(leagues): raise SystemExit(1)
if __name__=='__main__':main()
