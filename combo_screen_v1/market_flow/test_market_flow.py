import pandas as pd

from combo_screen_v1.market_flow import analyze as A


def test_jockey_today_uses_only_earlier_races():
    rows = [("2026-01-05", "中山", r, "A", w) for r, w in ((1, 1), (2, 1), (3, 0), (5, 1))] + \
           [("2026-01-05", "中山", r, "B", 0) for r in (1, 2, 3, 4)] + [("2026-01-05", "京都", 6, "A", 0)]
    d = pd.DataFrame(rows, columns=["date", "venue", "rno", "jockey", "win"])
    g = A.jockey_today(d).tolist()
    assert g[:4] == ["それ以外", "それ以外", "その日すでに2勝以上", "その日すでに2勝以上"]   # 3R は 1R・2R の2勝、当日の 5R の勝ちは使わない
    assert g[7] == "前に3回以上乗って0勝" and g[6] == "それ以外"
    assert g[8] == "それ以外"                                                               # 別の競馬場は数えない


def test_stable_role_and_parity():
    d = pd.DataFrame({"code": ["r"] * 4, "trainer": ["x", "x", "y", "z"], "pop": [5, 2, 1, 3], "no": [1, 2, 3, 4]})
    assert A.stable_role(d).tolist() == ["複数出走・それ以外", "複数出走・厩舎の中で一番人気", "1頭だけの厩舎", "1頭だけの厩舎"]


def test_odds_band_edges():
    from combo_screen_v1.market_flow.odds_bands import band_of
    assert band_of(pd.Series([1.0, 1.49, 1.5, 9.9, 10.0, 19.9, 20.0, 100.0, 523.4])).tolist() == \
        ["1.0〜1.4倍", "1.0〜1.4倍", "1.5〜1.9倍", "7.0〜9.9倍", "10〜14.9倍", "15〜19.9倍", "20〜29.9倍", "100倍〜", "100倍〜"]
