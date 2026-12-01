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
if __name__=='__main__':
    unittest.main()
