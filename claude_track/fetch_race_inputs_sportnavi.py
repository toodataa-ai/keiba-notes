#!/usr/bin/env python3
"""Price-blind race cards from Sportnavi (fallback when the JRA card endpoint refuses access).

2026-12-12: JRA の出馬表の窓口（JRADB/accessD.html）が 12/8 から 403 を返すため、同じ形の入力を
Sportnavi の出馬表（/keiba/race/denma/<code>）と馬のページ（近走）から作る。
- 出馬表の「人気(オッズ)」列と「馬体重」列は読まない（オッズ・人気は除去。当日の馬体重は朝には未発表）。
- 近走は馬のページの出走履歴から今日より前の4走（過去のレースの人気は現在のオッズではない）。
- 出力は fetch_race_inputs.py と同じ形：claude_track/inputs/<date>-<venue>-<RR>/<UTC>.json（追加のみ）。
  source_cname は Sportnavi のレースコードから JRA の形に合わせて作る（fetch_odds.race_code が読める形）。
レースコード（YY+場+回+日目+R）は、直近に保存した出馬表から日目を進めた候補と、見つかったページの
競馬場リンクから探し、ページの日付が対象日と一致するものだけ使う。
"""
from __future__ import annotations

import argparse, glob, hashlib, json, re, sys, time
from datetime import datetime, timezone, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

from claude_track.fetch_odds import UA, race_code

JST = timezone(timedelta(hours=9))
DENMA = "https://sports.yahoo.co.jp/keiba/race/denma/{code}"
HORSE = "https://sports.yahoo.co.jp/keiba/directory/horse/{hid}/"
VENUES = {"01": "札幌", "02": "函館", "03": "福島", "04": "新潟", "05": "東京", "06": "中山", "07": "中京", "08": "京都", "09": "阪神", "10": "小倉"}
HEAD_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日（.）\s*(\d+回\S+?\d+日)\s*(\d{1,2}):(\d{2})発走\s*(.+?)\s+(芝|ダート|障害)・?(\S*)\s+([\d,]+)m")


def _t(x) -> str:
    return re.sub(r"\s+", " ", x.get_text(" ", strip=True)).strip()


