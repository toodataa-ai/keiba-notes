import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from weekend_v1 import c08_record as C     # noqa: E402


def h(no, final, res, live=None):
    return {"no": no, "name": f"H{no}", "hits": [{"id": "C08", "v": "day", "final": final}], "result": res}


def test_build_main_and_live_separate(tmp_path, monkeypatch):
    page = {"days": [{"date": "2027-01-09", "races": [{"code": "X1", "status": "ok", "venue": "中山", "race_no": 7, "start_at": "2027-01-09T13:10:00+09:00",
             "horses": [h(13, True, {"finish": 11, "status": "完走", "win_pay": 0, "place_pay": 0}),
                        h(15, True, {"finish": 1, "status": "完走", "win_pay": 3200, "place_pay": 600}),
                        h(16, False, {"finish": 2, "status": "完走", "win_pay": 0, "place_pay": 400}),
                        h(12, None, {"finish": None, "status": "除外", "win_pay": 0, "place_pay": 0})]}]}],
            "captured_at": "2027-01-08T08:40:00+00:00"}
    (tmp_path / "p.json").write_text(json.dumps(page))
    live = tmp_path / "live"; live.mkdir()
    (live / "2027-01-09.json").write_text(json.dumps({"races": {"X1": {"status": "ok", "odds_at": "2027-01-09T03:40:00+00:00",
        "horses": [{"no": 16, "win_odds": 25.0, "pop": 10, "match": True}, {"no": 15, "win_odds": 18.1, "pop": 9, "match": False}]}}}))
    monkeypatch.setattr(C, "PAGE", tmp_path / "p.json"); monkeypatch.setattr(C, "ARCHIVE", tmp_path / "none"); monkeypatch.setattr(C, "LIVE", live)
    d = C.build()
    w = d["weeks"][0]
    assert w["n_cands"] == 4 and w["n_excluded"] == 1
    assert d["cum"]["main"] == {"n": 2, "wins": 1, "top3": 1, "stake": 200, "win_return": 3200, "place_return": 600, "roi": 16.0, "place_roi": 3.0}
    assert d["cum"]["live"]["n"] == 1 and d["cum"]["live"]["place_roi"] == 4.0          # 実際に買えたオッズの列は別に数える
    assert d["last_win"]["main"] == "2027-01-09" and d["losing_streak"]["main"] == 0    # 同じレースは馬番の順：13（負け）→15（勝ち）
