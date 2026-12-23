#!/usr/bin/env python3
"""前走内枠で大敗 → 今回外枠 × ダート（研究のみ）。定義は README.md（計算の前に固定）。
  python3 -m combo_screen_v1.inner_outer.analyze --table <表.pkl> --data <data_v2> --out docs/lab/data/inner_outer_v1.json
出力は集計だけ（馬名なし）。"""
from __future__ import annotations

import argparse
import bisect
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from combo_screen_v1 import screen as S
from combo_screen_v1.c08_inside.analyze import margin_sec
from sire_db_v1.debut_common import load_horses

PER = ("disc", "conf", "final")


def frame_of(no, heads) -> int | None:
    """JRA の枠の決め方：8頭以下は馬番＝枠。9頭以上は各枠 heads//8 頭、余り r 頭を外の r 枠に1頭ずつ足す"""
    try:
        no, heads = int(no), int(heads)
    except (TypeError, ValueError):
        return None
    if not (1 <= no <= heads <= 18):
        return None
    if heads <= 8:
        return no
    base, r = divmod(heads, 8)
    sizes = [base] * (8 - r) + [base + 1] * r
    c = 0
    for f, s in enumerate(sizes, 1):
        c += s
        if no <= c:
            return f
    return None


def add_hist(c: pd.DataFrame, data_dir: Path) -> pd.DataFrame:
    hs = load_horses(data_dir)
    pf, pm, streak = [], [], []
    cache = {}
    for hid, dt in zip(c["horse"], c["date"]):
        if hid not in cache:
            h = hs.get(hid)
            rows = sorted((r for r in ((h or {}).get("history") or []) if r.get("date")), key=lambda r: r["date"])
            cache[hid] = ([r["date"] for r in rows], rows)
        dates, rows = cache[hid]
        before = rows[:bisect.bisect_left(dates, dt)]          # 当日より前だけ
        prev = before[-1] if before else None
        pf.append(frame_of(prev.get("horse_no"), prev.get("heads")) if prev else None)
        pm.append(margin_sec(prev))
        k = 0
        for r in reversed(before):
            if isinstance(r.get("finish"), int) and r["finish"] >= 10:
                k += 1
            else:
                break
        streak.append(k)
    c["prev_frame"] = pf; c["prev_margin"] = pm; c["bad_streak"] = streak
    return c


def stats(x: pd.DataFrame, rng=None) -> dict:
    n = len(x)
    if not n:
        return {"n": 0}
    s = {k: float(x[k].sum()) for k in S.SUMS}
    w = S.stats(s, "win"); p = S.stats(s, "elim")
    out = {"n": n, "wins": int(s["win"]), "top3": int(s["top3"]), "dist": w["dist"], "win_rate": round(s["win"] / n, 4),
           "ae": S.r(w["ae"]), "lo": S.r(w["lo"]), "hi": S.r(w["hi"]), "roi": S.r(w["roi"]), "place_roi": S.r(w["place_roi"]),
           "top3_ae": S.r(p["ae"]), "exp": round(s["exp"], 2)}
    if rng is not None and n:
        g = x.groupby("code")[["win", "exp"]].sum().to_numpy()
        idx = rng.integers(0, len(g), size=(S.BOOT, len(g)))
        ae = g[idx, 0].sum(1) / g[idx, 1].sum(1)
        out["boot_lo"], out["boot_hi"] = S.r(float(np.percentile(ae, 2.5))), S.r(float(np.percentile(ae, 97.5)))
    return out


def c08_mask(x: pd.DataFrame) -> pd.Series:
    """C08 の定義そのもの：7〜8枠 × 10番人気以下 × 前走10着以下 × 単勝20〜50倍（確定オッズ）"""
    return (x["frame"] >= 7) & (x["pop"] >= 10) & (x["prev_finish"] == "10着以下") & (x["odds"] >= 20) & (x["odds"] < 50)


