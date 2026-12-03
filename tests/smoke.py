"""Integration and regression checks using only downloaded real fixtures/results."""
import asyncio
from datetime import date, datetime, timezone
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from history_data import club_key
from openliga import overlay
from wiki_results import overlay as overlay_wikimedia
import research
from squad_data import Squad, normalize_espn_roster, squad_view


AS_OF = date(2026, 12, 1)
MODELS = {'Poisson', 'Dixon-Coles', 'Elo', 'XGBoost', 'LightGBM', 'Ensemble'}


def request(method, path, **kwargs):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url='http://test') as client:
            return await client.request(method, path, **kwargs)
    return asyncio.run(send())


class RealDataSmoke(unittest.TestCase):
    def test_v77_preview_status_and_security_headers(self):
        env={k:'' for k in ('BANTER_DATABASE_URL','BANTER_ADMIN_TOKEN','BANTER_RATE_SECRET','GOAT_RATE_SECRET','BANTER_SUBMISSIONS_ENABLED','GOAT_CLICKS_ENABLED')}
        with patch.dict(os.environ,env):
            r=request('GET','/api/preview-status').raise_for_status()
            self.assertEqual(r.json()['edition'],'7.7-rc1')
            self.assertFalse(r.json()['community_configured'])
            self.assertFalse(r.json()['global_goat_configured'])
            self.assertEqual(r.headers['cache-control'],'no-store')
            self.assertEqual(r.headers['x-content-type-options'],'nosniff')
            self.assertEqual(request('POST','/api/banter/comments',json={'body':'preview test'}).status_code,503)
            self.assertEqual(request('GET','/api/banter/admin/comments').status_code,403)
        self.assertEqual(request('GET','/api/health').json()['edition'],'7.7-rc1')
        self.assertEqual(request('GET','/preview.html').status_code,200)

    def test_restored_v55_context_real_matches(self):
        from match_context import match_context
        for league in research.LEAGUES:
            a=app.model(league)
            rows=a['rows']
            # Use a real observed match from the current dataset; history must exclude it.
            day,h,t,hg,ag=rows[-1]
            c=match_context(rows,h,t,day)
            self.assertEqual(c,match_context(rows[:-1],h,t,day))
            self.assertTrue(all(m['date']<day for m in c['h2h']))
            self.assertLessEqual(len(c['h2h']),5)
            self.assertEqual(sum(c['h2h_summary'].values()),len(c['h2h']))
            for name,p in ((h,c['home']),(t,c['away'])):
                s=p['season']
                self.assertEqual(s['played'],s['wins']+s['draws']+s['losses'])
                self.assertEqual(s['points'],3*s['wins']+s['draws'])
                self.assertLessEqual(p['opponent_sample'],10)
                self.assertTrue(all(r['date']<day for r in p['opponents']))
                if p['opponents']:
                    self.assertAlmostEqual(p['opponent_elo_mean'],sum(r['pre_match_elo'] for r in p['opponents'])/len(p['opponents']),delta=.11)

    def test_context_does_not_change_predictions(self):
        # Exercise a real six-model fixture and compare output with context disabled.
        with patch('app.clock',return_value=datetime(2026,12,1,10,tzinfo=timezone.utc)):
            for league in research.LEAGUES:
                a=app.model(league)
                for d,h,t in a['fixtures']:
                    if not AS_OF<=d<=AS_OF+__import__('datetime').timedelta(days=90):
                        continue
                    payload={'league':league,'home':h,'away':t,'match_date':d.isoformat()}
                    before=request('POST','/api/predict',json=payload)
                    if before.status_code!=200:
                        continue
                    with patch('app.match_context',return_value={}):
                        after=request('POST','/api/predict',json=payload).raise_for_status().json()
                    original=before.json()
                    self.assertIn('h2h',original['match_context'])
                    for k in ('models','prediction','baseline','model','report'):
                        self.assertEqual(original[k],after[k])
                    break
                else:
                    # Some domestic snapshots contain no future fixtures. Their
                    # real history is covered by test_restored_v55_context_real_matches.
                    self.assertTrue(a['rows'])


    def test_standings_contract(self):
        from standings import CODES, parse_groups, parse_logos, safe_logo
        logo='https://a.espncdn.com/i/teamlogos/soccer/500/359.png'
        team={'id':'359','displayName':'Arsenal','logos':[{'href':logo}]}
        self.assertEqual(safe_logo(logo),logo)
        self.assertIsNone(safe_logo('https://a.espncdn.com.evil.test/i/teamlogos/soccer/500/359.png'))
        self.assertEqual(parse_logos({'sports':[{'leagues':[{'teams':[{'team':team}]}]}]}, ['Arsenal FC'])['Arsenal FC']['url'],logo)
        stats=[{'name':'rank','value':1},{'name':'points','value':3}]
        self.assertEqual(parse_groups({'children':[{'name':'League','standings':{'entries':[{'team':team,'stats':stats}]}}]})[0]['rows'][0]['points'],3)
        with patch.dict(os.environ, {'MATCHDAY_ESPN_DISPLAY_AUTHORIZED':'0'}):
            with patch('standings.fetch_espn', side_effect=AssertionError('disabled provider called')):
                for league in CODES:
                    result=request('GET','/api/standings',params={'league':league}).raise_for_status().json()
                    self.assertFalse(result['live'])
                    self.assertEqual(result['logos'],{})
                    self.assertIn(CODES[league],result['source_url'])
                    rows=result['groups'][0]['rows']
                    self.assertTrue(rows)
                    if league=='UCL':
                        self.assertEqual(len(rows),36)
                        self.assertTrue(all(r['played']==5 for r in rows))
                    for r in rows:
                        self.assertEqual(r['played'],r['wins']+r['draws']+r['losses'])
                        self.assertEqual(r['points'],3*r['wins']+r['draws'])

    def test_user_supplied_crest_assets(self):
        import hashlib
        from crests import combined_manifest, MANIFEST, crest_for
        for team in ('Arsenal FC','AFC Bournemouth'):
            r=crest_for(team)
            self.assertEqual(r['source'],'user supplied')
            img=(MANIFEST.parent/r['url'].split('/')[-1]).read_bytes()
            self.assertTrue(img.startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertEqual(hashlib.sha256(img).hexdigest()[:24],r['url'].split('/')[-1].split('.')[0])
        self.assertEqual(combined_manifest()['user_supplied_count'],2)

    def test_wikimedia_results_overlay(self):
        evidence = {
            'LaLiga': (date(2026,11,30), 'Espanyol', 'Getafe', 0, 0),
            'SerieA': (date(2026,11,30), 'US Lecce', 'Atalanta', 1, 2),
            'Ligue1': (date(2026,11,29), 'Toulouse FC', 'Stade Rennais FC 1901', 3, 2),
        }
        for league,(day, home, away, hg, ag) in evidence.items():
            initial = research.read_competition(league, AS_OF, 2018)
            result = overlay_wikimedia(initial, league, AS_OF)
            indexed = {(d,club_key(h),club_key(a)):(x,y) for d,h,a,x,y in result['rows']}
            self.assertEqual(indexed[(day,club_key(home),club_key(away))], (hg,ag))
            self.assertEqual(len(indexed), len(result['rows']))
            self.assertEqual(result['live_source']['license'], 'CC-BY-SA-4.0')
            self.assertGreater(result['live_source']['additional_results'], 0)
            self.assertTrue(all(indexed[(d,club_key(h),club_key(a))]==(x,y) for d,h,a,x,y in initial['rows']))
            replay = overlay_wikimedia(initial, league, day)
            self.assertTrue(all(d < day for d,*_ in replay['rows']))

    def test_current_season_overlay(self):
        evidence = {
            'EPL': (date(2026, 11, 29), 'Arsenal', 'Manchester City', 2, 2),
            'Bundesliga': (date(2026, 11, 29), 'Borussia Dortmund', 'Bayer 04 Leverkusen', 1, 2),
            'UCL': (date(2026, 11, 25), 'Sporting CP', 'Manchester United', 2, 2),
        }
        for league, (day, home, away, gh, ga) in evidence.items():
            baseline = research.read_competition(league, AS_OF, 2018)
            merged = overlay(baseline, league, AS_OF)
            self.assertGreater(len(merged['rows']), len(baseline['rows']))
            self.assertLess(baseline['rows'][-1][0], day)
            self.assertEqual(merged['live_source']['license'], 'ODbL-1.0')
            self.assertTrue(all(d < AS_OF for d, *_ in merged['rows']))
            key = day, club_key(home), club_key(away)
            matches = {(d, club_key(h), club_key(a)): (x,y) for d,h,a,x,y in merged['rows']}
            self.assertEqual(matches[key], (gh, ga))
            self.assertEqual(len(matches), len(merged['rows']))
            if league == 'EPL':
                disagreement = date(2026, 9, 12), club_key('Bournemouth'), club_key('Brentford')
                self.assertEqual(matches[disagreement], (2, 2))
                if merged['live_source']['reconciled']:
                    with patch('openliga.VERIFIED_DISAGREEMENTS', {}):
                        with self.assertRaisesRegex(ValueError, 'conflicting full-time scores'):
                            overlay(baseline, league, AS_OF)

    def test_authorized_squad_contract(self):
        # A minimal offline export shape for a real ESPN club and goalkeeper.
        roster = normalize_espn_roster({'team': {'id': '359', 'displayName': 'Arsenal'},
                                        'athletes': [{'displayName': 'David Raya', 'position': {'abbreviation': 'G'}}]}, AS_OF)
        self.assertIsInstance(roster, Squad)
        visible = squad_view(roster, 'EPL', 'Arsenal FC', AS_OF, AS_OF)
        self.assertEqual(visible['espn_url'], 'https://www.espn.com/soccer/team/squad/_/id/359')
        self.assertEqual(visible['players'][0]['position'], 'gk')
        self.assertIsNone(visible['players'][0]['goal_contributions_per_90'])
        earlier = date(2026, 11, 30)
        self.assertEqual(squad_view(roster, 'EPL', 'Arsenal FC', earlier, earlier)['players'], [])

    def test_wiki_roster_parser(self):
        from wiki_squads import parse_players, roster_date
        html = '<p>As of 20 November 2026</p><table><tr><th>1</th><td>GK</td><td>ESP</td><td>Example Keeper</td></tr><tr><td>7</td><td>FW</td><td>ENG</td><td>Example Forward (captain)</td></tr></table><h4>Out on loan</h4><table><tr><td>9</td><td>FW</td><td>ENG</td><td>Loan Player</td></tr></table>'
        players = parse_players(html)
        self.assertEqual([(p.name, p.position, p.jersey) for p in players], [('Example Keeper', 'gk', 1), ('Example Forward', 'attack', 7)])
        self.assertEqual(roster_date(html, AS_OF), date(2026, 11, 20))
        full = '<h2>History</h2><h2>Players</h2><h3>First-team squad</h3>' + html + '<h2>Staff</h2>'
        self.assertEqual([p.name for p in parse_players(full, full_article=True)], ['Example Keeper', 'Example Forward'])

    def test_sources_and_regulation(self):
        epl = research.read_competition('EPL', AS_OF, 2018)
        self.assertEqual(len(epl['sources']), 9)
        self.assertIn((date(2026, 8, 21), 'Arsenal FC', 'Coventry City FC', 3, 0), epl['rows'])
        for league in ('LaLiga', 'SerieA'):
            data = research.read_competition(league, AS_OF, 2018)
            source = next(s for s in data['sources'] if s['season'] == 2024)
            self.assertEqual(source['unscored_past_fixtures'], 0)
            self.assertEqual(source['supplements'][0]['filled'], 10)
        ucl = research.read_competition('UCL', AS_OF, 2018)
        self.assertEqual(len(ucl['sources']), 8)
        self.assertEqual(len(ucl['rows']), 1122)
        self.assertIn((date(2026, 5, 30), 'Paris Saint-Germain FC', 'Arsenal FC', 1, 1), ucl['rows'])
        self.assertIn((date(2025, 3, 11), 'Liverpool FC', 'Paris Saint-Germain FC', 0, 1), ucl['rows'])
        self.assertEqual(club_key('FC Bayern München (GER)'), club_key('Bayern Munich'))
        self.assertEqual(club_key('Club Atlético de Madrid (ESP)'), club_key('Atletico Madrid'))
        self.assertNotEqual(club_key('Manchester City'), club_key('Manchester United'))

    def test_calendar_cutoff_and_no_future_results(self):
        cutoff = date(2026, 8, 22)
        full = research.read_competition('EPL', AS_OF, 2018)
        earlier = research.read_competition('EPL', cutoff, 2018)
        self.assertTrue(all(row[0] < cutoff for row in earlier['rows']))
        cal_full = research.calendar_from({'EPL': full})
        cal_earlier = research.calendar_from({'EPL': earlier})
        x_full, _, d_full, _ = research.dataset(full['rows'], cal_full)
        x_earlier, _, d_earlier, _ = research.dataset(earlier['rows'], cal_earlier)
        np.testing.assert_array_equal(d_full[d_full < cutoff], d_earlier)
        np.testing.assert_array_equal(x_full[d_full < cutoff], x_earlier)
        state = research.new_state()
        state['calendar'] = cal_full
        self.assertEqual(research.congestion(state, 'Arsenal', cutoff), (1, 1))
        self.assertEqual(research.congestion(state, 'Arsenal', cutoff.replace(day=21))[1], 0)

    def test_reports_and_probability_contract(self):
        self.assertEqual(request('GET', '/').status_code, 200)
        self.assertEqual(request('GET', '/dashboard.js').status_code, 200)
        self.assertEqual(set(request('GET', '/api/ready').json()['trained']), set(research.LEAGUES))
        for league in research.LEAGUES:
            report = request('GET', f'/api/backtest?league={league}').json()
            self.assertEqual(set(report['test']), MODELS)
            self.assertEqual(report['selected'], min(MODELS, key=lambda m: report['validation'][m]['score_log_loss']))
            self.assertLess(report['validation_start'], report['test_start'])
            self.assertEqual(sum(report[k] for k in ('train_n', 'validation_n', 'test_n')), report['eligible'])
            self.assertEqual(report['serving_matches'], len(app.model(league)['rows']))
            self.assertGreaterEqual(report['serving_data_end'], report['data_end'])
            self.assertGreaterEqual(len(report['sources']), 8)
            artifact = app.model(league)
            match = next(r for r in reversed(artifact['rows']) if r[1] in artifact['teams'] and r[2] in artifact['teams'])
            x = research.features(artifact['state'], match[1], match[2], AS_OF)
            result = research.distributions(artifact['models'], x)
            for p in result.values():
                self.assertGreaterEqual(p.min(), 0)
                np.testing.assert_allclose(p.sum(), 1.)
            elo_params, _ = artifact['models']['Elo']
            np.testing.assert_allclose(research.outcomes(result['Elo']), research.softmax(research.elo_logits(elo_params, x[None]), axis=1))

    def test_future_fixture_filter(self):
        from datetime import timedelta
        now = date(2026, 12, 3)
        previous, tomorrow, later = now-timedelta(days=1), now+timedelta(days=1), now+timedelta(days=2)
        artifact = {'report': {'serving_data_end': previous.isoformat()},
                    'rows': [(later,'C','D',2,0)],
                    'fixtures': [(previous,'A','B'),(now,'A','B'),(tomorrow,'A','B'),
                                 (later,'C','D'),(now+timedelta(days=91),'A','B')]}
        self.assertEqual(app.future_fixtures(artifact, now), [(tomorrow,'A','B')])

    def test_elo_snapshot_audit(self):
        for league in research.LEAGUES:
            response = request('GET', '/api/elo-audit', params={'league': league, 'limit': 3})
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertEqual(data['scope'], 'serving_snapshot_only')
            self.assertTrue(data['elo_replay_matches'], data['elo_mismatched_teams'])
            self.assertEqual(data['duplicate_match_keys'], 0)
            self.assertEqual(len(data['events']), 3)
            self.assertEqual(data['events'][0]['match_date'], data['serving_data_end'])
            for event in data['events']:
                self.assertTrue(event['included_in_serving_snapshot'])
                expected = 1 / (1 + 10 ** ((event['away_before'] - event['home_before'] - 55) / 400))
                hg, ag = event['home_goals'], event['away_goals']
                actual = 1 if hg > ag else .5 if hg == ag else 0
                self.assertAlmostEqual(event['home_delta'], 20 * (actual - expected), places=8)
                self.assertAlmostEqual(event['away_delta'], -event['home_delta'], places=8)

    def test_player_impact_model(self):
        from player_impact import impact_report, adjust_models
        def absence(name='A',side='home',position='attack',importance=.18,availability=1,impact_mode='auto'):
            return app.Absence(name=name,side=side,position=position,importance=importance,availability=availability,impact_mode=impact_mode)
        snapshot={'snapshot':{'provider':'club','stats_scope':'synthetic test season','as_of':'2026-11-30','stale':False},
                  'players':[{'name':'A','position':'attack','minutes':900,'goals':10,'assists':3},
                             {'name':'B','position':'attack','minutes':450,'goals':1,'assists':1},
                             {'name':'C','position':'attack','minutes':300,'goals':0,'assists':0}]}
        report=impact_report([absence()],{'home':snapshot})
        row=report['players'][0]
        self.assertEqual(row['mode'],'attack_proxy')
        self.assertGreater(row['weight'],.1)
        self.assertLessEqual(row['weight'],.18)
        self.assertEqual(row['peer_count'],2)
        self.assertFalse(report['calibrated'])
        fallback=impact_report([absence()],{})
        self.assertEqual(fallback['players'][0]['mode'],'manual')
        self.assertEqual(fallback['players'][0]['weight'],.18)
        stale={**snapshot,'snapshot':{**snapshot['snapshot'],'stale':True}}
        self.assertEqual(impact_report([absence()],{'home':stale})['players'][0]['reason'],'no_fresh_scoped_statistics')
        self.assertEqual(impact_report([absence(position='def')],{'home':snapshot})['players'][0]['reason'],'player_or_position_not_verified')
        other=impact_report([absence(),absence('B')],{'home':snapshot})
        self.assertEqual(other['players'][0]['peer_count'],1)
        with self.assertRaises(ValueError):
            impact_report([absence(availability=0),absence()],{})
        cap=impact_report([absence(str(i),impact_mode='manual') for i in range(10)],{})
        self.assertAlmostEqual(cap['effects']['home']['attack'],.45)
        original=research.matrix([1.26,1.71])
        native={'Poisson':original,'Dixon-Coles':research.matrix([1.26,1.71],-.1)}
        native['Ensemble']=np.mean(list(native.values()),axis=0)
        copies={k:v.copy() for k,v in native.items()}
        adjusted=adjust_models(native,fallback)
        for name,p in adjusted.items():
            self.assertAlmostEqual(p.sum(),1)
            self.assertGreaterEqual(p.min(),0)
            self.assertLess(research.summarize(p)['expected_goals'][0],research.summarize(native[name])['expected_goals'][0])
            np.testing.assert_array_equal(native[name],copies[name])
        self.assertFalse(np.allclose(adjusted['Poisson'],adjusted['Dixon-Coles']))
        np.testing.assert_allclose(adjusted['Ensemble'],(adjusted['Poisson']+adjusted['Dixon-Coles'])/2)
        zero=impact_report([absence(availability=0)],{})
        for k,p in adjust_models(native,zero).items():
            np.testing.assert_array_equal(p,native[k])

    def test_outcome_consistent_score_display(self):
        # User-reported case: the most probable exact score is a draw,
        # even though the sum of away-win scores is greatest.
        p = np.zeros((len(research.GOALS), len(research.GOALS)))
        for (h, a), prob in {
            (1,1):.110,(1,2):.096,(0,1):.090,(0,2):.075,(2,1):.066,
            (2,3):.080,(1,3):.080,(0,3):.063,
            (0,0):.065,(2,2):.060,
            (1,0):.080,(2,0):.070,(3,1):.065
        }.items():
            p[h,a] = prob
        p /= p.sum()
        before = p.copy()
        s = research.summarize(p)
        self.assertEqual(s['primary_outcome'], 'away_win')
        self.assertEqual(s['primary_score'], '1 : 2')
        self.assertEqual(s['global_best_score'], '1 : 1')
        self.assertEqual(s['score'], '1 : 1')
        self.assertAlmostEqual(s['primary_score_probability'], p[1,2])
        self.assertAlmostEqual(s['global_best_score_probability'], p[1,1])
        np.testing.assert_array_equal(p, before)
        np.testing.assert_allclose([s['home_win'],s['draw'],s['away_win']],research.outcomes(p))
        # Highest score in the leading outcome can be outside the displayed 0–5 grid and top five.
        p[:] = 0
        for h,a in [(0,0),(1,1),(2,2),(3,3),(4,4)]:
            p[h,a] = .08
        for h,a in [(6,7),(6,8),(7,8),(7,9),(8,9),(8,10),(9,10),(9,11)]:
            p[h,a] = .075
        s=research.summarize(p)
        self.assertEqual(s['primary_outcome'],'away_win')
        self.assertEqual(s['primary_score'],'6 : 7')
        self.assertNotIn(s['primary_score'],[v['score'] for v in s['top_scores']])
        # Deterministic ties follow home, draw, away then row-major score order.
        p[:] = 0
        p[1,0]=p[0,0]=p[0,1]=1/3
        self.assertEqual(research.summarize(p)['primary_outcome'],'home_win')
        for h,a,key in [(2,0,'home_win'),(0,0,'draw'),(0,2,'away_win')]:
            p[:]=0
            p[h,a]=1
            self.assertEqual(research.summarize(p)['primary_outcome'],key)

    def test_prediction_scenarios_and_settlement(self):
        good = Path(app.MODELS)
        when = datetime(2026, 8, 20, 10, tzinfo=timezone.utc)
        final = datetime(2026, 8, 24, 10, tzinfo=timezone.utc)
        payload = {'league': 'EPL', 'home': 'Everton', 'away': 'Crystal Palace', 'match_date': '2026-08-22', 'save': True}
        headers = {'Authorization': 'Bearer local-integration-token'}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Replay the real 2026/27 Premier League fixture from a pre-match snapshot.
            with patch.object(research, 'MODELS', root):
                research.train('EPL', when.date(), quiet=True)
            with patch.object(app, 'MODELS', root), patch.object(app, 'DB', root/'records.sqlite3'), patch.object(app, 'clock', return_value=when), patch.dict(os.environ, {'MATCHDAY_RECORD_TOKEN': 'local-integration-token', 'MATCHDAY_DATABASE_URL': os.getenv('SMOKE_POSTGRES_URL', ''), 'MATCHDAY_CLOUD': os.getenv('SMOKE_POSTGRES_CLOUD', '0')}):
                app.cached.cache_clear()
                app.cached_report.cache_clear()
                self.assertEqual(request('GET', '/api/teams?league=UCL').status_code, 503)
                self.assertEqual(request('POST', '/api/predict', json=payload).status_code, 401)
                for day in ('2026-08-19', '2026-08-20', '2026-08-21'):
                    bad = {**payload, 'match_date': day, 'save': False}
                    self.assertEqual(request('POST', '/api/predict', json=bad).status_code, 400)
                self.assertEqual(request('POST', '/api/predict', json={**payload, 'home': payload['away'], 'away': payload['home'], 'save': False}).status_code, 400)
                response = request('POST', '/api/predict', json=payload, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertTrue(result['saved'] and result['fixture_in_snapshot'])
                self.assertEqual(set(result['models']), MODELS)
                for summary in [*result['models'].values(), result['prediction'], result['baseline']]:
                    h,a=map(int,summary['primary_score'].split(':'))
                    key='home_win' if h>a else 'draw' if h==a else 'away_win'
                    self.assertEqual(summary['primary_outcome'],key)
                    self.assertEqual(summary[key],max(summary[k] for k in ('home_win','draw','away_win')))
                    self.assertEqual(summary['global_best_score'],summary['top_scores'][0]['score'])
                    self.assertEqual(summary['score'],summary['global_best_score'])
                    self.assertLessEqual(summary['primary_score_probability'],summary['global_best_score_probability'])
                self.assertEqual(request('POST', '/api/predict', json=payload, headers=headers).status_code, 409)
                with patch.object(app, 'current_roster', return_value=None):
                    squad = request('GET', '/api/squads', params={k: v for k, v in payload.items() if k != 'save'}).json()
                self.assertTrue(squad['home']['espn_url'].startswith('https://www.espn.com/'))
                # Dwight McNeil played for Everton. This is a manual what-if, not an injury claim.
                absence = {'name': 'Dwight McNeil', 'side': 'home', 'position': 'attack', 'importance': .18, 'availability': 1}
                scenario_payload = {**payload, 'save': False, 'absences': [absence]}
                scenario = request('POST', '/api/predict', json=scenario_payload).json()
                self.assertTrue(scenario['scenario'])
                self.assertEqual(scenario['baseline_models'],result['models'])
                self.assertEqual(scenario['home']['elo'],result['home']['elo'])
                self.assertEqual(scenario['away']['elo'],result['away']['elo'])
                self.assertEqual(set(scenario['models']),MODELS)
                self.assertEqual(scenario['player_impact']['players'][0]['mode'],'manual')
                for name in MODELS:
                    self.assertLess(scenario['models'][name]['expected_goals'][0],result['models'][name]['expected_goals'][0])
                zero=request('POST','/api/predict',json={**scenario_payload,'absences':[{**absence,'availability':0}]}).json()
                self.assertEqual(zero['models'],result['models'])
                with patch('app.player_impact_snapshots',return_value={}):
                    automatic=request('POST','/api/predict',json={**scenario_payload,'absences':[{**absence,'impact_mode':'auto'}]}).json()
                self.assertEqual(automatic['player_impact']['players'][0]['reason'],'no_fresh_scoped_statistics')
                sp=scenario['prediction']
                h,a=map(int,sp['primary_score'].split(':'))
                self.assertEqual(sp['primary_outcome'],'home_win' if h>a else 'draw' if h==a else 'away_win')
                self.assertEqual(sp[sp['primary_outcome']],max(sp[k] for k in ('home_win','draw','away_win')))
                self.assertLess(scenario['prediction']['expected_goals'][0], scenario['baseline']['expected_goals'][0])
                self.assertEqual(request('POST', '/api/predict', json={**scenario_payload, 'save': True}, headers=headers).status_code, 400)
                self.assertEqual(request('POST', '/api/predict', json={**scenario_payload, 'absences': [absence, absence]}).status_code, 400)
                ledger = request('GET', '/api/records').json()
                self.assertEqual(ledger['settled'], 0)
                self.assertEqual((ledger['success'], ledger['failure'], ledger['pending'], ledger['total']), (0, 0, 1, 1))
                self.assertEqual(len(ledger['records']), 1)
                self.assertIsNone(ledger['records'][0]['outcome_correct'])
                self.assertIsNone(ledger['records'][0]['actual_outcome'])
                record_id = ledger['records'][0]['id']
                # A newly selected model must not produce a second official forecast.
                artifact = app.model('EPL')
                old_selected = artifact['report']['selected']
                alternate = next(n for n in MODELS if n != old_selected)
                try:
                    artifact['report']['selected'] = alternate
                    self.assertEqual(request('POST', '/api/predict', json=payload, headers=headers).status_code, 409)
                finally:
                    artifact['report']['selected'] = old_selected

                # Load the later data and leave the originally saved forecast in the same database.
                with patch.object(app, 'MODELS', good), patch.object(app, 'clock', return_value=final):
                    app.cached.cache_clear()
                    app.cached_report.cache_clear()
                    app.final_results.cache_clear()
                    ledger = request('GET', '/api/records').json()
                    self.assertEqual(ledger['settled'], 1)
                    self.assertEqual(ledger['success'] + ledger['failure'], 1)
                    self.assertEqual(ledger['pending'], 0)
                    self.assertEqual(ledger['total'], 1)
                    self.assertEqual(ledger['records'][0]['actual'], '2 : 0')
                    entry = ledger['records'][0]
                    self.assertEqual(entry['actual_outcome'], 'home_win')
                    self.assertEqual(entry['outcome_correct'], entry['predicted_outcome'] == 'home_win')
                    self.assertEqual(ledger['success'], int(entry['outcome_correct']))
                    self.assertEqual(ledger['failure'], int(not entry['outcome_correct']))
                    repeated = request('GET', '/api/records', params={'limit': 1}).json()
                    for key in ('success', 'failure', 'pending', 'total'):
                        self.assertEqual(repeated[key], ledger[key])
                    self.assertEqual(entry['exact_correct'], entry['score'] == '2 : 0')
                    self.assertEqual(ledger['records'][0]['score'], result['prediction']['score'])
                    source = 'https://www.premierleague.com/en/news/4693877/blues-see-off-palace-to-start-season-in-style'
                    fix = {'played_on': payload['match_date'], 'home_goals': 2, 'away_goals': 0, 'source_url': source}
                    path = f'/api/records/{record_id}/result'
                    self.assertEqual(request('POST', path, json=fix).status_code, 401)
                    self.assertEqual(request('POST', path, json={**fix, 'home_goals': 0}, headers=headers).status_code, 409)
                    self.assertEqual(request('POST', path, json={**fix, 'played_on': '2026-08-23'}, headers=headers).status_code, 400)
                    self.assertEqual(request('POST', path, json=fix, headers=headers).status_code, 201)
                    self.assertEqual(request('POST', path, json=fix, headers=headers).status_code, 409)
                    audited = request('GET', '/api/records').json()['records'][0]
                    self.assertEqual(audited['source_url'], source)
                    self.assertEqual(audited['status'], '人工核對')


if __name__ == '__main__':
    unittest.main(verbosity=2)
