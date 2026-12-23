"""combo_screen_v1/live（事前記録）のテスト。ネット・非公開データは使わない。
  python3 -m pytest -q combo_screen_v1/live
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

import combo_screen_v1.live.record as R
import combo_screen_v1.live.summarize as S
from combo_screen_v1.live import fail_issue as FI
from combo_screen_v1.live import freeze as FZ

HERE = Path(__file__).resolve().parent


# ---------- 条件の固定 ----------
def test_conditions_frozen():
    d = json.loads((HERE / "conditions_v1.json").read_text(encoding="utf-8"))
    cs = d["conditions"]
    assert [c["id"] for c in cs] == [f"C{i:02d}" for i in range(1, 14)]
    assert sum(c["mode"] == "all" for c in cs) == 4
    assert sum(c["mode"] == "20-50:win" for c in cs) == 4
    assert sum(c["mode"] == "10+:win" for c in cs) == 5
    for c in cs:
        assert c["e_target"] == FZ.e_target(c["final_check"]["ae"])
    assert [c["id"] for c in cs if c["chokuzen"]] == ["C08"]
    # 研究の結果ファイルから作り直しても同じ（条件をあとから変えていない）
    assert FZ.build()["conditions"] == cs


def test_freeze_refuses_overwrite():
    with pytest.raises(SystemExit):
        FZ.main()


# ---------- 判定 ----------
def row(**kw):
    base = {k: None for k in R.CARD_KEYS}
    base.update(kw)
    return base


def test_card_match_and_odds_band():
    r = row(surface="ダート", sire_line="シアトルスルー系", nichi_band="開催中盤(4〜6日目)", interval="4〜8週", surf_change="同じ芝ダ")
    cand = R.card_match(r)
    assert set(cand) == {"C03", "C09", "C10", "C11", "C12", "C13"}
    assert set(R.odds_match(cand, 5.0, 2)) == {"C03"}                     # 10倍未満は穴馬の条件に入らない
    assert set(R.odds_match(cand, 10.0, 5)) == set(cand)                  # 10倍ちょうどは入る
    assert R.odds_match(cand, None, None) == []                           # オッズなし＝該当なし


def test_20_50_band_edges():
    r = row(dist_band="1700〜2000m", starts_band="4〜9戦")
    cand = R.card_match(r)
    assert cand == ["C07"]
    assert R.odds_match(cand, 19.9, 8) == []
    assert R.odds_match(cand, 20.0, 8) == ["C07"]
    assert R.odds_match(cand, 49.9, 12) == ["C07"]
    assert R.odds_match(cand, 50.0, 13) == []


def test_pop_condition_uses_morning_rank():
    r = row(frame_band="外枠(7〜8)", prev_finish="10着以下")
    cand = R.card_match(r)
    assert "C08" in cand                                                   # 人気は朝の時点では決めない
    assert "C08" in R.odds_match(cand, 30.0, 10)
    assert "C08" not in R.odds_match(cand, 30.0, 9)


def test_write_once(tmp_path):
    p = tmp_path / "a" / "card-x.json"
    assert R.write_once(p, {"v": 1})
    assert not R.write_once(p, {"v": 2})
    assert json.loads(p.read_text())["v"] == 1


# ---------- 朝の記録 ----------
def card(start="2026-12-26T12:00:00+09:00", surface="ダート"):
    hs = [{"number": i, "frame": (i + 1) // 2, "name": f"H{i}", "sex": "牡", "age": 4, "sportnavi_horse_id": f"20220000{i:02d}"} for i in range(1, 9)]
    return {"date": "2026-12-26", "start_at": start, "surface": surface, "distance_m": 1800, "class": "2勝クラス",
            "race_name": "テスト", "field_size": 8, "horses": hs}


def fake_horses():
    """馬1：前走 11/20（6着）と、未来の 12/27 のレース（使ってはいけない）。ほかは記録なし。"""
    return {"2022000001": {"birth": "2022-03-01", "ped": {"sire": "X"},
                           "history": [{"date": "2026-10-01", "finish": 3, "surface": "ダート", "dist": 1800},
                                       {"date": "2026-11-20", "finish": 6, "surface": "ダート", "dist": 1800, "ninki": 5},
                                       {"date": "2026-12-27", "finish": 1, "surface": "芝", "dist": 2000, "ninki": 1}]}}


@pytest.fixture
def rec_env(tmp_path, monkeypatch):
    import sire_db_v1.debut_common as dc
    import sire_db_v1.lineage as ln
    monkeypatch.setattr(R, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(dc, "load_horses", lambda _d: fake_horses())
    monkeypatch.setattr(ln, "lineage_map", lambda hs: ({}, None))
    monkeypatch.setattr(R, "data_last_date", lambda _d: "2026-12-21")
    return tmp_path


def test_card_uses_only_past_history(rec_env):
    now = datetime(2026, 12, 25, 22, 0, tzinfo=timezone.utc)
    res = R.run_card(Path("x"), "2026-12-26", get=object(), codes=["2609050610"], cards={"2609050610": card()}, now=now)
    assert res["saved"] == 1 and not res["errors"]
    o = json.loads(next((rec_env / "records").glob("2026-12-26/*/card-*.json")).read_text(encoding="utf-8"))
    h1 = o["horses"][0]
    assert h1["features"]["prev_finish"] == "6〜9着"            # 12/27 の1着（未来）は使わない
    assert h1["features"]["interval"] == "4〜8週"               # 11/20 → 12/26 は36日
    assert h1["features"]["starts_band"] == "1〜3戦"             # 当日より前の2走
    assert h1["features"]["nichi_band"] == "開催中盤(4〜6日目)"
    assert "C04" in h1["cand"]
    assert o["horses"][1]["missing"] and o["horses"][1]["features"]["starts_band"] is None
    assert o["horses"][1]["features"]["age_band"] is None        # 出走歴のない馬は年齢を使わない（研究の表と同じ）
    assert o["data_stale"] is False
    for k in ("captured_at", "race_id", "code", "start_at"):
        assert o[k]
    # 2回目は書かない
    res2 = R.run_card(Path("x"), "2026-12-26", get=object(), codes=["2609050610"], cards={"2609050610": card()}, now=now)
    assert res2["saved"] == 0 and res2["skipped"][0]["why"] == "保存済み"


def test_card_skips_jump_and_started(rec_env):
    now = datetime(2026, 12, 26, 4, 0, tzinfo=timezone.utc)      # 13:00 JST
    res = R.run_card(Path("x"), "2026-12-26", get=object(), codes=["2609050601", "2609050602"],
                     cards={"2609050601": card(surface="障害"), "2609050602": card(start="2026-12-26T12:00:00+09:00")}, now=now)
    assert res["saved"] == 0
    assert [s["why"] for s in res["skipped"]] == ["平地でない（障害）", "発走後"]


def tfw_html(odds: dict) -> str:
    tr = "".join(f"<tr><td>{(n + 1) // 2}</td><td>{n}</td><td>H{n}</td><td>{o}</td></tr>" for n, o in odds.items())
    return f"<html><table><tr><th>枠</th><th>馬番</th><th>馬名</th><th>単勝</th></tr>{tr}</table></html>"


def test_odds_stage(rec_env):
    R.run_card(Path("x"), "2026-12-26", get=object(), codes=["2609050610"], cards={"2609050610": card()},
               now=datetime(2026, 12, 25, 22, 0, tzinfo=timezone.utc))
    od = {n: o for n, o in zip(range(1, 9), [12.5, 3.1, 4.0, 8.0, 25.0, 40.0, 60.0, 9.0])}
    res = R.run_odds("2026-12-26", now=datetime(2026, 12, 26, 0, 20, tzinfo=timezone.utc), odds_pages={"2609050610": tfw_html(od)})
    assert res["saved"] == 1, res
    o = json.loads(next((rec_env / "records").glob("2026-12-26/*/odds-*.json")).read_text(encoding="utf-8"))
    h = {x["no"]: x for x in o["horses"]}
    assert h[1]["win_odds"] == 12.5 and h[2]["pop"] == 1 and h[7]["pop"] == 8
    # 発走2分前を過ぎたら取らない（欠測）・2回目は取らない
    res2 = R.run_odds("2026-12-26", now=datetime(2026, 12, 26, 0, 30, tzinfo=timezone.utc), odds_pages={"2609050610": tfw_html(od)})
    assert res2["saved"] == 0 and "保存済み" in res2["skipped"][0]["why"]
    res3 = R.run_odds("2026-12-26", now=datetime(2026, 12, 26, 2, 59, tzinfo=timezone.utc), odds_pages={})
    assert res3["skipped"][0]["why"].startswith("発走直前")


# ---------- 集計・判定 ----------
def put_race(root: Path, code: str, date: str, match: dict, odds: dict):
    d = root / date / code
    d.mkdir(parents=True)
    (d / "card-1.json").write_text(json.dumps({"code": code, "date": date, "race_id": code}), encoding="utf-8")
    (d / "odds-1.json").write_text(json.dumps({"horses": [{"no": n, "win_odds": o, "match": match.get(n, [])} for n, o in odds.items()]}), encoding="utf-8")


def test_summarize_and_judge_once(tmp_path, monkeypatch):
    root = tmp_path / "records"
    monkeypatch.setattr(S, "RECORDS", root)
    odds = {1: 2.0, 2: 4.0, 3: 4.0, 4: 99.0}
    res = {}
    for i in range(40):
        code = f"26090506{i:02d}"
        put_race(root, code, "2026-12-26", {1: ["C03"]}, odds)
        win = 1 if i % 2 == 0 else 2
        res[code] = {"rows": {1: {"finish": 1 if win == 1 else 2, "odds": 2.2}, 2: {"finish": 1 if win == 2 else 3, "odds": 3.8},
                              3: {"finish": 4, "odds": 4.1}, 4: {"finish": None, "odds": None}},       # 4番は取消（確定オッズなし）
                     "place": {1: 110, 2: 130, 3: 150}}
    monkeypatch.setattr(S, "load_results", lambda _d, _c: res)
    jp = tmp_path / "j.json"
    s = S.summarize(Path("x"), "2026-12-29", judg_path=jp)
    c3 = next(c for c in s["conditions"] if c["id"] == "C03")["stats"]
    # 取消の馬を外して朝のオッズをそろえ直す：1/2 ÷ (1/2+1/4+1/4) = 0.5
    assert c3["n"] == 40 and c3["wins"] == 20 and abs(c3["exp"] - 20.0) < 1e-9 and c3["ae"] == 1.0
    assert c3["roi"] == pytest.approx(20 * 220 / 4000)
    assert c3["place_roi"] == pytest.approx(1.1)
    assert s["missing"]["races_used"] == 40
    assert not jp.exists()                                       # 目標（198）に届いていない＝判定しない
    # 期限を過ぎた集計では1回だけ判定し、その後は書き換えない
    s2 = S.summarize(Path("x"), "2029-01-02", judg_path=jp)
    assert "C03" in s2["new_judgments"]
    j = json.loads(jp.read_text(encoding="utf-8"))
    assert j["C03"]["verdict"].startswith("不採用") and j["C03"]["reason"].startswith("期限")
    s3 = S.summarize(Path("x"), "2029-02-01", judg_path=jp)
    assert s3["new_judgments"] == []
    assert json.loads(jp.read_text(encoding="utf-8"))["C03"]["judged_on"] == "2029-01-02"


def test_verdict_rules():
    assert S.verdict({"lo": 1.05, "p_one": 0.001}).startswith("提案")
    assert S.verdict({"lo": 1.01, "p_one": 0.02}).startswith("参考")
    assert S.verdict({"lo": 0.9, "p_one": 0.2}).startswith("不採用")


def test_missing_morning_odds_excluded(tmp_path, monkeypatch):
    root = tmp_path / "records"
    monkeypatch.setattr(S, "RECORDS", root)
    put_race(root, "2609050601", "2026-12-26", {1: ["C03"]}, {1: 2.0, 2: None})
    monkeypatch.setattr(S, "load_results", lambda _d, _c: {"2609050601": {"rows": {1: {"finish": 1, "odds": 2.0}, 2: {"finish": 2, "odds": 2.0}}, "place": {}}})
    s = S.summarize(Path("x"), "2026-12-29", judg_path=tmp_path / "j.json")
    assert s["missing"]["starter_without_odds"] == 1 and s["missing"]["races_used"] == 0


# ---------- 失敗の Issue ----------
def test_fail_issue_decide():
    assert FI.decide("card", "2026-12-26", "success", {"errors": []}) is None
    it = FI.decide("card", "2026-12-26", "success", {"errors": [{"code": "2609050601", "error": "x"}]})
    assert it["title"] == "2026-12-26 事前記録（combo_live）の失敗"
    assert FI.decide("odds", "2026-12-26", "failure", None) is not None
    assert FI.decide("odds", "2026-12-26", "success", None) is not None       # 報告ファイルなし＝失敗扱い


# ---------- HANDOFF.md ----------
def test_handoff_only_touches_claude_block():
    from combo_screen_v1.live import handoff as H
    base = "# ChatGPT の研究\nA\n\n# Claude の研究（combo_screen_v1）｜2026-12-22\nB\n\n# ChatGPT の追記\nC\n"
    t1 = H.update(base, "### 途中経過1\nx")
    assert t1 is not None and H.START in t1
    assert t1.index(H.START) < t1.index("# ChatGPT の追記")        # Claude の節の中に入る
    assert H.strip_block(t1).replace("\n", "") == base.replace("\n", "")
    t2 = H.update(t1, "### 途中経過2\ny")
    assert "途中経過1" not in t2 and "途中経過2" in t2
    assert H.strip_block(t2) == H.strip_block(t1)
    assert H.update("# ChatGPT だけ\n", "x") is None                  # Claude の見出しが無ければ書かない


def test_focus_streak_and_weeks():
    def r(date, code, win, top3=0, pay=0.0, pp=0):
        return {"date": date, "code": code, "no": 1, "match": ["C08"], "p_m": 0.03, "p_f": 0.03, "win": win,
                "top3": max(top3, win), "win_pay": pay, "place_pay": pp}
    rows = [r("2026-12-26", "a", 0), r("2026-12-27", "b", 1, pay=3000, pp=800), r("2026-12-28", "c", 0),
            r("2027-01-04", "d", 0), r("2027-01-05", "e", 0)]
    f = S.focus_stats(rows)
    assert f["last_win_date"] == "2026-12-27" and f["losing_streak"] == 3
    assert [w["week"] for w in f["weeks"]] == ["2026-12-26", "2027-01-02"]
    assert f["weeks"][0]["cum_n"] == 3 and f["weeks"][0]["cum_roi"] == 10.0
    assert f["weeks"][1]["cum_n"] == 5 and f["weeks"][1]["cum_roi"] == 6.0
    assert S.focus_stats([])["weeks"] == [] and S.focus_stats([])["losing_streak"] == 0
