#!/usr/bin/env python3
"""C08 に足す条件・外す条件を探す（研究のみ）。項目と判定は README.md（計算の前に固定）。
  python3 -m combo_screen_v1.c08_filter.analyze --table <表.pkl> --data <data_v2> --out docs/lab/data/c08_filter_v1.json
出力は集計だけ（馬名なし）。"""
from __future__ import annotations

import argparse
import bisect
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from combo_screen_v1 import screen as S
from combo_screen_v1.hidden_form.analyze import SMALL, WIDE
from combo_screen_v1.inner_outer.analyze import c08_mask, stats
from combo_screen_v1.weight_drop.analyze import load_race_weights
from sire_db_v1.debut_common import load_horses

PER = ("disc", "conf", "final")


def band(v, edges, names):
    """edges は上限（含む）の並び。最後の名前はそれより上"""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    for e, n in zip(edges, names):
        if v <= e:
            return n
    return names[-1]


def kg_band(diff):
    if diff is None or (isinstance(diff, float) and np.isnan(diff)):
        return None
    return "減" if diff < -0.5 else "増" if diff > 0.5 else "同じ"


ITEMS = {  # id: (名前, 列, 組の並び, 直前か)
    "F1": ("本当の大外か", "it1", ["大外（馬番＝頭数）", "7〜8枠のそれ以外"], False),
    "F2": ("芝・ダート", "it2", ["芝", "ダート", "その他"], False),
    "F3": ("距離", "it3", ["〜1400m", "1500〜1800m", "1900m〜"], False),
    "F4": ("頭数", "it4", ["〜14頭", "15〜16頭", "17〜18頭"], False),
    "F5": ("競馬場", "it5", ["小回り", "広い"], False),
    "F6": ("開催の時期", "it6", ["序盤（1〜3日目）", "中盤（4〜6日目）", "終盤（7日目〜）"], False),
    "F7": ("前走の人気", "it7", ["前走も10番人気以下", "前走は9番人気以上"], False),
    "F8": ("間隔", "it8", ["〜3週", "4〜8週", "9週〜"], False),
    "F9": ("斤量の増減（前走から）", "it9", ["減", "同じ", "増"], False),
    "F10": ("騎手の乗り替わり", "it10", ["あり", "なし"], False),
    "F11": ("年齢", "it11", ["2〜3歳", "4歳以上"], False),
    "F12": ("性別", "it12", ["牡", "牝", "せん"], False),
    "F13": ("馬体重", "it13", ["〜459kg", "460〜489kg", "490kg〜"], True),
    "F14": ("前走の脚質", "it14", ["逃げ・先行", "差し・追込"], False),
}


def add_items(c: pd.DataFrame, data_dir: Path) -> pd.DataFrame:
    c = c.copy()
    c["it1"] = np.where(c["no"] == c["heads"], "大外（馬番＝頭数）", "7〜8枠のそれ以外")
    c["it2"] = [s if s in ("芝", "ダート") else "その他" for s in c["surface"]]
    c["it3"] = [band(v, [1400, 1800], ["〜1400m", "1500〜1800m", "1900m〜"]) for v in c["dist"]]
    c["it4"] = [band(v, [14, 16], ["〜14頭", "15〜16頭", "17〜18頭"]) for v in c["heads"]]
    c["it5"] = ["小回り" if v in SMALL else "広い" if v in WIDE else None for v in c["venue"]]
    c["it6"] = [band(v, [3, 6], ["序盤（1〜3日目）", "中盤（4〜6日目）", "終盤（7日目〜）"]) for v in c["nichi"]]
    c["it10"] = c["jockey_change"].map({"乗り替わり": "あり", "同じ騎手": "なし"})
    c["it11"] = [None if pd.isna(v) else ("2〜3歳" if v <= 3 else "4歳以上") for v in c["age"]]
    c["it12"] = c["sex"].map({"牡": "牡", "牝": "牝", "ん": "せん", "せん": "せん"})
    c["it13"] = [band(v, [459, 489], ["〜459kg", "460〜489kg", "490kg〜"]) for v in c["weight"]]
    c["it14"] = c["prev_style"].map({"逃げ": "逃げ・先行", "先行": "逃げ・先行", "差し": "差し・追込", "追込": "差し・追込"})
    hs = load_horses(data_dir)
    rw = load_race_weights(data_dir, set(c["code"]))
    f7, f8, f9 = [], [], []
    for code, no, hid, dt in zip(c["code"], c["no"], c["horse"], c["date"]):
        rows = sorted((x for x in ((hs.get(hid) or {}).get("history") or []) if x.get("date")), key=lambda x: x["date"])
        i = bisect.bisect_left([x["date"] for x in rows], dt)          # 当日より前だけ
        p = rows[i - 1] if i > 0 else None
        nk = p.get("ninki") if p else None
        f7.append(None if not isinstance(nk, int) else ("前走も10番人気以下" if nk >= 10 else "前走は9番人気以上"))
        gap = (date.fromisoformat(dt) - date.fromisoformat(p["date"])).days if p else None
        f8.append(band(gap, [21, 56], ["〜3週", "4〜8週", "9週〜"]))
        r = rw.get(code) or {"denma": {}, "result": {}}
        k = r["denma"].get(int(no), r["result"].get(int(no)))
        pk = p.get("carried") if p else None
        f9.append(kg_band(k - pk) if k is not None and pk is not None else None)
    c["it7"], c["it8"], c["it9"] = f7, f8, f9
    return c


