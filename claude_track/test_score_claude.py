import json, tempfile, unittest
from pathlib import Path
from claude_track import score_claude as sc

RESULT = {"race_id": "r1", "scheduled_start_at": "2026-11-08T15:00:00+09:00", "finish_order": [5, 10, 8, 7],
          "official_payouts_yen_per_100": {"単勝": {"5": 1130}, "馬連": {"5-10": 1960}, "馬単": {"5-10": 4760}, "三連複": {"5-8-10": 19450}}}


def pred(**kw):
    p = {"schema_version": 1, "predictor": "claude", "race_id": "r1", "generated_at": "2026-11-08T08:00:00+09:00",
         "odds_seen_before_step1": False,
         "horses": [{"no": 5, "mark": "◎", "win_prob": 0.5}, {"no": 10, "mark": "○", "win_prob": 0.3}, {"no": 8, "mark": "▲", "win_prob": 0.1}, {"no": 7, "win_prob": 0.1}],
         "bets": [{"type": "三連複", "selection": [10, 8, 5], "stake_yen": 100}, {"type": "馬単", "selection": [10, 5], "stake_yen": 100}]}
    p.update(kw); return p


class T(unittest.TestCase):
    def test_keys_unordered_vs_ordered(self):
        self.assertEqual(sc.bet_key("三連複", [10, 8, 5]), "5-8-10")
        self.assertEqual(sc.bet_key("馬単", [10, 5]), "10-5")

    def test_scoring(self):
        e = sc.score_prediction(pred(), RESULT)
        self.assertTrue(e["prospective"]); self.assertTrue(e["honmei_win"]); self.assertEqual(e["marked_in_top3"], 3)
        self.assertEqual(e["payout_yen"], 19450)      # 三連複 hit, 馬単 10-5 missed (paid on 5-10)
        self.assertAlmostEqual(e["log_loss"], -__import__("math").log(0.5))

    def test_after_start_is_not_prospective(self):
        e = sc.score_prediction(pred(generated_at="2026-11-08T16:00:00+09:00"), RESULT)
        self.assertFalse(e["prospective"])
        self.assertEqual(sc.aggregate([e])["races"], 0)

    def test_odds_seen_is_not_prospective(self):
        self.assertFalse(sc.score_prediction(pred(odds_seen_before_step1=True), RESULT)["prospective"])

    def test_run_counts_first_file_only(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "p/r1").mkdir(parents=True); (d / "res").mkdir()
            (d / "res/r1.json").write_text(json.dumps(RESULT), encoding="utf-8")
            (d / "p/r1/a.json").write_text(json.dumps(pred()), encoding="utf-8")
            (d / "p/r1/b.json").write_text(json.dumps(pred(bets=[])), encoding="utf-8")
            r = sc.run(d / "p", d / "res")
            self.assertEqual(r["summary"]["races"], 1); self.assertEqual(r["summary"]["payout_yen"], 19450)


if __name__ == "__main__":
    unittest.main()


class PublicTest(unittest.TestCase):
    def test_public_build(self):
        from claude_track import build_public as bp
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "p/r1").mkdir(parents=True); (d / "res").mkdir()
            (d / "p/r1/a.json").write_text(json.dumps(pred(race_name="テストS", venue="東京", date="2026-11-08")), encoding="utf-8")
            r = bp.build(d / "p", d / "res")
            self.assertEqual(r["races"][0]["race_name"], "テストS"); self.assertIsNone(r["races"][0]["result"])
            self.assertEqual([m["mark"] for m in r["races"][0]["marks"]], ["◎", "○", "▲"])
            (d / "res/r1.json").write_text(json.dumps(RESULT), encoding="utf-8")
            r = bp.build(d / "p", d / "res")
            self.assertEqual(r["races"][0]["result"]["payout_yen"], 19450)
            br = r["races"][0]["result"]["bet_results"]
            self.assertEqual(sum(b["payout_yen"] for b in br), 19450)
            self.assertTrue(all({"type", "selection", "stake_yen", "hit", "payout_yen"} <= set(b) for b in br))


