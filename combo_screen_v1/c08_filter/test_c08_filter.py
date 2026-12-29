import pandas as pd

from combo_screen_v1.c08_filter import analyze as A


def test_bands():
    assert A.band(1400, [1400, 1800], ["a", "b", "c"]) == "a" and A.band(1900, [1400, 1800], ["a", "b", "c"]) == "c"
    assert A.band(None, [1], ["a", "b"]) is None
    assert A.kg_band(-1.0) == "減" and A.kg_band(0.5) == "同じ" and A.kg_band(1.0) == "増" and A.kg_band(None) is None


def test_uses_only_history_before_race_day(monkeypatch):
    hist = [{"date": "2026-05-01", "ninki": 4, "carried": 57.0},           # 前走
            {"date": "2026-07-01", "ninki": 15, "carried": 54.0}]          # 当日（使わない）
    monkeypatch.setattr(A, "load_horses", lambda d: {"h": {"history": hist}})
    monkeypatch.setattr(A, "load_race_weights", lambda d, codes: {"r": {"denma": {16: 55.0}, "result": {}}})
    c = pd.DataFrame([{"code": "r", "no": 16, "heads": 16, "horse": "h", "date": "2026-07-01", "surface": "芝", "dist": 1600,
                       "venue": "中山", "nichi": 7, "jockey_change": "乗り替わり", "age": 4.0, "sex": "牝", "weight": 470.0,
                       "prev_style": "逃げ"}])
    c = A.add_items(c, None)
    r = c.iloc[0]
    assert r["it1"] == "大外（馬番＝頭数）" and r["it5"] == "小回り" and r["it6"] == "終盤（7日目〜）"
    assert r["it7"] == "前走は9番人気以上" and r["it8"] == "9週〜" and r["it9"] == "減" and r["it14"] == "逃げ・先行"
