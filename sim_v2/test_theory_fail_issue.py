"""理論の印の計算失敗 → Issue。実際の Issue は立てない（dry-run と純粋な関数で確かめる）"""
import builtins, json, shutil, tempfile
from pathlib import Path
from sim_v2 import theory_fail_issue as T

FIX = Path(__file__).parent / "fixtures" / "step1_factors_theory_fail_2026-12-20_中山.json"


def test_failed_version_opens_issue(capsys):
    """12/20 に実際に失敗した版の補助データ（scipy 不足）→ Issue を作る処理に入る"""
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(FIX, Path(d) / "2026-12-20_中山.json")
        fails = T.failures(Path(d), ["2026-12-20"])
        assert len(fails) == 1 and "scipy" in fails[0]["error"] and "中山 11R" in fails[0]["race"]
        it = T.decide("2026-12-20", fails, None)
        assert it["title"] == "2026-12-20 理論の印の計算失敗"
        assert "scipy" in it["body"] and "理論の印なし" in it["body"] and "中山 11R" in it["body"]
        assert T.main(["--dates", "2026-12-20", "--out-dir", d, "--dry-run"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["would_open"][0]["title"] == "2026-12-20 理論の印の計算失敗"


def test_success_opens_nothing():
    with tempfile.TemporaryDirectory() as d:
        x = json.loads(FIX.read_text(encoding="utf-8")); x["theory_note"] = None; x["theory_version"] = "theory_eval_v1/adopted_v1.json"
        (Path(d) / "2026-12-27_中山.json").write_text(json.dumps(x, ensure_ascii=False), encoding="utf-8")
        assert T.failures(Path(d), ["2026-12-27"]) == []
        assert T.decide("2026-12-27", [], None) is None


def test_preflight_catches_missing_scipy(monkeypatch):
    real = builtins.__import__
    def fake(name, *a, **k):
        if name == "scipy" or name.startswith("scipy."):
            raise ModuleNotFoundError("No module named 'scipy'")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake)
    import sys
    for m in [m for m in sys.modules if m == "scipy" or m.startswith("scipy.")]:
        monkeypatch.delitem(sys.modules, m)
    err = T.preflight(("numpy", "scipy"))
    assert err and "scipy" in err
    it = T.decide("2026-12-27", [], err)
    assert it and "対象はこの日の全レース" in it["body"]


def test_preflight_ok_in_this_env():
    assert T.preflight(("json",)) is None


def test_never_fails_without_token(monkeypatch, capsys):
    """トークンが無くても終了コード0（予想の流れを止めない）"""
    monkeypatch.delenv("GH_TOKEN", raising=False); monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(FIX, Path(d) / "2026-12-20_中山.json")
        assert T.main(["--dates", "2026-12-20", "--out-dir", d]) == 0
        assert "GH_TOKEN が無い" in capsys.readouterr().out
