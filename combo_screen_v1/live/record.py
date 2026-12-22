#!/usr/bin/env python3
"""combo_screen_v1 で残った条件の事前記録（研究のみ。正式の印・買い目・STEP1・STEP2・理論の印には触れない）。
  朝（オッズなし）：python3 -m combo_screen_v1.live.record card --data <data_v2> --date YYYY-MM-DD
  朝のオッズ　　　：python3 -m combo_screen_v1.live.record odds --date YYYY-MM-DD
- 対象：その日の JRA の平地の全レース（スポーツナビの開催一覧 → 出馬表）。
- card：出馬表（オッズ・人気・馬体重の列は読まない）と、非公開 data_v2 の前日までの履歴から、条件の項目を作って
  該当馬を選び、records/<日付>/<レースコード>/card-<UTC>.json に保存（追加のみ・書き換えない）。
  項目の作り方は combo_screen_v1 と同じ関数（factor_screen_v1.build_table.horse_part と factor_screen_v1.screen.prep）。
- odds：発走前のレースだけ、スポーツナビの単勝オッズを読み、records/.../odds-<UTC>.json に保存。
  オッズの帯（10倍以上・20〜50倍）と人気（直前の条件）は、ここで初めて決まる。
- 記録の項目は ChatGPT の事前記録とそろえる：取得時刻（captured_at）・レースID（race_id）・馬番（no）・単勝（win_odds）・
  条件（match）・欠測（missing）。
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

HERE = Path(__file__).resolve().parent
RECORDS = Path(os.environ["COMBO_LIVE_RECORDS"]) if os.environ.get("COMBO_LIVE_RECORDS") else HERE / "records"   # 1頭ずつの記録は非公開リポジトリに置く（2026-12-22 ユーザー決定）
CONDS = json.loads((HERE / "conditions_v1.json").read_text(encoding="utf-8"))["conditions"]
JST = timezone(timedelta(hours=9))
UA = "keiba-notes claude-track research/1.0 (low rate, research only; contact: github.com/toodataa-ai/keiba-notes)"
DENMA = "https://sports.yahoo.co.jp/keiba/race/denma/{code}"
ODDS = "https://sports.yahoo.co.jp/keiba/race/odds/tfw/{code}?ninki=0"
VENUE_NAME = {"01": "札幌", "02": "函館", "03": "福島", "04": "新潟", "05": "東京", "06": "中山", "07": "中京", "08": "京都", "09": "阪神", "10": "小倉"}
CARD_KEYS = sorted({c["key"] for x in CONDS for c in x["cond"]} - {"pop_band", "weight_band", "wdiff_band"})


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def stamp(t: datetime) -> str:
    return t.strftime("%Y%m%dT%H%M%SZ")


def write_once(path: Path, obj: dict) -> bool:
    """同じ名前のファイルがあれば書かない（追加のみ）"""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)
    return True


# ---------- 条件の判定 ----------
def card_frame(card: dict, code: str, hs: dict, LM) -> pd.DataFrame:
    """出馬表1レース -> combo_screen_v1 と同じ列の表（オッズ・人気・馬体重・結果は空）"""
    from factor_screen_v1.build_table import horse_part
    from trends_v1.parse import klass
    d = card["date"]; d0 = date.fromisoformat(d)
    rows = []
    for h in card["horses"]:
        hid = h.get("sportnavi_horse_id")
        rec = {"date": d, "year": d0.year, "month": d0.month, "code": code, "venue": VENUE_NAME.get(code[2:4]),
               "surface": card["surface"], "dist": card["distance_m"], "inout": "", "going": None,
               "klass": klass(f"{card.get('class') or ''} {card.get('race_name') or ''}"), "nichi": int(code[6:8]),
               "heads": card["field_size"], "frame": h.get("frame"), "no": h["number"], "sex": h.get("sex"), "age": h.get("age"),
               "weight": None, "wdiff": None, "pop": None, "odds": None, "p": None, "finish": None,
               "jockey": None, "trainer": None, "horse": hid, "jockey_name": None, "trainer_name": None,
               "fair": 1.0 / card["field_size"]}
        hd = hs.get(hid) if hid else None
        hx = None
        if hd is not None:
            hr = sorted([r for r in (hd.get("history") or []) if r.get("date")], key=lambda r: r["date"])
            hx = ([r["date"] for r in hr], hr, hd)
        rec.update(horse_part(hx, LM, d, d0, card["surface"], card["distance_m"], None))
        if not rec.get("starts"):
            # 研究の表では、年齢は結果ページの「馬体重(増減)」の欄から読むため、前走の計量がない馬（主に初出走）は年齢が空。
            # 同じ扱いにするため、出走歴のない馬・記録のない馬は年齢を使わない。
            rec["age"] = None
        rec["_found"] = hd is not None
        rows.append(rec)
    return pd.DataFrame(rows)


def banded(df: pd.DataFrame) -> pd.DataFrame:
    from factor_screen_v1.screen import prep
    x = df.copy()
    for k in ("weight", "wdiff", "pop", "odds", "p", "finish", "age", "starts", "heads", "frame", "no", "dist", "nichi", "month"):
        x[k] = pd.to_numeric(x[k], errors="coerce")
    return prep(x)


def card_match(row: dict) -> list[str]:
    """オッズ・人気を使わない部分がそろった条件の id（オッズの帯・人気は odds で決める）"""
    out = []
    for c in CONDS:
        if all(row.get(k["key"]) == k["value"] for k in c["cond"] if k["key"] != "pop_band"):
            out.append(c["id"])
    return out


def odds_match(cand: list[str], win_odds, pop) -> list[str]:
    out = []
    for cid in cand:
        c = next(x for x in CONDS if x["id"] == cid)
        if win_odds is None:
            continue
        b = c["odds_band"]
        if b is not None and not (win_odds >= b[0] and (b[1] is None or win_odds < b[1])):
            continue
        pc = next((k for k in c["cond"] if k["key"] == "pop_band"), None)
        if pc is not None:
            from factor_screen_v1.screen import cut
            pb = cut(pd.Series([pop], dtype="float"), [0, 1, 3, 6, 9, 99], ["1番人気", "2〜3番人気", "4〜6番人気", "7〜9番人気", "10番人気〜"])[0]
            if pb != pc["value"]:
                continue
        out.append(cid)
    return out


# ---------- 取得 ----------
class Getter:
    def __init__(self, delay: float = 2.0):
        import requests
        self.s = requests.Session(); self.s.headers["User-Agent"] = UA; self.delay = delay; self.n = 0

    def __call__(self, url: str):
        import requests
        from bs4 import BeautifulSoup
        for i in range(3):
            try:
                r = self.s.get(url, timeout=30); self.n += 1; time.sleep(self.delay)
                if r.status_code == 404:
                    return None
                r.raise_for_status()
                return BeautifulSoup(r.text, "html.parser")
            except requests.RequestException as e:
                print("retry", url, e, file=sys.stderr); time.sleep(5 * (i + 1))
        return None

    def html(self, url: str):
        s = self(url)
        return None if s is None else str(s)


def day_codes(get, d: str) -> list[str]:
    """その日の JRA の全レースコード（スポーツナビの月の日程 → 日ごとの一覧）"""
    from sire_db_v1.schedule import DAYLIST, MONTHLY, parse_daylist, parse_monthly
    y, m = int(d[:4]), int(d[5:7])
    soup = get(MONTHLY.format(y=y, m=m))
    if soup is None:
        raise RuntimeError("月の日程ページが読めない")
    out = []
    for dd, day in parse_monthly(soup, y, m):
        if dd != d:
            continue
        ds = get(DAYLIST.format(day=day))
        if ds is None:
            raise RuntimeError(f"レース一覧が読めない: {day}")
        out += parse_daylist(ds, day)
    return sorted(set(out))


def data_last_date(data_dir: Path) -> str | None:
    ps = sorted((data_dir / "race_pages").glob("*.jsonl"))
    if not ps:
        return None
    last = None
    with ps[-1].open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                dt = json.loads(line).get("date")
                if dt and (last is None or dt > last):
                    last = dt
    return last


def run_card(data_dir: Path, d: str, get=None, codes: list[str] | None = None, cards: dict | None = None, now=None) -> dict:
    """戻り値：{"saved": n, "skipped": [...], "errors": [...]}"""
    from claude_track.fetch_race_inputs_sportnavi import parse_denma_card
    from sire_db_v1.debut_common import load_horses
    from sire_db_v1.lineage import lineage_map
    now = now or now_utc()
    get = get or Getter()
    codes = codes if codes is not None else day_codes(get, d)
    hs = load_horses(data_dir); LM, _ = lineage_map(hs)
    last = data_last_date(data_dir)
    res = {"date": d, "races": len(codes), "saved": 0, "skipped": [], "errors": []}
    if codes and (last is None or (date.fromisoformat(d) - date.fromisoformat(last)).days > 9):
        res["errors"].append({"code": "-", "error": f"非公開 data_v2 が古い（最後の日 {last}）。前走の情報が欠ける恐れ。記録は続ける"})
    for code in codes:
        dirp = RECORDS / d / code
        if list(dirp.glob("card-*.json")):
            res["skipped"].append({"code": code, "why": "保存済み"}); continue
        try:
            card = (cards or {}).get(code)
            if card is None:
                html = get.html(DENMA.format(code=code))
                if html is None:
                    raise RuntimeError("出馬表が読めない")
                card = parse_denma_card(html, code)
            if card["date"] != d:
                raise RuntimeError(f"出馬表の日付が違う: {card['date']}")
            if card["surface"] not in ("芝", "ダート"):
                res["skipped"].append({"code": code, "why": f"平地でない（{card['surface']}）"}); continue
            start = datetime.fromisoformat(card["start_at"])
            if start <= now:
                res["skipped"].append({"code": code, "why": "発走後"}); continue
            b = banded(card_frame(card, code, hs, LM))
            horses = []
            for row in b.to_dict("records"):
                miss = []
                if not row["_found"]:
                    miss.append("非公開データに馬の記録なし（新馬・転入など）")
                if row.get("horse") is None:
                    miss.append("馬IDなし")
                feats = {k: (None if (isinstance(row.get(k), float) and row.get(k) != row.get(k)) else row.get(k)) for k in CARD_KEYS}
                horses.append({"no": int(row["no"]), "horse_id": row.get("horse"), "features": feats, "cand": card_match(row), "missing": miss})
            rid = f"{d}-{code[2:4]}-{code[8:10]}"
            obj = {"schema": "combo_live_card_v1", "captured_at": now.isoformat(timespec="seconds"), "race_id": rid, "code": code,
                   "date": d, "start_at": card["start_at"], "venue": VENUE_NAME.get(code[2:4]), "race_no": int(code[8:10]),
                   "race_name": card.get("race_name"), "surface": card["surface"], "distance_m": card["distance_m"],
                   "class": card.get("class"), "field_size": card["field_size"], "data_last_date": last,
                   "data_stale": bool(last is None or (date.fromisoformat(d) - date.fromisoformat(last)).days > 9),
                   "conditions_file": "combo_screen_v1/live/conditions_v1.json", "horses": horses}
            if write_once(dirp / f"card-{stamp(now)}.json", obj):
                res["saved"] += 1
        except Exception as e:      # 1レースの失敗で全体を止めない（Issue で知らせる）
            res["errors"].append({"code": code, "error": f"{type(e).__name__}: {e}"})
    return res


def run_odds(d: str, get=None, now=None, odds_pages: dict | None = None) -> dict:
    from bs4 import BeautifulSoup
    from claude_track.fetch_odds import parse_odds
    now = now or now_utc()
    get = get or Getter()
    res = {"date": d, "saved": 0, "skipped": [], "errors": []}
    for dirp in sorted((RECORDS / d).glob("*")):
        cards = sorted(dirp.glob("card-*.json"))
        if not cards:
            continue
        card = json.loads(cards[0].read_text(encoding="utf-8"))
        code = card["code"]
        if datetime.fromisoformat(card["start_at"]) <= now + timedelta(minutes=2):
            res["skipped"].append({"code": code, "why": "発走直前・発走後（欠測）"}); continue
        if list(dirp.glob("odds-*.json")):
            res["skipped"].append({"code": code, "why": "朝のオッズは保存済み"}); continue
        try:
            if odds_pages is not None:
                soup = BeautifulSoup(odds_pages[code], "html.parser")
            else:
                soup = get(ODDS.format(code=code))
            if soup is None:
                raise RuntimeError("オッズのページが読めない")
            raw = parse_odds("tfw", soup)
            win = {k[1][0]: v for k, v in raw.items() if k[0] == "単勝" and isinstance(v, (int, float))}
            if len(win) < 2:
                raise RuntimeError("単勝オッズが読めない（発売前の可能性）")
            order = sorted(win, key=lambda n: win[n])
            pop = {n: order.index(n) + 1 for n in win}       # 同じオッズは馬番の小さい方を上に（記録として固定）
            horses = []
            for h in card["horses"]:
                o = win.get(h["no"])
                miss = [] if o is not None else ["単勝オッズなし（取消・除外など）"]
                horses.append({"no": h["no"], "win_odds": o, "pop": pop.get(h["no"]),
                               "match": odds_match(h["cand"], o, pop.get(h["no"])), "missing": miss})
            obj = {"schema": "combo_live_odds_v1", "captured_at": now.isoformat(timespec="seconds"), "race_id": card["race_id"],
                   "code": code, "start_at": card["start_at"], "card_file": cards[0].name, "source": ODDS.format(code=code), "horses": horses}
            if write_once(dirp / f"odds-{stamp(now)}.json", obj):
                res["saved"] += 1
        except Exception as e:
            res["errors"].append({"code": code, "error": f"{type(e).__name__}: {e}"})
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["card", "odds"])
    ap.add_argument("--data")
    ap.add_argument("--date", default=datetime.now(JST).strftime("%Y-%m-%d"))
    ap.add_argument("--report", help="結果の要約を書く JSON（失敗の Issue 用）")
    a = ap.parse_args(argv)
    if a.stage == "card":
        if not a.data:
            ap.error("--data が要る")
        res = run_card(Path(a.data), a.date)
    else:
        res = run_odds(a.date)
    print(json.dumps({k: v for k, v in res.items()}, ensure_ascii=False))
    if a.report:
        Path(a.report).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
