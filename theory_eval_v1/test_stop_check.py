"""やめる基準の計算の確認（事前登録 2026-12-20）"""
from theory_eval_v1.stop_check import _theory_without, evaluate


def _row(w, wo):
    return {"race_id": "x", "winner": 1, "ll_with": w, "ll_without": wo, "ll_without_outside": wo, "ll_without_other8": wo,
            "ll_market": 2.0, "ll_step2_win_discount": None, "ll_step2_win_no_discount": None}


def test_verdicts():
    assert "まだ判定しない" in evaluate([_row(2.0, 1.9)] * 19)["verdict"]
    worse = [_row(2.0 + 0.01 * (i % 3), 1.9) for i in range(20)]
    assert "外す改善案" in evaluate(worse)["verdict"]
    mixed = [_row(2.0 if i % 2 else 1.8, 1.9) for i in range(20)]
    assert "40レースで同じ比較" in evaluate(mixed)["verdict"]
    assert "外す案は出さない" in evaluate(mixed * 2)["verdict"] and "40レースで同じ" not in evaluate(mixed * 2)["verdict"]


def test_theory_without_recaps():
    h = {"theory_factor": [{"flag": "t2_outside_loss", "mult": 1.036}, {"flag": "t0_handicap_drop", "mult": 1.05}]}
    assert abs(_theory_without(h, {"t2_outside_loss"}) - 1.05) < 1e-9
    assert _theory_without(h, {"t2_outside_loss", "t0_handicap_drop"}) == 1.0
