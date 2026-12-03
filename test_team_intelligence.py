import unittest
from team_intelligence import summarize_team
class TeamTests(unittest.TestCase):
    def test_results(self):
        r=summarize_team([('2026-01-01','A','B',2,0),('2026-01-02','B','A',1,1),('2026-01-03','C','A',3,0)],'A')
        self.assertEqual(r['overall']['wins'],1)
        self.assertEqual(r['overall']['draws'],1)
        self.assertEqual(r['overall']['losses'],1)
        self.assertEqual(r['home']['win_rate'],1)
        self.assertEqual(r['away']['goals_against'],4)
        self.assertIsNone(r['pass_accuracy'])
    def test_empty(self):
        self.assertIsNone(summarize_team([], 'A')['overall']['win_rate'])
    def test_limit(self):
        r=summarize_team([('2026-01-01','A','B',2,0),('2026-01-02','B','A',1,1)],'A',1)
        self.assertEqual(r['overall']['draws'],1)
    def test_form_and_scoring(self):
        r=summarize_team([('2026-01-01','A','B',0,0),('2026-01-02','B','A',1,3),('2026-01-03','A','C',2,1)],'A')
        self.assertEqual(r['form'],['W','W','D'])
        self.assertEqual(r['streak'],{'result':'W','length':2})
        self.assertEqual(r['overall']['btts'],2)
        self.assertEqual(r['overall']['over_2_5'],2)
        self.assertEqual(r['overall']['won_by_two_plus'],1)
        self.assertEqual(r['overall']['failed_to_score'],1)
        self.assertEqual(r['overall']['goal_distribution'],{'0':1,'1':0,'2':1,'3':1,'4+':0})
        self.assertEqual(r['recent_5']['matches'],3)
        self.assertIsNone(r['xg'])
    def test_form_empty_and_sample(self):
        r=summarize_team([], 'A')
        self.assertEqual(r['streak']['length'],0)
        self.assertIsNone(r['overall']['btts_rate'])
        self.assertIsNone(r['overall']['max_goals_for'])
        r=summarize_team([(f'2026-01-{i:02d}','A','B',i%3,0) for i in range(1,13)],'A')
        self.assertEqual(r['recent_5']['matches'],5)
        self.assertEqual(r['recent_10']['matches'],10)
        self.assertEqual(r['overall']['matches'],12)
    def test_scoreline_metrics_and_chronology(self):
        r=summarize_team([('2026-01-03','A','B',3,0),('2026-01-01','B','A',0,0),('2026-01-02','A','C',0,1)],'A')
        o=r['overall']
        self.assertEqual(o['clean_sheets'],2)
        self.assertEqual(o['won_to_nil'],1)
        self.assertEqual(o['lost_to_nil'],1)
        self.assertEqual(o['goalless_draws'],1)
        self.assertEqual(o['lost_by_one'],1)
        self.assertEqual(o['scored_three_plus_rate'],1/3)
        self.assertEqual(o['data_start'],'2026-01-01')
        self.assertEqual(o['data_end'],'2026-01-03')
        self.assertEqual([x['points'] for x in r['rolling']],[1,1,4])
        self.assertAlmostEqual(r['rolling'][-1]['points_per_game'],o['points_per_game'])
        self.assertIsNone(r['possession'])
        self.assertEqual(summarize_team([], 'A')['rolling'],[])
        self.assertIsNone(summarize_team([], 'A')['overall']['won_to_nil_rate'])
if __name__=='__main__':
    unittest.main()
