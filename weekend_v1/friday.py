#!/usr/bin/env python3
"""金曜の一覧：週末の JRA 平地の全レースで、研究の条件（Claude・ChatGPT）に当てはまる馬を一覧にする（研究のみ・読み物）。
  一覧　：python3 -m weekend_v1.friday list --data <data_v2> [--date 金曜の日付]
  集計　：python3 -m weekend_v1.friday summary --data <data_v2>
- 正式の印・買い目・STEP1・STEP2・理論の印には触れない。ChatGPT の予想・買い目・回顧・成績は読まない（条件は research/ から写したもの）。
- 対象の日：実行日の翌日から4日先まで（土日と、月曜の祝日開催）のうち JRA の開催がある日。出馬表がまだ出ていないレースは「出馬表まだ」。
- 金曜に分からない情報（当日の馬体重・確定人気・確定オッズ）を使う条件は「当日判定」の欄。前日オッズが取れたレースだけ「前日オッズで仮判定」を付ける。
- 記録：1頭ずつの一覧は WEEKEND_RECORDS（既定 weekend_v1/records。本番は非公開リポジトリ research/weekend/records）に
  <レースの日付>/<レースコード>/list-<UTC>.json として保存（追加のみ・書き換えない＝発走前の時刻つきの事前記録）。
  読み物用の最新の一覧は docs/data/weekend_v1.json（こちらは毎回置き換える）。
- Claude の13条件（C01〜C13）の成績は、すでに動いている事前記録 combo_live_v1 が数える（二重に数えない）。
  ここで数えるのは ChatGPT の条件だけ（K8＝前走度外視は 2026-12-22 ユーザー決定で対象外。C04 とほぼ同じ馬を拾うため）。当日の部分は結果ページの確定値（体重・人気・単勝）で決める。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from combo_screen_v1.live import record as R          # noqa: E402
from weekend_v1 import judge as J                      # noqa: E402

HERE = Path(__file__).resolve().parent
RECORDS = Path(os.environ["WEEKEND_RECORDS"]) if os.environ.get("WEEKEND_RECORDS") else HERE / "records"
PAGE = ROOT / "docs/data/weekend_v1.json"
SUMMARY = ROOT / "docs/data/weekend_v1_summary.json"
CONDS_FILE = HERE / "research_conditions_v1.json"
JST = timezone(timedelta(hours=9))
GPT_IDS = ["B01", "B02", "E01", "F55", "F56", "F57", "F58", "F59", "F63", "F72", "F73", "F74", "F75"]
COUNTED = GPT_IDS                                       # ここで成績を数える条件（K8 は対象外）
START = "2026-12-26"                                   # 最初の対象日（これより前の結果は数えない）


def conditions() -> list[dict]:
    return json.loads(CONDS_FILE.read_text(encoding="utf-8"))["conditions"]


# ---------- 1頭の材料 ----------
def jockey_ids(html: str) -> dict:
    """出馬表の各行の {馬ID: 騎手ID}"""
    from bs4 import BeautifulSoup
    s = BeautifulSoup(html, "html.parser")
    out = {}
    for tr in s.find_all("tr"):
        h = tr.find("a", href=re.compile(r"directory/horse/\d+"))
        j = tr.find("a", href=re.compile(r"directory/jockey/\d+"))
        if h and j:
            out[re.search(r"horse/(\d+)", h["href"])[1]] = re.search(r"jockey/(\d+)", j["href"])[1]
    return out


def horse_facts(card: dict, h: dict, hd: dict | None, line_of: dict, jid: str | None) -> dict:
    """ChatGPT の条件に使う材料（金曜に分かるものだけ。体重・人気・オッズは空）"""
    d = card["date"]
    hist = sorted([r for r in ((hd or {}).get("history") or []) if r.get("date") and r["date"] < d], key=lambda r: r["date"], reverse=True)
    pv = hist[0] if hist else {}
    sire = h.get("sire") or ((hd or {}).get("ped") or {}).get("sire")
    hid = h.get("sportnavi_horse_id")
    gap = (date.fromisoformat(d) - date.fromisoformat(pv["date"])).days if pv.get("date") else None
    dirt = [r for r in hist if r.get("surface") == "ダート"]
    return {"surface": card["surface"], "dist": card["distance_m"], "sire": sire, "sire_line": line_of.get(sire),
            "prev": {"date": pv.get("date"), "surface": pv.get("surface"), "dist": pv.get("dist"),
                     "carried": pv.get("carried"), "jockey_id": pv.get("jockey_id")} if pv else {},
            "gap": gap, "gpt_age": (int(d[:4]) - int(hid[:4])) if hid and hid[:4].isdigit() else None,
            "carried": h.get("weight_kg"), "jockey_id": jid, "prev_weight": pv.get("body_weight"),
            "dirt_exp": bool(dirt), "dirt_top3": any(isinstance(r.get("finish"), int) and r["finish"] <= 3 for r in dirt),
            "weight": None, "pop": None, "odds": None, "pre_pop": None, "pre_odds": None}


def judge_race(card: dict, html: str, hs: dict, LM, line_of: dict, pre: dict | None) -> list[dict]:
    """1レースの全馬 -> 当てはまった条件の行"""
    jids = jockey_ids(html) if html else {}
    code = card["code"]
    b = R.banded(R.card_frame(card, code, hs, LM))
    live = {c["id"]: c for c in R.CONDS}
    facts = []
    for h in card["horses"]:
        hid = h.get("sportnavi_horse_id")
        f = horse_facts(card, h, hs.get(hid), line_of, jids.get(hid))
        if pre:
            o = pre.get(h["number"]) or {}
            f["pre_odds"], f["pre_pop"] = o.get("win_odds"), o.get("pop")
        facts.append(f)
    J.e01_field(facts, False)
    if pre:
        J.e01_field(facts, True)
    out = []
    for i, (h, row, f) in enumerate(zip(card["horses"], b.to_dict("records"), facts)):
        hits = []
        for cid in R.card_match(row):                       # Claude の13条件
            c = live[cid]
            needs = c["odds_band"] is not None or any(k["key"] == "pop_band" for k in c["cond"])
            prov = None
            if needs and pre and (pre.get(h["number"]) or {}).get("win_odds") is not None:
                o = pre[h["number"]]
                prov = cid in R.odds_match([cid], o["win_odds"], o["pop"])
            hits.append({"id": cid, "v": "day" if needs else "yes", "prov": prov})
        now = J.gpt_atoms(f)
        prov = J.gpt_atoms(f, use_prov=True) if pre else {}
        for cid in GPT_IDS:
            v = J.verdict(now[cid], prov.get(cid))
            if v:
                hits.append({"id": cid, **{"prov": None, **v}})
        out.append({"no": h["number"], "name": h.get("name"), "horse_id": h.get("sportnavi_horse_id"),
                    "sire": f["sire"], "sire_line": f["sire_line"], "jockey": h.get("jockey"), "hits": hits,
                    "facts": {k: f[k] for k in ("gap", "gpt_age", "carried", "jockey_id", "dirt_exp", "dirt_top3", "prev_weight")} | {"prev": f["prev"]},
                    "missing": [] if hs.get(h.get("sportnavi_horse_id")) else ["非公開データに馬の記録なし（新馬・転入など）"]})
    return out


# ---------- 一覧 ----------
def target_days(get, run_day: str) -> list[tuple[str, list[str]]]:
    d0 = date.fromisoformat(run_day)
    out = []
    for k in range(1, 5):
        d = (d0 + timedelta(days=k)).isoformat()
        codes = R.day_codes(get, d)
        if codes:
            out.append((d, codes))
    return out


def pre_odds(get, code: str, html: str | None = None) -> dict | None:
    """前日オッズ（スポーツナビの単勝）。2頭以上読めなければ None。人気は record.run_odds と同じ決め方"""
    from bs4 import BeautifulSoup
    from claude_track.fetch_odds import parse_odds
    soup = BeautifulSoup(html, "html.parser") if html is not None else get(R.ODDS.format(code=code))
    if soup is None:
        return None
    raw = parse_odds("tfw", soup)
    win = {k[1][0]: v for k, v in raw.items() if k[0] == "単勝" and isinstance(v, (int, float))}
    if len(win) < 2:
        return None
    order = sorted(win, key=lambda n: win[n])
    return {n: {"win_odds": win[n], "pop": order.index(n) + 1} for n in win}


def run_list(data_dir: Path, run_day: str, get=None, days=None, cards: dict | None = None, now=None, want_pre: bool = True,
             day_mode: bool = False) -> dict:
    """day_mode：開催日の再判定。発走まで KEEP_MIN 分を切ったレースは作り直さない（前の一覧のまま残す）"""
    from claude_track.fetch_race_inputs_sportnavi import parse_denma_card
    from sire_db_v1.debut_common import load_horses
    from sire_db_v1.lineage import lineage_map
    now = now or R.now_utc()
    get = get or R.Getter()
    days = days if days is not None else target_days(get, run_day)
    hs = load_horses(data_dir); LM, _ = lineage_map(hs)
    line_of = json.loads((ROOT / "sire_db_v1/lineage_v1.json").read_text(encoding="utf-8"))["line_of"]
    last = R.data_last_date(data_dir)
    res = {"run_day": run_day, "captured_at": now.isoformat(timespec="seconds"), "data_last_date": last,
           "days": [], "errors": [], "saved": 0, "races": 0, "pre_odds_races": 0}
    if last is None or (date.fromisoformat(run_day) - date.fromisoformat(last)).days > 9:
        res["errors"].append({"code": "-", "error": f"非公開 data_v2 が古い（最後の日 {last}）。前走の情報が欠ける恐れ"})
    for d, codes in days:
        races = []
        try_pre = want_pre
        for code in codes:
            try:
                html = None
                card = (cards or {}).get(code)
                if card is None:
                    html = get.html(R.DENMA.format(code=code))
                    if html is None:
                        races.append({"code": code, "status": "出馬表まだ"}); continue
                    card = parse_denma_card(html, code)
                else:
                    html = card.get("_html")
                if card["date"] != d:
                    races.append({"code": code, "status": "出馬表まだ"}); continue
                if card["surface"] not in ("芝", "ダート"):
                    continue
                card = {**card, "code": code}
                pre = None
                if day_mode and datetime.fromisoformat(card["start_at"]) <= now + timedelta(minutes=KEEP_MIN):
                    races.append({"code": code, "status": "keep"}); continue      # 発走直前・発走後：前の判定のまま
                if day_mode and not try_pre and want_pre:
                    try_pre = True
                if try_pre and datetime.fromisoformat(card["start_at"]) <= now:
                    try_pre = False                         # 発走後のレース（試しの実行など）は確定オッズになるので取らない
                if try_pre:
                    pre = pre_odds(get, code)
                    if pre is None:
                        try_pre = False                     # その日の最初のレースに前日オッズがなければ、その日は取りに行かない
                    else:
                        res["pre_odds_races"] += 1
                horses = judge_race(card, html, hs, LM, line_of, pre)
                rid = f"{d}-{code[2:4]}-{code[8:10]}"
                obj = {"schema": "weekend_list_v1", "captured_at": now.isoformat(timespec="seconds"), "race_id": rid, "code": code,
                       "date": d, "start_at": card["start_at"], "venue": R.VENUE_NAME.get(code[2:4]), "race_no": int(code[8:10]),
                       "race_name": card.get("race_name"), "surface": card["surface"], "distance_m": card["distance_m"],
                       "class": card.get("class"), "field_size": card["field_size"], "pre_odds": bool(pre),
                       "odds_at": now.isoformat(timespec="seconds") if pre else None,
                       "data_last_date": last, "conditions_file": "weekend_v1/research_conditions_v1.json", "horses": horses}
                if R.write_once(RECORDS / d / code / f"list-{R.stamp(now)}.json", obj):
                    res["saved"] += 1
                res["races"] += 1
                races.append({k: obj[k] for k in ("code", "race_id", "start_at", "venue", "race_no", "race_name", "surface",
                                                  "distance_m", "class", "field_size", "pre_odds", "odds_at")} | {"status": "ok",
                             "horses": [x for x in horses if x["hits"]]})
            except Exception as e:      # 1レースの失敗で全体を止めない（Issue で知らせる）
                res["errors"].append({"code": code, "error": f"{type(e).__name__}: {e}"})
        res["days"].append({"date": d, "races": races})
    return res


KEEP_MIN = 5                                            # 開催日の再判定で、発走まで5分を切ったレースは作り直さない


def merge_pages(old: dict | None, new: dict, today: str) -> dict:
    """開催日の再判定：今日より前の日は前の一覧のまま。今日の発走直前・発走後のレース（status=keep）は前の一覧の行に戻す"""
    if not old or not old.get("days"):
        for d in new["days"]:
            d["races"] = [r for r in d["races"] if r.get("status") != "keep"]
        return new
    old_days = {d["date"]: d for d in old["days"]}
    old_race = {r["code"]: r for d in old["days"] for r in d["races"]}
    days = [d for d in old["days"] if d["date"] < today]
    for d in new["days"]:
        rs = []
        for r in d["races"]:
            if r.get("status") == "keep":
                if r["code"] in old_race:
                    rs.append(old_race[r["code"]])
                continue
            rs.append(r)
        days.append({"date": d["date"], "races": rs})
    have = {d["date"] for d in days}
    days += [d for dt, d in old_days.items() if dt not in have and dt >= today]
    days.sort(key=lambda d: d["date"])
    errs = [e for e in new["errors"]]
    return {**new, "run_day": old.get("run_day", new["run_day"]), "trial": old.get("trial", new["trial"]),
            "first_captured_at": old.get("first_captured_at") or old.get("captured_at"), "days": days, "errors": errs}


WEIGHT_NEAR = {"B01": lambda w: w >= 511, "F63": lambda w: w <= 449}     # 読み物での表示だけ：前走の体重が線から10kg以内


def shown(h: dict) -> list[dict]:
    """読み物に出す当てはまり。体重を使う条件の「当日判定」は、前走の体重が線から10kg以内の馬だけ（記録には全部残す）"""
    pw = (h.get("facts") or {}).get("prev_weight")
    out = []
    for x in h["hits"]:
        if x["v"] == "day" and x["id"] in WEIGHT_NEAR and not (pw is not None and WEIGHT_NEAR[x["id"]](pw)):
            continue
        out.append(x)
    return out


def page_json(res: dict) -> dict:
    cs = conditions()
    days = []
    for d in res["days"]:
        races = []
        for r in d["races"]:
            if r.get("status") != "ok":
                races.append(r); continue
            hs = []
            for h in r["horses"]:
                hits = shown(h)
                if hits:
                    hs.append({"no": h["no"], "name": h["name"], "horse_id": h["horse_id"], "sire": h["sire"],
                               "prev_weight": (h.get("facts") or {}).get("prev_weight"), "hits": hits})
            races.append({**{k: v for k, v in r.items() if k != "horses"}, "horses": hs})
        days.append({"date": d["date"], "races": races})
    return {"schema": "weekend_v1_page", "note": "研究中の条件で、成績を約束するものではない。馬券の推奨ではない",
            "run_day": res["run_day"], "trial": res["run_day"] < "2026-12-25", "captured_at": res["captured_at"], "data_last_date": res["data_last_date"],
            "conditions": [{k: c.get(k) for k in ("id", "short", "source", "side", "group", "definition", "status", "past", "needs_day", "link")} for c in cs],
            "days": days, "errors": res["errors"]}


# ---------- 週明けの集計（ChatGPT の条件だけ） ----------
def latest_lists() -> list[dict]:
    out = []
    for dirp in sorted(RECORDS.glob("*/*")):
        ps = sorted(dirp.glob("list-*.json"))
        if ps:
            x = json.loads(ps[0].read_text(encoding="utf-8"))       # 一番早い（発走前の最初の）記録を使う
            if x["date"] >= START:
                out.append(x)
    return out


def load_results(data_dir: Path, codes: set) -> dict:
    """{code: {"rows": {馬番: parse_race の行}, "place": {馬番: 払戻}}}"""
    from combo_screen_v1.table import place_payouts
    from trends_v1.parse import parse_race
    out = {}
    for y in sorted({"20" + c[:2] for c in codes}):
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
                if pr:
                    out[rec["code"]] = {"rows": {r["no"]: r for r in pr[1] if r["no"] is not None}, "place": place_payouts(rec) or {}}
    return out


def settle(lst: dict, res: dict) -> list[tuple[str, int]]:
    """1レースの記録と結果 -> [(条件, 馬番)]（当日の部分は結果ページの確定値で決める）"""
    rows = res["rows"]
    facts = {}
    for h in lst["horses"]:
        r = rows.get(h["no"])
        if r is None or r.get("finish") is None and r.get("odds") is None:
            continue                                     # 取消・除外
        f = {"surface": lst["surface"], "dist": lst["distance_m"], "sire": h["sire"], "sire_line": h["sire_line"],
             **h["facts"], "weight": r.get("weight"), "pop": r.get("pop"), "odds": r.get("odds")}
        facts[h["no"]] = f
    J.e01_field(list(facts.values()), False)
    out = []
    for h in lst["horses"]:
        f = facts.get(h["no"])
        if f is None:
            continue
        ids = {x["id"] for x in h["hits"]}
        now = J.gpt_atoms(f)
        for cid in GPT_IDS:
            if cid in ids and now[cid] is True:
                out.append((cid, h["no"]))
    return out


def raw_finish(rec: dict) -> dict:
    """結果ページの着順の欄の文字（取消・除外・中止・失格・降着も） -> {馬番: 文字}"""
    t = next((t for t in rec["pages"]["result"].get("tables") or [] if t and t[0] and t[0][0] == "着順"), None)
    if not t:
        return {}
    head = t[0]
    i_no = next((i for i, h in enumerate(head) if h.startswith("馬番")), None)
    out = {}
    for r in t[1:]:
        if i_no is None or len(r) <= i_no or not r[i_no].strip().isdigit():
            continue
        out[int(r[i_no])] = re.sub(r"\s+", " ", r[0]).strip()
    return out


def result_status(raw: str | None, finish) -> str:
    if raw is None:
        return "結果なし"
    for k in ("取消", "除外", "中止", "失格"):
        if k in raw:
            return k
    if "降" in raw:
        return "降着"
    return "完走" if finish is not None else (raw or "結果なし")


def final_hits(code: str, rows: dict, place: dict) -> set | None:
    """発走前の記録（非公開）と確定値から、当日判定の条件が実際に当てはまった (条件, 馬番) の集合。記録がなければ None。
    ChatGPT の条件は確定の体重・人気・単勝、Claude の条件は確定の単勝・人気（事前記録 combo_live は朝のオッズが基準なので、ここは参考）"""
    ps = sorted((RECORDS).glob(f"*/{code}/list-*.json"))
    if not ps:
        return None
    lst = json.loads(ps[0].read_text(encoding="utf-8"))
    out = set(settle(lst, {"rows": rows, "place": place}))
    for h in lst["horses"]:
        r = rows.get(h["no"])
        if not r or r.get("odds") is None:
            continue
        for x in h["hits"]:
            if x["id"].startswith("C") and x["id"] in R.odds_match([x["id"]], r["odds"], r.get("pop")):
                out.add((x["id"], h["no"]))
    return out


def add_results(page: dict, data_dir: Path) -> int:
    """読み物のデータの該当馬に、公開の結果（着順・確定単勝オッズ・人気・単勝払戻・複勝払戻・取消など）を書き足す。
    書き足した馬の数を返す。結果がまだのレースはそのまま"""
    from combo_screen_v1.table import place_payouts
    from trends_v1.parse import parse_race
    codes = {r["code"] for d in page["days"] for r in d["races"] if r.get("status") == "ok"}
    found = {}
    for y in sorted({"20" + c[:2] for c in codes}):
        p = data_dir / "race_pages" / f"{y}.jsonl"
        if not p.exists():
            continue
        with p.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec.get("code") in codes:
                    found[rec["code"]] = rec
    n = 0
    for d in page["days"]:
        for r in d["races"]:
            rec = found.get(r.get("code"))
            if rec is None or r.get("status") != "ok":
                continue
            pr = parse_race(rec)
            rows = {x["no"]: x for x in pr[1] if x["no"] is not None} if pr else {}
            raws = raw_finish(rec)
            place = place_payouts(rec) or {}
            final = final_hits(r["code"], rows, place)
            for h in r["horses"]:
                for x_hit in h["hits"]:
                    if x_hit["v"] == "day":                  # 当日判定：確定した体重・人気・オッズで当てはまったか（None＝記録なし）
                        x_hit["final"] = None if final is None else (x_hit["id"], h["no"]) in final
                x = rows.get(h["no"]) or {}
                fin = x.get("finish")
                st = result_status(raws.get(h["no"]), fin)
                h["result"] = {"finish": fin, "status": st, "raw": raws.get(h["no"]), "pop": x.get("pop"), "odds": x.get("odds"),
                               "win_pay": int(round(x["odds"] * 100)) if fin == 1 and x.get("odds") else 0,
                               "place_pay": int(place.get(h["no"], 0)) if fin in (1, 2, 3) else 0}
                n += 1
            r["has_result"] = True
    return n


def run_summary(data_dir: Path) -> dict:
    lists = latest_lists()
    resd = load_results(data_dir, {x["code"] for x in lists})
    agg = {cid: {"n": 0, "w": 0, "p2": 0, "p3": 0, "win_pay": 0.0, "place_pay": 0, "races": set()} for cid in COUNTED}
    pending = 0
    for lst in lists:
        res = resd.get(lst["code"])
        if res is None:
            pending += 1; continue
        for cid, no in settle(lst, res):
            r = res["rows"][no]; a = agg[cid]
            fin = r.get("finish")
            a["n"] += 1; a["races"].add(lst["code"])
            if fin == 1:
                a["w"] += 1; a["win_pay"] += (r.get("odds") or 0) * 100
            if fin in (1, 2):
                a["p2"] += 1
            if fin in (1, 2, 3):
                a["p3"] += 1
            a["place_pay"] += res["place"].get(no, 0)
    rows = []
    for cid, a in agg.items():
        n = a["n"]
        rows.append({"id": cid, "n": n, "races": len(a["races"]), "wins": a["w"], "top2": a["p2"], "top3": a["p3"],
                     "win_roi": round(a["win_pay"] / (100 * n), 4) if n else None,
                     "place_roi": round(a["place_pay"] / (100 * n), 4) if n else None})
    return {"schema": "weekend_v1_summary", "start": START, "races_recorded": len(lists), "races_waiting_result": pending,
            "note": "ChatGPT の条件だけ（Claude の13条件は事前記録 combo_live が数える）",
            "rows": rows}


ARCHIVE = ROOT / "docs/data/weekend_archive"


def archive_page(new_first: str | None = None) -> str | None:
    """新しい一覧で置き換える前に、今の読み物のデータ（結果つき）を週ごとに残す：weekend_archive/<最初の対象日>.json と index.json"""
    if not PAGE.exists():
        return None
    page = json.loads(PAGE.read_text(encoding="utf-8"))
    if not page.get("days"):
        return None
    first = page["days"][0]["date"]
    if new_first is not None and new_first == first:
        return None                                     # 同じ週の作り直し：過去の週として残さない
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (ARCHIVE / f"{first}.json").write_text(json.dumps(page, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    idx_p = ARCHIVE / "index.json"
    idx = json.loads(idx_p.read_text(encoding="utf-8")) if idx_p.exists() else {"weeks": []}
    idx["weeks"] = [w for w in idx["weeks"] if w["first"] != first]
    idx["weeks"].append({"first": first, "dates": [d["date"] for d in page["days"]], "trial": bool(page.get("trial")),
                         "file": f"{first}.json"})
    idx["weeks"].sort(key=lambda w: w["first"], reverse=True)
    idx_p.write_text(json.dumps(idx, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return first


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["list", "day", "summary"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--date", default=None, help="実行日（JST）。既定は今日")
    ap.add_argument("--no-pre-odds", action="store_true")
    ap.add_argument("--out", default=None, help="結果の要約（Issue 用）")
    a = ap.parse_args(argv)
    run_day = a.date or datetime.now(JST).date().isoformat()
    data = Path(a.data)
    if a.stage in ("list", "day"):
        day = a.stage == "day"
        start = (date.fromisoformat(run_day) - timedelta(days=1)).isoformat() if day else run_day   # day：今日の開催から
        res = run_list(data, start, want_pre=not a.no_pre_odds, day_mode=day)
        new = page_json(res)
        old = json.loads(PAGE.read_text(encoding="utf-8")) if PAGE.exists() else None
        if day:
            new = merge_pages(old, new, run_day)
        else:
            archive_page(new["days"][0]["date"] if new["days"] else None)
        PAGE.parent.mkdir(parents=True, exist_ok=True)
        PAGE.write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        n_hit = sum(len(r.get("horses", [])) for d in res["days"] for r in d["races"])
        print(f"days={[d['date'] for d in res['days']]} races={res['races']} saved={res['saved']} horses_with_hits={n_hit} "
              f"pre_odds_races={res['pre_odds_races']} errors={len(res['errors'])}")
        summ = {"stage": a.stage, "date": run_day, "errors": res["errors"]}
        if not res["days"]:
            summ["note"] = "対象の日に JRA の開催が見つからない"
    else:
        s = run_summary(data)
        SUMMARY.write_text(json.dumps(s, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if PAGE.exists():                                   # 読み物の該当馬に公開の結果を書き足す
            page = json.loads(PAGE.read_text(encoding="utf-8"))
            k = add_results(page, data)
            PAGE.write_text(json.dumps(page, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(f"results_added={k}")
        print(json.dumps(s, ensure_ascii=False)[:2000])
        summ = {"stage": "summary", "date": run_day, "errors": []}
    from weekend_v1 import c08_record                  # C08 の成績ページのデータ（毎回作り直す）
    c08_record.write()
    if a.out:
        Path(a.out).write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
