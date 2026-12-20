"""比較用の勝率を、Claude が予想したレースごとに書き出す（研究のみ。正式の予想には使わない）。
  python3 -m market_residual_v1.shadow --data <非公開 data_v2>

- 対象：Claude の STEP1 が登録時刻（REGISTERED_AT）以降に作られたレース。
- オッズ：Claude の STEP2 が使った朝のオッズのファイル（STEP2 が無ければ、発走前に保存した最初のファイル）。
- 材料：そのレースの日より前の記録だけ（bigdata.build_rows_v3。今回のレースから使うのは出馬表で朝に分かる項目だけ）。
  結果ページが保存されてから計算するが、結果・確定オッズは勝率の計算に使わない（出走した馬の一覧にだけ使う）。
- 出力：claude_track/shadow/market_residual_gbm_v1/<race_id>.json（馬番ごとの勝率だけ。馬名なし）。一度書いたファイルは書き換えない。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from e2e_validation.challengers import market_residual_gbm_v1 as ch  # noqa: E402

REGISTERED_AT = "2026-12-18T12:00:00+09:00"
OUT = ROOT / "claude_track" / "shadow" / "market_residual_gbm_v1"
PRED = ROOT / "claude_track" / "predictions"
ODDS = ROOT / "claude_track" / "odds"


def _ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def targets(root: Path = ROOT):
    """[(race_id, odds_file)]：登録後の STEP1 があり、まだ書き出していないレース"""
    from claude_track import score_claude as sc
    out = []
    official = sc.load_race_files(root / "claude_track" / "predictions")   # 正式の版（発走前に保存した一番新しい版）
    for d in sorted((root / "claude_track" / "predictions").glob("*")):
        slot = official.get(d.name)
        if not slot or slot["step1"] is None:
            continue
        step1 = slot["step1"]
        if not step1.get("generated_at") or _ts(step1["generated_at"]) < _ts(REGISTERED_AT):
            continue
        if (root / "claude_track" / "shadow" / "market_residual_gbm_v1" / f"{d.name}.json").exists():
            continue
        of = None
        if slot["step2"]:
            src = slot["step2"].get("odds_source")
            if src and (root / src).exists():
                of = root / src
        if of is None:
            fs = sorted((root / "claude_track" / "odds" / d.name).glob("*.json"))
            fs = [f for f in fs if _ts(json.loads(f.read_text(encoding="utf-8"))["captured_at"]) < _ts(json.loads(f.read_text(encoding="utf-8"))["start_at"])]
            of = fs[0] if fs else None
        if of is not None:
            out.append((d.name, of))
    return out


def win_odds(path: Path) -> dict[int, float]:
    q = json.loads(path.read_text(encoding="utf-8"))
    return {e["selection"][0]: float(e["market_odds"]) for e in q.get("entries", [])
            if e.get("type") == "単勝" and isinstance(e.get("market_odds"), (int, float)) and e["market_odds"] > 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    a = ap.parse_args()
    tg = targets()
    if not tg:
        print("対象のレースなし")
        return 0
    from market_residual_v1.bigdata import V3_NAMES, build_rows_v3, load_horses
    from market_residual_v1.features import State, load_pedigree
    from market_residual_v1.model import ef_2018, load_races
    meta = json.loads(ch.META.read_text(encoding="utf-8"))
    assert meta["features"] == V3_NAMES, "材料の並びが登録時と違う"
    codes = {}
    for rid, of in tg:
        codes[json.loads(of.read_text(encoding="utf-8"))["race_code"]] = (rid, of)
    data = Path(a.data)
    sire_of, line_of = load_pedigree(data)
    races = load_races(data)
    have = {rc["code"] for rc, _ in races}
    since = min(rid[:10] for rid, _ in tg)
    last = max(rid[:10] for rid, _ in tg)
    races = [t for t in races if t[0]["date"] <= last]
    rows = build_rows_v3(races, State(sire_of, line_of, ef=ef_2018(races)), load_horses(data), since=since)
    model = ch.load()
    blob = subprocess.run(["git", "hash-object", str(ROOT / "e2e_validation/challengers/market_residual_gbm_v1.py")],
                          capture_output=True, text=True).stdout.strip()
    OUT.mkdir(parents=True, exist_ok=True)
    n = 0
    for d, code, X, _lo, _w, rc, rs in rows:
        if code not in codes:
            continue
        rid, of = codes[code]
        p = ch.win_probs({r["no"]: x for r, x in zip(rs, X)}, win_odds(of), model)
        if not p:
            continue
        rec = {"schema_version": 1, "id": ch.ID, "race_id": rid, "race_code": code, "research_only": True,
               "registered_at": REGISTERED_AT, "odds_source": str(of.relative_to(ROOT)),
               "odds_captured_at": json.loads(of.read_text(encoding="utf-8"))["captured_at"],
               "model_sha256": meta["model_sha256"], "challenger_git_blob": blob,
               "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "win_prob": {str(k): round(v, 6) for k, v in sorted(p["challenger"].items())},
               "odds_only_prob": {str(k): round(v, 6) for k, v in sorted(p["odds_only"].items())}}
        (OUT / f"{rid}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        n += 1
    missing = [rid for c, (rid, _) in codes.items() if c not in have]
    print("書き出し", n, "レース／結果ページ未取得", len(missing), missing)
    return 0


if __name__ == "__main__":
    sys.exit(main())
