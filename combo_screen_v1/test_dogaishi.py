"""前走度外視のテスト（漏れ防止・定義どおりか）。ネット・非公開データは使わない。"""
from __future__ import annotations

import pandas as pd

from combo_screen_v1 import dogaishi as G


def run(date, finish, margin, passing="5-5", heads=16, code="2606050101", surface="ダート", dist=1800, no="3"):
    return {"date": date, "finish": finish, "margin": margin, "passing": passing, "heads": heads, "code": code,
            "surface": surface, "dist": dist, "horse_no": no}


def test_bad_good_definitions():
    assert G.is_bad(run("2026-01-01", 5, "+0.6"))
    assert not G.is_bad(run("2026-01-01", 5, "+0.4"))
    assert G.is_bad(run("2026-01-01", 6, None)) and not G.is_bad(run("2026-01-01", 5, None))
    assert not G.is_bad(run("2026-01-01", "中止", None)) and not G.is_good(run("2026-01-01", "中止", None))
    assert G.is_good(run("2026-01-01", 3, "+0.8")) and G.is_good(run("2026-01-01", 7, "+0.3"))
    assert not G.is_good(run("2026-01-01", 7, "+0.4"))


def frame(rows):
    return pd.DataFrame(rows)


def horses():
    # 3〜5走前に好走、前2走は凡走、そして今回より後（12/27）に1着＝使ってはいけない走り
    h = [run("2026-06-01", 2, "+0.1", code="2605010101"), run("2026-07-01", 8, "+0.9", code="2605010201"),
         run("2026-08-01", 6, "+0.5", code="2605010301"),
         run("2026-10-01", 9, "+1.2", passing="14-14", code="2606010101"),
         run("2026-11-20", 10, "+1.5", passing="15-15", code="2606020101", surface="芝"),
         run("2026-12-27", 1, "-0.3", code="2606050801")]
    return {"H1": {"history": h}}


def test_flags_use_only_past_runs():
    d = frame([{"date": "2026-12-26", "horse": "H1", "surface": "ダート", "dist": 1800, "klass": "1勝",
                "prev_finish": "10着以下", "interval": "4〜8週"}])
    rix = {"2606020101": ("1勝", "良", {3: 2})}
    out = G.flags(d.copy(), horses(), rix, {})
    r = out.iloc[0]
    assert r["r1a"] and r["r1b"]            # 前走（11/20）と前2走（10/1）が凡走。12/27 の1着は見ない
    assert r["r2"]                           # 3〜5走前＝8/1・7/1・6/1。6/1（5走前）の2着が好走
    assert r["p1_outside"]                   # 前走で2コーナー外を併走
    assert r["p1_cond"]                      # 前走は芝（今回ダート）
    assert r["p1_any"]


def test_r2_window_is_p3_to_p5():
    h = {"H1": {"history": [run("2026-05-01", 1, "-0.2"), run("2026-06-01", 9, "+1.0"), run("2026-07-01", 9, "+1.0"),
                            run("2026-08-01", 9, "+1.0"), run("2026-09-01", 9, "+1.0"), run("2026-10-01", 9, "+1.0")]}}
    d = frame([{"date": "2026-11-01", "horse": "H1", "surface": "ダート", "dist": 1800, "klass": "1勝", "prev_finish": "", "interval": ""}])
    assert not G.flags(d.copy(), h, {}, {}).iloc[0]["r2"]          # 好走は6走前＝窓の外
    h["H1"]["history"][3] = run("2026-08-01", 3, "+0.4")              # 3走前に好走
    assert G.flags(d.copy(), h, {}, {}).iloc[0]["r2"]


def test_late_start_needs_history():
    runs = [run("2026-01-01", 5, "+0.6", passing="2-2"), run("2026-02-01", 5, "+0.6", passing="3-3"),
            run("2026-03-01", 9, "+1.0", passing="12-12")]
    o = G.reasons(runs, 2, {"surface": "ダート", "dist": 1800, "klass": "1勝"}, {}, {})
    assert o["late"]                                                  # ふだん 0.07〜0.13 → 0.73
    o1 = G.reasons(runs[1:], 1, {"surface": "ダート", "dist": 1800, "klass": "1勝"}, {}, {})
    assert not o1["late"]                                             # それ以前が1走だけなら判定しない


def test_going_reason_front_day():
    runs = [run("2026-03-01", 9, "+1.0", passing="12-12", code="2606010101")]
    today = {"surface": "ダート", "dist": 1800, "klass": "1勝"}
    assert not G.reasons(runs, 0, today, {"2606010101": ("1勝", "良", {})}, {})["going"]
    assert G.reasons(runs, 0, today, {"2606010101": ("1勝", "重", {})}, {})["going"]
    assert G.reasons(runs, 0, today, {"2606010101": ("1勝", "良", {})}, {("2026-03-01", "06", "ダート"): 0.6})["going"]


def test_front_baseline_uses_2018_2021_only(monkeypatch):
    seen = {}
    from baba_bias_v1 import core
    import baba_bias_v1.baselines as bl
    races = [{"date": "2021-12-31", "code": "2106010101"}, {"date": "2022-01-05", "code": "2206010101"}]
    monkeypatch.setattr(bl, "load_races", lambda _d: iter(races))
    monkeypatch.setattr(core, "build_baselines", lambda rs, built_from=None: seen.setdefault("rs", rs) and {})
    monkeypatch.setattr(core, "day_scores", lambda rs, base: {})
    G.front_days("x")
    assert [r["date"] for r in seen["rs"]] == ["2021-12-31"]
