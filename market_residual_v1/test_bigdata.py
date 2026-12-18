"""大規模探索 v3 の漏れ防止テスト：馬の履歴・関係者の A/E に、そのレースの日以降の記録が混ざらないこと。
  python3 -m pytest market_residual_v1/test_bigdata.py -q"""
from __future__ import annotations

import copy
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from market_residual_v1.bigdata import V3_NAMES, build_rows_v3  # noqa: E402
from market_residual_v1.features import State  # noqa: E402
from market_residual_v1.test_features import DATES, EF, make_races, scramble  # noqa: E402


def make_horses(races, seed=0):
    """結果ページの架空レースから、馬のページの履歴（同じ出走）と、2018年の古い出走を作る"""
    rnd = random.Random(seed)
    H = {}
    for race, rows in races:
        for r in rows:
            h = H.setdefault(r["horse"], {"sire": "s1", "dam": "d%d" % rnd.randint(1, 9), "damsire": "ds%d" % rnd.randint(1, 4),
                                          "owner": "o%d" % rnd.randint(1, 5), "breeder": "b%d" % rnd.randint(1, 5),
                                          "birth": "2016-04-01", "sex": rnd.choice(["牡", "牝"]),
                                          "runs": [{"date": "2018-06-01", "code": "x", "race": "未勝利", "venue": "東京", "surface": "芝",
                                                    "dist": 1600, "heads": 12, "finish": rnd.randint(1, 12), "jockey_id": "j1",
                                                    "carried": 55.0, "ninki": rnd.randint(1, 12), "odds": 10.0, "body_weight_diff": 2,
                                                    "margin": "+0.5", "passing": "03-04", "last3f": 35.0}]})
            h["runs"].append({"date": race["date"], "code": race["code"], "race": "1勝クラス", "venue": race["venue"],
                              "surface": race["surface"], "dist": race["dist"], "heads": len(rows), "finish": r["finish"],
                              "jockey_id": r["jockey"], "carried": 55.0 + (r["no"] % 3), "ninki": r["pop"], "odds": r["odds"],
                              "body_weight_diff": r["weight"] % 7 - 3, "margin": "+%.1f" % (r["finish"] * 0.2),
                              "passing": "-".join(str(x) for x in r["pass"]), "last3f": r["last3"]})
    for h in H.values():
        h["runs"].sort(key=lambda x: x["date"]); h["dates"] = [x["date"] for x in h["runs"]]
    return H


def resync(races, H, cut):
    """結果ページを書き換えたら、馬のページの同じ出走も書き換える（本物のデータと同じく両方に載るため）"""
    H = copy.deepcopy(H)
    by = {(race["code"], r["horse"]): (race, r) for race, rows in races for r in rows}
    for hid, h in H.items():
        for x in h["runs"]:
            if (x["code"], hid) in by and x["date"] >= cut:
                race, r = by[(x["code"], hid)]
                x.update(finish=r["finish"], ninki=r["pop"], odds=r["odds"], last3f=r["last3"], margin="+%.1f" % (r["finish"] * 0.3),
                         passing="-".join(str(v) for v in r["pass"]), body_weight_diff=r["weight"] % 5 - 2)
    return H


def feats(races, H, s, l):
    rows = build_rows_v3(copy.deepcopy(races), State(s, l, ef=EF, min_day_races=1), H, since="2019-01-01")
    return {r[1]: r[2] for r in rows}


def test_future_data_does_not_change_v3_features():
    races, s, l = make_races()
    H = make_horses(races)
    base = feats(races, H, s, l)
    for cut in DATES[3::3]:
        alt = scramble(races, cut)
        a = feats(alt, resync(alt, H, cut), s, l)
        for race, _ in races:
            if race["date"] < cut:
                assert a[race["code"]] == base[race["code"]], (cut, race["code"])


def test_same_day_results_do_not_change_v3_features():
    races, s, l = make_races()
    H = make_horses(races)
    base = feats(races, H, s, l)
    d = DATES[6]
    alt = copy.deepcopy(races)
    for race, rows in alt:
        if race["date"] == d and race["no"] != 11:
            for r in rows:
                r["finish"] = 11 - r["finish"]; r["odds"] = 99.0; r["last3"] = 40.0
    a = feats(alt, resync(alt, H, d), s, l)
    for race, _ in races:
        if race["date"] == d and race["no"] == 11:
            assert a[race["code"]] == base[race["code"]]


def test_v3_features_are_used():
    races, s, l = make_races()
    base = feats(races, make_horses(races), s, l)
    xs = [x for X in base.values() for x in X]
    assert len(xs[0]) == len(V3_NAMES)
    for k in ("prev_margin", "days_since", "jt_ae", "owner_ae", "carried", "dist_fit"):
        i = V3_NAMES.index(k)
        assert any(x[i] != 0 for x in xs), k
