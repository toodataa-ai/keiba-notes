#!/usr/bin/env python3
"""事前記録の集計（研究のみ）。
  python3 -m combo_screen_v1.live.summarize --data <data_v2> [--today YYYY-MM-DD]
- 結果（着順・確定オッズ・複勝払戻）は非公開 data_v2 のレースのページから読む（取得は増やさない）。
- 朝のオッズ：そのレースで最初に保存した odds-*.json（発走前のもの）。出走した馬の朝の単勝の逆数を合計1にそろえた確率が基準。
  出走した馬に朝のオッズが無いレースは、評価から外して欠測として数える。
- 条件ごとに：出走数・勝ち・3着内・朝のオッズでの期待勝ち数 E・A/E と95%の幅・単勝回収率（公式払戻＝確定オッズ×100）・
  複勝回収率（公式払戻）・確定オッズでの A/E（参考）。
- 判定（README の事前登録どおり）：E が目標（conditions_v1.json の e_target）に初めて届いた集計で1回だけ行い、
  judgments_v1.json に書く（一度書いた条件は書き換えない）。2028-12-31 を過ぎた集計では、届いていない条件もその1回で判定する。
出力：docs/lab/data/combo_live_v1.json（集計だけ。馬名なし）と、HANDOFF.md 用の要約（--md）。
"""
from __future__ import annotations

import argparse
import json
import os
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
RECORDS = Path(os.environ["COMBO_LIVE_RECORDS"]) if os.environ.get("COMBO_LIVE_RECORDS") else HERE / "records"   # 1頭ずつの記録は非公開リポジトリに置く（2026-12-22 ユーザー決定）
JUDG = HERE / "judgments_v1.json"
OUT = ROOT / "docs/lab/data/combo_live_v1.json"
CONDS = json.loads((HERE / "conditions_v1.json").read_text(encoding="utf-8"))["conditions"]
DEADLINE = "2028-12-31"
Z95 = 1.959964
ALPHA_BONF = 0.05 / len(CONDS)          # 13条件ぶんの多重比較（ボンフェローニ）
JST = timezone(timedelta(hours=9))


def load_results(data_dir: Path, codes: set[str]) -> dict:
    """{code: {"rows": {馬番: {finish, odds}}, "place": {馬番: 払戻}}}"""
    from combo_screen_v1.table import place_payouts
    from trends_v1.parse import parse_race
    out = {}
    years = sorted({"20" + c[:2] for c in codes})
    for y in years:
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
                pr = parse_race(rec)
                if not pr:
                    continue
                _, rows = pr
                out[rec["code"]] = {"rows": {r["no"]: {"finish": r["finish"], "odds": r["odds"]} for r in rows if r["no"] is not None},
                                    "place": place_payouts(rec)}
    return out


def collect(data_dir: Path) -> tuple[list[dict], dict]:
    """1頭1行（朝の記録と結果を合わせたもの）と、欠測の数"""
    recs = []
    for dirp in sorted(RECORDS.glob("*/*")):
        cards = sorted(dirp.glob("card-*.json")); odds = sorted(dirp.glob("odds-*.json"))
        if cards:
            recs.append((json.loads(cards[0].read_text(encoding="utf-8")), json.loads(odds[0].read_text(encoding="utf-8")) if odds else None))
    res = load_results(data_dir, {c["code"] for c, _ in recs})
    miss = {"races_recorded": len(recs), "no_morning_odds": 0, "no_result_yet": 0, "starter_without_odds": 0, "races_used": 0}
    rows = []
    for card, od in recs:
        if od is None:
            miss["no_morning_odds"] += 1; continue
        r = res.get(card["code"])
        if r is None:
            miss["no_result_yet"] += 1; continue
        mo = {h["no"]: h for h in od["horses"]}
        starters = [n for n, x in r["rows"].items() if x["odds"] is not None]
        if any(mo.get(n, {}).get("win_odds") is None for n in starters):
            miss["starter_without_odds"] += 1; continue
        inv_m = {n: 1.0 / mo[n]["win_odds"] for n in starters}; sm = sum(inv_m.values())
        inv_f = {n: 1.0 / r["rows"][n]["odds"] for n in starters}; sf = sum(inv_f.values())
        miss["races_used"] += 1
        for n in starters:
            fin = r["rows"][n]["finish"]
            rows.append({"date": card["date"], "code": card["code"], "no": n, "match": mo[n]["match"],
                         "p_m": inv_m[n] / sm, "p_f": inv_f[n] / sf, "win": 1 if fin == 1 else 0,
                         "top3": 1 if isinstance(fin, int) and fin <= 3 else 0,
                         "win_pay": r["rows"][n]["odds"] * 100 if fin == 1 else 0.0,
                         "place_pay": (r["place"] or {}).get(n, 0) if r["place"] is not None else None})
    return rows, miss


