#!/usr/bin/env python3
"""出走1行の表（作業用・公開しない）。factor_screen_v1.build_table の表に、複勝の払戻と Harville の複勝圏の確率を足す。
  python3 -m combo_screen_v1.table --data <data_v2> --out <表.pkl>"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from factor_screen_v1.build_table import build

YEN = re.compile(r"^([\d,]+)円$")


def place_payouts(rec: dict) -> dict[int, int] | None:
    """払戻表から複勝の {馬番: 100円あたり払戻}。読めなければ None"""
    for t in rec["pages"]["result"].get("tables") or []:
        if not t or not t[0] or "払戻金" not in t[0]:
            continue
        out, on = {}, False
        for r in t[1:]:
            if r and r[0] == "複勝":
                on = True; cells = r[1:]
            elif on and len(r) == 3 and r[0].strip().isdigit():
                cells = r
            else:
                if on:
                    break
                continue
            m = YEN.match(cells[1].strip()) if len(cells) >= 2 else None
            if cells[0].strip().isdigit() and m:
                out[int(cells[0])] = int(m.group(1).replace(",", ""))
        if out:
            return out
    return None


def all_place_payouts(data_dir: Path) -> dict[str, dict[int, int]]:
    res = {}
    for p in sorted((Path(data_dir) / "race_pages").glob("*.jsonl")):
        with p.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    pp = place_payouts(rec)
                    if pp:
                        res[rec["code"]] = pp
    return res


def harville_place(p: np.ndarray, k: int) -> np.ndarray:
    """単勝の確率 p（合計1）から、各馬が k 着以内（k=2 か 3）に入る確率（Harville）"""
    p = np.asarray(p, float)
    q = p / (1 - p)                                   # 1着が j のとき、残りの中で i が勝つ確率の係数
    p2 = p * (q.sum() - q)                           # Σ_{j≠i} p_j p_i/(1-p_j)
    out = p + p2
    if k >= 3:
        n = len(p)
        J = p[:, None] / (1 - p[:, None])            # p_j/(1-p_j)
        den = 1 - p[:, None] - p[None, :]
        with np.errstate(divide="ignore", invalid="ignore"):
            M = np.where(np.eye(n, dtype=bool), 0.0, J * p[None, :] / den)   # M[j,k]=p_j/(1-p_j) * p_k/(1-p_j-p_k)  (=P(j1着,k2着)/(1-p_j-p_k))
        M = np.nan_to_num(M)
        S = M.sum()
        # 3着が i：Σ_{j≠k, j,k≠i} P(j,k) p_i/(1-p_j-p_k) = p_i × (S − 行i − 列i)
        p3 = p * (S - M.sum(axis=1) - M.sum(axis=0))
        out = out + p3
    return np.clip(out, 0, 1)


def add_place(df: pd.DataFrame, pays: dict) -> pd.DataFrame:
    df = df.sort_values(["code", "no"]).reset_index(drop=True)
    pp = np.zeros(len(df)); pay = np.full(len(df), np.nan)
    for code, idx in df.groupby("code").indices.items():
        sub = df.iloc[idx]
        k = 2 if sub["heads"].iloc[0] <= 7 else 3
        pp[idx] = harville_place(sub["p"].to_numpy(), k)
        pt = pays.get(code)
        if pt:
            pay[idx] = [pt.get(int(n), 0) for n in sub["no"]]
    df["p_place"] = pp
    df["place_pay"] = pay
    df["place_k"] = np.where(df["heads"] <= 7, 2, 3)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    df = build(Path(a.data))
    df = add_place(df, all_place_payouts(Path(a.data)))
    df.to_pickle(a.out)
    print("rows", len(df), "races", df["code"].nunique(), "years", sorted(df["year"].unique()),
          "place_pay_ok", round(float(df["place_pay"].notna().mean()), 3))


if __name__ == "__main__":
    main()
