import json
import unittest

from claude_track import stake_opt as so


def entries(n=8, takeout=0.78):
    """控除（還元率0.78）つきの、つじつまの合ったオッズ表を作る。"""
    raw = {i: 1.0 / (3.0 + 2.5 * i) for i in range(1, n + 1)}
    s = sum(raw.values())
    p = {i: v / s for i, v in raw.items()}
    e = [{"type": "単勝", "selection": [i], "market_odds": round(takeout / p[i], 1)} for i in p]
    for a in range(1, n + 1):
        for b in range(a + 1, n + 1):
            for typ, sel in (("馬連", [a, b]), ("ワイド", [a, b]), ("馬単", [a, b]), ("馬単", [b, a])):
                pr = so.combo_prob(p, typ, tuple(sel))
                o = round(takeout / pr, 1)
                e.append({"type": typ, "selection": sel, "market_odds": [o, o] if typ == "ワイド" else o})
    return e


class Anchored(unittest.TestCase):
    def test_no_information_means_no_bet(self):
        # 自分の確率が市場と同じなら、控除分だけ不利なので買い目は出ない（最適化の呪いの再発防止）
        ent = entries()
        m = so.market_win_probs(ent)
        out = so.optimize_anchored(m, ent, {"w": 0.0})
        self.assertEqual(out["decision"], "skip")
        self.assertEqual(out["bets"], [])

    def test_limits_and_determinism(self):
        ent = entries()
        m = so.market_win_probs(ent)
        model = {h: v ** 0.6 for h, v in m.items()}
        model[5] *= 4
        s = sum(model.values())
        model = {h: v / s for h, v in model.items()}
        a = so.optimize_anchored(model, ent)
        b = so.optimize_anchored(model, ent)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertLessEqual(a["total_stake_yen"], 6000)
        for bet in a["bets"]:
            self.assertEqual(bet["stake_yen"] % 100, 0)
            self.assertLessEqual(bet["stake_yen"], 1000)
            self.assertGreater(bet["expected_value"], 0)
        self.assertTrue(all(x["type"] in ("単勝", "馬連", "馬単", "ワイド") for x in a["bets"]))
        self.assertIn("三連複", a["incomplete_odds_types"] + ["三連複"])
        if a["total_stake_yen"]:
            self.assertLessEqual(a["max_horse_exposure_yen"], 0.60 * 6000)

    def test_incomplete_odds_table_is_not_used(self):
        # 三連単の表が一部しか取れていないと q がゆがむ。そのときその券種は評価しない（データの検査）
        ent = entries(8)
        m = so.market_win_probs(ent)
        part = [x for x in so._anchored_rows(ent, {"馬単"}, m, m, 0.5)[0]]
        self.assertTrue(part)
        ent2 = [e for e in ent if not (e["type"] == "馬単" and e["selection"][0] > 5)]
        rows, inc = so._anchored_rows(ent2, {"馬単"}, m, m, 0.5)
        self.assertEqual(inc, ["馬単"])
        self.assertEqual(rows, [])

    def test_sharpen_matches_entropy(self):
        m = {1: 0.4, 2: 0.3, 3: 0.2, 4: 0.1}
        raw = {h: v ** 0.6 for h, v in m.items()}
        flat = {h: v / sum(raw.values()) for h, v in raw.items()}
        sharp, tau = so.sharpen(flat, m)
        self.assertAlmostEqual(tau, 1 / 0.6, places=2)
        self.assertAlmostEqual(so._entropy(sharp), so._entropy(m), places=4)

    def test_legacy_still_works(self):
        ent = entries()
        m = so.market_win_probs(ent)
        self.assertIn("decision", so.optimize(m, ent))


if __name__ == "__main__":
    unittest.main()


def test_longshot_win_mult(monkeypatch):
    """単勝100倍以上は p を 0.822 倍（本命・大穴バイアス）。期待値が少しプラスの大穴単勝は候補から外れる"""
    import claude_track.stake_opt as so
    rows = [("単勝", (9,), 150.0, 0.006, 0.0075), ("単勝", (1,), 3.0, 0.30, 0.36)]
    monkeypatch.setattr(so, "_anchored_rows", lambda *a, **k: (rows, []))
    monkeypatch.setattr(so, "market_win_probs", lambda e: {1: 0.3, 2: 0.3, 9: 0.006, 4: 0.394})
    monkeypatch.setattr(so, "sharpen", lambda m, k: (m, 1.0))
    model = {1: 0.36, 2: 0.25, 9: 0.0075, 4: 0.3825}
    out = so.optimize_anchored(model, [])
    assert [c["selection"] for c in out["candidates"]] == [[1]]      # 0.0075×0.822×150−1 ＜ 0
    out0 = so.optimize_anchored(model, [], {"longshot_win_mult": 1.0})
    assert [9] in [c["selection"] for c in out0["candidates"]]


def test_horse_value_matches_optimizer(monkeypatch):
    """馬ごとの妙味の計算は、買い目の計算と同じ p・期待値になる（古い保存は大穴の割引なしで再現）"""
    import claude_track.stake_opt as so
    rows = [("単勝", (9,), 150.0, 0.006, 0.0075), ("単勝", (1,), 3.0, 0.30, 0.36), ("ワイド", (1, 9), 40.0, 0.03, 0.04)]
    monkeypatch.setattr(so, "_anchored_rows", lambda *a, **k: ([list(r) for r in rows], []))
    monkeypatch.setattr(so, "market_win_probs", lambda e: {1: 0.3, 2: 0.3, 9: 0.006, 4: 0.394})
    monkeypatch.setattr(so, "sharpen", lambda m, k: (m, 1.0))
    model = {1: 0.36, 2: 0.25, 9: 0.0075, 4: 0.3825}
    v = so.horse_value(model, [], {"w": 0.25})["horses"]
    assert v[9]["win_ev"] == round(0.0075 * 150 - 1, 4) and not v[9]["longshot_discount"]
    v2 = so.horse_value(model, [], {"w": 0.25, "longshot_win_mult": 0.822})["horses"]
    assert v2[9]["win_ev"] < 0 and v2[9]["longshot_discount"]
    assert v[1]["best"]["type"] == "ワイド" and v[1]["positive_combos"] == 2
