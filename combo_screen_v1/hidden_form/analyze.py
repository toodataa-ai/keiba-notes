#!/usr/bin/env python3
"""前走の中身の3つの仮説（研究のみ）。定義は README.md（計算の前に固定）。
  python3 -m combo_screen_v1.hidden_form.analyze --table <表.pkl> --data <data_v2> --out docs/lab/data/hidden_form_v1.json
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
from combo_screen_v1.inner_outer.analyze import block, stats as st_
from sire_db_v1.debut_common import load_horses
from trends_v1.parse import iter_races

PER = ("disc", "conf", "final")
SMALL = {"札幌", "函館", "福島", "中山", "小倉"}
WIDE = {"東京", "中京", "新潟", "京都", "阪神"}
BANDS = {"all": ("全馬", 1, 99), "p4_9": ("4〜9番人気", 4, 9), "p10": ("10番人気以下", 10, 99)}


def race_facts(race: dict, rows: list[dict]) -> dict:
    """1レースの中身：馬番ごとの（着順・最初のコーナー比・4コーナー比・上がりの順位）と、先行馬の崩れ"""
    n = race.get("n") or len(rows)
    l3 = sorted(r["last3"] for r in rows if isinstance(r.get("last3"), (int, float)))
    out, front = {}, []
    for r in rows:
        if r.get("no") is None:
            continue
        ps = r.get("pass") or []
        first = ps[0] / n if ps and n else None
        last = ps[-1] / n if ps and n else None
        rank = bisect.bisect_left(l3, r["last3"]) + 1 if isinstance(r.get("last3"), (int, float)) else None
        fin = r.get("finish")
        out[r["no"]] = {"finish": fin, "first": first, "last": last, "l3rank": rank}
        if first is not None and first <= 0.3 and isinstance(fin, int):
            front.append(fin / n)
    return {"venue": race.get("venue"), "horses": out, "collapse": (sum(front) / len(front) >= 0.6) if front else None}


def load_facts(data_dir: Path) -> dict:
    return {race["code"]: race_facts(race, rows) for race, rows in iter_races(data_dir)}


def add_prev(d: pd.DataFrame, data_dir: Path, facts: dict) -> tuple[pd.DataFrame, dict]:
    hs = load_horses(data_dir)
    cols = {k: [] for k in ("p_fin", "p_first", "p_last", "p_l3", "p_collapse", "p_venue")}
    cnt = {"rows": len(d), "no_prev": 0, "prev_not_in_pages": 0}
    cache = {}
    for hid, dt in zip(d["horse"], d["date"]):
        if hid not in cache:
            h = hs.get(hid)
            rows = sorted((x for x in ((h or {}).get("history") or []) if x.get("date")), key=lambda x: x["date"])
            cache[hid] = ([x["date"] for x in rows], rows)
        dates, rows = cache[hid]
        i = bisect.bisect_left(dates, dt)                       # 当日より前だけ
        p = rows[i - 1] if i > 0 else None
        f = facts.get(p.get("code")) if p else None
        hr = None
        if f:
            try:
                hr = f["horses"].get(int(p.get("horse_no")))
            except (TypeError, ValueError):
                hr = None
        if p is None:
            cnt["no_prev"] += 1
        elif hr is None:
            cnt["prev_not_in_pages"] += 1
        cols["p_fin"].append(hr["finish"] if hr else None); cols["p_first"].append(hr["first"] if hr else None)
        cols["p_last"].append(hr["last"] if hr else None); cols["p_l3"].append(hr["l3rank"] if hr else None)
        cols["p_collapse"].append(f["collapse"] if hr else None); cols["p_venue"].append(f["venue"] if hr else None)
    for k, v in cols.items():
        d[k] = v
    d = d[d["p_fin"].notna()].copy()                    # 前走の着順が数字（中止・除外などは None）
    cnt["used"] = len(d)
    return d, cnt


def hyps(d: pd.DataFrame) -> dict:
    """{id: (名前, 前走の着順の線, 中身の mask)}"""
    small_prev = d["p_venue"].isin(SMALL); wide_prev = d["p_venue"].isin(WIDE)
    small_now = d["venue"].isin(SMALL); wide_now = d["venue"].isin(WIDE)
    h3 = (d["p_first"] <= 0.3) & (d["p_collapse"] == True)
    h4 = (d["p_l3"] <= 3) & (d["p_last"] >= 0.7)
    return {"H3a": ("展開に負けた（前走で先行×前に行った馬が崩れた）", 10, h3),
            "H3b": ("展開に負けた（同上）", 6, h3),
            "H4": ("脚を余した（前走の上がり3位以内×4コーナーで後方）", 6, h4),
            "H5a": ("前走が小回り → 今回が広い", 10, small_prev & wide_now),
            "H5b": ("前走が小回り → 今回が広い", 6, small_prev & wide_now),
            "H5c": ("前走が広い → 今回が小回り", 10, wide_prev & small_now),
            "H5d": ("前走が広い → 今回が小回り", 6, wide_prev & small_now)}


def run(d: pd.DataFrame) -> dict:
    rng = np.random.default_rng(S.SEED)
    cells = []
    for hid, (name, fin, m) in hyps(d).items():
        base = d["p_fin"] >= fin
        for bid, (bname, lo, hi) in BANDS.items():
            band = d["pop"].between(lo, hi)
            x = d[base & band & m]; y = d[base & band & ~m]
            bx = block(x, rng)
            bx["total"] = st_(x, rng)
            s = {k: float(x[k].sum()) for k in S.SUMS}
            z = S.stats(s, "win")["z"] if len(x) else None
            ok_per = all((bx[p].get("ae") or 0) >= 1.0 for p in PER)
            surv = bool(bx["total"].get("boot_lo") and bx["total"]["boot_lo"] > 1 and ok_per)
            cells.append({"id": hid, "name": name, "prev_finish_from": fin, "band": bid, "band_name": bname,
                          "chokuzen": bid != "all", "x": bx, "comp": block(y, None), "p": S.p_one_sided(z), "survived": surv})
    qs = S.bh([c["p"] for c in cells])
    for c, q in zip(cells, qs):
        c["q"] = S.r(q, 4); c["p"] = S.r(c["p"], 5)
    return {"cells": cells}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d = S.prepare(pd.read_pickle(a.table))
    d = d[d["period"].isin(PER) & (d["prev_finish"].isin(["6〜9着", "10着以下"]))].copy()
    facts = load_facts(Path(a.data))
    d, cnt = add_prev(d, Path(a.data), facts)
    res = run(d)
    res = {"schema": "hidden_form_v1", "generated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
           "readme": "combo_screen_v1/hidden_form/README.md", "counts": cnt, "years_used": [2018, 2026],
           "excluded_years": "2009〜2017（レースのページが無く、出走馬のうち手元にいる割合 7〜66%。全頭そろわない）",
           "note": "全期間の全量。2025〜26 はこれまでの検証で4回使った期間。q≥0.10 は偶然の可能性が大きい。", **res}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(cnt)
    for c in res["cells"]:
        t = c["x"]["total"]; ct = c["comp"]["total"]
        print(c["id"], c["band"], "n", t.get("n"), "w", t.get("wins"), "ae", t.get("ae"), "blo", t.get("boot_lo"), "per", [c["x"][p].get("ae") for p in PER],
              "roi", t.get("roi"), "pl", t.get("place_roi"), "t3ae", t.get("top3_ae"), "| comp ae", ct.get("ae"), ct.get("roi"), "q", c["q"], "S" if c["survived"] else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
