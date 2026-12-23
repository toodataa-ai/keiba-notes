import pandas as pd

from combo_screen_v1.weight_drop import analyze as A


def test_table_weights_reads_kg():
    page = {"tables": [[["枠番", "馬番", "馬名", "騎手名 斤量"], ["1", "1", "x", "武 豊 58.0⟨/keiba/directory/jockey/00666/⟩"],
                        ["1", "2", "y", "C.ルメール 55"], ["2", "3", "z", ""]]]}
    assert A.table_weights(page) == {1: 58.0, 2: 55.0}


def test_race_rule():
    assert A.race_rule({"pages": {"denma": {"text": "3歳以上 1勝クラス ハンデ 本賞金"}}}) == "ハンデ"
    assert A.race_rule({"pages": {"denma": {"text": "なし"}}}) is None


def test_apprentice_rule():
    rows = pd.DataFrame([{"jockey": "a", "date": "2019-03-02", "finish": 1}, {"jockey": "a", "date": "2019-04-01", "finish": 5},
                         {"jockey": "old", "date": "2018-01-06", "finish": 3}])
    f = A.apprentice_fn(rows)
    assert f("a", "2020-01-01") and not f("a", "2025-01-01")        # 5年を過ぎたら外れる
    assert not f("old", "2019-01-01")                                # データの最初から乗っている騎手は見習いにしない
