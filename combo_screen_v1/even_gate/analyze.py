#!/usr/bin/env python3
"""偶数の馬番の確かめ（2009〜2017年・研究のみ）。判定は README.md（計算の前に固定）。
  python3 -m combo_screen_v1.even_gate.analyze --data <data_v2> --out docs/lab/data/even_gate_v1.json"""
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
from sire_db_v1.debut_common import load_horses

JRA = {"札幌", "函館", "福島", "新潟", "東京", "中山", "中京", "京都", "阪神", "小倉"}


def rows(data_dir: Path) -> pd.DataFrame:
    out, seen = [], set()
    for hid, h in load_horses(data_dir).items():
        for r in h.get("history") or []:
            dt, code, no, od, fin = r.get("date") or "", r.get("code"), str(r.get("horse_no") or ""), r.get("odds"), r.get("finish")
            if not ("2009-01-01" <= dt <= "2017-12-31") or r.get("venue") not in JRA or not code or not no.isdigit():
                continue
            if not isinstance(od, (int, float)) or od < 1 or not isinstance(fin, int) or (code, no) in seen:
                continue
            seen.add((code, no))
            out.append({"code": code, "year": int(dt[:4]), "no": int(no), "odds": float(od), "win": int(fin == 1)})
    d = pd.DataFrame(out)
    d["exp"] = 1 / d["odds"]; d["ret"] = d["odds"] * d["win"]; d["even"] = d["no"] % 2 == 0
    return d


def compare(x: pd.DataFrame, rng) -> dict:
    g = x.groupby(["code", "even"])[["win", "exp"]].sum().unstack(fill_value=0)
    W1, E1, W0, E0 = (g[(k, b)].to_numpy() for k, b in (("win", True), ("exp", True), ("win", False), ("exp", False)))
    r0 = (W1.sum() / E1.sum()) / (W0.sum() / E0.sum())
    i = rng.integers(0, len(g), size=(S.BOOT, len(g)))
    with np.errstate(divide="ignore", invalid="ignore"):
        rb = (W1[i].sum(1) / E1[i].sum(1)) / (W0[i].sum(1) / E0[i].sum(1))
    lo, hi = np.percentile(rb[np.isfinite(rb)], [2.5, 97.5])
    ev, od = x[x["even"]], x[~x["even"]]
    verdict = "確かめられた" if lo > 1 else "再現しない" if r0 < 1 else "この期間では確かめられない（数が足りない）"
    return {"n_even": len(ev), "n_odd": len(od), "wins_even": int(ev["win"].sum()), "wins_odd": int(od["win"].sum()),
            "ratio": S.r(r0), "lo": S.r(float(lo)), "hi": S.r(float(hi)), "roi_even": S.r(float(ev["ret"].mean())),
            "roi_odd": S.r(float(od["ret"].mean())), "verdict": verdict,
            "by_year": {int(y): S.r(float((a[a.even].win.sum() / a[a.even].exp.sum()) / (a[~a.even].win.sum() / a[~a.even].exp.sum())))
                        for y, a in x.groupby("year") if a[~a.even].win.sum() and a[a.even].exp.sum()}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d = rows(Path(a.data))
    rng = np.random.default_rng(S.SEED)
    res = {"schema": "even_gate_v1", "generated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
           "readme": "combo_screen_v1/even_gate/README.md", "n": len(d), "n_races": int(d["code"].nunique()),
           "main": compare(d[(d["odds"] >= 10) & (d["odds"] < 20)], rng), "all": compare(d, rng)}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(res["n"], res["n_races"]); print("main", res["main"]); print("all", res["all"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
