#!/usr/bin/env python3
"""有馬記念に似たレースの傾向（研究のみ・参考）。定義は README.md（計算の前に固定）。
  python3 -m combo_screen_v1.arima_like.analyze --table <表.pkl> --data <data_v2> --list <金曜の一覧の記録.json> --out docs/lab/data/arima_like_v1.json
出力：集計は馬名なし。今年の出走馬の当てはまり一覧だけ馬名つき（出馬表は公開情報）。"""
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
from combo_screen_v1.hidden_form.analyze import WIDE, load_facts
from combo_screen_v1.inner_outer.analyze import block, stats as st_
from sire_db_v1.debut_common import load_horses

PER = ("disc", "conf", "final")
GRADED = {"GI", "GII", "GIII", "重賞"}
HYP = {"Ha1": "広いコース → 中山（前走が東京・京都・阪神・中京・新潟）",
       "Ha2": "広いコース → 中山 × 前走6着以下",
       "Hb1": "前走が重賞で10着以下",
       "Hb2": "前走が重賞で6着以下",
       "Hc": "芝2400m以上で3着内の経験あり",
       "Hd": "前走で先行（最初のコーナーの位置÷頭数≤0.3）",
       "He1": "内枠（1〜3枠）（参考）",
       "He2": "外枠（7〜8枠）（参考）"}


def target(d: pd.DataFrame) -> pd.Series:
    return (d["venue"] == "中山") & (d["surface"] == "芝") & (d["dist"] >= 2200)


def is_arima(d: pd.DataFrame) -> pd.Series:
    return target(d) & (d["dist"] == 2500) & (d["klass"] == "OP・重賞") & (d["month"] == 12)


def prev_info(hist: list[dict], day: str, facts: dict) -> dict:
    """day より前の履歴だけで、前走の場・格・着順・最初のコーナー比と、芝2400m以上の3着内の経験"""
    rows = sorted((x for x in hist if x.get("date") and x["date"] < day), key=lambda x: x["date"])
    p = rows[-1] if rows else None
    first = None
    if p:
        f = facts.get(p.get("code"))
        try:
            hr = f["horses"].get(int(p.get("horse_no"))) if f else None
        except (TypeError, ValueError):
            hr = None
        first = hr["first"] if hr else None
    fin = p.get("finish") if p else None
    return {"p_venue": (p.get("venue") or p.get("loc")) if p else None, "p_grade": p.get("grade") if p else None,
            "p_fin": fin if isinstance(fin, int) else None, "p_first": first,
            "long_top3": any(x.get("surface") == "芝" and (x.get("dist") or 0) >= 2400 and isinstance(x.get("finish"), int)
                             and x["finish"] <= 3 for x in rows)}


def masks(x: pd.DataFrame) -> dict:
    wide = x["p_venue"].isin(WIDE); g = x["p_grade"].isin(GRADED); pf = x["p_fin"].fillna(0)
    return {"Ha1": wide, "Ha2": wide & (pf >= 6), "Hb1": g & (pf >= 10), "Hb2": g & (pf >= 6),
            "Hc": x["long_top3"] == True, "Hd": x["p_first"].notna() & (x["p_first"] <= 0.3),
            "He1": x["frame"] <= 3, "He2": x["frame"] >= 7}


def add_prev(d: pd.DataFrame, hs: dict, facts: dict) -> pd.DataFrame:
    rows = [prev_info((hs.get(h) or {}).get("history") or [], dt, facts) for h, dt in zip(d["horse"], d["date"])]
    return pd.concat([d.reset_index(drop=True), pd.DataFrame(rows)], axis=1)


def summarize(x: pd.DataFrame) -> dict:
    rng = np.random.default_rng(S.SEED)
    out = {"n_runs": int(len(x)), "n_races": int(x["code"].nunique()), "by_klass": x.groupby("klass")["code"].nunique().to_dict(),
           "base": st_(x, None), "cells": []}
    for hid, m in masks(x).items():
        a, b = x[m], x[~m]
        bx = block(a, rng); bx["total"] = st_(a, rng)
        s = {k: float(a[k].sum()) for k in S.SUMS}
        z = S.stats(s, "win")["z"] if len(a) else None
        ok = all((bx[p].get("ae") or 0) >= 1.0 for p in PER)
        out["cells"].append({"id": hid, "name": HYP[hid], "x": bx, "comp": block(b, None), "p": S.p_one_sided(z),
                             "survived": bool(bx["total"].get("boot_lo") and bx["total"]["boot_lo"] > 1 and ok)})
    for c, q in zip(out["cells"], S.bh([c["p"] for c in out["cells"]])):
        c["q"] = S.r(q, 4); c["p"] = S.r(c["p"], 5)
    return out