def p_one(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2))


def cond_stats(rows: list[dict], cid: str) -> dict:
    s = [x for x in rows if cid in x["match"]]
    n = len(s)
    if not n:
        return {"n": 0, "wins": 0, "top3": 0, "exp": 0.0, "ae": None, "lo": None, "hi": None, "z": None, "p_one": None,
                "roi": None, "place_roi": None, "ae_final_odds": None, "races": 0}
    w = sum(x["win"] for x in s); e = sum(x["p_m"] for x in s); v = sum(x["p_m"] * (1 - x["p_m"]) for x in s)
    ef = sum(x["p_f"] for x in s)
    z = (w - e) / math.sqrt(v) if v > 0 else None
    pl = [x for x in s if x["place_pay"] is not None]
    return {"n": n, "wins": w, "top3": sum(x["top3"] for x in s), "exp": round(e, 3),
            "ae": round(w / e, 4) if e else None,
            "lo": round(max(0.0, (w - Z95 * math.sqrt(v)) / e), 4) if e else None, "hi": round((w + Z95 * math.sqrt(v)) / e, 4) if e else None,
            "z": round(z, 3) if z is not None else None, "p_one": p_one(z) if z is not None else None,
            "roi": round(sum(x["win_pay"] for x in s) / (100 * n), 4),
            "place_roi": round(sum(x["place_pay"] for x in pl) / (100 * len(pl)), 4) if pl else None,
            "ae_final_odds": round(w / ef, 4) if ef else None, "races": len({x["code"] for x in s})}


FOCUS = "C08"   # ユーザーが注目している条件（2026-12-23）。累計と週ごとの推移を別に出す（判定の手順は変えない）


def week_of(date: str) -> str:
    """その週の土曜日（金曜の一覧と同じ週の区切り。月曜開催は前の土曜の週）"""
    d = datetime.strptime(date, "%Y-%m-%d").date()
    return (d - timedelta(days=(d.weekday() - 5) % 7)).isoformat()


def focus_stats(rows: list[dict], cid: str = FOCUS) -> dict:
    s = sorted((x for x in rows if cid in x["match"]), key=lambda x: (x["date"], x["code"], x["no"]))
    st = cond_stats(rows, cid)
    last_win = max((x["date"] for x in s if x["win"]), default=None)
    streak = 0
    for x in reversed(s):
        if x["win"]:
            break
        streak += 1
    weeks, cum = [], {"n": 0, "wins": 0, "top3": 0, "win_pay": 0.0, "place_pay": 0.0, "pl_n": 0}
    for wk in sorted({week_of(x["date"]) for x in s}):
        ws = [x for x in s if week_of(x["date"]) == wk]
        cum["n"] += len(ws); cum["wins"] += sum(x["win"] for x in ws); cum["top3"] += sum(x["top3"] for x in ws)
        cum["win_pay"] += sum(x["win_pay"] for x in ws)
        pl = [x for x in ws if x["place_pay"] is not None]
        cum["place_pay"] += sum(x["place_pay"] for x in pl); cum["pl_n"] += len(pl)
        weeks.append({"week": wk, "n": len(ws), "wins": sum(x["win"] for x in ws), "top3": sum(x["top3"] for x in ws),
                      "cum_n": cum["n"], "cum_wins": cum["wins"], "cum_top3": cum["top3"],
                      "cum_roi": round(cum["win_pay"] / (100 * cum["n"]), 4),
                      "cum_place_roi": round(cum["place_pay"] / (100 * cum["pl_n"]), 4) if cum["pl_n"] else None})
    return {"id": cid, "stats": st, "last_win_date": last_win, "losing_streak": streak, "weeks": weeks}


