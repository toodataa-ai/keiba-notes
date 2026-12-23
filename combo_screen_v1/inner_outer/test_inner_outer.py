import pandas as pd

from combo_screen_v1.inner_outer import analyze as A


def test_frame_of():
    assert [A.frame_of(n, 8) for n in range(1, 9)] == list(range(1, 9))
    # 16頭：各枠2頭
    assert [A.frame_of(n, 16) for n in (1, 2, 3, 15, 16)] == [1, 1, 2, 8, 8]
    # 18頭：余り2 → 7枠・8枠が3頭（13〜15＝7枠、16〜18＝8枠）
    assert [A.frame_of(n, 18) for n in (12, 13, 15, 16, 18)] == [6, 7, 7, 8, 8]
    # 10頭：余り2 → 1〜6枠1頭、7枠＝7・8、8枠＝9・10
    assert [A.frame_of(n, 10) for n in (6, 7, 8, 9, 10)] == [6, 7, 7, 8, 8]
    assert A.frame_of("x", 10) is None and A.frame_of(11, 10) is None


def test_hist_uses_only_before(monkeypatch):
    hist = [{"date": "2026-04-01", "finish": 12, "horse_no": "1", "heads": 16, "margin": "+2.1"},
            {"date": "2026-05-01", "finish": 14, "horse_no": "3", "heads": 16, "margin": "+3.2"},
            {"date": "2026-06-01", "finish": 1, "horse_no": "16", "heads": 16, "margin": "-0.1"}]   # 当日（使わない）
    monkeypatch.setattr(A, "load_horses", lambda d: {"h": {"history": hist}})
    c = A.add_hist(pd.DataFrame([{"horse": "h", "date": "2026-06-01"}]), None)
    assert c.loc[0, "prev_frame"] == 2 and c.loc[0, "prev_margin"] == 3.2 and c.loc[0, "bad_streak"] == 2


def test_c08_mask_uses_full_definition():
    x = pd.DataFrame({"frame": [8, 3, 8, 8], "pop": [11, 11, 5, 11], "prev_finish": ["10着以下"] * 3 + ["6〜9着"], "odds": [30.0] * 4})
    assert list(A.c08_mask(x)) == [True, False, False, False]
