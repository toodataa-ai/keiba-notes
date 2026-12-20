import unittest
from claude_track import build_report as br

P = {"race_id": "2026-11-08-tokyo-11", "race_name": "テスト<賞>", "venue": "東京", "date": "2026-11-08", "prompt_version": "claude-v1.0",
     "generated_at": "2026-11-08T09:20:00+09:00", "going_forecast": {"probs": {"良": 0.8, "稍重": 0.2}, "most_likely": "良"},
     "horses": [{"no": 2, "name": "B", "mark": None, "ability": "C", "win_prob": 0.1, "top3_prob": 0.3, "reason": "x"},
                {"no": 1, "name": "A", "mark": "◎", "ability": "A", "win_prob": 0.4, "top3_prob": 0.7, "reason": "<script>"}]}
S2 = {"bets": [{"type": "馬単", "selection": [1, 2], "stake_yen": 300, "market_odds": 12.3, "reason": "r"}], "total_stake_yen": 300, "odds_observed_at": "t"}


class T(unittest.TestCase):
    def test_render(self):
        h = br.render(P, S2, {"summary": "反省", "lessons": ["l"]}, None, None)
        self.assertIn("テスト&lt;賞&gt;", h); self.assertNotIn("<script>", h)
        self.assertIn("1→2", h); self.assertIn("反省会", h); self.assertIn("良 80.0%", h)
        self.assertNotIn("結果を見る", h)

    def test_skip(self):
        h = br.render(P, {"bets": [], "skip_reason": "オッズ未取得"}, None, None, None)
        self.assertIn("見送り：オッズ未取得", h)


if __name__ == "__main__":
    unittest.main()


class T2(unittest.TestCase):
    def test_render_v2_without_factors_or_odds(self):
        h = br.render_v2(P, S2, None, None, None)
        self.assertIn("全馬の採点一覧", h); self.assertIn("各馬の馬券妙味", h)
        self.assertIn("オッズが無いので妙味は計算できません", h); self.assertNotIn("<script>", h)
        self.assertLess(h.index("全馬の採点一覧"), h.index("全頭の評価"))

    def test_value_text_tags(self):
        v = {"market_win": 0.1, "ratio": 0.5, "win_odds": 8.0, "win_p": 0.08, "win_ev": -0.36, "best": None, "positive_combos": 0}
        P_ = {"w": 0.25, "kelly": 0.25, "bankroll": 60000}
        self.assertEqual(br.value_text({"win_prob": 0.05}, [], v, [], P_)[1][1], "人気しすぎ＝妙味なし")
        v2 = dict(v, ratio=2.0, win_ev=0.1, best={"type": "単勝", "selection": [3], "market_odds": 11.0, "p": 0.1, "expected_value": 0.1})
        t, tag = br.value_text({"win_prob": 0.2}, [("調教師", 1.2)], v2, [], P_)
        self.assertIn("調教師×1.200", t); self.assertEqual(tag[1], "妙味あり（少額のため見送り）")


class T3(unittest.TestCase):
    def test_sticky_columns_order(self):
        """左の列の固定（ステージング案）：馬番｜馬名｜単勝 の順で、固定用の class がつく。本番の v2 は変わらない"""
        h = br.render_v2(P, S2, None, None, None, sticky=True)
        self.assertIn("tbl sc stk", h); self.assertIn("stkw", h)
        i = h.index("全馬の採点一覧"); row = h[h.index("<tr><th>馬番</th>", i):]
        self.assertLess(row.index("単勝"), row.index("<th>印</th>"))
        self.assertNotIn("stk", br.render_v2(P, S2, None, None, None))