def block(x: pd.DataFrame, rng) -> dict:
    o = {p: stats(x[x["period"] == p], rng) for p in PER}
    o["total"] = stats(x)
    o["by_year"] = {int(y): {"n": int(len(g)), "wins": int(g["win"].sum()), "roi": S.r(float(g["ret"].mean())),
                             "place_roi": S.r(float(g["pay"].sum() / 100 / g["pay_ok"].sum())) if g["pay_ok"].sum() else None}
                    for y, g in x.groupby("year")}
    o["c08_share"] = S.r(float(c08_mask(x).mean()), 3) if len(x) else None
    return o


def run(d: pd.DataFrame) -> dict:
    rng = np.random.default_rng(S.SEED)
    big = (d["prev_finish"] == "10着以下")
    inner = d["prev_frame"].between(1, 3); outer_prev = d["prev_frame"].between(4, 8)
    f78 = d["frame"] >= 7; dirt = d["surface"] == "ダート"; turf = d["surface"] == "芝"; p10 = d["pop"] >= 10
    H1 = big & inner & f78 & dirt & p10
    main = {"H1": ("本命：前走1〜3枠で10着以下 → 今回7〜8枠 × ダート × 10番人気以下", H1),
            "A": ("比べる相手A：前走が4〜8枠（ほかは同じ）", big & outer_prev & f78 & dirt & p10),
            "B": ("比べる相手B：今回が芝（ほかは同じ）", big & inner & f78 & turf & p10)}
    ref = {"m1": ("前走の差1秒以上", H1 & (d["prev_margin"] >= 1.0)), "m2": ("前走の差2秒以上", H1 & (d["prev_margin"] >= 2.0)),
           "m3": ("前走の差3秒以上", H1 & (d["prev_margin"] >= 3.0)),
           "f68": ("今回6〜8枠", big & inner & (d["frame"] >= 6) & dirt & p10), "f8": ("今回8枠", big & inner & (d["frame"] == 8) & dirt & p10),
           "p12": ("今回12番人気以下", H1 & (d["pop"] >= 12)),
           "s2": ("2走続けて10着以下", H1 & (d["bad_streak"] >= 2)), "s3": ("3走続けて10着以下", H1 & (d["bad_streak"] >= 3))}
    res = {"main": {k: {"name": n, **block(d[m], rng)} for k, (n, m) in main.items()},
           "ref": {k: {"name": n, **block(d[m], rng)} for k, (n, m) in ref.items()}}
    h = res["main"]["H1"]
    res["verdict"] = {"conf_lo_gt1": bool(h["conf"].get("lo") and h["conf"]["lo"] > 1),
                      "final_boot_lo_gt1": bool(h["final"].get("boot_lo") and h["final"]["boot_lo"] > 1)}
    res["verdict"]["survived"] = res["verdict"]["conf_lo_gt1"] and res["verdict"]["final_boot_lo_gt1"]
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d = S.prepare(pd.read_pickle(a.table))
    d = d[d["period"].isin(PER)]
    cand = d[(d["prev_finish"] == "10着以下") & (d["frame"] >= 6)].copy()      # 計算を軽くするため（どの表もこの中）
    cand = add_hist(cand, Path(a.data))
    res = run(cand)
    res = {"schema": "inner_outer_v1", "generated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
           "readme": "combo_screen_v1/inner_outer/README.md", "no_prev_frame": int(cand["prev_frame"].isna().sum()),
           "note": "2025〜26 は3回目の使用。参考の表は判定に使わない。単勝 A/E は確定オッズ基準、3着内 A/E は人気の基準。", **res}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for grp in ("main", "ref"):
        for k, v in res[grp].items():
            print(k, v["name"], [(v[p].get("n"), v[p].get("wins"), v[p].get("ae"), v[p].get("lo"), v[p].get("boot_lo"), v[p].get("roi"), v[p].get("place_roi"), v[p].get("top3_ae")) for p in PER], "c08", v["c08_share"])
    print(res["verdict"], "no_prev_frame", res["no_prev_frame"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
