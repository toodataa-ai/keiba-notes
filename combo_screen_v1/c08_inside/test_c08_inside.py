import pandas as pd

from combo_screen_v1.c08_inside import analyze as A


def test_margin_and_good_run():
    assert A.margin_sec({"finish": 1, "margin": "-0.2"}) == 0.0
    assert A.margin_sec({"finish": 5, "margin": "+1.8"}) == 1.8
    assert A.margin_sec({"finish": None, "margin": ""}) is None
    assert A.good_run({"finish": 3, "margin": "+0.9"}) and A.good_run({"finish": 6, "margin": "+0.5"})
    assert not A.good_run({"finish": 6, "margin": "+0.6"})


def test_upper_class():
    assert A.is_upper("OP・重賞") and A.is_upper("3勝")
    assert not any(A.is_upper(k) for k in ("未勝利", "1勝", "2勝", "新馬"))


def test_uses_only_history_before_race_day(monkeypatch):
    hist = [{"date": "2026-01-05", "finish": 2, "margin": "+0.1"},       # 5走前より前（数えない）
            {"date": "2026-02-01", "finish": 8, "margin": "+1.0"}, {"date": "2026-03-01", "finish": 9, "margin": "+1.2"},
            {"date": "2026-04-01", "finish": 7, "margin": "+0.9"}, {"date": "2026-05-01", "finish": 8, "margin": "+1.1"},
            {"date": "2026-06-01", "finish": 12, "margin": "+2.4"},        # 前走
            {"date": "2026-07-01", "finish": 1, "margin": "-0.3"}]         # 当日（使わない）
    monkeypatch.setattr(A, "load_horses", lambda d: {"h": {"history": hist}})
    c = pd.DataFrame([{"horse": "h", "date": "2026-07-01", "klass": "2勝"}])
    c = A.add_parts(c, None)
    assert c.loc[0, "prev_margin"] == 2.4 and c.loc[0, "h2"] == "2.0秒以上" and c.loc[0, "h1"] == "なし"
