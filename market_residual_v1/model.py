"""オッズ土台の補正モデル（研究のみ・正式の印・買い目・STEP1/STEP2 には使わない）。

モデル：sire_db_v1/debut_model.py と同じ、レース内の条件付きロジット
  得点 = a*log(オッズ由来の確率) + Σ b*特徴、勝つ確率 = exp(得点) / レース内の合計
オッズ由来の確率 = 単勝オッズの逆数をレース内で合計1に直したもの（控除の補正）。

先に決めた手順（後半の成績で係数を選び直さない）：
- 期間：2019-01-01〜2024-12-31 を前半（係数を決める）、2025-01-01〜 を後半（評価）。2018年は記録をためるだけ。
  分け目 2025-01-01 は debut_model.py と同じ。
- 係数は前半の全レース（各場の11R以外も含む）で決める（11Rだけでは数が少ないため）。参考として前半の11Rだけで決めた版も出す。
- 評価は後半の各開催場の11R。指標は「オッズだけのモデル（a だけ前半で決める）と比べた1レースあたり対数損失の差」と、
  レース単位のやり直し計算（ブートストラップ2000回）の95%幅。正の値＝補正モデルのほうが良い。
- 材料の足し方：①1つずつ足した版（オッズ＋その1つ）で、後半の改善の95%幅が0より上のものを「残す」。
  ②残したもので、効果の大きい順に1つずつ足し、足すたびに直前の版より後半が改善（95%幅が0より上）したものだけを最終版に入れる。
  ①②とも後半を使って材料を選ぶので、最終版の後半の数字は少し甘く出る（選び方の偏り）。その確認として、後半を前後2つに分けて両方で改善しているかも出す。
- 確定オッズの限界：過去データのオッズは確定オッズ（発走直前まで動いた最終値）。正式予想は朝に固定するので、
  ここで良くなっても本番で再現する保証はない。発走前の取得時刻つきオッズが残っているレースでも同じ比較をする（数は少ない）。

使い方：python3 -m market_residual_v1.model --data <非公開 data_v2> --out market_residual_v1/result_v1.json
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from market_residual_v1.features import ALL_NAMES, LABELS, NAMES, NAMES_V2, State, build_rows, clean_rows, load_pedigree  # noqa: E402
from trends_v1.parse import iter_races  # noqa: E402

SINCE = "2019-01-01"
SPLIT = "2025-01-01"
TARGET_R = 11
B = 2000
RIDGE = 1.0


class Pack:
    """レースの行をまとめて計算するための詰め物"""

    def __init__(self, rows):
        self.n = len(rows)
        sizes = [len(r[3]) for r in rows]
        self.start = np.concatenate([[0], np.cumsum(sizes)[:-1]]).astype(int)
        self.rid = np.repeat(np.arange(self.n), sizes)
        self.lo = np.concatenate([np.asarray(r[3], float) for r in rows])
        self.X = np.vstack([np.asarray(r[2], float) for r in rows])
        self.win = self.start + np.array([r[4] for r in rows])

    def per_race_nll(self, theta, cols):
        a, b = theta[0], theta[1:]
        s = a * self.lo + (self.X[:, cols] @ b if len(cols) else 0.0)
        mx = np.maximum.reduceat(s, self.start)
        e = np.exp(s - mx[self.rid])
        z = np.add.reduceat(e, self.start)
        return -(s[self.win] - mx - np.log(z)), e / z[self.rid]

    def obj(self, theta, cols, ridge):
        nl, pr = self.per_race_nll(theta, cols)
        Z = np.column_stack([self.lo] + [self.X[:, c] for c in cols])
        expz = np.add.reduceat(pr[:, None] * Z, self.start)
        g = -(Z[self.win] - expz).sum(0)
        b = theta[1:]
        f = nl.sum() + ridge * float(b @ b)
        g[1:] += 2 * ridge * b
        return f, g


def fit(pk: Pack, cols, ridge=RIDGE):
    th0 = np.concatenate([[1.0], np.zeros(len(cols))])
    return minimize(lambda t: pk.obj(t, cols, ridge), th0, jac=True, method="BFGS").x


def boot(dd, seed=0, n=B):
    rng = np.random.default_rng(seed)
    m = np.array([dd[rng.integers(0, len(dd), len(dd))].mean() for _ in range(n)])
    return [float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))]


def gain(pk, base_nll, th, cols, seed=0):
    """後半の1レースあたり対数損失の差（基準−新しい版。正＝新しい版が良い）、95%幅、後半を前後に分けた差"""
    nl, _ = pk.per_race_nll(th, cols)
    dd = base_nll - nl
    h = len(dd) // 2
    return {"gain": float(dd.mean()), "ci95": boot(dd, seed), "first_half": float(dd[:h].mean()), "second_half": float(dd[h:].mean()),
            "ll": float(nl.mean())}, nl


def load_races(data_dir: Path):
    return [(race, rows) for race, rows in iter_races(data_dir)]


def prerace_odds(root: Path):
    """発走前に保存したオッズ（取得時刻つき）。{レースコード: (取得時刻, {馬番: 単勝オッズ}, 出どころ)}。各レースで最も早いもの。"""
    out = {}

    def put(code, at, od, src):
        if code and od and (code not in out or at < out[code][0]):
            out[code] = (at, od, src)
    for f in glob.glob(str(root / "e2e_validation" / "quote-evidence" / "*" / "tfw.json")):
        q = json.loads(Path(f).read_text(encoding="utf-8"))
        code = (q.get("source_url") or "").split("/")[-1].split("?")[0]
        od = {e["selection"][0]: e["market_odds"] for e in q.get("entries", []) if e.get("type") == "単勝" and e.get("market_odds")}
        put(code, q.get("observed_at", ""), od, "e2e_validation/quote-evidence")
    for f in glob.glob(str(root / "claude_track" / "odds" / "*" / "*.json")):
        q = json.loads(Path(f).read_text(encoding="utf-8"))
        od = {e["selection"][0]: e["market_odds"] for e in q.get("entries", []) if e.get("type") == "単勝" and e.get("market_odds")}
        put(q.get("race_code"), q.get("captured_at", ""), od, "claude_track/odds")
    return out


def ef_2018(races):
    """B に使う「人気から期待される着順」の表を、2018年（係数・評価に使わない年）のレースだけで作る。"""
    from baba_bias_v1.core import expected_finish_table
    rs = []
    for race, rows in races:
        if race["date"] >= "2019-01-01" or race["surface"] not in ("芝", "ダート"):
            continue
        hs = [{"fin": r["finish"], "pop": r.get("pop"), "pos": r.get("pass"), "no": r.get("no")}
              for r in rows if isinstance(r.get("finish"), int) and r.get("no")]
        rs.append({"n": len(hs), "horses": hs})
    return expected_finish_table(rs)


V1_TEST_END = "2026-11-23"     # v1 の評価の最終日（確定オッズ）
V1_PRERACE_END = "2026-12-06"  # v1 の発走前オッズでの比較の最終日


def run_v2(rows, pre_rows, pre, out):
    """追加検証 v2（README の事前登録）：A・B をそれぞれオッズ＋その1つで評価。合否＝後半の95%幅の下限が0より上。
    期間は v1 と同じ（評価は V1_TEST_END まで、発走前オッズは V1_PRERACE_END まで）。"""
    rows = [r for r in rows if r[0] <= V1_TEST_END]
    pre_rows = [r for r in pre_rows if r[0] <= V1_PRERACE_END]
    tr = [r for r in rows if r[0] < SPLIT]
    te11 = [r for r in rows if r[0] >= SPLIT and r[5]["no"] == TARGET_R]
    P_tr, P_te = Pack(tr), Pack(te11)
    base = fit(P_tr, [])
    bnl, _ = P_te.per_race_nll(base, [])
    mkt, _ = P_te.per_race_nll(np.array([1.0]), [])
    v1c = NAMES.index("sire_ae")
    v1_th = fit(P_tr, [v1c]); v1_nl, _ = P_te.per_race_nll(v1_th, [v1c])
    res = {"note": "研究のみ。追加検証 v2（README の事前登録どおり）。C（前走の不利）は結果ページに文章が無いため見送り。オッズは確定オッズ。",
           "periods": {"train": f"{SINCE}〜{SPLIT}の前日", "test": f"{SPLIT}〜{te11[-1][0] if te11 else ''}"},
           "races": {"train_all": len(tr), "test_11R": len(te11)},
           "odds_only_ll": float(bnl.mean()), "market_raw_ll": float(mkt.mean()),
           "C_prev_trouble": "見送り：保存済みの結果ページにレースごとの不利・コメントの文章が無い（全レースを検索して0件。出遅れ・接触などの語は取得日のニュース欄＝別レースで、取得日がレースより後なので使うと漏れ）",
           "feature_labels": {k: LABELS[k] for k in NAMES_V2}, "candidates": {}}
    pr_rows = [r[:5] for r in pre_rows]
    Pp = Pack(pr_rows) if pr_rows else None
    pb = Pp.per_race_nll(base, [])[0] if Pp else None
    for k, name in enumerate(NAMES_V2):
        c = len(NAMES) + k
        col = P_tr.X[:, c]
        th = fit(P_tr, [c])
        g, _ = gain(P_te, bnl, th, [c], seed=200 + k)
        g.update({"coef": float(th[1]), "a": float(th[0]), "pass": g["ci95"][0] > 0,
                  "train_stats": {"mean": float(col.mean()), "sd": float(col.std()), "nonzero": float((col != 0).mean())},
                  "test_nonzero": float((P_te.X[:, c] != 0).mean())})
        th2 = fit(P_tr, [v1c, c])
        g2, _ = gain(P_te, v1_nl, th2, [v1c, c], seed=300 + k)
        g["ref_on_top_of_v1_final(sire_ae)"] = {**g2, "coef": float(th2[2])}
        if Pp:
            g["prerace"] = {"races": len(pr_rows), **gain(Pp, pb, th, [c], seed=400 + k)[0]}
        res["candidates"][name] = g
        print("%-13s b=%+.3f 改善 %+.4f 95%%[%+.4f,%+.4f] 合否 %s" % (name, th[1], g["gain"], *g["ci95"], g["pass"]), file=sys.stderr)
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    print(txt)
    if out:
        Path(out).write_text(txt + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--v2", action="store_true", help="追加検証 v2（A・B）だけを出す")
    a = ap.parse_args()
    data = Path(a.data)
    sire_of, line_of = load_pedigree(data)
    races = load_races(data)
    print("レース", len(races), "血統のある馬", len(sire_of), file=sys.stderr)
    pre = prerace_odds(ROOT)
    pre_rows = []
    rows = build_rows(races, State(sire_of, line_of, ef=ef_2018(races)), since=SINCE, alt_odds={k: v[1] for k, v in pre.items()}, alt_out=pre_rows)
    if a.v2:
        return run_v2(rows, pre_rows, pre, a.out)
    tr = [r for r in rows if r[0] < SPLIT]
    te11 = [r for r in rows if r[0] >= SPLIT and r[5]["no"] == TARGET_R]
    tr11 = [r for r in tr if r[5]["no"] == TARGET_R]
    te_all = [r for r in rows if r[0] >= SPLIT]
    P_tr, P_te, P_tr11, P_all = Pack(tr), Pack(te11), Pack(tr11), Pack(te_all)
    allc = list(range(len(NAMES)))
    res = {"note": "研究のみ。正式の印・買い目・STEP1/STEP2・公開済みの記録には使っていない。オッズは確定オッズ（下の prerace で発走前オッズでも比較）。",
           "periods": {"warmup": "2018", "train": f"{SINCE}〜{SPLIT}の前日", "test": f"{SPLIT}〜{te11[-1][0] if te11 else ''}"},
           "races": {"train_all": len(tr), "train_11R": len(tr11), "test_11R": len(te11), "test_all": len(te_all)},
           "feature_labels": LABELS}
    # 市場そのもの（a=1、補正なし）
    mkt, _ = P_te.per_race_nll(np.array([1.0]), [])
    base = fit(P_tr, [])
    bnl, _ = P_te.per_race_nll(base, [])
    res["market_raw_ll"] = float(mkt.mean())
    res["odds_only"] = {"a": float(base[0]), "ll": float(bnl.mean()), "vs_market_raw": float((mkt - bnl).mean()), "vs_market_raw_ci95": boot(mkt - bnl)}
    # 特徴の平均・標準偏差（前半）
    res["feature_stats_train"] = {NAMES[c]: {"mean": float(P_tr.X[:, c].mean()), "sd": float(P_tr.X[:, c].std()), "nonzero": float((P_tr.X[:, c] != 0).mean())} for c in allc}
    # ① 1つずつ
    single = {}
    for c in allc:
        th = fit(P_tr, [c])
        g, _ = gain(P_te, bnl, th, [c], seed=c)
        g["coef"] = float(th[1]); g["a"] = float(th[0])
        single[NAMES[c]] = g
        print("%-16s b=%+.3f 改善 %+.4f 95%%[%+.4f,%+.4f] 前/後 %+.4f/%+.4f" % (NAMES[c], th[1], g["gain"], *g["ci95"], g["first_half"], g["second_half"]), file=sys.stderr)
    res["single"] = single
    keep = [c for c in allc if single[NAMES[c]]["ci95"][0] > 0]
    res["kept_after_single"] = [NAMES[c] for c in keep]
    # ② 1つずつ積み上げ
    order = sorted(keep, key=lambda c: -single[NAMES[c]]["gain"])
    cur = []; cur_th = base; cur_nl = bnl; steps = []
    for c in order:
        th = fit(P_tr, cur + [c])
        g, nl = gain(P_te, cur_nl, th, cur + [c], seed=100 + c)
        ok = g["ci95"][0] > 0
        steps.append({"add": NAMES[c], "accepted": ok, **g})
        if ok:
            cur = cur + [c]; cur_th = th; cur_nl = nl
    res["stepwise"] = steps
    res["final"] = {"features": [NAMES[c] for c in cur], "coef": {NAMES[c]: float(x) for c, x in zip(cur, cur_th[1:])}, "a": float(cur_th[0])}
    fg, _ = gain(P_te, bnl, cur_th, cur, seed=999)
    res["final"]["vs_odds_only"] = fg
    fm, _ = gain(P_te, mkt, cur_th, cur, seed=998)
    res["final"]["vs_market_raw"] = fm
    # 参考：全部入り（選ばない版）／前半の11Rだけで決めた版／後半の全レース
    th_all = fit(P_tr, allc)
    res["all_features"] = {"coef": {NAMES[c]: float(x) for c, x in zip(allc, th_all[1:])}, **gain(P_te, bnl, th_all, allc, seed=7)[0]}
    b11 = fit(P_tr11, []); b11nl, _ = P_te.per_race_nll(b11, [])
    th11 = fit(P_tr11, allc)
    res["fit_on_11R_only_all_features"] = {"coef": {NAMES[c]: float(x) for c, x in zip(allc, th11[1:])}, **gain(P_te, b11nl, th11, allc, seed=8)[0]}
    ball, _ = P_all.per_race_nll(base, [])
    res["test_all_races_all_features"] = gain(P_all, ball, th_all, allc, seed=9)[0]
    if cur:
        res["test_all_races_final"] = gain(P_all, ball, cur_th, cur, seed=10)[0]
    # 発走前オッズ（取得時刻つき）での同じ比較：係数は前半の確定オッズで決めたものをそのまま使う
    by_code = {r[1]: r for r in rows}
    pr_rows = [r[:5] for r in pre_rows]
    info = [{"code": r[1], "date": r[0], "R": r[5]["no"], "captured_at": pre[r[1]][0], "source": pre[r[1]][2],
             "start_hour": r[5].get("hour")} for r in pre_rows]
    pre_res = {"races": len(pr_rows), "races_11R": sum(1 for x in info if x["R"] == TARGET_R),
               "dates": [min(x["date"] for x in info), max(x["date"] for x in info)] if info else None,
               "captured_at_examples": sorted({x["captured_at"][11:16] for x in info})[:3] + ["…"] + sorted({x["captured_at"][11:16] for x in info})[-3:] if info else None,
               "with_final_odds_too": sum(1 for x in info if x["code"] in by_code),
               "sources": sorted({x["source"] for x in info})}
    if pr_rows:
        Pp = Pack(pr_rows)
        pm, _ = Pp.per_race_nll(np.array([1.0]), [])
        pb, _ = Pp.per_race_nll(base, [])
        pre_res["market_raw_ll"] = float(pm.mean()); pre_res["odds_only_ll"] = float(pb.mean())
        if cur:
            pre_res["final_vs_odds_only"] = gain(Pp, pb, cur_th, cur, seed=11)[0]
        pre_res["all_features_vs_odds_only"] = gain(Pp, pb, th_all, allc, seed=12)[0]
        # 同じレースを確定オッズで評価した場合（比べるため）
        fin = [by_code[x["code"]][:5] for x in info if x["code"] in by_code]
        Pf = Pack(fin); fb, _ = Pf.per_race_nll(base, [])
        pre_res["same_races_final_odds_ll"] = float(fb.mean())
        if cur:
            pre_res["same_races_final_odds_final_vs_odds_only"] = gain(Pf, fb, cur_th, cur, seed=13)[0]
    res["prerace"] = pre_res
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    print(txt)
    if a.out:
        Path(a.out).write_text(txt + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
