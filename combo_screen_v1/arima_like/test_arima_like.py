from combo_screen_v1.arima_like import analyze as A


def test_prev_info_uses_only_before_day():
    hist = [{"date": "2026-11-29", "code": "X", "horse_no": 3, "venue": "東京", "grade": "GI", "finish": 12, "surface": "芝", "dist": 2400},
            {"date": "2026-12-27", "code": "Y", "horse_no": 1, "venue": "中山", "grade": "GI", "finish": 1, "surface": "芝", "dist": 2500},
            {"date": "2025-05-01", "code": "Z", "horse_no": 1, "venue": "京都", "grade": None, "finish": 2, "surface": "芝", "dist": 3200}]
    facts = {"X": {"horses": {3: {"first": 0.2}}}}
    p = A.prev_info(hist, "2026-12-27", facts)
    assert p["p_venue"] == "東京" and p["p_grade"] == "GI" and p["p_fin"] == 12 and p["p_first"] == 0.2
    assert p["long_top3"] is True                       # 2025 の京都3200m 2着（当日の1着は使わない）


def test_masks():
    import pandas as pd
    x = pd.DataFrame([{"p_venue": "東京", "p_grade": "GII", "p_fin": 11, "p_first": 0.1, "long_top3": False, "frame": 8}])
    m = {k: bool(v.iloc[0]) for k, v in A.masks(x).items()}
    assert m == {"Ha1": True, "Ha2": True, "Hb1": True, "Hb2": True, "Hc": False, "Hd": True, "He1": False, "He2": True}
