"""採用した理論の印を、開催日の出馬表に当てはめる（STEP1 の補助データ用。オッズ・今回の結果は使わない）。

使い方（sim_v2/step1_factors.py から）：
  st = build_state(data_dir, before=今日)       # 非公開データの前日までの記録で統計を作る
  res = card_theory(st, card, hists, pages)      # 馬ごとの印・倍率
採用の一覧と倍率：theory_eval_v1/adopted_v1.json（2026-12-20 ユーザー決定）。
"""
from __future__ import annotations

import itertools
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import market_residual_v1.bigdata as _bd  # noqa: E402

if "time" not in _bd.KEEP:
    _bd.KEEP = tuple(_bd.KEEP) + ("time", "horse_no")
from market_residual_v1.bigdata import load_horses  # noqa: E402
from market_residual_v1.model import ef_2018  # noqa: E402
from theory_eval_v1.features import FLAG_NAMES, TheoryState, accel, corner_outside, laps, race_features  # noqa: E402

ADOPTED = json.loads((Path(__file__).resolve().parent / "adopted_v1.json").read_text(encoding="utf-8"))
LIVE_CODE = "LIVE"


def build_state(data_dir, before):
    """before（今日）より前の日の記録で TheoryState を作る"""
    from theory_eval_v1.evaluate import load
    items = [t for t in load(Path(data_dir)) if t[1]["date"] < before and t[1]["surface"] in ("芝", "ダート")]
    items.sort(key=lambda t: (t[1]["date"], t[1]["code"]))
    st = TheoryState(load_horses(Path(data_dir)), ef_2018([(b, c) for _, b, c in items]))
    for d, g in itertools.groupby(items, key=lambda t: t[1]["date"]):
        st.update(d, list(g))
    return st


def add_page(st, run, tables, text):
    """非公開データに無い過去レース（直近の週）の結果ページを、印の材料に足す（そのレースの外の併走・ラップ・馬場）"""
    code = run.get("code")
    if not code or code in st.info:
        return
    m = re.search(r"馬場：\s*(\S+)", text or "")
    st.info[code] = {"date": run.get("date"), "venue": run.get("venue"), "surface": run.get("surface"), "dist": run.get("dist"),
                     "going": m.group(1) if m else None, "n": run.get("heads") or 0, "accel": accel(laps(tables)),
                     "outside": corner_outside(tables), "handicap": False}


def _wet(card):
    s = card.get("surface")
    for c in card.get("going_cells") or []:
        m = re.search(("芝" if s == "芝" else "ダート") + r"\s*(良|稍重|重|不良)", c)
        if m:
            return m.group(1) != "良"
    return False


def card_theory(st, card, hists):
    """card：claude_track/inputs の出馬表。hists：{馬番: (馬ID, 履歴[...])}。返り値：{馬番: {...}}"""
    d = card["date"]
    race = {"date": d, "code": LIVE_CODE, "venue": card["venue"], "surface": card["surface"], "dist": card["distance_m"],
            "handicap": (card.get("weight_rule") or "") == "ハンデ", "no": card.get("race_no", 11)}
    rows = []
    for h in card["horses"]:
        hid, hist = hists.get(h["number"], (None, None))
        key = hid or ("noid-%s" % h["number"])
        runs = sorted([{k: r.get(k) for k in _bd.KEEP} for r in (hist or []) if r.get("date") and r["date"] < d], key=lambda r: r["date"])
        runs.append({"date": d, "code": LIVE_CODE, "carried": h.get("weight_kg")})
        base = st.h.get(key) or {}
        st.h[key] = dict(base, sire=base.get("sire") or h.get("sire"), runs=runs, dates=[r["date"] for r in runs])
        rows.append({"horse": key, "no": h["number"]})
    _, F = race_features(st, race, rows, _wet(card))
    out = {}
    for r, f in zip(rows, F):
        marks, m = [], 1.0
        for i, v in enumerate(f):
            a = ADOPTED["flags"].get(FLAG_NAMES[i])
            if v and a:
                marks.append({"flag": FLAG_NAMES[i], "theory": a["theory"], "label": a["label"], "side": a["side"], "mult": a["mult"]})
                m *= a["mult"]
        lo, hi = ADOPTED["cap"]
        m = max(lo, min(hi, m))
        allf = [{"flag": FLAG_NAMES[i], "on": bool(v), "adopted": FLAG_NAMES[i] in ADOPTED["flags"],
                 "mult": ADOPTED["flags"][FLAG_NAMES[i]]["mult"] if FLAG_NAMES[i] in ADOPTED["flags"] else 1.0} for i, v in enumerate(f)]
        txt = "・".join("%s（%s ×%.3f）" % (x["label"], x["side"], x["mult"]) for x in marks) or "該当なし"
        out[r["no"]] = {"marks": marks, "all_flags": allf, "mult_theory": round(m, 3), "theory_reference": "理論の印：" + txt + "／理論の総合 ×%.3f" % m}
    return out
