"""Synthetic fixture only: exercises full training/API flow without publishing artificial accuracy."""
import sys, tempfile, csv, itertools
from pathlib import Path
from datetime import date, timedelta
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import research, app
from fastapi.testclient import TestClient

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);research.DATA=root/'data';research.MODELS=root/'models';app.MODELS=research.MODELS;app.DB=root/'records.sqlite3';app.cached.cache_clear()
        folder=research.DATA/'EPL';folder.mkdir(parents=True)
        rng=np.random.default_rng(42);teams=[f'Test team {i}' for i in range(8)]
        pairs=list(itertools.permutations(teams,2));start=date.today()-timedelta(days=180)
        with (folder/'fixture.csv').open('w',newline='') as f:
            w=csv.writer(f);w.writerow(['Date','HomeTeam','AwayTeam','FTHG','FTAG'])
            for i in range(720):
                h,a=pairs[i%len(pairs)];d=start+timedelta(days=i//5);w.writerow([d,h,a,int(rng.poisson(1.5)),int(rng.poisson(1.1))])
        # stdout includes synthetic metrics only locally; never distribute them as performance claims.
        research.train('EPL')
        c=TestClient(app.app)
        assert c.get('/').status_code==200
        assert c.get('/api/health').json()['trained']==['EPL']
        assert c.get('/api/teams?league=EPL').status_code==200
        report=c.get('/api/backtest?league=EPL').json();assert len(report['test'])==5
        payload={'league':'EPL','home':teams[0],'away':teams[1],'match_date':str(date.today()+timedelta(days=1)),'save':True}
        r=c.post('/api/predict',json=payload);assert r.status_code==200,r.text
        v=r.json();assert abs(sum(v['prediction'][k] for k in ['home_win','draw','away_win'])-1)<1e-9;assert len(v['models'])==5 and v['saved']
        assert c.post('/api/predict',json=payload).status_code==409
        payload['save']=False;payload['absences']=[{'name':'Test player','side':'home','position':'attack','importance':.18,'availability':1}]
        v=c.post('/api/predict',json=payload).json();assert v['scenario'] and v['prediction']['expected_goals'][0]<v['baseline']['expected_goals'][0]
        assert len(c.get('/api/records').json()['records'])==1
        assert c.get('/api/teams?league=UCL').status_code==503
        # Same-day games cannot leak each other's results into features.
        d=date.today()-timedelta(days=1);st=research.new_state(); x=research.features(st,'A','B',d);assert x[-2]==0
        print('SMOKE TEST PASSED: training, all 5 distributions, API, scenario, records, missing-model handling')
if __name__=='__main__':main()
