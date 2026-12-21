#!/usr/bin/env python3
"""前走度外視（研究のみ）。定義は combo_screen_v1/DOGAISHI.md（計算の前に事前登録）。
  python3 -m combo_screen_v1.dogaishi --data <data_v2> --table <combo_screen_v1.table の表.pkl> --out docs/lab/data/combo_dogaishi_v1.json
使うのはそのレースの日より前の情報だけ（馬の履歴・過去のレースのページ・2018〜21年で作った馬場傾向の基準）。
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from combo_screen_v1.screen import BOOT, SUMS, boot_ci, pub, prepare, stats

SEED = 20261222
MIN_N = {"disc": 300, "conf": 200, "final": 150}
PERIODS = ("disc", "conf", "final")
CLASS_RANK = {"新馬": 0, "未勝利": 0, "1勝": 1, "2勝": 2, "3勝": 3, "OP・重賞": 4}
REASONS = ("outside", "late", "going", "cond")
REASON_NAMES = {"outside": "外回し", "late": "出遅れ", "going": "馬場", "cond": "条件"}
COMBOS = [
    ("K1", "①a × ②", lambda x: x["r1a"] & x["r2"]),
    ("K2", "①b × ②", lambda x: x["r1b"] & x["r2"]),
    ("K3", "①a × ② × 外回し", lambda x: x["r1a"] & x["r2"] & x["p1_outside"]),
    ("K4", "①a × ② × 出遅れ", lambda x: x["r1a"] & x["r2"] & x["p1_late"]),
    ("K5", "①a × ② × 馬場", lambda x: x["r1a"] & x["r2"] & x["p1_going"]),
    ("K6", "①a × ② × 条件", lambda x: x["r1a"] & x["r2"] & x["p1_cond"]),
    ("K7", "①a × ② × ③any", lambda x: x["r1a"] & x["r2"] & x["p1_any"]),
    ("K8", "①b × ② × ③any（前走か前2走）", lambda x: x["r1b"] & x["r2"] & (x["p1_any"] | x["p2_any"])),
    ("K9", "①a × ② × ③なし（対照）", lambda x: x["r1a"] & x["r2"] & ~x["p1_any"]),
]
REFS = [
    ("R1", "前走6〜9着 × 間隔4〜8週（combo_screen_v1 の C04）", lambda x: (x["prev_finish"] == "6〜9着") & (x["interval"] == "4〜8週")),
    ("R2", "理論の印 T2：前走で外回し × 前走4〜9着", lambda x: x["p1_outside"] & x["p1_fin49"]),
]


def margin(v):
    if v is None:
        return None
    try:
        return float(str(v).replace("+", "").strip())
    except ValueError:
        return None


def fin_int(r):
    f = r.get("finish")
    return f if isinstance(f, int) else None


def is_bad(r) -> bool:
    f = fin_int(r)
    if f is None:
        return False
    m = margin(r.get("margin"))
    return (f >= 4 and m >= 0.5) if m is not None else f >= 6


def is_good(r) -> bool:
    f = fin_int(r)
    if f is None:
        return False
    m = margin(r.get("margin"))
    return f <= 3 or (m is not None and m <= 0.3)


def corner_rel(r, which: int):
    """通過順の最初（which=0）か最後（-1）のコーナーの位置 0〜1（前ほど0）"""
    ps = [int(x) for x in re.findall(r"\d+", str(r.get("passing") or ""))]
    h = r.get("heads")
    if not ps or not h or h < 2:
        return None
    return (ps[which] - 1) / (h - 1)


def race_index(data_dir: Path):
    """過去のレースのページ → {code: (クラス, 馬場, {馬番: 外の併走の数})}"""
    from theory_eval_v1.features import corner_outside
    from trends_v1.parse import parse_race
    out = {}
    for p in sorted((data_dir / "race_pages").glob("*.jsonl")):
        with p.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                pr = parse_race(rec)
                if not pr:
                    continue
                race, _ = pr
                out[rec["code"]] = (race["klass"], race["going"], dict(corner_outside(rec["pages"]["result"].get("tables"))))
    return out


def front_days(data_dir: Path) -> dict:
    """{(日付, 場コード, 芝/ダート): 前残りの z}。基準は 2018〜21年のレースだけで作る"""
    from baba_bias_v1 import core
    from baba_bias_v1.baselines import load_races
    races = list(load_races(str(data_dir)))
    base = core.build_baselines([r for r in races if r.get("date", "") < "2022-01-01"])
    by = defaultdict(list)
    for r in races:
        by[(r["date"], str(r["code"])[2:4])].append(r)
    out = {}
    for (d, v), rs in by.items():
        for k, cell in core.day_scores(rs, base).items():
            fz = (cell.get("front") or {}).get("z")
            if fz is not None:
                out[(d, v, "芝" if k == "turf" else "ダート")] = fz
    return out


def reasons(runs: list, j: int, today: dict, rix: dict, fdays: dict) -> dict:
    """runs[j]（凡走した走り）の理由。runs は日付順、today は今回のレース"""
    r = runs[j]
    code = r.get("code") or ""
    kl, going, outside = rix.get(code, (None, None, {}))
    try:
        no = int(r.get("horse_no"))
    except (TypeError, ValueError):
        no = None
    o = {}
    o["outside"] = bool(no is not None and outside.get(no, 0) >= 2)
    fr = corner_rel(r, 0)
    prev_fr = [x for x in (corner_rel(q, 0) for q in runs[:j]) if x is not None]
    o["late"] = bool(fr is not None and len(prev_fr) >= 2 and fr >= sum(prev_fr) / len(prev_fr) + 0.3)
    lr = corner_rel(r, -1)
    fz = fdays.get((r.get("date"), code[2:4], r.get("surface")))
    o["going"] = bool(going in ("重", "不良") or (fz is not None and fz >= 0.5 and lr is not None and lr >= 0.5))
    c = False
    if r.get("surface") and r["surface"] != today["surface"]:
        c = True
    if r.get("dist") and abs(r["dist"] - today["dist"]) >= 400:
        c = True
    kr = CLASS_RANK.get(kl)
    if kr is not None and CLASS_RANK.get(today["klass"]) is not None and kr > CLASS_RANK[today["klass"]]:
        c = True
    if j >= 1 and kr is not None:
        kp = CLASS_RANK.get(rix.get(runs[j - 1].get("code") or "", (None,))[0])
        if kp is not None and kr > kp:
            c = True
        try:
            if (date.fromisoformat(r["date"]) - date.fromisoformat(runs[j - 1]["date"])).days >= 91:
                c = True
        except (KeyError, TypeError, ValueError):
            pass
    o["cond"] = c
    o["any"] = any(o[k] for k in REASONS)
    return o


def flags(d: pd.DataFrame, hs: dict, rix: dict, fdays: dict) -> pd.DataFrame:
    hist = {}
    for hid, h in hs.items():
        rows = sorted([r for r in (h.get("history") or []) if r.get("date")], key=lambda r: r["date"])
        hist[hid] = ([r["date"] for r in rows], rows)
    cols = defaultdict(list)
    for rd, hid, surf, dist, kl in zip(d["date"], d["horse"], d["surface"], d["dist"], d["klass"]):
        h = hist.get(hid)
        i = bisect.bisect_left(h[0], rd) if h else 0          # 当日より前の走りだけ
        runs = h[1][:i] if h else []
        P = runs[::-1]                                         # P[0]=前走
        today = {"surface": surf, "dist": dist, "klass": kl}
        r1a = len(P) >= 1 and is_bad(P[0])
        r1b = len(P) >= 2 and is_bad(P[0]) and is_bad(P[1])
        r2 = len(P) >= 3 and any(is_good(x) for x in P[2:5])
        z = {"outside": False, "late": False, "going": False, "cond": False, "any": False}
        p1 = reasons(runs, len(runs) - 1, today, rix, fdays) if len(P) >= 1 else z
        p2 = reasons(runs, len(runs) - 2, today, rix, fdays) if len(P) >= 2 else z
        f1 = fin_int(P[0]) if P else None
        cols["r1a"].append(r1a); cols["r1b"].append(r1b); cols["r2"].append(r2)
        for k in REASONS + ("any",):
            cols[f"p1_{k}"].append(p1[k]); cols[f"p2_{k}"].append(p2[k])
        cols["p1_fin49"].append(f1 is not None and 4 <= f1 <= 9)
    for k, v in cols.items():
        d[k] = np.array(v, bool)
    return d


class _C:
    def __init__(self, d):
        self.race = d["code"].to_numpy()
        self.sums = {k: d[k].to_numpy(float) for k in SUMS}


def evaluate(d: pd.DataFrame) -> dict:
    rng = np.random.default_rng(SEED)
    C = _C(d)
    per = d["period"].to_numpy()
    base = {p: stats({k: float(d.loc[per == p, k].sum()) for k in SUMS}, "win") for p in PERIODS}
    out = []
    masks = {}
    for cid, name, fn in COMBOS + REFS:
        m = fn(d).to_numpy(bool)
        masks[cid] = m
        row = {"id": cid, "name": name, "ref": cid.startswith("R"), "morning_ok": True}
        for p in PERIODS:
            mm = m & (per == p)
            st = stats({k: float(C.sums[k][mm].sum()) for k in SUMS}, "win")
            if mm.sum() >= MIN_N[p] and st["ae"] is not None:
                lo, hi, plo, phi = boot_ci(C, mm, rng)
                st["lo"], st["hi"], st["place_lo"], st["place_hi"] = lo, hi, plo, phi
                st["enough"] = True
            else:
                st["enough"] = False
            row[p] = st
        D, Cf, F = row["disc"], row["conf"], row["final"]
        row["survived"] = bool(D["enough"] and D["ae"] and D["ae"] > 1 and Cf["enough"] and Cf["lo"] > 1)
        row["continued"] = bool(row["survived"] and F["enough"] and F["lo"] > 1)
        row["p_bonf_conf"] = (0.5 * math.erfc(Cf["z"] / 2 ** 0.5) * 9) if Cf.get("z") is not None else None
        out.append(row)
    # 上乗せ：R1・R2 との A/E の差
    for row in out:
        row["lift"] = {ref: {p: (None if row[p]["ae"] is None or next(x for x in out if x["id"] == ref)[p]["ae"] is None
                                 else row[p]["ae"] - next(x for x in out if x["id"] == ref)[p]["ae"]) for p in PERIODS} for ref in ("R1", "R2")}
        row["overlap_R1"] = {p: float((masks[row["id"]] & masks["R1"] & (per == p)).sum() / max(1, (masks[row["id"]] & (per == p)).sum())) for p in PERIODS}
    return {"base": base, "rows": out}


def tidy(x):
    if isinstance(x, dict):
        return {k: tidy(v) for k, v in x.items()}
    if isinstance(x, list):
        return [tidy(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else round(float(x), 4)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--table", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    t0 = time.time()
    from sire_db_v1.debut_common import load_horses
    data = Path(a.data)
    d = prepare(pd.read_pickle(a.table))
    print("表", len(d), round(time.time() - t0), "秒", flush=True)
    rix = race_index(data); print("レースのページ", len(rix), round(time.time() - t0), "秒", flush=True)
    fdays = front_days(data); print("馬場傾向の日", len(fdays), round(time.time() - t0), "秒", flush=True)
    hs = load_horses(data)
    d = flags(d, hs, rix, fdays); print("印", round(time.time() - t0), "秒", flush=True)
    res = evaluate(d)
    for row in res["rows"]:
        for p in PERIODS:
            row[p] = pub(row[p]) | {k: row[p].get(k) for k in ("enough", "place_lo", "place_hi")}
    out = {"schema": "combo_dogaishi_v1", "generated": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
           "seconds": round(time.time() - t0, 1), "definition": "combo_screen_v1/DOGAISHI.md",
           "design": {"periods": {"disc": "2018〜21", "conf": "2022〜24", "final": "2025〜26（combo_screen_v1 ですでに1回使用。2回目）"},
                      "min_n": MIN_N, "boot": BOOT, "seed": SEED, "combos": len(COMBOS), "chance_expected_conf": round(len(COMBOS) * 0.025, 2)},
           "base": res["base"], "rows": res["rows"],
           "flag_rates": {k: float(d[k].mean()) for k in ("r1a", "r1b", "r2", "p1_outside", "p1_late", "p1_going", "p1_cond", "p1_any")}}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(tidy(out), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for row in out["rows"]:
        print(row["id"], row["name"], [(p, row[p]["n"], row[p]["ae"] and round(row[p]["ae"], 3), row[p]["lo"] and round(row[p]["lo"], 3)) for p in PERIODS], row["survived"], row["continued"])


if __name__ == "__main__":
    main()
