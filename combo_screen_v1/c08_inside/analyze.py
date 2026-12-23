#!/usr/bin/env python3
"""C08 の中での違い（研究のみ・参考）。分け方は README.md（計算の前に固定）。
  python3 -m combo_screen_v1.c08_inside.analyze --table <表.pkl> --data <data_v2> --out docs/lab/data/c08_inside_v1.json
出力は集計だけ（馬名なし）。"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd

from combo_screen_v1 import screen as S
from sire_db_v1.debut_common import load_horses

MARGIN = re.compile(r"^[+-]?\d+(\.\d+)?$")
UPPER = ("3勝", "オープン", "OP", "重賞", "G", "L", "リステッド", "1600万", "1600")
PERIODS = {"disc": "発見用（2018〜2021）", "conf": "確認用（2022〜2024）", "final": "最終確認（2025〜2026・C08を選ぶときに使った期間）"}


def margin_sec(row) -> float | None:
    """勝ち馬との差（秒）。勝ち馬は0。読めなければ None"""
    if not row:
        return None
    f = row.get("finish")
    if f == 1:
        return 0.0
    m = str(row.get("margin") or "").strip()
    if not MARGIN.match(m):
        return None
    return max(0.0, float(m))


def good_run(row) -> bool:
    f = row.get("finish")
    if isinstance(f, int) and f <= 3:
        return True
    ms = margin_sec(row)
    return ms is not None and ms <= 0.5


def is_upper(klass: str) -> bool:
    k = str(klass or "")
    if any(x in k for x in ("未勝利", "新馬", "1勝", "2勝", "500万", "1000万")):
        return False
    return True


def c08(d: pd.DataFrame) -> pd.DataFrame:
    m = (d["frame"] >= 7) & (d["pop"] >= 10) & (d["prev_finish"] == "10着以下") & (d["odds"] >= 20) & (d["odds"] < 50)
    return d[m & d["period"].isin(["disc", "conf", "final"])].copy()


def add_parts(c: pd.DataFrame, data_dir: Path) -> pd.DataFrame:
    hs = load_horses(data_dir)
    hist = {}
    for hid in set(c["horse"]):
        h = hs.get(hid)
        if not h:
            continue
        rows = sorted((r for r in (h.get("history") or []) if r.get("date")), key=lambda r: r["date"])
        hist[hid] = ([r["date"] for r in rows], rows)
    pm, good = [], []
    for hid, dt in zip(c["horse"], c["date"]):
        x = hist.get(hid)
        if not x:
            pm.append(None); good.append(None); continue
        i = bisect.bisect_left(x[0], dt)            # 当日より前だけ
        before = x[1][:i]
        pm.append(margin_sec(before[-1]) if before else None)
        good.append(any(good_run(r) for r in before[-5:-1]))
    c["prev_margin"] = pm
    c["h1"] = ["あり" if g else "なし" for g in good]
    c["h2"] = [None if v is None else ("2.0秒未満" if v < 2.0 else "2.0秒以上") for v in pm]
    c["h3"] = ["3勝・オープン・重賞" if is_upper(k) else "未勝利・新馬・1勝・2勝" for k in c["klass"]]
    return c


def st(x: pd.DataFrame) -> dict:
    n = len(x)
    if not n:
        return {"n": 0}
    w = int(x["win"].sum()); e = float(x["exp"].sum())
    return {"n": n, "wins": w, "top3": int(x["top3"].sum()), "ae": round(w / e, 3) if e else None, "exp": round(e, 2),
            "win_rate": round(w / n, 4), "roi": round(float(x["ret"].mean()), 3),
            "place_roi": round(float(x["pay"].sum() / 100 / x["pay_ok"].sum()), 3) if x["pay_ok"].sum() else None}


SPLITS = {"h1": ("以前の好走（2〜5走前に3着内か0.5秒差以内）", ["あり", "なし"]),
          "h2": ("前走の負け方（勝ち馬との差）", ["2.0秒未満", "2.0秒以上"]),
          "h3": ("今回のクラス", ["3勝・オープン・重賞", "未勝利・新馬・1勝・2勝"])}


def run(c: pd.DataFrame) -> dict:
    out = {"all": {p: st(c[c["period"] == p]) for p in PERIODS} | {"total": st(c)}, "splits": [], "cross": []}
    for k, (name, groups) in SPLITS.items():
        rows = []
        for g in groups:
            x = c[c[k] == g]
            rows.append({"group": g, **{p: st(x[x["period"] == p]) for p in PERIODS}, "total": st(x)})
        a, b = rows
        dc = all((a[p].get("ae") or 0) > (b[p].get("ae") or 0) for p in ("disc", "conf"))
        wr = (a["total"].get("win_rate") or 0) / b["total"]["win_rate"] if b["total"].get("win_rate") else None
        out["splits"].append({"id": k, "name": name, "rows": rows, "excluded": int(c[k].isna().sum()),
                              "higher_ae_in_disc_and_conf": dc, "win_rate_ratio_total": round(wr, 2) if wr else None,
                              "verdict": "差がありそう" if dc and wr and wr >= 2 else "はっきりしない"})
    for g1 in SPLITS["h1"][1]:
        for g2 in SPLITS["h2"][1]:
            for g3 in SPLITS["h3"][1]:
                x = c[(c["h1"] == g1) & (c["h2"] == g2) & (c["h3"] == g3)]
                out["cross"].append({"h1": g1, "h2": g2, "h3": g3, "total": st(x), "disc_conf": st(x[x["period"].isin(["disc", "conf"])])})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d = S.prepare(pd.read_pickle(a.table))
    c = add_parts(c08(d), Path(a.data))
    res = run(c)
    res = {"schema": "c08_inside_v1", "generated": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
           "note": "参考の分析。C08 の定義と事前記録は変えない。2025〜2026 は C08 を選ぶときに使った期間。分け方は README.md に計算の前に固定。",
           "periods": PERIODS, "klass_values": c["klass"].value_counts().to_dict(), **res}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res["all"], ensure_ascii=False))
    for s in res["splits"]:
        print(s["name"], s["verdict"], s["win_rate_ratio_total"], s["excluded"])
        for r in s["rows"]:
            print("  ", r["group"], {p: (r[p].get("n"), r[p].get("wins"), r[p].get("top3"), r[p].get("ae"), r[p].get("roi"), r[p].get("place_roi")) for p in ("disc", "conf", "final", "total")})
    return 0


if __name__ == "__main__":
    sys.exit(main())
