"""理論の材料の漏れ防止テスト：ある日以降の結果を書き換えても、その日以前の材料・印は変わらない。
  python3 -m pytest theory_eval_v1/test_features.py -q"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from market_residual_v1.test_bigdata import make_horses, resync  # noqa: E402
from market_residual_v1.test_features import DATES, EF, make_races, scramble  # noqa: E402
from theory_eval_v1.features import FLAG_NAMES, build  # noqa: E402


def items(races):
    out = []
    for race, rows in races:
        laps = [["200m", "400m", "600m", "800m"], ["12.0(12.0)", "23.0(11.0)", "34.5(11.5)", "46.0(11.5)"],
                ["1000m", "1200m", "1400m", "1600m"], ["57.0(11.0)", "68.0(11.0)", "79.0(11.0)", "90.0(%.1f)" % (10.5 + rows[0]["finish"] / 10)]]
        corner = [["コーナー", "通過順位"], ["4コーナー", "(%d,%d)%d" % (rows[0]["no"], rows[1]["no"], rows[2]["no"])]]
        rec = {"pages": {"result": {"tables": [laps, corner], "text": "馬場： 良 3歳以上 1勝クラス ハンデ 本賞金" if race["no"] == 11 else ""}}}
        rs = [dict(r, time=90.0 + r["finish"] * 0.2) for r in rows]
        out.append((rec, race, rs))
    return out


def feats(races, H):
    return {r[1]: (r[3], r[4]) for r in build(copy.deepcopy(items(races)), H, EF, since="2019-01-01")}


def test_future_does_not_change_theory_features():
    races, _, _ = make_races()
    H = make_horses(races)
    base = feats(races, H)
    for cut in DATES[4::4]:
        alt = scramble(races, cut)
        a = feats(alt, resync(alt, H, cut))
        for race, _ in races:
            if race["date"] < cut:
                assert a[race["code"]] == base[race["code"]], (cut, race["code"])


def test_flags_fire():
    races, _, _ = make_races()
    base = feats(races, make_horses(races))
    F = [f for X, Fs in base.values() for f in Fs]
    fired = {FLAG_NAMES[i] for f in F for i, v in enumerate(f) if v}
    assert len(fired) >= 6, fired


def test_own_result_does_not_change_own_features():
    """そのレース自身の結果（着順・タイム・通過順・人気・オッズ）を書き換えても、そのレースの材料は変わらない"""
    races, _, _ = make_races()
    H = make_horses(races)
    base = feats(races, H)
    for idx in (20, 55, 90, 100):
        alt = copy.deepcopy(races)
        race, rows = alt[idx]
        fin = [r["finish"] for r in rows]
        for r, f in zip(rows, reversed(fin)):
            r["finish"] = f; r["last3"] = 50 - r["last3"]; r["pop"] = 11 - r["pop"]; r["pass"] = [11 - x for x in r["pass"]]
        H2 = copy.deepcopy(H)
        for r in rows:
            for x in H2[r["horse"]]["runs"]:
                if x["code"] == race["code"]:
                    x.update(finish=r["finish"], ninki=r["pop"], margin="+3.0", passing="-".join(str(v) for v in r["pass"]), time="2:00.0")
        assert feats(alt, H2)[race["code"]] == base[race["code"]], race["code"]


def test_live_card_theory_uses_only_past_and_card():
    """開催日の当てはめ：今回の斤量（出馬表）と過去の記録だけで印を作る。ハンデ戦の斤量減に印がつき、倍率は打ち切りの範囲内"""
    from theory_eval_v1.features import TheoryState
    from theory_eval_v1.live import ADOPTED, card_theory
    races, _, _ = make_races()
    H = make_horses(races)
    st = TheoryState(H, EF)
    import itertools
    its = items(races)
    for d, g in itertools.groupby(sorted(its, key=lambda t: t[1]["date"]), key=lambda t: t[1]["date"]):
        st.update(d, list(g))
    last = max(r["date"] for r, _ in races)
    hids = list(H)[:6]
    hists = {i + 1: (h, [dict(x, carried=57.0) for x in H[h]["runs"]]) for i, h in enumerate(hids)}
    card = {"date": "2099-01-01", "venue": "東京", "surface": "芝", "distance_m": 1600, "weight_rule": "ハンデ", "race_no": 11,
            "going_cells": ["芝 良"], "horses": [{"number": i + 1, "weight_kg": 54.0 if i == 0 else 57.0, "sire": None} for i in range(6)]}
    out = card_theory(st, card, hists)
    assert last < card["date"]
    assert any(m["flag"] == "t0_handicap_drop" for m in out[1]["marks"])
    assert not any(m["flag"] == "t0_handicap_drop" for m in out[2]["marks"])
    lo, hi = ADOPTED["cap"]
    assert all(lo <= v["mult_theory"] <= hi for v in out.values())