class TwoStageTest(unittest.TestCase):
    def test_two_stage_and_resolver(self):
        res = dict(RESULT, race_id="2026-11-08-test-s", date="2026-11-08", venue="東京")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "p/2026-11-08-05-11").mkdir(parents=True); (d / "res").mkdir()
            (d / "res/2026-11-08-test-s.json").write_text(json.dumps(res), encoding="utf-8")
            s1 = pred(race_id="2026-11-08-05-11", stage="step1", bets=[])
            s2 = {"race_id": "2026-11-08-05-11", "stage": "step2", "generated_at": "2026-11-08T08:50:00+09:00",
                  "bets": [{"type": "三連複", "selection": [5, 8, 10], "stake_yen": 100}]}
            (d / "p/2026-11-08-05-11/step1-a.json").write_text(json.dumps(s1), encoding="utf-8")
            (d / "p/2026-11-08-05-11/step2-a.json").write_text(json.dumps(s2), encoding="utf-8")
            r = sc.run(d / "p", d / "res")
            self.assertEqual(r["summary"]["races"], 1)
            self.assertEqual(r["summary"]["payout_yen"], 19450)
            # bets saved after the start do not count
            s2["generated_at"] = "2026-11-08T16:00:00+09:00"
            (d / "p/2026-11-08-05-11/step2-a.json").write_text(json.dumps(s2), encoding="utf-8")
            r = sc.run(d / "p", d / "res")
            self.assertEqual(r["summary"]["payout_yen"], 0)
            self.assertEqual(r["summary"]["races"], 1)


def test_theory_era_boundary():
    """理論の印の境目（2026-12-20〜）で区切る"""
    from claude_track.score_claude import theory_era
    assert theory_era("2026-12-19") == "pre_theory"
    assert theory_era("2026-12-20") == "theory_v1"


def test_theory_era_fallback_day():
    """12/20 の 9:23 の版は理論の印が計算できなかった（予想自身に theory_note を記録）→ 印入りに数えない。
    補助データはその後に印入りで作り直したが、予想自身の記録が優先される"""
    from claude_track.score_claude import theory_era
    p = {"step1_factors": {"file": "docs/data/step1_factors/2026-12-20_阪神.json", "theory_note": "理論の印を計算できない（倍率1.0）"}}
    assert theory_era("2026-12-20", p) == "pre_theory_fallback"
    assert theory_era("2026-12-20", {}) == "pre_theory_fallback"


def _revision_tree(tmp: Path, s1_times, s2_specs, edit=None):
    """tmp/<root>: inputs + predictions。s2_specs = [(generated_at, step1 のファイル名)]"""
    rid = "2026-12-20-06-11"
    inp = tmp / "claude_track/inputs" / rid; inp.mkdir(parents=True)
    (inp / "card.json").write_text(json.dumps({"start_at": "2026-12-20T15:11:00+09:00"}), encoding="utf-8")
    pd = tmp / "claude_track/predictions"; (pd / rid).mkdir(parents=True)
    names = []
    for i, t in enumerate(s1_times):
        n = f"step1-{i}.json"; names.append(n)
        body = {"race_id": rid, "stage": "step1", "generated_at": t, "input_file": f"claude_track/inputs/{rid}/card.json",
                "horses": [{"no": 1, "mark": "◎", "ability": "A", "top3_prob": 0.6, "win_prob": 0.6,
                            "reason": "A馬：重賞2着。理論の印：計算できない。補正 mult_total=1.1（調教師1.1）を掛けた"},
                           {"no": 2, "mark": None, "ability": "B", "top3_prob": 0.4, "win_prob": 0.4, "reason": "B馬：条件戦1着"}], "ver": i}
        if i:
            body.update({"revision_of": f"claude_track/predictions/{rid}/step1-0.json", "revision_reason": "補助データの作り直し",
                         "revision_method": "勝率に倍率を掛け直しただけ", "reviser_saw_odds_elsewhere": True})
            body["horses"][0]["reason"] = "A馬：重賞2着。理論の印：外回しロス（評価 ×1.036）／理論の総合 ×1.036。補正 mult_total=1.14（調教師1.1・理論1.036）を掛けた"
            body["horses"][0]["win_prob"] = 0.61; body["horses"][1]["win_prob"] = 0.39
            if edit:
                edit(body)
        (pd / rid / n).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    for j, (t, s1n) in enumerate(s2_specs):
        (pd / rid / f"step2-{j}.json").write_text(json.dumps({"race_id": rid, "stage": "step2", "generated_at": t, "bets": [], "ver": j,
                                                             "step1_file": f"claude_track/predictions/{rid}/{s1n}"}), encoding="utf-8")
    return pd, rid


