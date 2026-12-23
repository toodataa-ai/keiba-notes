from combo_screen_v1.hidden_form import analyze as A


def test_race_facts():
    race = {"n": 10, "venue": "中山"}
    rows = [{"no": 1, "finish": 9, "pass": [1, 1, 1, 2], "last3": 38.0},      # 先行で9着
            {"no": 2, "finish": 8, "pass": [3, 3, 3, 3], "last3": 37.5},      # 先行で8着
            {"no": 3, "finish": 1, "pass": [10, 10, 9, 9], "last3": 34.0},
            {"no": 4, "finish": 6, "pass": [8, 8, 8, 8], "last3": 34.5},      # 上がり2位、4角後方
            {"no": 5, "finish": 2, "pass": [5, 5, 5, 5], "last3": 34.5}]
    f = A.race_facts(race, rows)
    assert f["collapse"] is True                                   # 先行(1,2番)の着順比の平均 0.85 ≥ 0.6
    assert f["horses"][4]["l3rank"] == 2 and f["horses"][5]["l3rank"] == 2
    assert f["horses"][4]["last"] == 0.8 and f["horses"][1]["first"] == 0.1


def test_course_tables_disjoint():
    assert not (A.SMALL & A.WIDE) and len(A.SMALL | A.WIDE) == 10
