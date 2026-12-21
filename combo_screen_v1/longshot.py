#!/usr/bin/env python3
"""穴馬モード（研究のみ）：確定単勝10倍以上の馬の中で、勝つ・3着以内に来る馬に共通する条件の組み合わせ。定義は README.md の「穴馬モード」（回す前に固定）。
  python3 -m combo_screen_v1.longshot --table <表.pkl> --out docs/lab/data/combo_screen_longshot_v1.json"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from combo_screen_v1 import screen as S

BANDS = {"10-20": (10.0, 20.0), "20-50": (20.0, 50.0), "50+": (50.0, None), "10+": (10.0, None)}
BAND_NAMES = {"10-20": "単勝10〜20倍", "20-50": "単勝20〜50倍", "50+": "単勝50倍以上", "10+": "単勝10倍以上全体"}
TARGETS = {"win": "勝ち", "place": "3着以内"}
MIN_N = (500, 300, 200)


def band_rows(d: pd.DataFrame, band: str) -> pd.DataFrame:
    lo, hi = BANDS[band]
    m = d["odds"] >= lo
    if hi is not None:
        m &= d["odds"] < hi
    return d[m]


def base(b: pd.DataFrame) -> dict:
    out = {}
    for p in ("disc", "conf", "final"):
        x = b[b["period"] == p]
        n, w, pl = len(x), float(x["win"].sum()), float(x["placed"].sum())
        out[p] = {"n": n, "wins": int(w), "placed": int(pl), "win_rate": w / n if n else None, "place_rate": pl / n if n else None,
                  "win_ae": w / x["exp"].sum() if n else None, "place_ae": pl / x["p_place"].sum() if n else None,
                  "roi": float(x["ret"].mean()) if n else None,
                  "place_roi": float((x["pay"].sum() / 100) / x["pay_ok"].sum()) if n and x["pay_ok"].sum() else None}
    return out


def extras(st: dict | None, bs: dict) -> dict | None:
    """同じ帯の穴馬全体との比べ（勝率・3着以内率の比、勝った/負けた穴馬のうちこの条件の割合）"""
    if not st or not st.get("n") or not bs.get("n"):
        return None
    n, w, pl = st["n"], st["wins"], st["placed"]
    return {"win_rate": w / n, "place_rate": pl / n,
            "win_rate_ratio": (w / n) / bs["win_rate"] if bs["win_rate"] else None,
            "place_rate_ratio": (pl / n) / bs["place_rate"] if bs["place_rate"] else None,
            "share_in_winners": w / bs["wins"] if bs["wins"] else None, "share_in_losers": (n - w) / (bs["n"] - bs["wins"]),
            "share_in_placed": pl / bs["placed"] if bs["placed"] else None, "share_in_unplaced": (n - pl) / (bs["n"] - bs["placed"])}


def r(x, nd=4):
    return S.r(x, nd)


def run_all(d: pd.DataFrame) -> dict:
    t0 = time.time()
    out = {}
    for band in BANDS:
        b = band_rows(d, band)
        bs = base(b)
        for tg in TARGETS:
            res = S.run(b, MIN_N, tg)
            for row in res["ranking"]:
                row["conf_vs_band"] = {k: r(v) for k, v in (extras(row["conf"], bs["conf"]) or {}).items()}
                row["final_vs_band"] = {k: r(v) for k, v in (extras(row.get("final"), bs["final"]) or {}).items()} if row.get("final") else None
            for row in res["ranking"]:
                row["chokuzen"] = row.get("chokuzen", False)
            out[f"{band}:{tg}"] = {"band": band, "band_name": BAND_NAMES[band], "target": tg, "target_name": TARGETS[tg],
                                   "band_base": {p: {k: r(v) for k, v in x.items()} for p, x in bs.items()},
                                   "beam_log": res["beam_log"], "summary": res["summary"], "ranking": res["ranking"], "seconds": res["seconds"]}
    jst = timezone(timedelta(hours=9))
    return {"schema": "combo_screen_longshot_v1", "generated": datetime.now(jst).strftime("%Y-%m-%d %H:%M"), "seconds": round(time.time() - t0, 1),
            "design": {"bands": {k: BAND_NAMES[k] for k in BANDS}, "targets": TARGETS, "min_n": dict(zip(("disc", "conf", "final"), MIN_N)),
                       "place_expectation": "オッズから Harville の式で推定した複勝圏の確率（7頭以下は2着以内）",
                       "periods": {"disc": list(S.DISC), "conf": list(S.CONF), "final_from": S.FINAL_FROM}, "beam": S.BEAM, "top_final": S.TOP_FINAL,
                       "readme": "combo_screen_v1/README.md（穴馬モード）"},
            "modes": out,
            "limits": ["確定オッズでの検証（買うときの朝のオッズとはずれる。穴馬ほどずれが大きい）",
                       "単勝で回収率100%を超えるには、A/E がおおむね1.25以上必要（控除約20%）",
                       "払戻が大きく、少ない当たりで数字が大きく動く",
                       "何も残らない可能性がある",
                       "発見用・確認用の95%の幅は近似（同じレースの馬の相関を無視）。最終確認用はレース単位のブートストラップ"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    t = time.time()
    res = run_all(S.prepare(pd.read_pickle(a.table)))
    res["seconds_total"] = round(time.time() - t, 1)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for k, m in res["modes"].items():
        print(k, m["summary"]["conf_evaluated"], m["summary"]["conf_passed"], m["summary"]["chance_expected"], m["summary"]["final_continued"])
    print("seconds", res["seconds_total"], "bytes", Path(a.out).stat().st_size)


if __name__ == "__main__":
    main()
