"""比較用プログラム：オッズ土台の補正モデル（大規模探索 v3 の勾配ブースティング）。研究のみ。
Issue #510 でユーザーが A（登録する）と回答（2026-12-18、チャット）。

決まり（固定）：
- 勝率 = exp(a×log(朝のオッズ由来の確率) + 木の得点(標準化した材料)) をレース内で合計1に直したもの。
- オッズは朝に保存したもの（claude_track/odds の、Claude の STEP2 が使ったファイル）。確定オッズは使わない。
- 材料は market_residual_v1/bigdata.py の V3_NAMES（そのレースの日より前の記録だけ）。モデルと標準化の値は
  market_residual_v1/gbm_v3_model.txt・gbm_v3_meta.json で固定（2019〜2022年で学習、2026-12-18 判定済み）。
- 正式の印・買い目・STEP1・STEP2 には一切使わない。
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "market_residual_v1" / "gbm_v3_model.txt"
META = ROOT / "market_residual_v1" / "gbm_v3_meta.json"
ID = "claude+market_residual_gbm_v1"


def load():
    import lightgbm as lgb
    import numpy as np
    meta = json.loads(META.read_text(encoding="utf-8"))
    txt = MODEL.read_text(encoding="utf-8")
    if hashlib.sha256(txt.encode()).hexdigest() != meta["model_sha256"]:
        raise ValueError("モデルのファイルが登録時と違う")
    return lgb.Booster(model_str=txt), meta, np


def odds_probs(odds_by_no: dict[int, float]) -> dict[int, float]:
    inv = {k: 1.0 / v for k, v in odds_by_no.items()}
    t = sum(inv.values())
    return {k: v / t for k, v in inv.items()}


def win_probs(X_by_no: dict[int, list[float]], odds_by_no: dict[int, float], model=None) -> dict:
    """X_by_no：馬番 -> V3_NAMES の順の材料。odds_by_no：馬番 -> 朝の単勝オッズ。両方にある馬だけで計算。
    返り値：{"challenger": {馬番: 勝率}, "odds_only": {馬番: 勝率}}（odds_only は a だけ掛けたオッズの土台）"""
    bst, meta, np = model or load()
    nos = sorted(k for k in X_by_no if k in odds_by_no and odds_by_no[k])
    if len(nos) < 2:
        return {}
    mp = odds_probs({k: odds_by_no[k] for k in nos})
    X = (np.asarray([X_by_no[k] for k in nos], float) - np.asarray(meta["mu"])) / np.asarray(meta["sd"])
    tree = bst.predict(X, raw_score=True)
    out = {}
    for name, add in (("challenger", tree), ("odds_only", np.zeros(len(nos)))):
        s = [meta["a"] * math.log(mp[k]) + float(t) for k, t in zip(nos, add)]
        m = max(s)
        e = [math.exp(v - m) for v in s]
        z = sum(e)
        out[name] = {k: v / z for k, v in zip(nos, e)}
    return out
