#!/usr/bin/env python3
"""C08 の成績ページのデータ（docs/data/c08_record_v1.json）。定義：weekend_v1/C08_RECORD.md
- 主な記録：今週末の一覧で公開した C08 の候補（金曜、遅れたときは土曜の朝。どれもレース前）× 確定オッズでの最終判定
  （10番人気以下 × 単勝20〜50倍。人気は確定の人気）。結果は今週末の一覧の読み物のデータに書き足された結果（火曜の朝）。
- 実際に買えたオッズでの記録：発走30分前〜10分前のオッズでの判定（docs/data/c08_live/<日付>.json）。主な記録とは別の累計。
- 週：今週末の一覧の最初の対象日。【試し】の週（2026-12-19）は数えない。
馬名を含む（出馬表・結果は公開情報）。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/data/weekend_v1.json"
ARCHIVE = ROOT / "docs/data/weekend_archive"
LIVE = ROOT / "docs/data/c08_live"
OUT = ROOT / "docs/data/c08_record_v1.json"
START = "2026-12-26"
JST = timezone(timedelta(hours=9))
PAST = [{"name": "発見用", "years": "2018〜2021年", "n": 1070, "wins": 37, "ae": 1.58, "roi": 1.18, "place_roi": 0.93},
        {"name": "確認用", "years": "2022〜2024年", "n": 594, "wins": 22, "ae": 1.69, "roi": 1.28, "place_roi": 0.92},
        {"name": "最終確認", "years": "2025〜2026年", "n": 445, "wins": 20, "ae": 2.01, "roi": 1.58, "place_roi": 1.02}]
# 2026-12-26・27 は発走前の判定の仕組みがまだ無く、朝の事前記録（combo_live）が GitHub の遅れで 15時ごろになった。
# その記録で C08 に当てはまったのはこの1頭だけ（非公開の記録 research/combo_live/records/2026-12-27/2609050811/odds-20261227T060043Z.json）
LEGACY_LIVE = {"2026-12-27": {"2609050811": {"code": "2609050811", "venue": "阪神", "race_no": 11, "start_at": "2026-12-27T15:15:00+09:00",
                                             "status": "ok", "odds_at": "2026-12-27T06:00:43+00:00", "source": "朝の事前記録（combo_live）が遅れて15時ごろに取ったオッズ",
                                             "horses": [{"no": 15, "win_odds": 40.7, "pop": 12, "match": True}]}}}
WEEK_NOTES = {"2026-12-26": "最初の週。発走30分前の判定の仕組みはまだ無く、朝の事前記録も GitHub の遅れで 15時ごろになったため、"
                            "「実際に買えたオッズ」の列は1頭だけ（参考）。日曜の候補は金曜の夕方に馬番が未確定で、土曜の朝に公開。"}


def pages() -> list[dict]:
    out = {}
    if ARCHIVE.exists():
        for p in sorted(ARCHIVE.glob("*.json")):
            if p.name == "index.json":
                continue
            x = json.loads(p.read_text(encoding="utf-8"))
            if x.get("days") and not x.get("trial") and x["days"][0]["date"] >= START:
                out[x["days"][0]["date"]] = x
    if PAGE.exists():
        x = json.loads(PAGE.read_text(encoding="utf-8"))
        if x.get("days") and not x.get("trial") and x["days"][0]["date"] >= START:
            out[x["days"][0]["date"]] = x
    return [out[k] for k in sorted(out)]


def live_for(day: str) -> dict:
    p = LIVE / f"{day}.json"
    races = dict(LEGACY_LIVE.get(day, {}))
    if p.exists():
        races.update(json.loads(p.read_text(encoding="utf-8"))["races"])
    return races


def pays(res: dict | None) -> tuple[int, int, bool]:
    """(単勝払戻, 複勝払戻, 数えるか)。取消・除外は数えない（返還）"""
    if not res:
        return 0, 0, False
    if res.get("status") in ("取消", "除外", "結果なし"):
        return 0, 0, False
    return int(res.get("win_pay") or 0), int(res.get("place_pay") or 0), True


def stats(rows: list[dict]) -> dict:
    rs = [r for r in rows if r.get("counted")]
    n = len(rs)
    w = sum(1 for r in rs if r["result"].get("finish") == 1)
    t3 = sum(1 for r in rs if (r["result"].get("finish") or 99) <= 3)
    wp = sum(r["win_pay"] for r in rs); pp = sum(r["place_pay"] for r in rs)
    return {"n": n, "wins": w, "top3": t3, "stake": n * 100, "win_return": wp, "place_return": pp,
            "roi": round(wp / (n * 100), 3) if n else None, "place_roi": round(pp / (n * 100), 3) if n else None}


def streak(rows: list[dict]) -> tuple[str | None, int]:
    rs = sorted((r for r in rows if r.get("counted")), key=lambda r: (r["start_at"], r["no"]))
    last = None; k = 0
    for r in rs:
        if r["result"].get("finish") == 1:
            last = r["date"]; k = 0
        else:
            k += 1
    return last, k


def build() -> dict:
    weeks = []
    all_main, all_live = [], []
    for pg in pages():
        first = pg["days"][0]["date"]
        cands, main, live = [], [], []
        for d in pg["days"]:
            lv = live_for(d["date"])
            for r in d["races"]:
                if r.get("status") != "ok":
                    continue
                for h in r.get("horses", []):
                    x = next((y for y in h["hits"] if y["id"] == "C08"), None)
                    if not x:
                        continue
                    res = h.get("result")
                    wp, pp, ok = pays(res)
                    base = {"date": d["date"], "code": r["code"], "venue": r.get("venue"), "race_no": r.get("race_no"),
                            "race_name": r.get("race_name"), "start_at": r["start_at"], "no": h["no"], "name": h.get("name"),
                            "result": res or None}
                    c = {**base, "final": x.get("final"), "excluded": bool(res) and not ok}
                    cands.append(c)
                    if x.get("final") is True:
                        main.append({**base, "win_pay": wp, "place_pay": pp, "counted": ok})
                    lr = lv.get(r["code"])
                    if lr:
                        lh = next((y for y in lr["horses"] if y["no"] == h["no"]), None)
                        if lh is not None:
                            c["live"] = {"status": lr["status"], "odds_at": lr.get("odds_at"), "win_odds": lh.get("win_odds"),
                                         "pop": lh.get("pop"), "match": lh.get("match"), "source": lr.get("source")}
                            if lh.get("match"):
                                live.append({**base, "odds_at": lr.get("odds_at"), "win_odds": lh.get("win_odds"), "pop": lh.get("pop"),
                                             "win_pay": wp, "place_pay": pp, "counted": ok and res is not None})
        has_res = any(c["result"] for c in cands)
        weeks.append({"first": first, "dates": [d["date"] for d in pg["days"]], "list_captured_at": pg.get("first_captured_at") or pg.get("captured_at"),
                      "has_result": has_res, "note": WEEK_NOTES.get(first), "n_cands": len(cands),
                      "n_excluded": sum(1 for c in cands if c["excluded"]), "cands": cands, "main": main, "main_stats": stats(main) if has_res else None,
                      "live": live, "live_stats": stats(live) if has_res else None})
        if has_res:
            all_main += main; all_live += live
    cum, series = {"main": stats(all_main), "live": stats(all_live)}, []
    acc_m, acc_l = [], []
    for w in weeks:
        if not w["has_result"]:
            continue
        acc_m += w["main"]; acc_l += w["live"]
        series.append({"first": w["first"], "main_roi": stats(w["main"])["roi"], "main_cum_roi": stats(acc_m)["roi"],
                       "main_cum_place_roi": stats(acc_m)["place_roi"], "main_cum_n": stats(acc_m)["n"],
                       "live_cum_roi": stats(acc_l)["roi"], "live_cum_n": stats(acc_l)["n"]})
    lw, ls = streak(all_main); lw2, ls2 = streak(all_live)
    return {"schema": "c08_record_v1", "generated": datetime.now(JST).strftime("%Y-%m-%d %H:%M"), "start": START, "rule": "weekend_v1/C08_RECORD.md",
            "definition": "7〜8枠 × 10番人気以下 × 前走10着以下 × 単勝20〜50倍", "past": PAST,
            "cum": cum, "last_win": {"main": lw, "live": lw2}, "losing_streak": {"main": ls, "live": ls2}, "series": series,
            "weeks": list(reversed(weeks))}


def write() -> dict:
    d = build()
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return d


if __name__ == "__main__":
    d = write()
    print(json.dumps({k: d[k] for k in ("cum", "last_win", "losing_streak")}, ensure_ascii=False))