def parse_denma_card(html: str, code: str) -> dict:
    """出馬表ページ -> fetch_race_inputs.parse_card と同じ項目。オッズ・人気・馬体重の列は読まない。"""
    soup = BeautifulSoup(html, "html.parser")
    for b in soup(["script", "style", "noscript"]):
        b.decompose()
    text = _t(soup)
    m = HEAD_RE.search(text)
    if not m:
        raise ValueError("race header not found")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    after = text[m.end():m.end() + 300]
    weather = re.search(r"天気：\s*(\S+)", after); going = re.search(r"馬場：\s*(\S+)", after)
    cond = re.search(r"馬場：\s*\S+\s+(.*?)\s+本賞金", after)
    cond_words = cond.group(1).split() if cond else []
    weight_rule = next((w for w in cond_words if w in ("ハンデ", "定量", "別定", "馬齢")), None)
    age = next((w for w in cond_words if "歳" in w), None)
    cls = next((w for w in cond_words if w not in (weight_rule, age) and not w.startswith("（")), None)
    horses = []
    for t in soup.select("table"):
        rows = t.select("tr")
        if not rows:
            continue
        head = [_t(c) for c in rows[0].find_all(["th", "td"], recursive=False)]
        if "馬番" not in head:
            continue
        ix = {h.split(" ")[0]: i for i, h in enumerate(head)}
        for tr in rows[1:]:
            cells = tr.find_all(["th", "td"], recursive=False)
            if len(cells) < len(head):
                continue
            no = _t(cells[ix["馬番"]])
            if not no.isdigit():
                continue
            nm = _t(cells[ix["馬名"]])
            sm = re.search(r"(牡|牝|セ|せん)(\d+)", nm)
            jk = _t(cells[ix["騎手名"]]); kg = re.search(r"([\d.]+)$", jk)
            tr_ = _t(cells[ix["調教師名"]])
            ped = _t(cells[ix["父馬名"]])
            sire = re.search(r"父：\s*(.+?)\s+母：", ped); dam = re.search(r"母：\s*(.+?)\s*\(母父", ped); ds = re.search(r"母父：\s*(.+?)\)", ped)
            ha = cells[ix["馬名"]].select_one("a[href*='/keiba/directory/horse/']")
            hid = re.search(r"/horse/(\d+)/", ha["href"]).group(1) if ha else None
            fr = _t(cells[ix["枠番"]]) if "枠番" in ix else ""
            horses.append({"number": int(no), "frame": int(fr) if fr.isdigit() else None,
                           "name": nm.split(" ")[0], "sex": sm.group(1) if sm else None, "age": int(sm.group(2)) if sm else None,
                           "weight_kg": float(kg.group(1)) if kg else None,
                           "jockey": re.sub(r"\s*[\d.]+$", "", jk).strip(), "trainer": tr_,
                           "body_weight_kg": None, "body_weight_change": None,
                           "sire": sire.group(1).strip() if sire else None, "dam": dam.group(1).strip() if dam else None,
                           "dam_sire": ds.group(1).strip() if ds else None, "sportnavi_horse_id": hid})
        break
    if len(horses) < 5:
        raise ValueError("too few horses parsed")
    links = sorted(set(re.findall(r"/keiba/race/denma/(\d{10})", html)))
    return {"race_name": m.group(7).strip(), "date": f"{y:04d}-{mo:02d}-{d:02d}",
            "start_at": f"{y:04d}-{mo:02d}-{d:02d}T{int(m.group(5)):02d}:{m.group(6)}:00+09:00",
            "race_no": int(code[-2:]), "surface": m.group(8), "distance_m": int(m.group(10).replace(",", "")),
            "course_detail": m.group(9) or None, "age_condition": age, "class": cls, "weight_rule": weight_rule,
            "meeting": m.group(4),
            "going_cells": [f"天候 {weather.group(1) if weather else '不明'} {m.group(8)} {going.group(1) if going else '不明'}"],
            "field_size": len(horses), "horses": sorted(horses, key=lambda h: h["number"]), "_links": links}


def past_runs(hist: list[dict], before: str, n: int = 4) -> list[dict]:
    out = []
    for r in sorted([r for r in hist if r.get("date") and r["date"] < before], key=lambda r: r["date"], reverse=True)[:n]:
        pp = [int(x) for x in re.findall(r"\d+", r.get("passing") or "")]
        out.append({"date": r["date"], "distance_m": r.get("dist"), "surface": r.get("surface"),
                    "finish": r["finish"] if isinstance(r.get("finish"), int) else None, "field_size": r.get("heads"),
                    "going": None, "passing_positions": pp,
                    "excerpt": " ".join(str(x) for x in [r["date"], r.get("venue"), r.get("race"), r.get("grade") or "", f"{r.get('finish')}着/{r.get('heads')}頭",
                                                          f"{r.get('ninki')}番人気" if r.get("ninki") else "", r.get("jockey"), f"{r.get('carried')}kg",
                                                          f"{r.get('surface')}{r.get('dist')}m", r.get("time") or "", f"({r.get('margin')})" if r.get("margin") else "",
                                                          f"{r.get('body_weight')}kg" if r.get("body_weight") else "", f"通過{r.get('passing')}" if r.get("passing") else "",
                                                          f"3F {r.get('last3f')}" if r.get("last3f") else ""] if x)})
    return out


def seed_codes(inputs: Path, date: str) -> list[str]:
    """直近に保存した出馬表（各競馬場）から、日目を1〜2進めた候補と、次の回の1〜2日目。"""
    yy = date[2:4]; best = {}
    for f in sorted(glob.glob(str(inputs / "*-*-11/*.json"))):
        try:
            c = json.loads(Path(f).read_text(encoding="utf-8")); code = race_code(c["source_cname"])
        except Exception:
            continue
        if c.get("date", "") < date:
            best[code[2:4]] = code
    out = []
    for v, code in best.items():
        kai, nichi = int(code[4:6]), int(code[6:8])
        for k, n in [(kai, nichi + 1), (kai, nichi + 2), (kai + 1, 1), (kai + 1, 2)]:
            out.append(f"{yy}{v}{k:02d}{n:02d}11")
    return out


