"""漏れ防止のテスト：特徴の計算に、そのレースの日以降のデータが混ざらないこと。
架空のレースを作り、「ある日以降の結果・オッズ・馬場・馬体重を書き換えても、その日以前の特徴は1つも変わらない」ことを確かめる。
  python3 -m pytest market_residual_v1/test_features.py -q"""
from __future__ import annotations

import copy
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from market_residual_v1.features import ALL_NAMES, NAMES, State, build_rows  # noqa: E402

VENUES = ["東京", "京都"]
DATES = ["2019-01-%02d" % d for d in range(5, 29, 3)] + ["2019-02-%02d" % d for d in range(1, 28, 3)]


EF = [0.05 + 0.1 * i for i in range(10)]


def make_races(seed=0):
    rnd = random.Random(seed)
    horses = ["h%03d" % i for i in range(120)]
    races = []
    for d in DATES:
        for v in VENUES:
            for no in (1, 5, 11):
                field = rnd.sample(horses, 10)
                surface = rnd.choice(["芝", "ダート"])
                finish = list(range(1, 11)); rnd.shuffle(finish)
                rows = []
                for i, h in enumerate(field):
                    rows.append({"horse": h, "no": i + 1, "finish": finish[i], "odds": round(rnd.uniform(1.5, 80), 1),
                                 "pop": rnd.randint(1, 10), "last3": round(rnd.uniform(33, 39), 1), "pass": [rnd.randint(1, 10), rnd.randint(1, 10)],
                                 "jockey": "j%d" % rnd.randint(1, 8), "trainer": "t%d" % rnd.randint(1, 8), "weight": rnd.randint(400, 560)})
                code = "19%s01%s%02d" % ("05" if v == "東京" else "08", d[-2:], no)
                races.append(({"code": code, "date": d, "venue": v, "no": no, "surface": surface,
                               "dist": rnd.choice([1200, 1600, 2000, 2400]), "going": rnd.choice(["良", "良", "稍重", "重"])}, rows))
    sire_of = {h: "s%d" % (int(h[1:]) % 7) for h in horses}
    line_of = {"s0": "シアトルスルー系"}
    return races, sire_of, line_of


def feats(races, sire_of, line_of):
    # v2 の B を動かすため、期待着順の表を渡し、1日1レースでも傾向を測る（本番は2018年で固定・4レース以上）
    rows = build_rows(copy.deepcopy(races), State(sire_of, line_of, ef=EF, min_day_races=1), since="2019-01-01")
    return {r[1]: r[2] for r in rows}


def scramble(races, cut_date, keep_code=None, seed=1):
    """cut_date 以降のレースの結果・オッズ・上がり・通過順・馬体重・馬場を入れ替える（keep_code のレースの馬場は朝の代用に使わない11Rなので任意）"""
    rnd = random.Random(seed)
    out = copy.deepcopy(races)
    for race, rows in out:
        if race["date"] < cut_date:
            continue
        fin = [r["finish"] for r in rows]; rnd.shuffle(fin)
        for r, f in zip(rows, fin):
            r["finish"] = f; r["odds"] = round(rnd.uniform(1.5, 80), 1); r["last3"] = round(rnd.uniform(33, 39), 1)
            r["pass"] = [rnd.randint(1, 10)]; r["weight"] = rnd.randint(400, 560); r["pop"] = rnd.randint(1, 10)
        if race["no"] != 1:          # 朝の代用（その日の最初のレース）以外の馬場は変えてよい
            race["going"] = rnd.choice(["良", "不良"])
    return out


def test_future_data_does_not_change_features():
    races, s, l = make_races()
    base = feats(races, s, l)
    for cut in DATES[3:]:
        alt = feats(scramble(races, cut), s, l)
        for race, _ in races:
            if race["date"] < cut:
                assert alt[race["code"]] == base[race["code"]], (cut, race["code"])


def test_same_day_results_do_not_change_features():
    """同じ日の他のレース（1R・5R）の結果は、11Rの特徴に入らない（朝に固定するため）。
    ただし朝の馬場の代用（その日の最初のレースの馬場）だけは使う。"""
    races, s, l = make_races()
    base = feats(races, s, l)
    d = DATES[5]
    alt = copy.deepcopy(races)
    rnd = random.Random(3)
    for race, rows in alt:
        if race["date"] == d and race["no"] != 11:
            fin = [r["finish"] for r in rows]; rnd.shuffle(fin)
            for r, f in zip(rows, fin):
                r["finish"] = f; r["odds"] = 2.0 + f; r["last3"] = 30 + f
    a = feats(alt, s, l)
    for race, _ in races:
        if race["date"] == d:
            assert a[race["code"]] == base[race["code"]]


def test_own_result_does_not_change_own_features():
    races, s, l = make_races()
    base = feats(races, s, l)
    for idx in (10, 40, 90):
        alt = copy.deepcopy(races)
        race, rows = alt[idx]
        for r in rows:
            r["finish"] = 11 - r["finish"]; r["last3"] = 50 - r["last3"]; r["weight"] = 999; r["pop"] = 1
        assert feats(alt, s, l)[race["code"]] == base[race["code"]]


def test_state_refuses_to_look_back():
    races, s, l = make_races()
    st = State(s, l)
    race, rows = races[30]
    st.update(race["date"], [(race, rows)])
    with pytest.raises(ValueError):
        st.feature(race, rows, False)


def test_features_change_with_past_data():
    """対照：前日までの結果を変えれば特徴は変わる（テストが何も見ていないわけではないことの確認）"""
    races, s, l = make_races()
    base = feats(races, s, l)
    alt = scramble(races, DATES[0])
    a = feats(alt, s, l)
    last_day = [r["code"] for r, _ in races if r["date"] == DATES[-1]]
    assert any(a[c] != base[c] for c in last_day)
    assert len(base[last_day[0]][0]) == len(ALL_NAMES)


def test_v2_features_are_used():
    """A・B が実際に0以外の値を取る（テストが空回りしていないことの確認）"""
    races, s, l = make_races()
    base = feats(races, s, l)
    ia, ib = ALL_NAMES.index("race_level"), ALL_NAMES.index("bias_against")
    xs = [x for X in base.values() for x in X]
    assert any(x[ia] != 0 for x in xs) and any(x[ib] != 0 for x in xs)


def test_v2_future_wins_do_not_change_race_level():
    """前走の相手が、今回のレースの日以降に勝っても A は変わらない（勝ちの記録は前日まで）"""
    races, s, l = make_races()
    base = feats(races, s, l)
    ia = ALL_NAMES.index("race_level")
    for cut in DATES[4:]:
        alt = feats(scramble(races, cut, seed=7), s, l)
        for race, _ in races:
            if race["date"] < cut:
                assert [x[ia] for x in alt[race["code"]]] == [x[ia] for x in base[race["code"]]]
