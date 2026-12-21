"""漏れ防止と計算のテスト（非公開データは使わない）"""
import itertools
import numpy as np
import pandas as pd
import pytest

from factor_screen_v1 import build_table as BT
from combo_screen_v1 import screen as S
from combo_screen_v1.table import harville_place, place_payouts


def _race(code, d, finishes):
    race = {"code": code, "date": d, "year": int(d[:4]), "venue": "東京", "surface": "芝", "dist": 1600, "inout": "", "going": "良",
            "klass": "1勝", "nichi": 2}
    rows = [{"finish": f, "frame": i + 1, "no": i + 1, "jockey": "j1", "jockey_name": "J", "trainer": "t1", "trainer_name": "T",
             "pop": i + 1, "odds": 2.0 + i, "sex": "牡", "age": 3, "horse": f"h{i}", "weight": 480, "wdiff": 0} for i, f in enumerate(finishes)]
    return race, rows


def _table(monkeypatch, horses, races):
    monkeypatch.setattr(BT, "load_horses", lambda _: horses)
    monkeypatch.setattr(BT, "lineage_map", lambda hs: ({}, None))
    monkeypatch.setattr(BT, "iter_races", lambda _: iter(races))
    return BT.build("x")


def test_history_uses_only_races_before_the_day(monkeypatch):
    """当日と当日より後の履歴は、前走・経験に入らない（その出走の結果も入らない）"""
    hist = [{"date": "2020-01-05", "finish": 1, "ninki": 5, "surface": "芝", "dist": 1600, "passing": "1-1", "heads": 10},
            {"date": "2020-02-01", "finish": 12, "ninki": 1, "surface": "ダート", "dist": 1200},     # 当日（この出走そのもの）
            {"date": "2020-03-01", "finish": 1, "ninki": 1, "surface": "ダート", "dist": 2400}]     # 後日
    horses = {"h0": {"history": hist, "birth": "2017-03-01", "ped": {"sire": "x"}}}
    df = _table(monkeypatch, horses, [_race("2020020101", "2020-02-01", [12, 1, 2, 3])])
    r = df[df["horse"] == "h0"].iloc[0]
    assert r["starts"] == 1 and r["prev_finish"] == "1着" and r["dist_change"] == "同距離" and r["surf_change"] == "同じ芝ダ"
    # 後日の履歴を消しても・書き換えても、同じ値になる
    horses2 = {"h0": {"history": hist[:2], "birth": "2017-03-01", "ped": {"sire": "x"}}}
    df2 = _table(monkeypatch, horses2, [_race("2020020101", "2020-02-01", [12, 1, 2, 3])])
    cols = [c for c in df.columns if c not in ("finish",)]
    pd.testing.assert_frame_equal(df[cols].reset_index(drop=True), df2[cols].reset_index(drop=True))


def test_features_do_not_read_outcomes():
    """要素の帯は結果の列から作らない：結果を入れ替えても要素は同じ"""
    assert not (set(S.FEATS) & S.OUTCOME_COLS)
    rng = np.random.default_rng(1)
    n = 400
    raw = pd.DataFrame({"date": ["2020-01-01"] * n, "year": 2020, "month": 1, "code": [f"c{i // 10}" for i in range(n)], "venue": "東京",
                        "surface": "芝", "dist": 1600, "inout": "", "going": "良", "klass": "1勝", "nichi": 1, "heads": 10,
                        "frame": rng.integers(1, 9, n), "no": rng.integers(1, 11, n), "sex": "牡", "age": 3, "weight": 480, "wdiff": 0,
                        "pop": rng.integers(1, 11, n), "odds": 5.0, "p": 0.1, "finish": rng.integers(1, 11, n).astype(float),
                        "jockey": "j", "trainer": "t", "horse": "h", "jockey_name": "J", "trainer_name": "T", "fair": 0.1,
                        "starts": 3, "sire_line": "x", "age_m": 30, "prev_finish": "1着", "prev_vs_pop": "人気どおり", "prev_style": "先行",
                        "interval": "4〜8週", "surf_change": "同じ芝ダ", "dist_change": "同距離", "jockey_change": "同じ騎手",
                        "p_place": 0.3, "place_pay": 150.0, "place_k": 3})
    a = S.prepare(raw)
    raw2 = raw.copy(); raw2["finish"] = rng.permutation(raw2["finish"].to_numpy()); raw2["place_pay"] = 0.0
    b = S.prepare(raw2)
    pd.testing.assert_frame_equal(a[S.FEATS].reset_index(drop=True), b[S.FEATS].reset_index(drop=True))


def test_periods_are_fixed_and_disjoint():
    assert [S.period(y) for y in range(2017, 2027)] == ["unused", "disc", "disc", "disc", "disc", "conf", "conf", "conf", "final", "final"]


def test_harville_matches_brute_force():
    p = np.array([.35, .25, .15, .12, .08, .05])
    def brute(k):
        res = np.zeros(len(p))
        for perm in itertools.permutations(range(len(p)), k):
            pr, rem = 1.0, 1.0
            for x in perm:
                pr *= p[x] / rem; rem -= p[x]
            for x in perm:
                res[x] += pr
        return res
    assert np.allclose(harville_place(p, 3), brute(3)) and np.allclose(harville_place(p, 2), brute(2))