def ref_table(x: pd.DataFrame) -> dict:
    """参考：判定に使わない。仮説ごとの走数・勝ち・3着内・回収率だけ"""
    out = {"n_runs": int(len(x)), "n_races": int(x["code"].nunique()), "cells": []}
    for hid, m in masks(x).items():
        t = st_(x[m], None)
        out["cells"].append({"id": hid, "name": HYP[hid], **{k: t.get(k) for k in ("n", "wins", "top3", "ae", "roi", "place_roi", "top3_ae")}})
    return out


def entrants(card_list: dict, hs: dict, facts: dict) -> list[dict]:
    """今年の有馬記念：金曜の一覧の記録（発走前）の各馬に、Ha〜He と Claude の条件を付ける"""
    day = card_list["date"]
    out = []
    for h in card_list["horses"]:
        hd = hs.get(h.get("horse_id")) or {}
        pi = prev_info(hd.get("history") or [], day, facts)
        frame = h.get("frame")
        row = pd.DataFrame([{**pi, "frame": frame if frame is not None else np.nan}])
        hit = [k for k, m in masks(row).items() if bool(m.iloc[0])]
        cl = [{"id": y["id"], "kind": "候補（当日の人気・オッズ次第）" if y["v"] == "day" else "当てはまる"} for y in h["hits"] if y["id"].startswith("C")]
        out.append({"no": h["no"], "frame": frame, "name": h.get("name"), "prev": {k: pi[k] for k in ("p_venue", "p_grade", "p_fin")},
                    "prev_first": None if pi["p_first"] is None else round(pi["p_first"], 3), "long_top3": pi["long_top3"],
                    "hyp": hit, "claude": cl, "no_history": not hd})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True); ap.add_argument("--data", required=True)
    ap.add_argument("--list", required=True); ap.add_argument("--card", default=None, help="枠番を補う出馬表（parse_denma_card の JSON）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d = S.prepare(pd.read_pickle(a.table))
    d = d[d["period"].isin(PER) & target(d)].copy()
    data = Path(a.data)
    hs = load_horses(data); facts = load_facts(data)
    d = add_prev(d, hs, facts)
    main_x = d[d["klass"].isin(["3勝", "OP・重賞"])]
    lst = json.loads(Path(a.list).read_text(encoding="utf-8"))
    if a.card:
        fr = {h["number"]: h.get("frame") for h in json.loads(Path(a.card).read_text(encoding="utf-8"))["horses"]}
        for h in lst["horses"]:
            h["frame"] = fr.get(h["no"])
    res = {"schema": "arima_like_v1", "generated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
           "readme": "combo_screen_v1/arima_like/README.md", "data_through": str(d["date"].max())[:10],
           "main": summarize(main_x), "ref_all": ref_table(d), "ref_arima": ref_table(d[is_arima(d)]),
           "arima_dates": sorted(str(x)[:10] for x in d[is_arima(d)]["date"].unique()),
           "entrants": {"race": "2026-12-27 中山11R 有馬記念", "list_captured_at": lst["captured_at"], "horses": entrants(lst, hs, facts)},
           "note": "研究のみ・参考。数が少ない。2025〜26 はこれまでの検証で何度も使った期間。C08 と事前記録は変えない。"}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    m = res["main"]
    print("main runs", m["n_runs"], "races", m["n_races"], m["by_klass"], "base", m["base"].get("ae"), m["base"].get("roi"))
    for c in m["cells"]:
        t = c["x"]["total"]
        print(c["id"], t.get("n"), t.get("wins"), t.get("top3"), "ae", t.get("ae"), "lo", t.get("boot_lo"), [c["x"][p].get("ae") for p in PER],
              "roi", t.get("roi"), "pl", t.get("place_roi"), "t3", t.get("top3_ae"), "comp", c["comp"]["total"].get("ae"), "q", c["q"], "S" if c["survived"] else "")
    print("arima", res["arima_dates"]); print("ref_all", res["ref_all"]["n_runs"])
    for h in res["entrants"]["horses"]:
        print(h["no"], h["frame"], h["name"], h["prev"], h["prev_first"], h["long_top3"], h["hyp"], [c["id"] for c in h["claude"]])
    return 0


if __name__ == "__main__":
    sys.exit(main())
