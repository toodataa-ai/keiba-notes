#!/usr/bin/env python3
"""複勝版の組み合わせ検証（研究のみ）。定義は PLACE.md（計算の前に固定）。
  python3 -m combo_screen_v1.place --table <表.pkl> --out docs/lab/data/combo_screen_place_v1.json
基準：3着内 A/E ＝ 3着内の数 ÷ 人気の基準（同じ期間×確定人気の順位×頭数帯の3着内率。screen.py の b_top3）。"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from combo_screen_v1 import screen as S

BANDS = {"all": ("全馬", None, None), "p1_3": ("1〜3番人気", 1, 3), "p4_6": ("4〜6番人気", 4, 6),
         "p7_9": ("7〜9番人気", 7, 9), "p10": ("10番人気以下", 10, None)}
MIN_N = (500, 300, 200)
TOP_FINAL = 20
TG = "elim"        # stats() の "elim" ＝ (3着内, 人気の基準, 分散)。ここでは来る向き（sign=+1）で使う
CONDS = json.loads((Path(__file__).resolve().parent / "live/conditions_v1.json").read_text(encoding="utf-8"))["conditions"]


def band_rows(d: pd.DataFrame, band: str) -> pd.DataFrame:
    _, lo, hi = BANDS[band]
    m = pd.Series(True, index=d.index)
    if lo is not None:
        m &= d["pop"] >= lo
    if hi is not None:
        m &= d["pop"] <= hi
    return d[m]


def c_mask(d: pd.DataFrame) -> np.ndarray:
    """C01〜C13 のどれかに当てはまる走（確定オッズで当てはめ。過去の検証と同じ）"""
    any_m = np.zeros(len(d), bool)
    for c in CONDS:
        m = np.ones(len(d), bool)
        for x in c["cond"]:
            m &= (d[x["key"]] == x["value"]).to_numpy()
        if c.get("odds_band"):
            lo, hi = c["odds_band"]
            m &= ((d["odds"] >= lo) & (d["odds"] < hi)).to_numpy()
        any_m |= m
    return any_m


def pick(st) -> dict | None:
    if not st:
        return None
    keys = ("n", "wins", "placed", "ae", "lo", "hi", "z", "q", "place_roi", "win_ae", "roi", "pop_top3_ae", "continued")
    out = {k: S.r(st.get(k), 4) if isinstance(st.get(k), float) else st.get(k) for k in keys if k in st}
    out["top3"] = int(st["dist"][0] + st["dist"][1] + st["dist"][2]) if "dist" in st else None
    return out


def run_band(b: pd.DataFrame, rng) -> dict:
    parts = {p: b[b["period"] == p] for p in ("disc", "conf", "final")}
    D, C, F = (S.Codes(parts[p]) for p in ("disc", "conf", "final"))
    bm = S.beam(D, MIN_N[0], TG, 1)
    rows = []
    for cond, dst in bm["found"].items():
        rows.append({"cond": cond, "k": len(cond), "disc": dst, "conf": S.stats(C.total(C.mask(cond)), TG)})
    ev = [x for x in rows if x["conf"]["n"] >= MIN_N[1]]
    qs = S.bh([S.p_one_sided(x["conf"]["z"]) for x in ev])
    for x, q in zip(ev, qs):
        x["conf"]["q"] = q
    ok = lambda c: c["lo"] is not None and c["lo"] > 1.0 and (c["place_roi"] or 0) >= 1.0
    passed = sorted([x for x in ev if ok(x["conf"])], key=lambda x: -x["conf"]["lo"])
    for x in passed[:TOP_FINAL]:
        m = F.mask(x["cond"])
        fst = S.stats(F.total(m), TG)
        if fst["n"] >= MIN_N[2]:
            ci = S.boot_ci(F, m, rng, elim=True)
            fst.update({"lo": ci[4], "hi": ci[5], "continued": bool(ci[4] > 1.0 and (fst["place_roi"] or 0) >= 1.0)})
        else:
            fst.update({"lo": None, "hi": None, "continued": None})
        x["final"] = fst
    ev.sort(key=lambda x: -(x["conf"]["lo"] if x["conf"]["lo"] is not None else -9))
    fin = passed[:TOP_FINAL]
    return {"beam_log": bm["log"], "rows": ev, "passed": passed,
            "summary": {"found": len(rows), "conf_evaluated": len(ev), "conf_lo_gt1": sum(1 for x in ev if x["conf"]["lo"] and x["conf"]["lo"] > 1),
                        "conf_passed": len(passed), "chance_expected": round(len(ev) * 0.025, 1),
                        "bh_q10": sum(1 for x in ev if x["conf"]["q"] < 0.10),
                        "final_evaluated": sum(1 for x in fin if x["final"].get("lo") is not None),
                        "final_continued": sum(1 for x in fin if x["final"].get("continued"))}}


def overlap(b: pd.DataFrame, cond, cm: np.ndarray) -> dict:
    m = np.ones(len(b), bool)
    for f, v in cond:
        m &= (b[f] == v).to_numpy()
    n = int(m.sum())
    return {"n": n, "in_c": int((m & cm).sum()), "share": round(float((m & cm).sum() / n), 3) if n else None}


def run_all(d: pd.DataFrame) -> dict:
    t0 = time.time()
    rng = np.random.default_rng(S.SEED)
    cm_all = c_mask(d)
    out = {}
    for band in BANDS:
        b = band_rows(d, band)
        cm = cm_all[d.index.get_indexer(b.index)]
        t = time.time()
        res = run_band(b, rng)
        base = {p: pick(S.stats(S.Codes(b[b["period"] == p]).total(np.ones((b["period"] == p).sum(), bool)), TG)) for p in ("disc", "conf", "final")}

        def row(i, x):
            return {"rank": i + 1, "k": x["k"], "cond": [{"f": S.NAMES[f], "v": v} for f, v in x["cond"]],
                    "disc": pick(x["disc"]), "conf": pick(x["conf"]), "final": pick(x.get("final")),
                    "passed_conf": x in res["passed"],
                    "chokuzen": band != "all" or any(f in S.CHOKUZEN for f, _ in x["cond"]),
                    "overlap_c01_c13": overlap(b, x["cond"], cm) if x in res["passed"] else None}
        out[band] = {"name": BANDS[band][0], "base": base, "beam_log": res["beam_log"], "summary": res["summary"],
                     "survivors": [row(i, x) for i, x in enumerate(res["passed"][:TOP_FINAL]) if x["final"].get("continued")],
                     "final_list": [row(i, x) for i, x in enumerate(res["passed"][:TOP_FINAL])],
                     "ranking": [row(i, x) for i, x in enumerate(res["rows"][:100])], "seconds": round(time.time() - t, 1)}
        print(band, out[band]["summary"], out[band]["seconds"], flush=True)
    jst = timezone(timedelta(hours=9))
    return {"schema": "combo_screen_place_v1", "generated": datetime.now(jst).strftime("%Y-%m-%d %H:%M"), "seconds": round(time.time() - t0, 1),
            "design": {"readme": "combo_screen_v1/PLACE.md", "baseline": "人気の基準（同じ期間×確定人気の順位×頭数帯の3着内率）",
                       "bands": {k: v[0] for k, v in BANDS.items()}, "min_n": dict(zip(("disc", "conf", "final"), MIN_N)),
                       "periods": {"disc": list(S.DISC), "conf": list(S.CONF), "final_from": S.FINAL_FROM},
                       "survive": "確認用：3着内A/Eの95%の幅の下の端>1かつ複勝回収率≥100%。最終確認（上位20）：ブートストラップの下の端>1かつ複勝回収率≥100%",
                       "final_reuse": "2025〜26 は単勝の探索ですでに使った期間（2回目の使用）"},
            "bands": out,
            "limits": ["確定人気・確定オッズでの検証（買うときの朝のオッズとはずれる）",
                       "複勝で回収率100%を超えるには、3着内の率が人気の基準よりかなり高い必要がある（控除約20%）",
                       "発見用・確認用の95%の幅は近似（同じレースの馬の相関を無視）。最終確認はレース単位のブートストラップ",
                       "何も残らない可能性がある"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = run_all(S.prepare(pd.read_pickle(a.table)))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("seconds", res["seconds"], "bytes", Path(a.out).stat().st_size)


if __name__ == "__main__":
    main()
