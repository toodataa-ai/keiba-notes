#!/usr/bin/env python3
"""市場の動き方・当日の流れ（研究のみ）。仮説と判定は README.md（計算の前に固定）。
  python3 -m combo_screen_v1.market_flow.analyze --table <表.pkl> --data <data_v2> --out docs/lab/data/market_flow_v1.json
出力は集計だけ（馬名なし）。"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from combo_screen_v1 import screen as S
from combo_screen_v1.inner_outer.analyze import stats
from sire_db_v1.debut_common import load_horses

PER = ("disc", "conf", "final")
POP = {"1番人気": (1, 1), "2〜3番人気": (2, 3), "4〜9番人気": (4, 9), "10番人気以下": (10, 99)}
G1 = {"GI", "J・GI", "JGI", "G1"}


def g1_days(data_dir: Path) -> tuple[set, set]:
    """G1 のレースのコードと、G1 のある（日付・競馬場）"""
    codes, days = set(), set()
    for h in load_horses(data_dir).values():
        for r in h.get("history") or []:
            if r.get("grade") in G1 and r.get("code"):
                codes.add(r["code"]); days.add((r.get("date"), r.get("venue")))
    return codes, days


def jockey_today(d: pd.DataFrame) -> pd.Series:
    """同じ日・同じ場の、そのレースより前のレースでの騎手の（勝ち数, 騎乗数）から組を作る"""
    x = d[["date", "venue", "rno", "jockey", "win"]].copy()
    r = x.groupby(["date", "venue", "jockey", "rno"])["win"].agg(["sum", "size"]).reset_index()
    r = r.sort_values(["date", "venue", "jockey", "rno"])
    g = r.groupby(["date", "venue", "jockey"])
    r["w_before"] = g["sum"].cumsum() - r["sum"]
    r["n_before"] = g["size"].cumsum() - r["size"]
    m = x.merge(r[["date", "venue", "jockey", "rno", "w_before", "n_before"]], on=["date", "venue", "jockey", "rno"], how="left")
    out = np.where(m["w_before"] >= 2, "その日すでに2勝以上", np.where((m["n_before"] >= 3) & (m["w_before"] == 0), "前に3回以上乗って0勝", "それ以外"))
    return pd.Series(out, index=d.index)


def stable_role(d: pd.DataFrame) -> pd.Series:
    cnt = d.groupby(["code", "trainer"])["no"].transform("size")
    top = d.groupby(["code", "trainer"])["pop"].transform("min")
    return pd.Series(np.where(cnt == 1, "1頭だけの厩舎", np.where(d["pop"] == top, "複数出走・厩舎の中で一番人気", "複数出走・それ以外")), index=d.index)


def add_groups(d: pd.DataFrame, g1codes: set, g1day: set) -> pd.DataFrame:
    d = d.copy()
    d["rno"] = d["code"].str[-2:].astype(int)
    d["popb"] = None
    for k, (lo, hi) in POP.items():
        d.loc[d["pop"].between(lo, hi), "popb"] = k
    d["N1"] = np.where(d["rno"] == 12, "12R", "1〜11R")
    day = pd.Series(list(zip(d["date"], d["venue"])), index=d.index).isin(g1day)
    d["N2"] = np.where(d["code"].isin(g1codes), None, np.where(day, "G1の日（G1以外のレース）", "ふだんの日"))
    d["N3"] = jockey_today(d)
    d["N4"] = stable_role(d)
    d["N5"] = np.where(d["no"] % 2 == 0, "偶数", "奇数")
    fav = d.groupby("code")["odds"].transform("min")
    d["N6"] = np.where(fav <= 2.0, "1番人気が2.0倍以下", np.where(fav <= 3.5, "1番人気が2.1〜3.5倍", "1番人気が3.6倍以上"))
    return d


HYP = {"N1": ("最終レース（12R）", "12R", ["12R"], "1〜11R"),
       "N2": ("G1 の日の G1 以外のレース", "G1の日（G1以外のレース）", ["G1の日（G1以外のレース）"], "ふだんの日"),
       "N3": ("当日の騎手の調子", None, ["その日すでに2勝以上", "前に3回以上乗って0勝"], "それ以外"),
       "N4": ("同じ厩舎の複数出走", None, ["複数出走・厩舎の中で一番人気", "複数出走・それ以外"], "1頭だけの厩舎"),
       "N5": ("馬番の偶数・奇数", None, ["偶数"], "奇数"),
       "N6": ("レースのオッズの形", None, ["1番人気が2.0倍以下", "1番人気が3.6倍以上"], "1番人気が2.1〜3.5倍")}


def ratio_boot(x: pd.DataFrame, y: pd.DataFrame, rng) -> dict:
    a = pd.concat([x.assign(_g=1), y.assign(_g=0)])
    g = a.groupby(["code", "_g"])[["win", "exp"]].sum().unstack(fill_value=0)
    W1, E1, W0, E0 = (g[(k, b)].to_numpy() for k, b in (("win", 1), ("exp", 1), ("win", 0), ("exp", 0)))
    r0 = (W1.sum() / E1.sum()) / (W0.sum() / E0.sum())
    idx = rng.integers(0, len(g), size=(S.BOOT, len(g)))
    with np.errstate(divide="ignore", invalid="ignore"):
        rb = (W1[idx].sum(1) / E1[idx].sum(1)) / (W0[idx].sum(1) / E0[idx].sum(1))
    rb = rb[np.isfinite(rb) & (rb > 0)]
    lo, hi = np.percentile(rb, [2.5, 97.5])
    se = float(np.std(np.log(rb)))
    z = math.log(r0) / se if se > 0 and r0 > 0 else 0.0
    return {"ratio": S.r(r0), "lo": S.r(float(lo)), "hi": S.r(float(hi)), "p_up": S.p_one_sided(z), "p_down": S.p_one_sided(-z)}


def per_ratio(x, y, p):
    a, b = x[x["period"] == p], y[y["period"] == p]
    ea, eb = a["exp"].sum(), b["exp"].sum()
    if not ea or not eb or not b["win"].sum():
        return None
    return S.r((a["win"].sum() / ea) / (b["win"].sum() / eb))


def run(d: pd.DataFrame) -> dict:
    rng = np.random.default_rng(S.SEED)
    cells = []
    for hid, (name, _, groups, comp) in HYP.items():
        for g in groups:
            for pb in POP:
                base = d[d["popb"] == pb]
                x, y = base[base[hid] == g], base[base[hid] == comp]
                if not len(x) or not len(y):
                    continue
                c = {"id": hid, "name": name, "group": g, "comp": comp, "pop": pb,
                     "x": {p: stats(x[x["period"] == p]) for p in PER} | {"total": stats(x, rng)},
                     "y": {"total": stats(y)}, "per_ratio": {p: per_ratio(x, y, p) for p in PER}, **ratio_boot(x, y, rng)}
                pr = [c["per_ratio"][p] for p in PER]
                c["same_dir"] = "上" if all(v and v > 1 for v in pr) else "下" if all(v and v < 1 for v in pr) else None
                cells.append(c)
    tests = [(c, "q_up", c["p_up"]) for c in cells] + [(c, "q_down", c["p_down"]) for c in cells]
    for (c, k, _), q in zip(tests, S.bh([t[2] for t in tests])):
        c[k] = S.r(q, 4)
    for c in cells:
        up = c["same_dir"] == "上" and c["lo"] > 1 and c["q_up"] < 0.10
        dn = c["same_dir"] == "下" and c["hi"] < 1 and c["q_down"] < 0.10
        c["survived"] = "上" if up else "下" if dn else None
        c["p_up"], c["p_down"] = S.r(c["p_up"], 6), S.r(c["p_down"], 6)
    return {"cells": cells, "survived": [f'{c["id"]} {c["group"]} × {c["pop"]}（{c["survived"]}）' for c in cells if c["survived"]]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d = S.prepare(pd.read_pickle(a.table))
    d = d[d["period"].isin(PER)].copy()
    g1c, g1d = g1_days(Path(a.data))
    d = add_groups(d, g1c, g1d)
    res = run(d)
    out = {"schema": "market_flow_v1", "generated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
           "readme": "combo_screen_v1/market_flow/README.md", "n_runs": len(d), "n_races": int(d["code"].nunique()),
           "g1_races": len(g1c), "g1_days": len(g1d), "note": "研究のみ。2018〜2026。単勝 A/E は確定オッズ基準。", **res}
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(len(d), out["n_races"], "G1", len(g1c), len(g1d))
    for c in res["cells"]:
        t = c["x"]["total"]
        print(f'{c["id"]} {c["group"]:<16} {c["pop"]:<7} n{t["n"]:>6} ae {t["ae"]} roi {t["roi"]} | 比 {c["ratio"]} [{c["lo"]},{c["hi"]}] 期間 {[c["per_ratio"][p] for p in PER]} q {c["q_up"]}/{c["q_down"]} {c["survived"] or ""}')
    print("survived", res["survived"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
