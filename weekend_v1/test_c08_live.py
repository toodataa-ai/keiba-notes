import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from weekend_v1 import c08_live as L       # noqa: E402

PAGE = {"days": [{"date": "2027-01-04", "races": [
    {"code": "A", "status": "ok", "venue": "中山", "race_no": 1, "race_name": "x", "start_at": "2027-01-04T10:00:00+09:00",
     "horses": [{"no": 7, "name": "P", "hits": [{"id": "C08"}]}, {"no": 2, "name": "Q", "hits": [{"id": "C01"}]}]},
    {"code": "B", "status": "ok", "venue": "中山", "race_no": 2, "race_name": "y", "start_at": "2027-01-04T10:30:00+09:00",
     "horses": [{"no": 8, "name": "R", "hits": [{"id": "C04"}]}]}]}]}


def t(h, m):
    return datetime(2027, 1, 4, h, m, tzinfo=timezone.utc).replace(tzinfo=L.JST)


def test_candidates_and_window():
    rs = L.candidates(PAGE, "2027-01-04")
    assert [r["code"] for r in rs] == ["A"] and rs[0]["cands"] == [{"no": 7, "name": "P"}]
    assert L.status(rs[0], t(9, 29)) == "wait" and L.status(rs[0], t(9, 30)) == "due"
    assert L.status(rs[0], t(9, 49)) == "due" and L.status(rs[0], t(9, 50)) == "missed"


def test_judge_uses_band_and_pop():
    r = L.candidates(PAGE, "2027-01-04")[0]
    assert L.judge(r, {7: {"win_odds": 30.0, "pop": 11}}, t(9, 31))["horses"][0]["match"] is True
    assert L.judge(r, {7: {"win_odds": 18.1, "pop": 9}}, t(9, 31))["horses"][0]["match"] is False
    assert L.judge(r, {}, t(9, 31))["horses"][0]["missing"]


def test_step_writes_once_and_marks_missed(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "OUT", tmp_path)
    import weekend_v1.friday as F
    calls = []
    monkeypatch.setattr(F, "pre_odds", lambda get, code: calls.append(code) or {7: {"win_odds": 25.0, "pop": 12}})
    assert L.step(PAGE, "2027-01-04", t(9, 0), None) == []          # まだ早い
    assert L.step(PAGE, "2027-01-04", t(9, 35), None) == ["A"]
    assert L.step(PAGE, "2027-01-04", t(9, 40), None) == [] and calls == ["A"]   # 2回目は取らない
    import json
    assert json.loads((tmp_path / "2027-01-04.json").read_text())["races"]["A"]["horses"][0]["match"] is True
    monkeypatch.setattr(L, "OUT", tmp_path / "x")
    assert L.step(PAGE, "2027-01-04", t(9, 55), None) == ["A"]       # 取れないまま10分前を過ぎた
    assert json.loads((tmp_path / "x" / "2027-01-04.json").read_text())["races"]["A"]["status"] == "欠測"
