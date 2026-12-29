#!/usr/bin/env python3
"""単勝の倍率帯ごとの回収率（研究のみ・全体の傾向の一覧。計算の前に決まりを固定したものではない）。
  python3 -m combo_screen_v1.market_flow.odds_bands --table <表.pkl> --out docs/lab/data/odds_bands_v1.json"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from combo_screen_v1 import screen as S

PER = ("disc", "conf", "final")
EDGES = [1, 1.5, 2, 3, 5, 7, 10, 15, 20, 30, 50, 100, 1e9]
LABELS = ["1.0〜1.4倍", "1.5〜1.9倍", "2.0〜2.9倍", "3.0〜4.9倍", "5.0〜6.9倍", "7.0〜9.9倍", "10〜14.9倍", "15〜19.9倍",
          "20〜29.9倍", "30〜49.9倍", "50〜99.9倍", "100倍〜"]


def band_of(odds: pd.Series) -> pd.Series:
    return pd.cut(odds, EDGES, right=False, labels=LABELS)


def roi_ci(x: pd.DataFrame, rng) -> tuple[float, float]:
    g = x.groupby("code")["ret"].agg(["sum", "size"]).to_numpy()
    i = rng.integers(0, len(g), size=(S.BOOT, len(g)))
    r = g[i, 0].sum(1) / g[i, 1].sum(1)
    return S.r(float(np.percentile(r, 2.5))), S.r(float(np.percentile(r, 97.5)))


def run(d: pd.DataFrame) -> list[dict]:
    rng = np.random.default_rng(S.SEED)
    d = d.assign(ob=band_of(d["odds"]))
    out = []
    for b in LABELS:
        x = d[d["ob"] == b]
        if not len(x):
            continue
        lo, hi = roi_ci(x, rng)
        ev, od = x[x["no"] % 2 == 0], x[x["no"] % 2 == 1]
        out.append({"band": b, "n": len(x), "wins": int(x["win"].sum()), "win_rate": S.r(float(x["win"].mean()), 4),
                    "roi": S.r(float(x["ret"].mean())), "roi_lo": lo, "roi_hi": hi,
                    "roi_per": {p: S.r(float(x[x["period"] == p]["ret"].mean())) for p in PER},
                    "place_roi": S.r(float(x["pay"].sum() / 100 / x["pay_ok"].sum())),
                    "roi_even": S.r(float(ev["ret"].mean())), "roi_odd": S.r(float(od["ret"].mean())),
                    "roi_by_year": {int(y): S.r(float(g["ret"].mean())) for y, g in x.groupby("year")}})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d = S.prepare(pd.read_pickle(a.table))
    d = d[d["period"].isin(PER) & d["odds"].notna()]
    res = {"schema": "odds_bands_v1", "generated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
           "n": len(d), "note": "全体の傾向の一覧（計算の前に決まりを固定したものではない）。確定オッズ基準で、実際に買えるオッズとは違う。", "bands": run(d)}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for b in res["bands"]:
        print(b["band"], b["n"], b["roi"], b["roi_lo"], b["roi_hi"], b["place_roi"], b["roi_even"], b["roi_odd"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
