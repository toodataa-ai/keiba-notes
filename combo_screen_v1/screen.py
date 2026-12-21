#!/usr/bin/env python3
"""条件の組み合わせ（2つ・3つ・4つ）の網羅的な検証（研究のみ・予想には使わない）。定義と基準は README.md（回す前に固定）。
  python3 -m combo_screen_v1.screen --table <表.pkl> --out docs/lab/data/combo_screen_v1.json
公開するのは集計だけ（1頭ごとの記録・馬名は出さない）。"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from factor_screen_v1.screen import NAMES, PAIR_FEATS, prep, bh

# ---- 事前に決めた値（README.md と同じ。変えない） ----
DISC = (2018, 2021)
CONF = (2022, 2024)
FINAL_FROM = 2025
MIN_N_DISC, MIN_N_CONF, MIN_N_FINAL = 300, 200, 150
Z_FIND = 2.0
BEAM = {2: 400, 3: 400, 4: 400}
TOP_FINAL = 20
BOOT, SEED = 2000, 20261221
FEATS = list(PAIR_FEATS)
OUTCOME_COLS = {"finish", "win", "top3", "placed", "ret", "place_pay", "time", "pass", "last3"}


def period(y: int) -> str:
    return "disc" if DISC[0] <= y <= DISC[1] else ("conf" if CONF[0] <= y <= CONF[1] else ("final" if y >= FINAL_FROM else "unused"))


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    d = prep(df)
    d = d[d["pop"].notna() & d["finish"].notna()].copy()
    d["placed"] = (d["finish"] <= d["place_k"]).astype(float)
    d["pvar"] = d["p_place"] * (1 - d["p_place"])
    d["pay_ok"] = d["place_pay"].notna().astype(float)
    d["pay"] = d["place_pay"].fillna(0.0)
    d["period"] = d["year"].map(period)
    # 人気の基準（2026-12-22）：同じ期間×確定人気の順位×頭数帯（9頭以下・10〜12・13〜15・16〜18）の全馬の勝率・3着以内率
    d["hb4"] = pd.cut(d["heads"], [0, 9, 12, 15, 99], labels=["〜9頭", "10〜12頭", "13〜15頭", "16〜18頭"]).astype(str)
    d["f1"] = (d["finish"] == 1).astype(float); d["f2"] = (d["finish"] == 2).astype(float); d["f3"] = (d["finish"] == 3).astype(float)
    grp = d.groupby(["period", "pop", "hb4"])
    d["b_win"] = grp["f1"].transform("mean")
    d["b_top3"] = grp["top3"].transform("mean")
    d["bvar"] = d["b_top3"] * (1 - d["b_top3"])
    return d


SUMS = ["one", "win", "exp", "var", "placed", "p_place", "pvar", "ret", "pay", "pay_ok", "top3", "b_win", "b_top3", "bvar", "f1", "f2", "f3"]
CHOKUZEN = {"weight_band", "wdiff_band", "pop_band"}     # 発走直前にしか決まらない要素（朝に固定する予想では使えない）


def stats(s, target: str = "win") -> dict:
    """合計（Series か dict）→ 指標。target="win"（単勝 A/E）か "place"（複勝圏 A/E）で ae・z・幅を決める"""
    n = s["one"]
    w, e, v = {"win": (s["win"], s["exp"], s["var"]), "place": (s["placed"], s["p_place"], s["pvar"]),
               "elim": (s["top3"], s["b_top3"], s["bvar"])}[target]
    ae = w / e if e > 0 else None
    z = (w - e) / math.sqrt(v) if v > 0 else None
    se = math.sqrt(v * ae) / e if (ae and e > 0) else None
    pae = s["placed"] / s["p_place"] if s["p_place"] > 0 else None
    wae = s["win"] / s["exp"] if s["exp"] > 0 else None
    return {"n": int(n), "wins": int(s["win"]), "placed": int(s["placed"]), "exp": round(float(e), 2), "ae": ae, "z": z,
            "lo": (ae - 1.96 * se) if se is not None else None, "hi": (ae + 1.96 * se) if se is not None else None,
            "win_ae": wae, "place_ae": pae, "roi": s["ret"] / n if n else None, "place_roi": (s["pay"] / 100) / s["pay_ok"] if s["pay_ok"] else None,
            "pop_win_ae": s["win"] / s["b_win"] if s["b_win"] > 0 else None, "pop_top3_ae": s["top3"] / s["b_top3"] if s["b_top3"] > 0 else None,
            "dist": [int(s["f1"]), int(s["f2"]), int(s["f3"]), int(n - s["f1"] - s["f2"] - s["f3"])]}


class Codes:
    """要素を数字の配列にして、条件の当てはまりを速く数える"""
    def __init__(self, d: pd.DataFrame):
        self.cat = {f: pd.Categorical(d[f]) for f in FEATS}
        self.code = {f: np.asarray(self.cat[f].codes) for f in FEATS}
        self.vals = {f: list(self.cat[f].categories) for f in FEATS}
        self.sums = {k: d[k].to_numpy(float) for k in SUMS}
        self.race = d["code"].to_numpy()

    def mask(self, cond: tuple) -> np.ndarray:
        m = np.ones(len(self.race), bool)
        for f, v in cond:
            m &= self.code[f] == self.vals[f].index(v)
        return m

    def total(self, m) -> dict:
        return {k: float(a[m].sum()) for k, a in self.sums.items()}

    def split(self, m, f) -> dict:
        """条件 m の中を、要素 f の値ごとに合計"""
        c = self.code[f][m]
        ok = c >= 0
        out = {}
        nv = len(self.vals[f])
        for k, a in self.sums.items():
            out[k] = np.bincount(c[ok], weights=a[m][ok], minlength=nv)
        return {self.vals[f][i]: {k: out[k][i] for k in SUMS} for i in range(nv) if out["one"][i] > 0}


def key(cond) -> tuple:
    return tuple(sorted(cond, key=lambda x: FEATS.index(x[0])))


def passes(st, parent_ae=None, min_n=MIN_N_DISC, sign: int = 1) -> bool:
    """sign=1：オッズより来る向き。sign=-1：来ない向き（消し候補）"""
    if st["n"] < min_n or st["ae"] is None or st["z"] is None:
        return False
    if sign > 0:
        return st["ae"] > 1.0 and st["z"] >= Z_FIND and (parent_ae is None or st["ae"] > parent_ae)
    return st["ae"] < 1.0 and st["z"] <= -Z_FIND and (parent_ae is None or st["ae"] < parent_ae)


def beam(D: Codes, min_n: int = MIN_N_DISC, target: str = "win", sign: int = 1) -> dict:
    found, log = {}, {}
    level = []
    allm = np.ones(len(D.race), bool)
    tested = 0
    for f1, f2 in itertools.combinations(FEATS, 2):
        for v1, s1 in D.split(allm, f1).items():
            if s1["one"] < min_n:
                continue
            m1 = D.code[f1] == D.vals[f1].index(v1)
            for v2, s in D.split(m1, f2).items():
                tested += 1
                st = stats(s, target)
                if passes(st, None, min_n, sign):
                    level.append((key([(f1, v1), (f2, v2)]), st))
    level.sort(key=lambda x: -sign * x[1]["z"])
    log[2] = {"tested": tested, "passed": len(level), "kept": min(len(level), BEAM[2])}
    level = level[:BEAM[2]]
    found.update({k: st for k, st in level})
    for depth in (3, 4):
        nxt, tested = {}, 0
        for cond, pst in level:
            m = D.mask(cond)
            used = {f for f, _ in cond}
            for f in FEATS:
                if f in used:
                    continue
                for v, s in D.split(m, f).items():
                    tested += 1
                    st = stats(s, target)
                    k = key(list(cond) + [(f, v)])
                    if k in nxt:
                        continue
                    if passes(st, pst["ae"], min_n, sign):
                        nxt[k] = st
        lv = sorted(nxt.items(), key=lambda x: -sign * x[1]["z"])
        log[depth] = {"tested": tested, "passed": len(lv), "kept": min(len(lv), BEAM[depth])}
        level = lv[:BEAM[depth]]
        found.update({k: st for k, st in level})
    return {"found": found, "log": log}


def p_one_sided(z):
    return 0.5 * math.erfc(z / math.sqrt(2)) if z is not None else 1.0


def boot_ci(C: Codes, m: np.ndarray, rng, elim: bool = False) -> tuple:
    races, inv = np.unique(C.race[m], return_inverse=True)
    w = np.bincount(inv, weights=C.sums["win"][m]); e = np.bincount(inv, weights=C.sums["exp"][m])
    pl = np.bincount(inv, weights=C.sums["placed"][m]); pe = np.bincount(inv, weights=C.sums["p_place"][m])
    t3 = np.bincount(inv, weights=C.sums["top3"][m]); bt = np.bincount(inv, weights=C.sums["b_top3"][m])
    idx = rng.integers(0, len(races), size=(BOOT, len(races)))
    ae = w[idx].sum(1) / e[idx].sum(1); pae = pl[idx].sum(1) / pe[idx].sum(1)
    out = (float(np.percentile(ae, 2.5)), float(np.percentile(ae, 97.5)), float(np.percentile(pae, 2.5)), float(np.percentile(pae, 97.5)))
    if elim:
        eae = t3[idx].sum(1) / bt[idx].sum(1)
        out += (float(np.percentile(eae, 2.5)), float(np.percentile(eae, 97.5)))
    return out


def r(x, nd=3):
    return None if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else round(float(x), nd)


def pub(st: dict | None) -> dict | None:
    if not st:
        return None
    return {k: (r(v, 3) if isinstance(v, float) else v) for k, v in st.items()}


def run(d: pd.DataFrame, min_n: tuple = (MIN_N_DISC, MIN_N_CONF, MIN_N_FINAL), target: str = "win") -> dict:
    sign = -1 if target == "elim" else 1
    t0 = time.time()
    MIN_N_CONF_, MIN_N_FINAL_ = min_n[1], min_n[2]
    parts = {p: d[d["period"] == p] for p in ("disc", "conf", "final")}
    D, C, F = (Codes(parts[p]) for p in ("disc", "conf", "final"))
    b = beam(D, min_n[0], target, sign)
    rows = []
    for cond, dst in b["found"].items():
        cst = stats(C.total(C.mask(cond)), target)
        rows.append({"cond": cond, "k": len(cond), "disc": dst, "conf": cst})
    ev = [x for x in rows if x["conf"]["n"] >= MIN_N_CONF_]
    qs = bh([p_one_sided(sign * x["conf"]["z"] if x["conf"]["z"] is not None else None) for x in ev])
    for x, q in zip(ev, qs):
        x["conf"]["q"] = q
    ok = (lambda c: c["lo"] is not None and c["lo"] > 1.0) if sign > 0 else (lambda c: c["hi"] is not None and c["hi"] < 1.0)
    passed = [x for x in ev if ok(x["conf"])]
    if sign > 0:
        ev.sort(key=lambda x: -(x["conf"]["lo"] if x["conf"]["lo"] is not None else -9))
    else:
        ev.sort(key=lambda x: (x["conf"]["hi"] if x["conf"]["hi"] is not None else 9))
    rng = np.random.default_rng(SEED)
    for x in ev[:TOP_FINAL]:
        m = F.mask(x["cond"])
        fst = stats(F.total(m), target)
        if fst["n"] >= MIN_N_FINAL_:
            ci = boot_ci(F, m, rng, elim=target == "elim")
            wlo, whi, plo, phi = ci[:4]
            lo, hi = {"win": (wlo, whi), "place": (plo, phi), "elim": ci[4:6] if target == "elim" else (None, None)}[target]
            fst.update({"lo": lo, "hi": hi, "win_lo": wlo, "win_hi": whi, "place_lo": plo, "place_hi": phi,
                        "continued": (lo > 1.0) if sign > 0 else (hi < 1.0)})
        else:
            fst.update({"lo": None, "hi": None, "continued": None, "note": "数が足りない"})
        x["final"] = fst
    by_k = {k: {"found": sum(1 for x in rows if x["k"] == k), "evaluated": sum(1 for x in ev if x["k"] == k),
                "passed": sum(1 for x in passed if x["k"] == k)} for k in (2, 3, 4)}

    def out_row(i, x):
        return {"rank": i + 1, "k": x["k"], "cond": [{"f": NAMES[f], "v": v} for f, v in x["cond"]],
                "disc": pub(x["disc"]), "conf": pub(x["conf"]), "final": pub(x.get("final")),
                "passed_conf": bool(ok(x["conf"])), "chokuzen": any(f in CHOKUZEN for f, _ in x["cond"])}
    fin = [x for x in ev[:TOP_FINAL]]
    jst = timezone(timedelta(hours=9))
    return {
        "schema": "combo_screen_v1", "generated": datetime.now(jst).strftime("%Y-%m-%d %H:%M"), "seconds": round(time.time() - t0, 1),
        "design": {"periods": {"disc": list(DISC), "conf": list(CONF), "final_from": FINAL_FROM},
                   "min_n": {"disc": min_n[0], "conf": min_n[1], "final": min_n[2]}, "target": target, "z_find": Z_FIND, "beam": BEAM,
                   "top_final": TOP_FINAL, "boot": BOOT, "seed": SEED, "features": [NAMES[f] for f in FEATS], "readme": "combo_screen_v1/README.md"},
        "meta": {p: {"rows": int(len(parts[p])), "races": int(parts[p]["code"].nunique()),
                     "years": [int(parts[p]["year"].min()), int(parts[p]["year"].max())] if len(parts[p]) else None,
                     "ae": r(parts[p]["win"].sum() / parts[p]["exp"].sum()), "roi": r(parts[p]["ret"].mean()),
                     "last_date": str(parts[p]["date"].max()) if len(parts[p]) else None} for p in parts},
        "beam_log": b["log"],
        "summary": {"found": len(rows), "conf_evaluated": len(ev), "conf_too_few": len(rows) - len(ev),
                    "conf_passed": len(passed), "chance_expected": round(len(ev) * 0.025, 1),
                    "bh_q10": sum(1 for x in ev if x["conf"]["q"] < 0.10), "by_k": by_k,
                    "final_evaluated": sum(1 for x in fin if x["final"].get("lo") is not None),
                    "final_continued": sum(1 for x in fin if x["final"].get("continued")),
                    "final_chance_expected": round(sum(1 for x in fin if x["final"].get("lo") is not None) * 0.025, 1)},
        "ranking": [out_row(i, x) for i, x in enumerate(ev[:100])],
        "limits": ["確定オッズでの検証（買うときの朝のオッズとはずれる）",
                   "単勝で回収率100%を超えるには、A/E がおおむね1.25以上必要（控除約20%）",
                   "何も残らない可能性がある",
                   "発見用・確認用の95%の幅は近似（同じレースの馬の相関を無視）。最終確認用はレース単位のブートストラップ"],
    }


CHATGPT_REF = [   # ChatGPT の研究資料の候補（2025〜26年を見て選ばれている＝こちらの最終確認用で「確認済み」にしない。参考の列）
    ("521kg以上 ×（ダンチヒ系 または 100m超の短縮）× 単勝50〜100倍", "直前",
     lambda d: (d["weight"] >= 521) & ((d["sire_line"] == "ダンチヒ系") | (d["dist_change"] == "短縮")) & (d["odds"] >= 50) & (d["odds"] < 100)),
    ("2歳 × 前走から10日以内 × 10番人気以降", "直前",
     lambda d: (d["age"] == 2) & (d["interval"] == "連闘〜1週") & (d["pop"] >= 10)),
    ("前走から181日以上 × 1〜3番人気", "直前",
     lambda d: (d["interval"] == "半年以上") & (d["pop"] <= 3)),
]


def chatgpt_ref(d: pd.DataFrame) -> list[dict]:
    out = []
    for name, mark, fn in CHATGPT_REF:
        m = fn(d).fillna(False).to_numpy(bool)
        row = {"cond": name, "mark": mark, "note": "ChatGPT が全期間（2025〜26年を含む）を見て選んだ候補。参考の列で、こちらの最終確認には数えない"}
        for pname in ("disc", "conf", "final"):
            x = d[m & (d["period"] == pname).to_numpy()]
            row[pname] = pub(stats({k: float(x[k].sum()) for k in SUMS}, "win")) if len(x) else None
        out.append(row)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    t = time.time()
    d = prepare(pd.read_pickle(a.table))
    res = run(d)
    el = run(d, target="elim")
    res["elim"] = {"design": el["design"], "beam_log": el["beam_log"], "summary": el["summary"], "ranking": el["ranking"],
                   "note": "消し候補：3着以内が人気の基準（同じ期間×人気の順位×頭数帯）より明らかに少ない条件。確認用の3着以内 A/E の95%の幅の上の端の小さい順"}
    res["chatgpt_ref"] = chatgpt_ref(d)
    res["chokuzen_features"] = [NAMES[f] for f in sorted(CHOKUZEN)]
    res["seconds_total"] = round(time.time() - t, 1)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({"beam": res["beam_log"], "summary": res["summary"], "elim": res["elim"]["summary"], "seconds": res["seconds_total"]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
