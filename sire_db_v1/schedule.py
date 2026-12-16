"""取得するレースの一覧（研究用の取得プログラム共通）。

2026-12-09 から JRA のレース結果データベース（/JRADB/accessS.html）が GitHub Actions からのアクセスを 403 で拒否するようになり、
それまで一覧の元にしていた JRA の馬場ラベル（baba_models_v2/going_labels/jra_going_<年>.csv）が増えなくなった。
そこで一覧は次の2つを合わせて作る（ユーザー決定 2026-12-16）：
  1. 保存済みの馬場ラベル（ファイルを読むだけ。JRA へはアクセスしない）
  2. スポーツナビの開催一覧：月の日程ページ /keiba/schedule/monthly?year=&month= → その日のレース一覧 /keiba/race/list/<YYVVKKDD>
     → レースコード（/keiba/race/index/<YYVVKKDDRR>）。ラベルの最後の月から当月までを読む。
読み終えた過去の開催日は控えのファイル（非公開リポジトリ）に残し、次からは読み直さない。
スポーツナビには robots.txt が無い（2026-12-16 確認、404）。間隔は呼び出し側の get（2秒おき）に従う。"""
from __future__ import annotations

import csv
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "baba_models_v2" / "going_labels"
VENUE = {"札幌": "01", "函館": "02", "福島": "03", "新潟": "04", "東京": "05",
         "中山": "06", "中京": "07", "京都": "08", "阪神": "09", "小倉": "10"}
JRA_CODES = set(VENUE.values())
MONTHLY = "https://sports.yahoo.co.jp/keiba/schedule/monthly?year={y}&month={m}"
DAYLIST = "https://sports.yahoo.co.jp/keiba/race/list/{day}"
DAY_RE = re.compile(r"/keiba/race/list/(\d{8})$")
RACE_RE = re.compile(r"/keiba/race/index/(\d{10})$")


def today_jst() -> str:
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")


def label_codes(years) -> list[tuple[str, str]]:
    """保存済みの馬場ラベルから (日付, レースコード)。"""
    out = []
    for y in years:
        p = LABELS / f"jra_going_{y}.csv"
        if not p.exists():
            continue
        for r in csv.DictReader(p.open(encoding="utf-8")):
            v = VENUE.get(r["track"])
            if v:
                out.append((r["date"], f"{r['date'][2:4]}{v}{int(r['kai']):02d}{int(r['nichime']):02d}{int(r['race_no']):02d}"))
    return out


def parse_monthly(soup, year: int, month: int) -> list[tuple[str, str]]:
    """月の日程ページ -> [(日付, 開催日コード YYVVKKDD)]（JRA の10場だけ）。"""
    out = []
    for a in soup.find_all("a", href=True):
        m = DAY_RE.search(a["href"].split("?")[0])
        if not m or m.group(1)[2:4] not in JRA_CODES:
            continue
        td = a.find_parent("td")
        dm = re.search(r"(\d{1,2})日", td.get_text(" ", strip=True)) if td else None
        if not dm:
            continue
        d = date(year, month, int(dm.group(1))).isoformat()
        if (d, m.group(1)) not in out:
            out.append((d, m.group(1)))
    return out


def parse_daylist(soup, day: str) -> list[str]:
    """その日のレース一覧ページ -> レースコード（その開催日のものだけ、R順）。"""
    out = set()
    for a in soup.find_all("a", href=True):
        m = RACE_RE.search(a["href"].split("?")[0])
        if m and m.group(1).startswith(day):
            out.add(m.group(1))
    return sorted(out)


def months_between(a: str, b: str) -> list[tuple[int, int]]:
    """'YYYY-MM' から 'YYYY-MM' まで（両端を含む）"""
    y, m = int(a[:4]), int(a[5:7]); y2, m2 = int(b[:4]), int(b[5:7]); out = []
    while (y, m) <= (y2, m2):
        out.append((y, m)); m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def sportnavi_codes(get, cache_path: Path, start_month: str, today: str | None = None) -> list[tuple[str, str]]:
    """スポーツナビの開催一覧から、今日より前の開催日の (日付, レースコード)。
    get(url) -> BeautifulSoup か None。読み終えた過去の開催日は cache_path に控える。"""
    today = today or today_jst()
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {"days": {}}
    days = cache.setdefault("days", {})
    out = []
    for y, m in months_between(start_month, today[:7]):
        soup = get(MONTHLY.format(y=y, m=m))
        if soup is None:
            continue
        for d, day in parse_monthly(soup, y, m):
            if d >= today:
                continue                       # まだ終わっていない開催日は一覧に入れない
            if day not in days:
                ds = get(DAYLIST.format(day=day))
                codes = parse_daylist(ds, day) if ds is not None else []
                if not codes:
                    continue                   # 読めなかった日は控えず、次回また読む
                days[day] = {"date": d, "races": codes}
            out += [(d, c) for c in days[day]["races"]]
    for day, v in days.items():                # 月の日程が読めなかった月の分も、控えにあれば使う
        out += [(v["date"], c) for c in v["races"] if v["date"] < today]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp"); tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8"); tmp.replace(cache_path)
    return sorted(set(out))


def race_codes(years, get=None, cache_path: Path | None = None, today: str | None = None) -> list[tuple[str, str]]:
    """取得するレースの一覧（新しい順）。get と cache_path を渡すとスポーツナビの開催一覧も合わせる。"""
    lab = label_codes(years)
    out = set(lab)
    if get is not None and cache_path is not None:
        last = max((d for d, _ in lab), default=f"{max(years)}-01-01")
        ys = {str(y) for y in years}
        out |= {(d, c) for d, c in sportnavi_codes(get, cache_path, last[:7], today) if d[:4] in ys}
    return sorted(out, reverse=True)