def verdict(st: dict) -> str:
    if st["lo"] is not None and st["lo"] > 1 and st["p_one"] is not None and st["p_one"] < ALPHA_BONF:
        return "提案（95%の幅の下の端が1超え、かつ13条件ぶんの補正後も有意）"
    if st["lo"] is not None and st["lo"] > 1:
        return "参考（95%の幅の下の端は1超えだが、13条件ぶんの補正では有意でない。提案しない）"
    return "不採用（95%の幅の下の端が1以下）"


def summarize(data_dir: Path, today: str, judg_path: Path = JUDG) -> dict:
    rows, miss = collect(data_dir)
    judg = json.loads(judg_path.read_text(encoding="utf-8")) if judg_path.exists() else {}
    out = []
    new_j = []
    for c in CONDS:
        st = cond_stats(rows, c["id"])
        reached = st["exp"] >= c["e_target"]
        if c["id"] not in judg and (reached or today > DEADLINE) and st["n"] > 0:
            judg[c["id"]] = {"judged_on": today, "reason": "目標の期待勝ち数に到達" if reached else "期限（2028-12-31）",
                             "stats": st, "verdict": verdict(st)}
            new_j.append(c["id"])
        out.append({"id": c["id"], "label": c["label"], "mode_name": c["mode_name"], "chokuzen": c["chokuzen"],
                    "e_target": c["e_target"], "progress": round(st["exp"] / c["e_target"], 4), "stats": st,
                    "final_check": c["final_check"], "judgment": judg.get(c["id"])})
    if new_j:
        judg_path.write_text(json.dumps(judg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    dates = sorted({x["date"] for x in rows})
    return {"schema": "combo_live_summary_v1", "generated": datetime.now(JST).isoformat(timespec="seconds"), "today": today,
            "first_date": dates[0] if dates else None, "last_date": dates[-1] if dates else None,
            "missing": miss, "deadline": DEADLINE, "alpha_bonferroni": ALPHA_BONF, "new_judgments": new_j,
            "note": "途中経過は判断に使わない（判定は目標に届いた集計で1回だけ）", "conditions": out,
            "focus": focus_stats(rows)}


def to_md(s: dict) -> str:
    m = s["missing"]
    L = [f"### 事前記録の途中経過（{s['today']}）", "",
         f"- 記録したレース {m['races_recorded']}（集計に使えた {m['races_used']}、朝のオッズなし {m['no_morning_odds']}、結果待ち {m['no_result_yet']}、"
         f"出走馬の朝のオッズ欠け {m['starter_without_odds']}）。期間 {s['first_date']}〜{s['last_date']}。途中経過は判断に使わない。", ""]
    for c in s["conditions"]:
        st = c["stats"]
        ae = "—" if st["ae"] is None else f"{st['ae']:.2f}［{st['lo']:.2f}〜{st['hi']:.2f}］"
        roi = "—" if st["roi"] is None else f"{st['roi'] * 100:.0f}%"
        pr = "—" if st["place_roi"] is None else f"{st['place_roi'] * 100:.0f}%"
        j = f"／判定：{c['judgment']['verdict']}" if c.get("judgment") else ""
        L.append(f"- {c['id']} {c['label']}（{c['mode_name']}）：{st['n']}走 {st['wins']}勝、朝のオッズでの A/E {ae}、単勝 {roi}、複勝 {pr}、"
                 f"目標までの進み {c['progress'] * 100:.0f}%{j}")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--today", default=datetime.now(JST).strftime("%Y-%m-%d"))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--md", help="HANDOFF.md 用の要約を書くファイル")
    a = ap.parse_args(argv)
    s = summarize(Path(a.data), a.today)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(s, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if a.md:
        Path(a.md).write_text(to_md(s), encoding="utf-8")
    print(json.dumps({"missing": s["missing"], "new_judgments": s["new_judgments"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
