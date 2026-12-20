"""理論ごとの検証（研究のみ）。
  python3 -m theory_eval_v1.evaluate --data <非公開 data_v2> --out theory_eval_v1/result_v1.json
- 印ごと：実際の勝ち数 ÷ オッズ由来の期待の勝ち数（A/E）。2019〜2024 と 2025-01-01〜2026-11-23 に分けて、レース単位のやり直し計算の95%幅。参考に確定オッズでの単勝回収率。
- 理論ごと：オッズ＋その理論の材料（条件付きロジット、2019〜2024で係数）で、2025〜の全レース・各場11Rの対数損失がどれだけ減るか（95%幅）。
- 全理論：全部の材料を入れた版も同じく。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import market_residual_v1.bigdata as _bd  # noqa: E402
from market_residual_v1.bigdata import load_horses  # noqa: E402

# 理論の材料には過去走のタイム（スピード指数）と馬番（コーナーの外の併走）も要る
_bd.KEEP = tuple(_bd.KEEP) + ("time", "horse_no")
from market_residual_v1.model import Pack, boot, ef_2018, fit  # noqa: E402
from theory_eval_v1.features import CONT, CONT_NAMES, FLAGS, FLAG_NAMES, THEORIES, build  # noqa: E402
from trends_v1.parse import parse_race  # noqa: E402

TEST_START, TEST_END = "2025-01-01", "2026-11-23"


def load(data: Path):
    out = []
    for f in sorted((data / "race_pages").glob("*.jsonl")):
        for line in open(f, encoding="utf-8"):
            if not line.strip():
                continue
            rec = json.loads(line)
            pr = parse_race(rec)
            if not pr:
                continue
            res = rec["pages"]["result"]
            m = re.search(r"馬場： \S+ .+? 本賞金", res.get("text") or "")
            light = {"pages": {"result": {"tables": [t for t in res.get("tables") or [] if t and t[0] and (re.match(r"\d+m$", t[0][0] or "") or t[0][:2] == ["コーナー", "通過順位"])],
                                          "text": m.group(0) if m else ""}}}
            out.append((light, pr[0], pr[1]))
    return out


def ae_table(rows, idx, lo_d, hi_d, seed):
    by = defaultdict(list)
    for d, c, R, X, F, lo, w, od, hd in rows:
        if not (lo_d <= d <= hi_d):
            continue
        for j, f in enumerate(F):
            if f[idx]:
                by[c].append((np.exp(lo[j]), 1 if j == w else 0, od[j]))
    sel = [x for v in by.values() for x in v]
    if not sel:
        return {"horses": 0}
    W = sum(x[1] for x in sel); E = sum(x[0] for x in sel)
    ks = list(by); rng = random.Random(seed); bs = []
    for _ in range(1000):
        pk = [by[ks[rng.randrange(len(ks))]] for _ in ks]
        bw = sum(x[1] for v in pk for x in v); be = sum(x[0] for v in pk for x in v)
        bs.append(bw / be)
    bs.sort()
    return {"horses": len(sel), "wins": W, "expected": round(E, 1), "ae": round(W / E, 3), "ae_95": [round(bs[25], 3), round(bs[974], 3)],
            "roi_final_odds": round(sum(x[2] * x[1] for x in sel) / len(sel), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    data = Path(a.data)
    items = load(data)
    ef = ef_2018([(b, c) for _, b, c in items])
    rows = build(items, load_horses(data), ef)
    print("行", len(rows), file=sys.stderr)
    res = {"note": "研究のみ。予想家の理論の検証（theory_eval_v1）。オッズは確定オッズ。", "theories": THEORIES, "flags": {}, "theory_gain": {}}
    for k, (nm, t, sign, desc) in enumerate(FLAGS):
        res["flags"][nm] = {"theory": t, "direction": sign, "desc": desc,
                            "2019_2024": ae_table(rows, k, "2019-01-01", "2024-12-31", k),
                            "2025_": ae_table(rows, k, TEST_START, TEST_END, 100 + k)}
        r1, r2 = res["flags"][nm]["2019_2024"], res["flags"][nm]["2025_"]
        print("%-20s %s 前 A/E %s %s 後 A/E %s %s (%s頭)" % (nm, sign, r1.get("ae"), r1.get("ae_95"), r2.get("ae"), r2.get("ae_95"), r2.get("horses")), file=sys.stderr)
    # T10：本命・大穴バイアス（確定オッズの帯ごとの A/E）
    res["odds_bands"] = {}
    for lo_o, hi_o in ((1, 3), (3, 6), (6, 10), (10, 20), (20, 50), (50, 100), (100, 10000)):
        for per, (a1, a2) in (("2019_2024", ("2019-01-01", "2024-12-31")), ("2025_", (TEST_START, TEST_END))):
            sub = [(d, c, R, X, [[1.0] if lo_o <= o < hi_o else [0.0] for o in od], lo, w, od, hd) for d, c, R, X, F, lo, w, od, hd in rows]
            res["odds_bands"]["%d-%d倍 %s" % (lo_o, hi_o, per)] = r = ae_table(sub, 0, a1, a2, lo_o)
            print("オッズ %d-%d倍 %s A/E %s %s 回収 %s (%s頭)" % (lo_o, hi_o, per, r.get("ae"), r.get("ae_95"), r.get("roi_final_odds"), r.get("horses")), file=sys.stderr)
    tr = [(d, c, X, lo, w) for d, c, R, X, F, lo, w, od, hd in rows if d < TEST_START]
    te = [(d, c, X, lo, w) for d, c, R, X, F, lo, w, od, hd in rows if TEST_START <= d <= TEST_END]
    te11 = [(d, c, X, lo, w) for d, c, R, X, F, lo, w, od, hd in rows if TEST_START <= d <= TEST_END and R == 11]
    Ptr, Pte, P11 = Pack(tr), Pack(te), Pack(te11)
    mu = Ptr.X.mean(0); sd = Ptr.X.std(0); sd[sd == 0] = 1
    for P in (Ptr, Pte, P11):
        P.X = (P.X - mu) / sd
    base = fit(Ptr, [])
    b_all, _ = Pte.per_race_nll(base, []); b_11, _ = P11.per_race_nll(base, [])
    groups = {t: [i for i, (n, tt) in enumerate(CONT) if tt == t] for t in THEORIES}
    groups["ALL"] = list(range(len(CONT)))
    for t, cols in groups.items():
        if not cols:
            continue
        th = fit(Ptr, cols)
        nl, _ = Pte.per_race_nll(th, cols); n11, _ = P11.per_race_nll(th, cols)
        res["theory_gain"][t] = {"features": [CONT_NAMES[i] for i in cols], "coef": [round(float(x), 4) for x in th[1:]],
                                 "test_all": {"races": Pte.n, "gain": float((b_all - nl).mean()), "ci95": boot(b_all - nl, 1)},
                                 "test_11R": {"races": P11.n, "gain": float((b_11 - n11).mean()), "ci95": boot(b_11 - n11, 2)}}
        g = res["theory_gain"][t]
        print("%-4s 全レース %+.5f %s  11R %+.5f %s" % (t, g["test_all"]["gain"], [round(x, 5) for x in g["test_all"]["ci95"]], g["test_11R"]["gain"], [round(x, 4) for x in g["test_11R"]["ci95"]]), file=sys.stderr)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