def test_place_payout_parse():
    rec = {"pages": {"result": {"tables": [[["", "馬番", "払戻金", "人気"], ["単勝", "12", "190円", "1"], ["複勝", "12", "130円", "1"],
                                             ["1", "250円", "3"], ["14", "1,820円", "15"], ["枠連", "1-6", "870円", "2"]]]}}}
    assert place_payouts(rec) == {12: 130, 1: 250, 14: 1820}


def test_beam_needs_parent_improvement_and_limits():
    st = {"n": 500, "ae": 1.3, "z": 2.5}
    assert S.passes(st) and S.passes(st, 1.2) and not S.passes(st, 1.3) and not S.passes({**st, "n": 299})
    assert S.BEAM == {2: 400, 3: 400, 4: 400} and S.MIN_N_DISC == 300 and S.TOP_FINAL == 20


def test_longshot_bands_and_mins():
    from combo_screen_v1 import longshot as L
    d = pd.DataFrame({"odds": [9.9, 10.0, 19.9, 20.0, 49.9, 50.0, 300.0]})
    assert list(L.band_rows(d, "10-20")["odds"]) == [10.0, 19.9]
    assert list(L.band_rows(d, "20-50")["odds"]) == [20.0, 49.9]
    assert list(L.band_rows(d, "50+")["odds"]) == [50.0, 300.0]
    assert list(L.band_rows(d, "10+")["odds"]) == [10.0, 19.9, 20.0, 49.9, 50.0, 300.0]
    assert L.MIN_N == (500, 300, 200)


def test_longshot_shares_against_band():
    from combo_screen_v1 import longshot as L
    bs = {"n": 1000, "wins": 50, "placed": 200, "win_rate": 0.05, "place_rate": 0.2}
    e = L.extras({"n": 100, "wins": 10, "placed": 30}, bs)
    assert abs(e["win_rate_ratio"] - 2.0) < 1e-9 and abs(e["place_rate_ratio"] - 1.5) < 1e-9
    assert abs(e["share_in_winners"] - 0.2) < 1e-9 and abs(e["share_in_losers"] - 90 / 950) < 1e-9
    assert abs(e["share_in_placed"] - 0.15) < 1e-9 and abs(e["share_in_unplaced"] - 70 / 800) < 1e-9


def test_place_target_uses_place_expectation():
    s = {"one": 100, "win": 5, "exp": 4.0, "var": 3.8, "placed": 30, "p_place": 20.0, "pvar": 16.0, "ret": 80.0, "pay": 9000.0, "pay_ok": 100,
         "top3": 30, "b_top3": 40.0, "bvar": 24.0, "b_win": 10.0, "f1": 5, "f2": 12, "f3": 13}
    w, p = S.stats(s, "win"), S.stats(s, "place")
    assert abs(w["ae"] - 1.25) < 1e-9 and abs(p["ae"] - 1.5) < 1e-9 and p["win_ae"] == w["ae"] and abs(p["place_roi"] - 0.9) < 1e-9
    e = S.stats(s, "elim")
    assert abs(e["ae"] - 0.75) < 1e-9 and e["dist"] == [5, 12, 13, 70] and abs(e["pop_win_ae"] - 0.5) < 1e-9


def test_elim_direction():
    st = {"n": 500, "ae": 0.7, "z": -2.5}
    assert S.passes(st, None, 300, -1) and S.passes(st, 0.8, 300, -1) and not S.passes(st, 0.7, 300, -1)
    assert not S.passes({"n": 500, "ae": 1.3, "z": 2.5}, None, 300, -1)


def test_popularity_baseline_is_per_period_rank_and_heads():
    rows = []
    for y, pop, heads, fin in [(2019, 1, 8, 1), (2019, 1, 8, 2), (2019, 1, 16, 1), (2023, 1, 8, 4)]:
        rows.append({"date": f"{y}-01-01", "year": y, "month": 1, "code": f"c{y}{heads}{fin}", "venue": "東京", "surface": "芝", "dist": 1600,
                     "inout": "", "going": "良", "klass": "1勝", "nichi": 1, "heads": heads, "frame": 1, "no": 1, "sex": "牡", "age": 3,
                     "weight": 480, "wdiff": 0, "pop": pop, "odds": 2.0, "p": 0.4, "finish": float(fin), "jockey": "j", "trainer": "t",
                     "horse": "h", "jockey_name": "J", "trainer_name": "T", "fair": 0.1, "starts": 3, "sire_line": "x", "age_m": 30,
                     "prev_finish": "1着", "prev_vs_pop": "人気どおり", "prev_style": "先行", "interval": "4〜8週", "surf_change": "同じ芝ダ",
                     "dist_change": "同距離", "jockey_change": "同じ騎手", "p_place": 0.7, "place_pay": 110.0, "place_k": 3})
    d = S.prepare(pd.DataFrame(rows)).sort_values(["year", "heads", "finish"]).reset_index(drop=True)
    assert list(d["b_win"]) == [0.5, 0.5, 1.0, 0.0]          # 2019年・8頭の1番人気は2頭で1勝、16頭は別の帯、2023年は別の期間
