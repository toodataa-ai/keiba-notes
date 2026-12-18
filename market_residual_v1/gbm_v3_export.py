"""大規模探索 v3 で判定に合格した勾配ブースティング（search_v3_frozen.json の設定、2019〜2022年で学習）を、
比較用プログラム（e2e_validation/challengers/market_residual_gbm_v1.py）が読めるファイルに書き出す。研究のみ。
  python3 -m market_residual_v1.gbm_v3_export --data <data_v2>
出力：market_residual_v1/gbm_v3_model.txt（木の形と数字だけ）、gbm_v3_meta.json（材料の並び・標準化の値・オッズの係数）"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from market_residual_v1.bigdata import V3_NAMES
from market_residual_v1.model import Pack, fit
from market_residual_v1.search import FROZEN, TRAIN_END, build, gbm_train

HERE = Path(__file__).resolve().parent
MODEL = HERE / "gbm_v3_model.txt"
META = HERE / "gbm_v3_meta.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--cache", default=None)
    a = ap.parse_args()
    fz = json.loads(FROZEN.read_text(encoding="utf-8"))
    assert fz["features"] == V3_NAMES
    rows = build(Path(a.data), TRAIN_END, Path(a.cache) if a.cache else None)
    tr = [r for r in rows if r[0] < TRAIN_END]
    P = Pack(tr)
    mu = P.X.mean(0); sd = P.X.std(0); sd[sd == 0] = 1.0
    P.X = (P.X - mu) / sd
    base = fit(P, [])
    bst, _ = gbm_train(P, base[0], fz["gbm_params"], fz["gbm_rounds"])
    txt = bst.model_to_string()
    MODEL.write_text(txt, encoding="utf-8")
    META.write_text(json.dumps({"note": "大規模探索 v3 の最終モデル（勾配ブースティング）。2019〜2022年の全レースで学習。研究のみ。",
                                "features": V3_NAMES, "mu": mu.tolist(), "sd": sd.tolist(), "a": float(base[0]),
                                "train_races": len(tr), "params": fz["gbm_params"], "rounds": fz["gbm_rounds"],
                                "model_sha256": hashlib.sha256(txt.encode()).hexdigest()}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("保存", MODEL, len(txt), "bytes, a=%.4f" % base[0])


if __name__ == "__main__":
    main()
