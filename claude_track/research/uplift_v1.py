"""上昇幅の検証 v1（研究のみ。定義は uplift_v1.md の事前登録どおり）。
  python3 -m claude_track.research.uplift_v1 --out claude_track/research/uplift_v1_result.json"""
from __future__ import annotations

import argparse
import json
import random
from datetime import datetime
from pathlib import Path

from claude_track import score_claude as sc

ROOT = Path(__file__).resolve().parents[2]
THEORY_START = "2026-12-20"   # 理論の印入りの境目（PR #513）
REGISTERED_AT = "2026-12-19T11:26:00+09:00"   # 定義を push した時刻（12/19 の11R の結果より前）
GROUPS = {"up_1_5": lambda u: u >= 1.5, "up_2_0": lambda u: u >= 2.0, "down_0_67": lambda u: u <= 0.67}
B = 2000


def horses(pred_dir: Path, results_dir: Path):
    """[(race_id, 登録後か, 馬番, 上昇幅, オッズ由来の確率, 勝ったか, 単勝払戻(100円あたり))]"""
    out = []
    for rid, slot in sorted(sc.load_race_files(pred_dir).items()):
        s1, s2 = slot["step1"], slot.get("step2")
        rf = sc.resolve_result(rid, results_dir)
        if s1 is None or s2 is None or rf is None or not s2.get("odds_source") or not (ROOT / s2["odds_source"]).exists():
            continue
        res = json.loads(rf.read_text(encoding="utf-8"))
        if not sc.is_prospective(s1, res):
            continue
        q = json.loads((ROOT / s2["odds_source"]).read_text(encoding="utf-8"))
        od = {e["selection"][0]: float(e["market_odds"]) for e in q.get("entries", [])
              if e.get("type") == "単勝" and isinstance(e.get("market_odds"), (int, float)) and e["market_odds"] > 0}
        cl = {h["no"]: h["win_prob"] for h in s1.get("horses", []) if h.get("win_prob") is not None}
        common = sorted(set(cl) & set(od))
        if len(common) < 2:
            continue
        tc = sum(cl[k] for k in common); inv = {k: 1 / od[k] for k in common}; ti = sum(inv.values())
        winner = res["finish_order"][0]
        pay = {int(k): v for k, v in (res.get("official_payouts_yen_per_100") or {}).get("単勝", {}).items()}
        post = datetime.fromisoformat(s1["generated_at"]) >= datetime.fromisoformat(REGISTERED_AT)
        for k in common:
            pm = inv[k] / ti
            out.append((rid, post, k, (cl[k] / tc) / pm, pm, 1 if k == winner else 0, pay.get(k, 0)))
    return out


def summarize(rows, seed=0):
    races = sorted({r[0] for r in rows})
    res = {"races": len(races), "horses": len(rows)}
    for g, f in GROUPS.items():
        sel = [r for r in rows if f(r[3])]
        by = {}
        for r in sel:
            by.setdefault(r[0], []).append(r)
        w = sum(r[5] for r in sel); e = sum(r[4] for r in sel)
        rng = random.Random(seed)
        keys = list(by)
        boots = []
        for _ in range(B):
            pick = [by[keys[rng.randrange(len(keys))]] for _ in keys] if keys else []
            bw = sum(x[5] for rs in pick for x in rs); be = sum(x[4] for rs in pick for x in rs)
            if be > 0:
                boots.append(bw / be)
        boots.sort()
        res[g] = {"horses": len(sel), "races": len(keys), "wins": w, "expected_wins": round(e, 3),
                  "ae": round(w / e, 3) if e else None,
                  "ae_95": [round(boots[int(0.025 * len(boots))], 3), round(boots[int(0.975 * len(boots)) - 1], 3)] if boots else None,
                  "roi_win_100yen": round(sum(r[6] for r in sel) / (100 * len(sel)), 3) if sel else None}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--predictions", type=Path, default=ROOT / "claude_track/predictions")
    ap.add_argument("--results", type=Path, default=ROOT / "e2e_validation/results")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    rows = horses(a.predictions, a.results)
    applied = set()
    for rid, slot in sc.load_race_files(a.predictions).items():
        f = ((slot["step1"] or {}).get("step1_factors") or {}).get("file")
        if f and (ROOT / f).is_file():
            d = json.loads((ROOT / f).read_text(encoding="utf-8"))
            if d.get("theory_version") and not d.get("theory_note"):
                applied.add(rid)
    out = {"note": "研究のみ。定義は claude_track/research/uplift_v1.md（2026-12-19 事前登録）。オッズは STEP2 が使った朝のオッズ、回収率は公式の単勝払戻。",
           "registered_at": REGISTERED_AT, "all": summarize(rows), "after_registration_only": summarize([r for r in rows if r[1]], seed=1),
           # 12/20 の予想から STEP1 に理論の印が入った（PR #513）。主な結論は (a) から出し、(b) は印入りの参考（2026-12-20 追記、結果を見る前）
           "theory_split_note": "主な結論は (a) 12/19 以前。(b) 12/20 以降は理論の印入りの STEP1 なので参考",
           "a_before_theory": summarize([r for r in rows if r[0][:10] < THEORY_START], seed=2),
           "b_theory_v1": summarize([r for r in rows if r[0][:10] >= THEORY_START and r[0] in applied], seed=3),
           # 12/20 は補助データで理論の印が計算できず倍率1.0（PR #520）。(b) から外し、別に並べる
           "b_fallback_no_theory": summarize([r for r in rows if r[0][:10] >= THEORY_START and r[0] not in applied], seed=4)}
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    print(txt)
    if a.out:
        a.out.write_text(txt + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