def test_prerace_revision_becomes_official():
    with tempfile.TemporaryDirectory() as d:
        pd, rid = _revision_tree(Path(d), ["2026-12-20T09:23:40+09:00", "2026-12-20T11:00:00+09:00"],
                                 [("2026-12-20T09:28:51+09:00", "step1-0.json"), ("2026-12-20T11:10:00+09:00", "step1-1.json")])
        s = sc.load_race_files(pd)[rid]
        assert s["step1"]["ver"] == 1 and s["step2"]["ver"] == 1 and s["revised"]
        assert len(s["files"]) == 4                     # 古い版も消えずに残る


def test_revision_after_start_is_ignored():
    with tempfile.TemporaryDirectory() as d:
        pd, rid = _revision_tree(Path(d), ["2026-12-20T09:23:40+09:00", "2026-12-20T15:30:00+09:00"],
                                 [("2026-12-20T09:28:51+09:00", "step1-0.json"), ("2026-12-20T15:31:00+09:00", "step1-1.json")])
        s = sc.load_race_files(pd)[rid]
        assert s["step1"]["ver"] == 0 and s["step2"]["ver"] == 0


def test_step2_pairs_with_official_step1():
    """新しい STEP1 だけ発走前に保存でき、STEP2 が古い STEP1 を指すときは、古い STEP2 を新しい STEP1 と組ませない"""
    with tempfile.TemporaryDirectory() as d:
        pd, rid = _revision_tree(Path(d), ["2026-12-20T09:23:40+09:00", "2026-12-20T11:00:00+09:00"],
                                 [("2026-12-20T09:28:51+09:00", "step1-0.json")])
        s = sc.load_race_files(pd)[rid]
        assert s["step1"]["ver"] == 1 and s["step2"] is None


def test_theory_applied_prefers_prediction_record():
    assert not sc.theory_applied({"step1_factors": {"file": "x", "theory_note": "計算できない"}})
    assert sc.theory_applied({"step1_factors": {"file": "nope.json", "theory_version": "theory_eval_v1/adopted_v1.json", "theory_note": None}})


def _official_ver(edit):
    with tempfile.TemporaryDirectory() as d:
        pd, rid = _revision_tree(Path(d), ["2026-12-20T09:23:40+09:00", "2026-12-20T11:00:00+09:00"], [], edit=edit)
        s = sc.load_race_files(pd)[rid]
        return s["step1"]["ver"], s["rejected_revisions"]


def test_revision_conditions_ok():
    assert _official_ver(None) == (1, [])          # 理論の印と補正の値だけ違う＝計算での直し → 正式


def test_revision_missing_record_is_not_official():
    for k in ("revision_reason", "revision_method", "reviser_saw_odds_elsewhere"):
        ver, rej = _official_ver(lambda b, k=k: b.pop(k))
        assert ver == 0 and k in rej[0]["reason"]
    ver, rej = _official_ver(lambda b: b.update(reviser_saw_odds_elsewhere="はい"))
    assert ver == 0


def test_revision_changing_judgment_is_not_official():
    assert _official_ver(lambda b: b["horses"][1].update(mark="▲"))[0] == 0
    assert _official_ver(lambda b: b["horses"][0].update(ability="A+"))[0] == 0
    assert _official_ver(lambda b: b["horses"][0].update(top3_prob=0.7))[0] == 0
    assert _official_ver(lambda b: b["horses"][1].update(reason="B馬：条件戦1着。今回は上積みが大きい"))[0] == 0
    assert _official_ver(lambda b: b.update(revision_of="claude_track/predictions/x/step1-9.json"))[0] == 0


def test_2026_12_20_revisions_meet_conditions():
    """実際の 12/20 の改訂3レースが条件を満たす"""
    d = sc.load_race_files(sc.ROOT / "claude_track/predictions")
    for rid in ("2026-12-20-06-11", "2026-12-20-07-11", "2026-12-20-09-11"):
        assert d[rid]["rejected_revisions"] == [] and d[rid]["official_files"][0].endswith("step1-20261220T014941Z.json")
