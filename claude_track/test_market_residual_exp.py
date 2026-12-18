"""オッズ土台の補正モデルの比較（experiments.market_residual）のテスト"""
import json
import tempfile
import unittest
from pathlib import Path

from claude_track import experiments as ex
from claude_track import score_claude as sc

RID = "2026-12-13-09-11"


class T(unittest.TestCase):
    def _shadow(self, d: Path):
        step1 = sc.load_race_files(ex.ROOT / "claude_track/predictions")[RID]["step1"]
        nos = [h["no"] for h in step1["horses"]]
        p = {str(k): 1.0 / len(nos) for k in nos}
        (d / f"{RID}.json").write_text(json.dumps({"race_id": RID, "win_prob": p, "odds_only_prob": p}), encoding="utf-8")

    def test_before_registration_is_not_counted(self):
        with tempfile.TemporaryDirectory() as t:
            self._shadow(Path(t))
            r = ex.market_residual(ex.ROOT / "claude_track/predictions", ex.ROOT / "e2e_validation/results", Path(t))
            self.assertEqual(r["pairs"], 0)        # 12/13 は登録（12/18）より前の予想なので数えない
            self.assertEqual(r["state"], "collecting")

    def test_counts_after_registration(self):
        old = ex.MARKET_RESIDUAL_REGISTERED_AT
        try:
            ex.MARKET_RESIDUAL_REGISTERED_AT = "2026-12-01T00:00:00+09:00"
            with tempfile.TemporaryDirectory() as t:
                self._shadow(Path(t))
                r = ex.market_residual(ex.ROOT / "claude_track/predictions", ex.ROOT / "e2e_validation/results", Path(t))
                self.assertEqual(r["pairs"], 1)
                self.assertAlmostEqual(r["mean_log_loss_challenger"], r["mean_log_loss_odds_only"])
                self.assertIsNotNone(r["mean_log_loss_claude"])
        finally:
            ex.MARKET_RESIDUAL_REGISTERED_AT = old


if __name__ == "__main__":
    unittest.main()
