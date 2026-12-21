#!/usr/bin/env python3
"""最終確認まで残った条件を、事前記録用に固定する（1回だけ実行して commit。以後は書き換えない）。
  python3 -m combo_screen_v1.live.freeze
入力：docs/lab/data/combo_screen_v1.json（全馬・単勝）と combo_screen_longshot_v1.json（穴馬・単勝の帯）。
出力：combo_screen_v1/live/conditions_v1.json
判定に使う「目標の期待勝ち数」：E* = max(30, ceil(((1.96 + 0.84) / (最終確認の A/E − 1))^2))。
  ＝最終確認の A/E が本当なら、95%の幅の下の端が1を超える見込みが8割になる量（最終確認の A/E は選んだ分だけ高めに出るので、実際の見込みはもっと低い）。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from factor_screen_v1.screen import NAMES

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "conditions_v1.json"
DIRECT = {"weight_band", "wdiff_band", "pop_band"}          # 直前（当日のオッズ・馬体重）まで決まらない
BANDS = {"all": None, "20-50:win": [20.0, 50.0], "10+:win": [10.0, None]}


def e_target(ae: float) -> int:
    return max(30, math.ceil(((1.96 + 0.84) / (ae - 1)) ** 2))


def build() -> dict:
    inv = {v: k for k, v in NAMES.items()}
    main = json.loads((ROOT / "docs/lab/data/combo_screen_v1.json").read_text(encoding="utf-8"))
    ls = json.loads((ROOT / "docs/lab/data/combo_screen_longshot_v1.json").read_text(encoding="utf-8"))
    src = [("all", x) for x in main["ranking"]]
    for k in ("20-50:win", "10+:win"):
        src += [(k, x) for x in ls["modes"][k]["ranking"]]
    out = []
    for mode, x in src:
        F = x.get("final") or {}
        if not F.get("continued"):
            continue
        cond = [{"key": inv[c["f"]], "name": c["f"], "value": c["v"]} for c in x["cond"]]
        weeks = 104.0     # 最終確認用（2025-01〜2026-12）のおよその週の数
        out.append({
            "id": f"C{len(out) + 1:02d}", "mode": mode,
            "mode_name": {"all": "全馬・単勝", "20-50:win": "穴馬 単勝20〜50倍・単勝", "10+:win": "穴馬 単勝10倍以上・単勝"}[mode],
            "odds_band": BANDS[mode], "cond": cond,
            "label": " × ".join(f"{c['name']}={c['value']}" for c in cond),
            "chokuzen": any(c["key"] in DIRECT for c in cond),
            "final_check": {k: F.get(k) for k in ("n", "wins", "exp", "ae", "lo", "hi", "roi")},
            "e_target": e_target(F["ae"]),
            "exp_per_week_hist": round(F["exp"] / weeks, 3),
            "weeks_to_target_hist": round(e_target(F["ae"]) / (F["exp"] / weeks)),
        })
    return {"schema": "combo_live_conditions_v1", "frozen_from": ["docs/lab/data/combo_screen_v1.json", "docs/lab/data/combo_screen_longshot_v1.json"],
            "note": "最終確認まで残った条件だけ。定義は combo_screen_v1 のまま固定（結果を見て足したり変えたりしない）",
            "conditions": out}


def main():
    if OUT.exists():
        raise SystemExit(f"{OUT} は固定済み。書き換えない")
    OUT.write_text(json.dumps(build(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
