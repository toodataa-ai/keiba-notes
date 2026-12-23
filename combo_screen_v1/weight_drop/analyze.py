#!/usr/bin/env python3
"""前走大敗 × 人気薄 × 斤量3キロ以上減（研究のみ）。定義は README.md（計算の前に固定）。
  python3 -m combo_screen_v1.weight_drop.analyze --table <表.pkl> --data <data_v2> --out docs/lab/data/weight_drop_v1.json
出力は集計だけ（馬名なし）。"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from combo_screen_v1 import screen as S
from combo_screen_v1.inner_outer.analyze import block
from sire_db_v1.debut_common import load_horses

PER = ("disc", "conf", "final")
RULE = re.compile(r"(ハンデ|別定|定量|馬齢)")
KG = re.compile(r"(\d{2}(?:\.\d)?)\s*(?:⟨|$)")


def table_weights(page: dict | None) -> dict[int, float]:
    """出馬表か結果の表から {馬番: 斤量}"""
    out = {}
    if not page:
        return out
    for tb in page.get("tables") or []:
        if not tb or not tb[0]:
            continue
        h = tb[0]
        if "馬番" not in h or not any("斤量" in c for c in h):
            continue
        i_no = h.index("馬番"); i_kg = next(i for i, c in enumerate(h) if "斤量" in c)
        for r in tb[1:]:
            try:
                no = int(r[i_no])
            except (ValueError, IndexError):
                continue
            m = KG.search(r[i_kg]) if i_kg < len(r) else None
            if m:
                out[no] = float(m.group(1))
    return out


def race_rule(rec: dict) -> str | None:
    for k in ("denma", "result"):
        p = rec["pages"].get(k)
        if p:
            m = RULE.search(p.get("text") or "")
            if m:
                return m.group(1)
    return None


def load_race_weights(data_dir: Path, codes: set[str]) -> dict:
    out = {}
    for y in sorted({"20" + c[:2] for c in codes}):
        p = data_dir / "race_pages" / f"{y}.jsonl"
        if not p.exists():
            continue
        with p.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec.get("code") not in codes:
                    continue
                out[rec["code"]] = {"denma": table_weights(rec["pages"].get("denma")),
                                    "result": table_weights(rec["pages"].get("result")), "rule": race_rule(rec)}
    return out


def apprentice_fn(all_rows: pd.DataFrame):
    """減量騎手の判定（README の決まり）：最初に乗ったのが 2018-03-01 以降、5年以内、その日より前の勝ち数 100 以下"""
    j = all_rows[["jockey", "date", "finish"]].dropna(subset=["jockey"]).sort_values("date")
    first = j.groupby("jockey")["date"].min().to_dict()
    wins = {}
    for jk, g in j[j["finish"] == 1].groupby("jockey"):
        wins[jk] = sorted(g["date"])

    def f(jk, dt) -> bool:
        fd = first.get(jk)
        if not fd or fd < "2018-03-01":
            return False
        if (date.fromisoformat(dt) - date.fromisoformat(fd)).days > 5 * 365:
            return False
        return bisect.bisect_left(wins.get(jk, []), dt) <= 100
    return f


def prepare_rows(d_all: pd.DataFrame, data_dir: Path) -> tuple[pd.DataFrame, dict]:
    d = d_all[d_all["period"].isin(PER) & (d_all["prev_finish"] == "10着以下") & (d_all["pop"] >= 10)].copy()
    rw = load_race_weights(data_dir, set(d["code"]))
    hs = load_horses(data_dir)
    appr = apprentice_fn(d_all)
    cnt = {"rows": len(d), "no_denma_used_result": 0, "denma_result_differ": 0, "no_today_kg": 0, "no_prev_kg": 0}
    now, prev, rule, ap = [], [], [], []
    cache = {}
    for code, no, hid, dt, jk in zip(d["code"], d["no"], d["horse"], d["date"], d["jockey"]):
        r = rw.get(code) or {"denma": {}, "result": {}, "rule": None}
        kd, kr = r["denma"].get(int(no)), r["result"].get(int(no))
        if kd is None and kr is not None:
            cnt["no_denma_used_result"] += 1
        if kd is not None and kr is not None and abs(kd - kr) > 1e-9:
            cnt["denma_result_differ"] += 1
        k = kd if kd is not None else kr
        if hid not in cache:
            h = hs.get(hid)
            rows = sorted((x for x in ((h or {}).get("history") or []) if x.get("date")), key=lambda x: x["date"])
            cache[hid] = ([x["date"] for x in rows], rows)
        dates, rows = cache[hid]
        i = bisect.bisect_left(dates, dt)                 # 当日より前だけ
        pk = rows[i - 1].get("carried") if i > 0 else None
        if k is None:
            cnt["no_today_kg"] += 1
        if pk is None:
            cnt["no_prev_kg"] += 1
        now.append(k); prev.append(pk); rule.append(r["rule"]); ap.append(appr(jk, dt))
    d["kg"] = now; d["prev_kg"] = prev; d["rule"] = rule; d["appr"] = ap
    d["kg_diff"] = d["kg"] - d["prev_kg"]
    cnt["excluded_no_kg"] = int(d["kg_diff"].isna().sum())
    d = d[d["kg_diff"].notna()].copy()
    cnt["used"] = len(d)
    return d, cnt


def run(d: pd.DataFrame) -> dict:
    rng = np.random.default_rng(S.SEED)
    h2 = d["kg_diff"] <= -3.0
    main = {"H2": ("本命：前走10着以下 × 10番人気以下 × 斤量3キロ以上減", h2),
            "A": ("比べる相手A：斤量が同じ（±0.5キロ以内）", d["kg_diff"].abs() <= 0.5),
            "B": ("比べる相手B：1.0〜2.5キロ減", (d["kg_diff"] <= -1.0) & (d["kg_diff"] >= -2.5))}
    handi = d["rule"] == "ハンデ"
    appr = ~handi & d["appr"]
    other = ~handi & ~d["appr"]
    ref = {"handi": ("理由：ハンデ戦", h2 & handi), "appr": ("理由：減量騎手（見習いの決まりで判定）", h2 & appr),
           "other": ("理由：それ以外", h2 & other)}
    for r in ("定量", "別定", "馬齢"):
        ref["o_" + r] = (f"それ以外のうち{r}", h2 & other & (d["rule"] == r))
    ref.update({"dirt": ("ダート", h2 & (d["surface"] == "ダート")), "turf": ("芝", h2 & (d["surface"] == "芝")),
                "p12": ("12番人気以下", h2 & (d["pop"] >= 12))})
    res = {"main": {k: {"name": n, **block(d[m], rng)} for k, (n, m) in main.items()},
           "ref": {k: {"name": n, **block(d[m], rng)} for k, (n, m) in ref.items()}}
    h = res["main"]["H2"]
    v = {"conf_lo_gt1": bool(h["conf"].get("lo") and h["conf"]["lo"] > 1),
         "final_boot_lo_gt1": bool(h["final"].get("boot_lo") and h["final"]["boot_lo"] > 1)}
    v["survived"] = v["conf_lo_gt1"] and v["final_boot_lo_gt1"]
    res["verdict"] = v
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    d_all = S.prepare(pd.read_pickle(a.table))
    d, cnt = prepare_rows(d_all, Path(a.data))
    res = run(d)
    res = {"schema": "weight_drop_v1", "generated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
           "readme": "combo_screen_v1/weight_drop/README.md", "counts": cnt,
           "note": "2025〜26 は4回目の使用。生き残っても有望な候補の扱い。参考の表は判定に使わない。", **res}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(cnt)
    for grp in ("main", "ref"):
        for k, v in res[grp].items():
            print(k, v["name"], [(v[p].get("n"), v[p].get("wins"), v[p].get("ae"), v[p].get("lo"), v[p].get("boot_lo"), v[p].get("roi"), v[p].get("place_roi"), v[p].get("top3_ae")) for p in PER], "c08", v["c08_share"])
    print(res["verdict"])
    return 0


if __name__ == "__main__":
    sys.exit(main())


def fill_prev_from_pages(d_all: pd.DataFrame, data_dir: Path) -> pd.DataFrame:
    """補足（README の決まりの外）：履歴に前走の斤量が無い走を、前走のレースのページ（出馬表）の値で埋める"""
    d = d_all[d_all["period"].isin(PER) & (d_all["prev_finish"] == "10着以下") & (d_all["pop"] >= 10)].copy()
    hs = load_horses(data_dir)
    prev_code, prev_no, prev_kg = [], [], []
    for hid, dt in zip(d["horse"], d["date"]):
        h = hs.get(hid)
        rows = sorted((x for x in ((h or {}).get("history") or []) if x.get("date") and x["date"] < dt), key=lambda x: x["date"])
        p = rows[-1] if rows else {}
        prev_code.append(p.get("code")); prev_kg.append(p.get("carried"))
        try:
            prev_no.append(int(p.get("horse_no")))
        except (TypeError, ValueError):
            prev_no.append(None)
    need = {c for c, k in zip(prev_code, prev_kg) if k is None and c}
    rw = load_race_weights(data_dir, need | set(d["code"]))
    filled = []
    for c, n, k in zip(prev_code, prev_no, prev_kg):
        if k is None and c and n is not None:
            r = rw.get(c) or {}
            k = (r.get("denma") or {}).get(n, (r.get("result") or {}).get(n))
        filled.append(k)
    d["prev_kg"] = filled
    d["kg"] = [((rw.get(c) or {}).get("denma") or {}).get(int(n)) for c, n in zip(d["code"], d["no"])]
    d["rule"] = [(rw.get(c) or {}).get("rule") for c in d["code"]]
    d["appr"] = False
    d["kg_diff"] = d["kg"] - d["prev_kg"]
    return d
