import numpy as np
import pandas as pd

from combo_screen_v1.even_gate import analyze as A


def test_rows_keep_only_2009_2017_jra(monkeypatch):
    hist = [{"date": "2015-05-01", "venue": "東京", "code": "a", "horse_no": "2", "odds": 12.0, "finish": 1},
            {"date": "2018-01-06", "venue": "中山", "code": "b", "horse_no": "3", "odds": 12.0, "finish": 1},   # 2018年は使わない
            {"date": "2016-05-01", "venue": "大井", "code": "c", "horse_no": "4", "odds": 12.0, "finish": 1},   # 地方は使わない
            {"date": "2016-06-01", "venue": "阪神", "code": "d", "horse_no": "5", "odds": 15.0, "finish": 3}]
    monkeypatch.setattr(A, "load_horses", lambda d: {"h": {"history": hist}})
    d = A.rows(None)
    assert d["code"].tolist() == ["a", "d"] and d["even"].tolist() == [True, False] and d["ret"].tolist() == [12.0, 0.0]


def test_compare_ratio():
    d = pd.DataFrame({"code": ["r1", "r1", "r2", "r2"], "year": [2015] * 4, "no": [2, 1, 4, 3], "odds": [10.0] * 4, "win": [1, 0, 1, 0]})
    d["exp"] = 1 / d["odds"]; d["ret"] = d["odds"] * d["win"]; d["even"] = d["no"] % 2 == 0
    d = pd.concat([d, d.assign(code=["r3", "r3", "r4", "r4"], win=[0, 1, 0, 0], ret=[0.0, 10.0, 0.0, 0.0])])
    c = A.compare(d, np.random.default_rng(0))
    assert c["ratio"] == 2.0 and c["wins_even"] == 2 and c["wins_odd"] == 1
