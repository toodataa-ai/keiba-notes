"""理論の印をやめる基準（theory_eval_v1/stop_rule_v1.md）の計算。2026-12-20 に、結果を見る前に登録。
  python3 -m theory_eval_v1.stop_check [--out result.json]
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from claude_track import score_claude as sc  # noqa: E402
from claude_track.stake_opt import horse_value, market_win_probs  # noqa: E402

START = "2026-12-20"
SEED = 20261220
CAP = (0.85, 1.18)
G_OUTSIDE = {"t2_outside_loss"}
MIN_FIRST, MIN_SECOND = 20, 40


def _norm(d):
    t = sum(d.values())
    return {k: v / t for k, v in d.items()} if t > 0 else d


def _ll(p, w):
    return -math.log(max(p.get(w, 0.0), 1e-9))


def _theory_without(h, drop):
    """その馬の理論の倍率から drop の印を外したもの（残りの積を同じ範囲で打ち切り直す）"""
    m = 1.0
    for x in h.get("theory_factor") or []:
        if x["flag"] not in drop:
            m *= x["mult"]
    return max(CAP[0], min(CAP[1], m))


def race_rows(pred_dir=None, results_dir=None):
    pred_dir = pred_dir or ROOT / "claude_track/predictions"
    results_dir = results_dir or ROOT / "e2e_validation/results"
    out = []
    for rid, slot in sorted(sc.load_race_files(pred_dir).items()):
        p, s2 = slot["step1"], slot["step2"]
        if not p or rid[:10] < START or not rid.endswith("-11"):
            continue
        rf = sc.resolve_result(rid, results_dir)
        fpath = (p.get("step1_factors") or {}).get("file")
        if not rf or not fpath or not (ROOT / fpath).is_file():
            continue
        res = json.loads(rf.read_text(encoding="utf-8"))
        if not sc.is_prospective(p, res):
            continue
        fac = json.loads((ROOT / fpath).read_text(encoding="utf-8"))
        if not fac.get("theory_version") or fac.get("theory_note"):   # 理論の印が実際に計算されたレースだけ
            continue
        fh = {int(h["no"]): h for h in fac["horses"]}
        w = int(res["finish_order"][0])
        wp = {int(h["no"]): float(h.get("win_prob") or 0) for h in p["horses"]}
        mt = {k: (fh.get(k) or {}).get("mult_theory") or 1.0 for k in wp}
        with_ = _norm(wp)
        without = _norm({k: v / mt[k] for k, v in wp.items()})
        no_out = _norm({k: v / mt[k] * _theory_without(fh.get(k) or {}, G_OUTSIDE) for k, v in wp.items()})
        drop8 = {x["flag"] for h in fh.values() for x in h.get("theory_factor") or []} - G_OUTSIDE
        no_8 = _norm({k: v / mt[k] * _theory_without(fh.get(k) or {}, drop8) for k, v in wp.items()})
        row = {"race_id": rid, "winner": w, "ll_with": _ll(with_, w), "ll_without": _ll(without, w),
               "ll_without_outside": _ll(no_out, w), "ll_without_other8": _ll(no_8, w), "ll_market": None,
               "ll_step2_win_discount": None, "ll_step2_win_no_discount": None}
        if s2 and s2.get("odds_source") and (ROOT / s2["odds_source"]).is_file():
            ent = json.loads((ROOT / s2["odds_source"]).read_text(encoding="utf-8"))["entries"]
            row["ll_market"] = _ll(market_win_probs(ent), w)
            prm = dict(s2.get("params") or {})
            a = horse_value(with_, ent, dict(prm, longshot_win_mult=0.822)).get("horses", {})
            b = horse_value(with_, ent, dict(prm, longshot_win_mult=1.0)).get("horses", {})
            if a and b:
                row["ll_step2_win_discount"] = _ll(_norm({k: v["win_p"] or 0 for k, v in a.items()}), w)
                row["ll_step2_win_no_discount"] = _ll(_norm({k: v["win_p"] or 0 for k, v in b.items()}), w)
        out.append(row)
    return out


def diff_ci(xs):
    if not xs:
        return None
    rng = random.Random(SEED)
    bs = sorted(sum(rng.choice(xs) for _ in xs) / len(xs) for _ in range(2000))
    return {"mean": sum(xs) / len(xs), "ci95": [bs[49], bs[1949]], "races": len(xs)}


def evaluate(rows):
    n = len(rows)
    d = diff_ci([r["ll_with"] - r["ll_without"] for r in rows])
    stage = MIN_SECOND if n >= MIN_SECOND else MIN_FIRST if n >= MIN_FIRST else None
    if stage is None:
        verdict = f"まだ判定しない（{n}/{MIN_FIRST}レース）"
    elif d["mean"] > 0 and d["ci95"][0] > 0:
        verdict = f"{stage}レース：印で悪くなったと言える → 理論の印を外す改善案を Issue（A/B/C）で出す"
    else:
        verdict = (f"{stage}レース：悪いとまでは言えない → 外す案は出さない"
                   + ("。40レースで同じ比較をもう一度" if stage == MIN_FIRST else ""))
    mk = [r for r in rows if r["ll_market"] is not None]
    s2 = [r for r in rows if r["ll_step2_win_discount"] is not None]
    return {"rule": "theory_eval_v1/stop_rule_v1.md", "start": START, "races": n, "verdict": verdict,
            "d_with_minus_without": d,
            "breakdown": {"without_outside_loss": diff_ci([r["ll_with"] - r["ll_without_outside"] for r in rows]),
                          "without_other8": diff_ci([r["ll_with"] - r["ll_without_other8"] for r in rows]),
                          "longshot_discount_step2_win": diff_ci([r["ll_step2_win_discount"] - r["ll_step2_win_no_discount"] for r in s2])},
            "reference_vs_market": {"with_minus_market": diff_ci([r["ll_with"] - r["ll_market"] for r in mk]),
                                    "without_minus_market": diff_ci([r["ll_without"] - r["ll_market"] for r in mk])},
            "rows": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    res = evaluate(race_rows())
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(txt + "\n", encoding="utf-8")
    print(res["verdict"])


if __name__ == "__main__":
    main()
