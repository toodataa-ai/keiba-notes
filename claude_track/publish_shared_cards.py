#!/usr/bin/env python3
"""オッズなしの出馬表を、Claude・ChatGPT 共通の読み込み場所へ写す。

入力：claude_track/inputs/<race_id>/<UTC日時>.json（レースごとに一番新しいもの）
出力：docs/data/race_cards/<日付>_<競馬場>.json（11R）／<日付>_<競馬場>_<R>R.json（11R以外）
      ファイル名は docs/data/step1_factors/ と同じ規則。常に最新の内容に置き換える（過去の版は inputs に残る）。
price_blind でないもの、オッズらしい項目があるものは公開しない（失敗させる）。
"""
from __future__ import annotations

import argparse, json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JST = timezone(timedelta(hours=9))


def price_leaks(card: dict) -> list[str]:
    """現在のオッズ・人気が混ざっていないかの検査。近走の欄（past）の過去の人気は対象外。"""
    bad = [] if card.get("price_blind") is True else ["price_blind が true でない"]

    def walk(v, where):
        if isinstance(v, dict):
            for k, x in v.items():
                if k == "past":
                    continue
                if any(w in k.lower() for w in ("odds", "popular", "ninki")):
                    bad.append(f"{where}.{k}")
                walk(x, f"{where}.{k}")
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{where}[{i}]")
        elif isinstance(v, str) and ("番人気" in v or "オッズ" in v) and where != "card.note":
            bad.append(where)

    walk(card, "card")
    return bad


def file_name(card: dict) -> str:
    suffix = "" if card["race_no"] == 11 else f"_{card['race_no']}R"
    return f"{card['date']}_{card['venue']}{suffix}.json"


def publish(dates: list[str], inputs: Path, out: Path) -> list[Path]:
    written = []
    for d in sorted(p for date in dates for p in inputs.glob(f"{date}-*")):
        files = sorted(d.glob("*.json"))
        if not files:
            continue
        text = files[-1].read_text(encoding="utf-8")
        card = json.loads(text)
        bad = price_leaks(card)
        if bad:
            raise ValueError(f"{files[-1]}: オッズなしと確認できないため公開しません: {bad[:5]}")
        out.mkdir(parents=True, exist_ok=True)
        dest = out / file_name(card)
        if not dest.exists() or dest.read_text(encoding="utf-8") != text:
            dest.write_text(text, encoding="utf-8")
            written.append(dest)
    return written


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", action="append", help="YYYY-MM-DD（省略時は今日と明日、JST）")
    a = ap.parse_args()
    today = datetime.now(JST).date()
    dates = a.date or [today.isoformat(), (today + timedelta(days=1)).isoformat()]
    for p in publish(dates, ROOT / "claude_track/inputs", ROOT / "docs/data/race_cards"):
        print("published", p.relative_to(ROOT))


if __name__ == "__main__":
    main()
