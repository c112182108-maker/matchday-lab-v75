"""Frozen 2026/27 historical replay. Never reads or writes personal predictions."""
from datetime import date
from itertools import groupby
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import openliga
import wiki_results
import research as r

START = date(2026, 7, 1)
STOP = date(2026, 12, 22)  # exclusive, stadium date
FILE = r.MODELS / "replay-20261221.json"
LABELS = ["主勝", "和局", "客勝"]


def load_results(league, folder):
    base = r.read_competition(league, STOP, 2018)
    if league in openliga.LEAGUES:
        openliga.refresh([league], 2026, folder)
        return openliga.overlay(base, league, STOP, folder)
    feed = wiki_results.fetch(league, STOP)
    path = folder / "2026" / (league + ".json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(feed), encoding="utf8")
    return wiki_results.overlay(base, league, STOP, folder)


def replay(league, data, calendar):
    history = [row for row in data["rows"] if row[0] < START]
    season = sorted(row for row in data["rows"] if START <= row[0] < STOP)
    minimum = 3 if league == "UCL" else 5
    X,Y,dates,state = r.dataset(history, calendar, minimum)
    # Use the same chronological validation rule as research.train, frozen before July.
    days = sorted(set(dates))
    a,b = days[int(.70*len(days))], days[int(.85*len(days))]
    fit, val = dates < a, (dates >= a) & (dates < b)
    candidates = r.distributions(r.fit_models(X[fit], Y[fit]), X[val])
    chosen = min(candidates, key=lambda k: r.metrics(candidates[k],Y[val])["score_log_loss"])
    models = r.fit_models(X,Y)
    vectors = []
    for day, group in groupby(season, key=lambda row: row[0]):
        batch = list(group)
        vectors.extend(r.features(state,h,a,day) for _,h,a,_,_ in batch)
        for row in batch:
            r.update(state,row)
    if not vectors:
        raise ValueError(league + " empty season")
    probs = r.outcomes(r.distributions(models,np.asarray(vectors))[chosen])
    if not np.isfinite(probs).all() or not np.allclose(probs.sum(axis=1),1):
        raise ValueError("invalid probabilities")
    rows = []
    for (day,h,a,hg,ag),p in zip(season,probs):
        pick = LABELS[int(p.argmax())]
        actual = LABELS[0 if hg>ag else 2 if hg<ag else 1]
        rows.append(dict(day=str(day),home=h,away=a,pick=pick,actual=actual,
                         confidence=float(p.max()),hit=pick==actual))
    return dict(league=league,label=r.LEAGUES[league][1],model=chosen,train_end=str(history[-1][0]),
                train_n=len(X),source=data["live_source"],rows=rows)


def build():
    with TemporaryDirectory() as tmp:
        data = {league:load_results(league,Path(tmp)) for league in r.LEAGUES}
    calendar = r.calendar_from(data)
    reports = []
    for league, competition in data.items():
        report = replay(league,competition,calendar)
        rows = report["rows"]
        print("Replay",league,len(rows),rows[-1]["day"],sum(x["hit"] for x in rows),flush=True)
        reports.append(report)
    FILE.write_text(json.dumps(reports,ensure_ascii=False,allow_nan=False),encoding="utf8")


def publish():
    import personal_picks
    if not FILE.exists():
        return
    try:
        reports = json.loads(FILE.read_text(encoding="utf8"))
        with personal_picks.connect() as con:
            for report in reports:
                con.execute("""INSERT INTO public.v77_replay(season,cutoff,league,payload)
                    VALUES (2026,%s,%s,%s::jsonb)
                    ON CONFLICT (season,cutoff,league) DO NOTHING""",
                    (STOP, report["league"],json.dumps(report)))
    except Exception:
        logging.exception("Historical replay persistence failed")


def read():
    import personal_picks
    try:
        with personal_picks.connect() as con:
            result = con.execute("""SELECT payload FROM public.v77_replay
                WHERE season=2026 AND cutoff=%s ORDER BY league""",(STOP,)).fetchall()
        if len(result)==len(r.LEAGUES):
            return [row["payload"] for row in result]
    except Exception:
        logging.warning("Replay database unavailable")
    return json.loads(FILE.read_text(encoding="utf8")) if FILE.exists() else []


if __name__ == "__main__":
    build()