def run(date: str, out_root: Path, delay: float, race_no: int, extra: list[str]) -> int:
    import requests
    from sire_db_v1.crawl import parse_horse
    s = requests.Session(); s.headers["User-Agent"] = UA

    def get(url):
        time.sleep(delay)
        r = s.get(url, timeout=30)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r

    queue = list(dict.fromkeys(extra + seed_codes(out_root, date)))
    seen, found = set(), {}
    while queue:
        code = queue.pop(0)
        if code in seen:
            continue
        seen.add(code)
        try:
            r = get(DENMA.format(code=code))
        except Exception as e:
            print("fetch failed", code, e); continue
        if r is None:
            continue
        try:
            card = parse_denma_card(r.text, code)
        except ValueError as e:
            print("skip", code, e); continue
        if card["date"] != date:
            continue
        found[code[2:4]] = (code, r.content, card)
        for l in card["_links"]:     # 同じ日の他の競馬場（同じレース番号）
            if l[-2:] == code[-2:] and l[2:4] not in found:
                queue.append(l)
    written = 0
    for v, (code, raw, card) in sorted(found.items()):
        if race_no != 11:
            code = code[:-2] + f"{race_no:02d}"
            r = get(DENMA.format(code=code))
            if r is None:
                continue
            raw = r.content; card = parse_denma_card(r.text, code)
        card.pop("_links", None)
        now = datetime.now(JST)
        if now.isoformat() >= card["start_at"]:
            print("skip (already started)", card["race_name"]); continue
        for h in card["horses"]:
            hid = h.get("sportnavi_horse_id"); h["past"] = []
            if hid:
                try:
                    hr = get(HORSE.format(hid=hid))
                    if hr is not None:
                        hist = parse_horse(BeautifulSoup(hr.text, "html.parser")).get("history") or []
                        h["past"] = past_runs(hist, card["date"])
                        h["starts_before_race"] = len([x for x in hist if x.get("date") and x["date"] < card["date"]])
                except Exception as e:
                    h["past_note"] = f"馬のページを読めない: {e}"
        rid = f"{card['date']}-{v}-{race_no:02d}"
        cname = f"pw01dde01{v}20{code[:2]}{code[4:6]}{code[6:8]}{race_no:02d}{card['date'].replace('-', '')}"
        assert race_code(cname) == code, (cname, code)
        doc = {"schema_version": 1, "race_id": rid, "venue": VENUES[v], "venue_code": v,
               "source": "Sportnavi race card (出馬表) + horse pages (JRA card endpoint returned 403)",
               "source_cname": cname, "source_race_code": code, "source_url": DENMA.format(code=code),
               "source_html_sha256": hashlib.sha256(raw).hexdigest(), "captured_at": now.isoformat(timespec="seconds"),
               "price_blind": True, "note": "現在の単勝オッズ・人気・当日の馬体重は読んでいない（列ごと除外）。ChatGPTの評価は含まない。近走は馬のページの履歴（過去の人気は当時のもの）。", **card}
        d = out_root / rid
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        written += 1
        print("saved", rid, card["race_name"], card["field_size"], "horses")
    return written


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", action="append", help="YYYY-MM-DD（既定：今日 JST）")
    ap.add_argument("--out", default="claude_track/inputs")
    ap.add_argument("--delay", type=float, default=2.0)
    ap.add_argument("--race-no", type=int, default=11)
    ap.add_argument("--code", action="append", default=[], help="探す起点のレースコード（任意）")
    a = ap.parse_args()
    dates = a.date or [datetime.now(JST).date().isoformat()]
    n = sum(run(d, Path(a.out), a.delay, a.race_no, a.code) for d in dates)
    print("done", n)
    if n == 0:
        print("no race card saved (sportnavi)")


if __name__ == "__main__":
    main()
