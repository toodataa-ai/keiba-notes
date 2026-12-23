import numpy as np
import pandas as pd

from combo_screen_v1 import place as P
from combo_screen_v1 import screen as S


def test_bands():
    d = pd.DataFrame({"pop": [1, 3, 4, 6, 7, 9, 10, 18]})
    assert list(P.band_rows(d, "p1_3")["pop"]) == [1, 3]
    assert list(P.band_rows(d, "p4_6")["pop"]) == [4, 6]
    assert list(P.band_rows(d, "p10")["pop"]) == [10, 18]
    assert len(P.band_rows(d, "all")) == 8


def test_baseline_is_popularity_top3_rate():
    s = {"one": 10, "win": 1, "exp": 0.5, "var": 0.4, "placed": 4, "p_place": 2.0, "pvar": 1.5, "ret": 0, "pay": 500, "pay_ok": 10,
         "top3": 4, "b_top3": 2.0, "bvar": 1.6, "b_win": 0.5, "f1": 1, "f2": 2, "f3": 1}
    st = S.stats(s, P.TG)
    assert st["ae"] == 2.0 and st["place_roi"] == 0.5        # 3着内 4 ÷ 人気の基準 2.0、複勝 500円÷10走


def test_c_mask_uses_odds_band():
    rows = {"frame_band": ["外枠(7〜8)"] * 2, "pop_band": ["10番人気〜"] * 2, "prev_finish": ["10着以下"] * 2, "odds": [25.0, 60.0]}
    d = pd.DataFrame(rows)
    for c in P.CONDS:
        for x in c["cond"]:
            if x["key"] not in d:
                d[x["key"]] = "該当なし"
    assert list(P.c_mask(d)) == [True, False]
