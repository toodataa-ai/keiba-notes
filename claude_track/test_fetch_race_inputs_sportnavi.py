import unittest
from claude_track.fetch_race_inputs_sportnavi import parse_denma_card, past_runs

HTML = """<html><head><title>競馬 - 2026年テストステークス 出馬表 - スポーツナビ</title></head><body>
<p>11R 2026年12月6日（日） 5回阪神2日 15:11発走 テストステークス ダート・右 1200m 天気： 曇 馬場： 不良 3歳以上 オープン （国際） ハンデ 本賞金：2200万円</p>
<table><tr><th>枠番</th><th>馬番</th><th>馬名 性齢/毛色</th><th>騎手名 斤量</th><th>調教師名 (所属)</th><th>父馬名 母馬名 (母父馬名)</th><th>馬体重</th><th>人気(オッズ)</th></tr>
%s</table></body></html>"""
ROW = '<tr><td>1</td><td>%d</td><td><a href="/keiba/directory/horse/20191017%02d/">ウマ%d</a> 牡4/鹿毛</td><td>騎手 55.0</td><td>調教 (栗東)</td><td>父： A 母： B (母父：C)</td><td>480(-16)</td><td>3( 9.9 )</td></tr>'


class T(unittest.TestCase):
    def test_parse_drops_odds(self):
        c = parse_denma_card(HTML % "".join(ROW % (i, i, i) for i in range(1, 7)), "2609050211")
        self.assertEqual(c["date"], "2026-12-06"); self.assertEqual(c["start_at"], "2026-12-06T15:11:00+09:00")
        self.assertEqual(c["distance_m"], 1200); self.assertEqual(c["surface"], "ダート"); self.assertEqual(c["weight_rule"], "ハンデ")
        h = c["horses"][0]
        self.assertEqual((h["name"], h["age"], h["weight_kg"], h["sire"], h["dam_sire"]), ("ウマ1", 4, 55.0, "A", "C"))
        self.assertIsNone(h["body_weight_kg"])
        self.assertNotIn("9.9", repr(c)); self.assertNotIn("odds", repr(c))

    def test_past_runs_before_date(self):
        hist = [{"date": "2026-12-06", "finish": 1}, {"date": "2026-11-01", "finish": 3, "heads": 10, "passing": "02-02"}]
        p = past_runs(hist, "2026-12-06")
        self.assertEqual(len(p), 1); self.assertEqual(p[0]["passing_positions"], [2, 2])


if __name__ == "__main__":
    unittest.main()