def judge(c: pd.DataFrame, rng) -> dict:
    base = {p: stats(c[c["period"] == p]) for p in PER}
    base["total"] = stats(c, rng)
    items, tests = [], []
    for iid, (name, col, groups, choku) in ITEMS.items():
        rows = []
        for g in groups:
            m = c[col] == g
            x, rest = c[m], c[~m & c[col].notna()]
            if not len(x):
                continue
            r = {"group": g, **{p: stats(x[x["period"] == p]) for p in PER}, "total": stats(x, rng),
                 "rest": {p: stats(rest[rest["period"] == p]) for p in PER} | {"total": stats(rest)}}
            t = r["total"]
            s = {k: float(x[k].sum()) for k in S.SUMS}
            z = S.stats(s, "win")["z"]
            r["p_up"], r["p_down"] = S.p_one_sided(z), S.p_one_sided(-z if z is not None else None)
            r["add"] = bool(all((r[p].get("ae") or 0) > (base[p].get("ae") or 0) for p in PER)
                            and (t.get("boot_lo") or 0) > (base["total"].get("ae") or 9))
            r["drop"] = bool(all((r[p].get("ae") if r[p].get("ae") is not None else 9) < 1 for p in PER)
                             and (t.get("boot_hi") or 9) < 1 and t["n"] <= len(c) / 3)
            r["top3_dir"] = None if t.get("top3_ae") is None or base["total"].get("top3_ae") is None else \
                ("上" if t["top3_ae"] > base["total"]["top3_ae"] else "下")
            rows.append(r); tests += [(r, "q_up", r["p_up"]), (r, "q_down", r["p_down"])]
        items.append({"id": iid, "name": name, "chokuzen": choku, "missing": int(c[col].isna().sum()), "rows": rows})
    qs = S.bh([t[2] for t in tests])
    for (r, k, _), q in zip(tests, qs):
        r[k] = S.r(q, 4)
    for it in items:
        for r in it["rows"]:
            r["p_up"], r["p_down"] = S.r(r["p_up"], 5), S.r(r["p_down"], 5)
    return {"base": base, "items": items,
            "add": [f'{it["id"]} {r["group"]}' for it in items for r in it["rows"] if r["add"]],
            "drop": [f'{it["id"]} {r["group"]}' for it in items for r in it["rows"] if r["drop"]]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d = S.prepare(pd.read_pickle(a.table))
    c = d[c08_mask(d) & d["period"].isin(PER)].copy()
    c = add_items(c, Path(a.data))
    res = judge(c, np.random.default_rng(S.SEED))
    out = {"schema": "c08_filter_v1", "generated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
           "readme": "combo_screen_v1/c08_filter/README.md", "n": len(c), "years_used": [2018, 2026],
           "note": "研究のみ。C08 の定義・事前記録・成績ページは変えない。2025〜26 は C08 を選ぶときに使った期間。14項目・37組を同時に見ている。", **res}
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    b = res["base"]
    print("C08", len(c), {p: (b[p]["n"], b[p]["wins"], b[p]["ae"], b[p]["roi"], b[p]["place_roi"], b[p]["top3_ae"]) for p in (*PER, "total")})
    for it in res["items"]:
        print(it["id"], it["name"], "missing", it["missing"])
        for r in it["rows"]:
            t = r["total"]
            print(f'   {r["group"]:<14} n{t["n"]:>5} w{t["wins"]:>3} t3 {t["top3"]:>3} ae', [r[p].get("ae") for p in PER], t["ae"], "boot", t.get("boot_lo"), t.get("boot_hi"),
                  "roi", t["roi"], "pl", t["place_roi"], "t3ae", t["top3_ae"], "q", r["q_up"], r["q_down"], "ADD" if r["add"] else "", "DROP" if r["drop"] else "")
    print("add", res["add"], "drop", res["drop"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
