"""weekend_v1 の判定の単体テスト（ChatGPT の条件の言葉の決まり・当日判定・記録の集計）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from weekend_v1 import judge as J          # noqa: E402
from weekend_v1 import friday as F         # noqa: E402


def facts(**kw):
    f = {"surface": "ダート", "dist": 1600, "sire": "X", "sire_line": "サンデーサイレンス系",
         "prev": {"date": "2026-11-01", "surface": "芝", "dist": 1800, "carried": 56.0, "jockey_id": "001"},
         "gap": 50, "gpt_age": 3, "carried": 56.0, "jockey_id": "001", "dirt_exp": False, "dirt_top3": False,
         "weight": None, "pop": None, "odds": None, "pre_pop": None, "pre_odds": None}
    f.update(kw)
    return f


def test_friday_unknowns_become_day():
    a = J.gpt_atoms(facts())
    assert a["F55"] == J.U                       # 芝→ダ。人気だけ分からない
    assert a["F56"] == J.U                       # 1600m は 1401〜1800 に入る
    assert J.gpt_atoms(facts(dist=1500))["F56"] == J.U
    assert J.gpt_atoms(facts(dist=2100))["F56"] is False
    assert J.gpt_atoms(facts(surface="芝"))["F55"] is False


def test_b01_needs_prev_dist_and_line_or_short():
    assert J.gpt_atoms(facts())["B01"] == J.U            # 1800→1600 は 200m 短縮
    assert J.gpt_atoms(facts(dist=1800))["B01"] is False  # 短縮なし・ダンチヒ系でない
    assert J.gpt_atoms(facts(dist=1800, sire_line="ダンチヒ系"))["B01"] == J.U
    assert J.gpt_atoms(facts(prev={}))["B01"] is False   # 前走距離不明
    f = facts(weight=530, odds=60.0)
    assert J.gpt_atoms(f)["B01"] is True
    assert J.gpt_atoms(facts(weight=520, odds=60.0))["B01"] is False
    assert J.gpt_atoms(facts(weight=530, odds=100.0))["B01"] is False


def test_f72_rider_change_and_gap():
    f = facts(gap=200, jockey_id="002", pop=12)
    assert J.gpt_atoms(f)["F72"] is True
    assert J.gpt_atoms(facts(gap=200, jockey_id="001", pop=12))["F72"] is False
    assert J.gpt_atoms(facts(gap=200, jockey_id=None, pop=12))["F72"] is False   # 騎手が分からなければ入れない


def test_f75_age_and_gap():
    assert J.gpt_atoms(facts(gpt_age=2, gap=7))["F75"] == J.U
    assert J.gpt_atoms(facts(gpt_age=2, gap=11))["F75"] is False


def test_e01_race_level_pop1():
    a = facts(dirt_exp=True, dirt_top3=False, pop=2)
    b = facts(dirt_exp=True, dirt_top3=False, pop=1)       # 1番人気も E01 の馬 → 非該当
    J.e01_field([a, b], False)
    assert J.gpt_atoms(a)["E01"] is False
    c = facts(surface="ダート", prev={"date": "2026-11-01", "surface": "ダート", "dist": 1600}, pop=1)
    a2 = facts(dirt_exp=True, dirt_top3=False, pop=3)
    J.e01_field([a2, c], False)
    assert J.gpt_atoms(a2)["E01"] is True


def test_provisional_uses_pre_odds_only():
    f = facts(pre_pop=2, pre_odds=4.0)
    assert J.gpt_atoms(f)["F55"] == J.U
    assert J.gpt_atoms(f, use_prov=True)["F55"] is True
    v = J.verdict(J.gpt_atoms(f)["F55"], J.gpt_atoms(f, use_prov=True)["F55"])
    assert v == {"v": "day", "prov": True}
    assert J.verdict(False) is None and J.verdict(True) == {"v": "yes"}


def test_shown_weight_filter_keeps_record():
    h = {"facts": {"prev_weight": 480}, "hits": [{"id": "B01", "v": "day"}, {"id": "F55", "v": "day"}, {"id": "C04", "v": "yes"}]}
    assert [x["id"] for x in F.shown(h)] == ["F55", "C04"]
    h["facts"]["prev_weight"] = 515
    assert [x["id"] for x in F.shown(h)] == ["B01", "F55", "C04"]
    assert len(h["hits"]) == 3                  # 記録は削らない


def test_settle_uses_confirmed_values():
    lst = {"surface": "ダート", "distance_m": 1600, "horses": [
        {"no": 1, "sire": "X", "sire_line": "サンデーサイレンス系", "hits": [{"id": "F55", "v": "day"}, {"id": "K8", "v": "yes"}],   # 試しの記録に残る K8 は数えない
         "facts": {k: v for k, v in facts().items() if k in ("gap", "gpt_age", "carried", "jockey_id", "dirt_exp", "dirt_top3", "prev")}},
        {"no": 2, "sire": "X", "sire_line": "サンデーサイレンス系", "hits": [{"id": "F55", "v": "day"}],
         "facts": {k: v for k, v in facts().items() if k in ("gap", "gpt_age", "carried", "jockey_id", "dirt_exp", "dirt_top3", "prev")}},
        {"no": 3, "sire": "X", "sire_line": None, "hits": [{"id": "F55", "v": "day"}], "facts": {"prev": {}}}]}
    res = {"rows": {1: {"finish": 1, "pop": 2, "odds": 4.0, "weight": 480}, 2: {"finish": 5, "pop": 7, "odds": 20.0, "weight": 470},
                    3: {"finish": None, "pop": None, "odds": None, "weight": None}}, "place": {1: 150}}
    got = sorted(F.settle(lst, res))
    assert got == [("F55", 1)]                  # 2番は7番人気で外れる、3番は取消、K8 は対象外


def test_result_status():
    assert F.result_status("取消", None) == "取消"
    assert F.result_status("除外", None) == "除外"
    assert F.result_status("中止", None) == "中止"
    assert F.result_status("3 (降)", 3) == "降着"
    assert F.result_status("1", 1) == "完走"
    assert F.result_status(None, None) == "結果なし"


def test_raw_finish_reads_horse_numbers():
    rec = {"pages": {"result": {"tables": [[["着順", "枠番", "馬番", "馬名"], ["1", "1", "2", "A"], ["取消", "7", "13", "B"], ["3\n(降)", "2", "4", "C"]]]}}}
    assert F.raw_finish(rec) == {2: "1", 13: "取消", 4: "3 (降)"}


def test_archive_keeps_past_week(tmp_path, monkeypatch):
    import json
    page = tmp_path / "w.json"
    page.write_text(json.dumps({"trial": True, "days": [{"date": "2026-12-19", "races": []}, {"date": "2026-12-20", "races": []}]}))
    monkeypatch.setattr(F, "PAGE", page)
    monkeypatch.setattr(F, "ARCHIVE", tmp_path / "arc")
    assert F.archive_page() == "2026-12-19"
    idx = json.loads((tmp_path / "arc" / "index.json").read_text())
    assert idx["weeks"][0]["dates"] == ["2026-12-19", "2026-12-20"] and idx["weeks"][0]["trial"] is True
    assert F.archive_page() == "2026-12-19"          # 同じ週は1つにまとめる
    assert len(json.loads((tmp_path / "arc" / "index.json").read_text())["weeks"]) == 1


def test_every_condition_has_short_name():
    import json
    cs = json.loads(F.CONDS_FILE.read_text(encoding="utf-8"))["conditions"]
    assert len(cs) == 26
    for c in cs:
        assert c.get("short") and len(c["short"]) <= 20, c["id"]


def test_archive_skips_same_week(tmp_path, monkeypatch):
    import json
    page = tmp_path / "w.json"
    page.write_text(json.dumps({"days": [{"date": "2026-12-26", "races": []}]}))
    monkeypatch.setattr(F, "PAGE", page)
    monkeypatch.setattr(F, "ARCHIVE", tmp_path / "arc")
    assert F.archive_page("2026-12-26") is None and not (tmp_path / "arc").exists()   # 同じ週の作り直しは残さない
    assert F.archive_page("2027-01-04") == "2026-12-26"


def test_merge_pages_keeps_past_and_started():
    old = {"run_day": "2026-12-25", "trial": False, "captured_at": "2026-12-25T09:36:15+00:00",
           "days": [{"date": "2026-12-26", "races": [{"code": "A1", "status": "ok", "horses": ["old-sat"]}]},
                    {"date": "2026-12-27", "races": [{"code": "B1", "status": "ok", "horses": ["old1"]},
                                                     {"code": "B2", "status": "ok", "horses": ["old2"]}]}]}
    new = {"run_day": "2026-12-26", "trial": False, "captured_at": "2026-12-27T00:40:00+00:00", "errors": [],
           "days": [{"date": "2026-12-27", "races": [{"code": "B1", "status": "keep"},
                                                     {"code": "B2", "status": "ok", "horses": ["new2"]},
                                                     {"code": "B3", "status": "keep"}]}]}
    m = F.merge_pages(old, new, "2026-12-27")
    assert [d["date"] for d in m["days"]] == ["2026-12-26", "2026-12-27"]
    assert m["days"][0]["races"][0]["horses"] == ["old-sat"]                 # 前の日はそのまま
    assert [r["horses"] for r in m["days"][1]["races"]] == [["old1"], ["new2"]]  # 発走後は前の判定、未発走は最新、前に無いものは出さない
    assert m["run_day"] == "2026-12-25" and m["first_captured_at"] == "2026-12-25T09:36:15+00:00"
    assert m["captured_at"] == "2026-12-27T00:40:00+00:00"
