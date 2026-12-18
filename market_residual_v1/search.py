"""大規模探索 v3（研究のみ）。README の事前登録どおり。
  探す：python3 -m market_residual_v1.search --data <data_v2> dev    （2019〜2024年だけを読み込む。判定期間は開けない）
  判定：python3 -m market_residual_v1.search --data <data_v2> final  （dev が書いた search_v3_frozen.json の2モデルだけを1回判定）
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from market_residual_v1.bigdata import LABELS3, V3_NAMES, build_rows_v3, load_horses  # noqa: E402
from market_residual_v1.features import State, load_pedigree  # noqa: E402
from market_residual_v1.model import B, Pack, boot, ef_2018, fit, load_races, prerace_odds  # noqa: E402

TRAIN_END = "2023-01-01"
VAL_END = "2025-01-01"
TEST_END = "2026-11-23"
PRERACE_END = "2026-12-06"
TARGET_R = 11
FROZEN = ROOT / "market_residual_v1" / "search_v3_frozen.json"
GBM_GRID = [
    {"num_leaves": 7, "learning_rate": 0.03, "min_data_in_leaf": 400, "feature_fraction": 0.7, "lambda_l2": 10.0},
    {"num_leaves": 15, "learning_rate": 0.03, "min_data_in_leaf": 400, "feature_fraction": 0.7, "lambda_l2": 10.0},
    {"num_leaves": 31, "learning_rate": 0.02, "min_data_in_leaf": 800, "feature_fraction": 0.5, "lambda_l2": 30.0},
    {"num_leaves": 7, "learning_rate": 0.05, "min_data_in_leaf": 200, "feature_fraction": 0.9, "lambda_l2": 1.0},
    {"num_leaves": 3, "learning_rate": 0.05, "min_data_in_leaf": 800, "feature_fraction": 0.7, "lambda_l2": 10.0},
]


def build(data: Path, until: str, cache: Path | None):
    if cache and cache.exists():
        rows = pickle.loads(cache.read_bytes())
        return [r for r in rows if r[0] < until]
    sire_of, line_of = load_pedigree(data)
    horses = load_horses(data)
    races = load_races(data)
    ef = ef_2018(races)
    # 判定期間を開けないとき：レースそのものを読み込まない（結果に触れない）
    races = [t for t in races if t[0]["date"] < until]
    rows = build_rows_v3(races, State(sire_of, line_of, ef=ef), horses)
    rows = [(d, c, X, lo, w, {"no": rc["no"], "date": rc["date"]}) for d, c, X, lo, w, rc, _ in rows]
    if cache:
        cache.write_bytes(pickle.dumps(rows))
    return rows


def standardize(Ptr, *packs):
    mu = Ptr.X.mean(0); sd = Ptr.X.std(0); sd[sd == 0] = 1.0
    for p in (Ptr,) + packs:
        p.X = (p.X - mu) / sd
    return mu, sd


def val_gain(pk, base_nl, th, cols, seed=0):
    nl, _ = pk.per_race_nll(th, cols)
    dd = base_nl - nl
    return float(dd.mean()), boot(dd, seed), nl


# ---------- 勾配ブースティング（オッズを土台にしたレース内の勝率） ----------
def gbm_obj(offset, start, rid, win):
    def f(preds, data):
        s = preds + offset
        mx = np.maximum.reduceat(s, start)
        e = np.exp(s - mx[rid]); z = np.add.reduceat(e, start)
        p = e / z[rid]
        y = np.zeros_like(p); y[win] = 1.0
        return p - y, np.maximum(p * (1 - p), 1e-6)
    return f


def race_nll(raw, pk):
    mx = np.maximum.reduceat(raw, pk.start)
    e = np.exp(raw - mx[pk.rid]); z = np.add.reduceat(e, pk.start)
    return -(raw[pk.win] - mx - np.log(z))


def gbm_train(Ptr, a, params, rounds, Pval=None, base_val=None):
    import lightgbm as lgb
    off = a * Ptr.lo
    ds = lgb.Dataset(Ptr.X, label=np.zeros(len(Ptr.lo)), free_raw_data=False)
    prm = dict(params, objective=gbm_obj(off, Ptr.start, Ptr.rid, Ptr.win), verbose=-1, num_threads=4, seed=0,
               deterministic=True, force_row_wise=True)
    hist = []
    if Pval is None:
        return lgb.train(prm, ds, num_boost_round=rounds), hist
    fobj = prm.pop("objective")
    bst = lgb.Booster(params=dict(prm, objective="none"), train_set=ds)
    best = (-1e9, 0)
    for it in range(1, rounds + 1):
        bst.update(fobj=fobj)
        if it % 25 == 0:
            nl = race_nll(bst.predict(Pval.X, raw_score=True) + a * Pval.lo, Pval)
            g = float((base_val - nl).mean())
            hist.append((it, g))
            if g > best[0]:
                best = (g, it)
            elif it - best[1] >= 300:
                break
    return bst, hist, best


def dev(a):
    data = Path(a.data)
    rows = build(data, VAL_END, Path(a.cache) if a.cache else None)
    assert max(r[0] for r in rows) < VAL_END, "判定期間が混ざっている"
    tr = [r for r in rows if r[0] < TRAIN_END]
    va = [r for r in rows if TRAIN_END <= r[0] < VAL_END]
    va11 = [r for r in va if r[5]["no"] == TARGET_R]
    Ptr, Pva, Pva11 = Pack(tr), Pack(va), Pack(va11)
    mu, sd = standardize(Ptr, Pva, Pva11)
    print("前半", len(tr), "選ぶ期間", len(va), "うち11R", len(va11), file=sys.stderr)
    base = fit(Ptr, [])
    bnl, _ = Pva.per_race_nll(base, [])
    res = {"periods": {"train": f"2019-01-01〜{TRAIN_END}の前日", "select": f"{TRAIN_END}〜{VAL_END}の前日"},
           "races": {"train": len(tr), "select_all": len(va), "select_11R": len(va11)}, "odds_only_a": float(base[0])}
    # ① 1つずつ（選ぶ期間の全レース）
    single = {}
    for c, nm in enumerate(V3_NAMES):
        th = fit(Ptr, [c])
        g, ci, _ = val_gain(Pva, bnl, th, [c], seed=c)
        single[nm] = {"gain": g, "ci95": ci, "coef": float(th[1])}
        print("%-16s %+.5f [%+.5f,%+.5f] b=%+.3f" % (nm, g, ci[0], ci[1], th[1]), file=sys.stderr)
    res["single_select_period"] = single
    # ② 積み上げ（毎回、いちばん改善するものを足す。直前より95%幅が0より上のときだけ）
    cur, cur_nl, steps = [], bnl, []
    cand = [c for c, nm in enumerate(V3_NAMES) if single[nm]["ci95"][0] > 0]
    while cand:
        best = None
        for c in cand:
            th = fit(Ptr, cur + [c])
            g, ci, nl = val_gain(Pva, cur_nl, th, cur + [c], seed=500 + c)
            if best is None or g > best[1]:
                best = (c, g, ci, nl, th)
        c, g, ci, nl, th = best
        steps.append({"add": V3_NAMES[c], "gain": g, "ci95": ci, "accepted": ci[0] > 0})
        print("積み上げ", V3_NAMES[c], "%+.5f [%+.5f,%+.5f]" % (g, *ci), file=sys.stderr)
        if ci[0] <= 0:
            break
        cur.append(c); cur_nl = nl; cand.remove(c)
    th_sw = fit(Ptr, cur)
    g_all, ci_all, _ = val_gain(Pva, bnl, th_sw, cur, seed=900)
    b11, _ = Pva11.per_race_nll(base, [])
    g11, ci11, _ = val_gain(Pva11, b11, th_sw, cur, seed=901)
    res["stepwise"] = {"steps": steps, "features": [V3_NAMES[c] for c in cur], "coef": dict(zip([V3_NAMES[c] for c in cur], map(float, th_sw[1:]))),
                       "a": float(th_sw[0]), "select_all": {"gain": g_all, "ci95": ci_all}, "select_11R": {"gain": g11, "ci95": ci11}}
    # ③ 勾配ブースティング（設定は選ぶ期間だけで決める）
    gb = []
    for k, prm in enumerate(GBM_GRID):
        bst, hist, best = gbm_train(Ptr, base[0], prm, 3000, Pva, bnl)
        gb.append({"params": prm, "best_gain_select": best[0], "best_rounds": best[1], "curve": hist[::4]})
        print("GBM", k, prm, "最良 %+.5f @%d" % best, file=sys.stderr)
    bk = max(range(len(gb)), key=lambda k: gb[k]["best_gain_select"])
    prm, rounds = GBM_GRID[bk], gb[bk]["best_rounds"]
    bst, _ = gbm_train(Ptr, base[0], prm, rounds)
    nl = race_nll(bst.predict(Pva.X, raw_score=True) + base[0] * Pva.lo, Pva)
    nl11 = race_nll(bst.predict(Pva11.X, raw_score=True) + base[0] * Pva11.lo, Pva11)
    imp = sorted(zip(V3_NAMES, bst.feature_importance("gain")), key=lambda t: -t[1])
    res["gbm"] = {"grid": gb, "chosen": {"params": prm, "rounds": rounds},
                  "select_all": {"gain": float((bnl - nl).mean()), "ci95": boot(bnl - nl, 902)},
                  "select_11R": {"gain": float((b11 - nl11).mean()), "ci95": boot(b11 - nl11, 903)},
                  "importance_top20": [(n, float(v)) for n, v in imp[:20]]}
    res["labels"] = LABELS3
    frozen = {"note": "大規模探索 v3 の最終モデル（選ぶ期間だけで決定。判定期間はまだ開けていない）",
              "stepwise_features": [V3_NAMES[c] for c in cur], "gbm_params": prm, "gbm_rounds": rounds,
              "features": V3_NAMES}
    FROZEN.write_text(json.dumps(frozen, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("races", "stepwise")}, ensure_ascii=False)[:3000])
    print("GBM", res["gbm"]["chosen"], res["gbm"]["select_all"], res["gbm"]["select_11R"])


def final(a):
    fz = json.loads(FROZEN.read_text(encoding="utf-8"))
    assert fz["features"] == V3_NAMES, "材料の並びが凍結時と違う"
    data = Path(a.data)
    sire_of, line_of = load_pedigree(data)
    horses = load_horses(data)
    races = load_races(data)
    pre = prerace_odds(ROOT)
    rows_full = build_rows_v3(races, State(sire_of, line_of, ef=ef_2018(races)), horses)
    rows = [r[:5] + ({"no": r[5]["no"]},) for r in rows_full]
    tr = [r for r in rows if r[0] < TRAIN_END]
    te11 = [r for r in rows if VAL_END <= r[0] <= TEST_END and r[5]["no"] == TARGET_R]
    te_all = [r for r in rows if VAL_END <= r[0] <= TEST_END]
    # 発走前オッズ：同じ材料で、オッズだけ発走前のものに差し替える
    pr = []
    for d, c, X, lo, w, rc, rs in rows_full:
        if c in pre and VAL_END <= d <= PRERACE_END:
            od = pre[c][1]
            o = [od.get(r.get("no")) for r in rs]
            if all(o):
                inv = [1 / x for x in o]; t = sum(inv)
                pr.append((d, c, X, [float(np.log(x / t)) for x in inv], w, {"no": rc["no"]}))
    Ptr, Pte, Pall = Pack(tr), Pack(te11), Pack(te_all)
    packs = [Pte, Pall] + ([Pack(pr)] if pr else [])
    standardize(Ptr, *packs)
    base = fit(Ptr, [])
    cols = [V3_NAMES.index(n) for n in fz["stepwise_features"]]
    th = fit(Ptr, cols)
    bst, _ = gbm_train(Ptr, base[0], fz["gbm_params"], fz["gbm_rounds"])

    def judge(pk, seed):
        bnl, _ = pk.per_race_nll(base, [])
        mkt, _ = pk.per_race_nll(np.array([1.0]), [])
        out = {"races": pk.n, "odds_only_ll": float(bnl.mean()), "market_raw_ll": float(mkt.mean())}
        for name, nl in (("stepwise", pk.per_race_nll(th, cols)[0]),
                         ("gbm", race_nll(bst.predict(pk.X, raw_score=True) + base[0] * pk.lo, pk))):
            dd = bnl - nl
            rng = np.random.default_rng(seed)
            m = np.array([dd[rng.integers(0, len(dd), len(dd))].mean() for _ in range(B)])
            out[name] = {"gain": float(dd.mean()), "ci97_5": [float(np.percentile(m, 1.25)), float(np.percentile(m, 98.75))],
                         "ci95": [float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))],
                         "vs_market_raw": float((mkt - nl).mean())}
            out[name]["pass"] = out[name]["ci97_5"][0] > 0
            h = len(dd) // 2   # 参考（合否には使わない）：判定期間の前半・後半
            out[name]["first_half"] = float(dd[:h].mean()); out[name]["second_half"] = float(dd[h:].mean())
            out[name]["share_races_better"] = float((dd > 0).mean())
        return out
    res = {"note": "大規模探索 v3 の判定（1回だけ）。合否は判定期間の各場11Rで、97.5%幅の下限が0より上。確定オッズ。",
           "frozen": fz, "test_11R": judge(Pte, 1), "test_all_races_ref": judge(Pall, 2)}
    if pr:
        res["prerace_ref"] = judge(packs[2], 3)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "frozen"}, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("mode", choices=["dev", "final"])
    a = ap.parse_args()
    (dev if a.mode == "dev" else final)(a)


if __name__ == "__main__":
    main()
