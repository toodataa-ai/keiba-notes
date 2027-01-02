#!/usr/bin/env python3
"""スポーツナビの開催日程から、これからの開催日のメインレース(11R)を docs/data/upcoming_schedule.json に登録する。
今日以降の日だけ追加・更新。過去の日は触らない。取れなかった日は既存のまま残す。

2027-01-02 ユーザー承認で取得先を JRA の開催日程ページからスポーツナビに切り替えた
（JRA のページは自動のアクセスを 403 で断るため、2026-12 以降は1日分も取れていなかった）。
  月の日程 /keiba/schedule/monthly?year=&month= → 開催日コード → 出馬表 /keiba/race/denma/<YYVVKKDDRR>
発走時刻がまだ出ていない（「-」）ときは post_time を空にし、既に時刻があればそれを残す。"""
import datetime as dt, json, re, sys, time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from sire_db_v1.schedule import MONTHLY, parse_monthly  # noqa: E402

PATH = ROOT / "docs/data/upcoming_schedule.json"
DENMA = "https://sports.yahoo.co.jp/keiba/race/denma/{code}"
UA = "Mozilla/5.0 (compatible; keiba-notes research; schedule)"
WD = "月火水木金土日"
JST = dt.timezone(dt.timedelta(hours=9))
GRADE = {"GI": "GⅠ", "GII": "GⅡ", "GIII": "GⅢ", "J・GI": "J・GⅠ", "J・GII": "J・GⅡ", "J・GIII": "J・GⅢ", "L": "L"}
HEAD = re.compile(r"\d+回(\D+?)\d+日\s+(\d{1,2}:\d{2}|-)\s*発走\s+(.+?)\s+(?:(J・GI{1,3}|GI{1,3}|L)\s+)?(?:芝|ダート|障害)")


def parse_head(text: str):
    """出馬表ページの文字 -> {track, race, post_time}（読めなければ None）"""
    m = HEAD.search(re.sub(r"\s+", " ", text))
    if not m:
        return None
    track, post, name, grade = m.group(1), m.group(2), m.group(3).strip(), m.group(4)
    if grade:
        name = f"{name}（{GRADE[grade]}）"
    hm = re.fullmatch(r"(\d{1,2}):(\d{2})", post)
    return {"track": track, "race": name, "post_time": f"{int(hm.group(1)):02d}:{hm.group(2)}" if hm else ""}


class Get:
    def __init__(self):
        self.s = requests.Session(); self.s.headers["User-Agent"] = UA

    def __call__(self, url):
        for i in range(3):
            try:
                r = self.s.get(url, timeout=30); time.sleep(2)
                if r.status_code == 404 or "/error/" in r.url:   # まだ無いレースはエラーページに飛ぶ
                    return None
                r.raise_for_status()
                return BeautifulSoup(r.text, "html.parser")
            except requests.RequestException as e:
                print("retry", url, e, file=sys.stderr); time.sleep(5 * (i + 1))
        return None


def page_text(soup):
    for b in soup(["script", "style", "noscript"]):
        b.decompose()
    return soup.get_text(" ", strip=True)


def main(today=None, horizon=14, get=None):
    get = get or Get()
    today = today or dt.datetime.now(JST).date()
    end = today + dt.timedelta(days=horizon)
    data = json.loads(PATH.read_text(encoding="utf-8"))
    days = {x["date"]: x for x in data["days"]}
    want = {}   # 日付 -> [開催日コード]
    months = sorted({(today.year, today.month), (end.year, end.month)})
    miss = 0
    for y, m in months:
        soup = get(MONTHLY.format(y=y, m=m))
        if soup is None:
            print("ERR monthly", y, m); miss += 1; continue
        for d, code in parse_monthly(soup, y, m):
            if today.isoformat() <= d <= end.isoformat():
                want.setdefault(d, []).append(code)
    changed, ok = [], 0
    for d in sorted(want):
        races = []
        for code in sorted(want[d]):
            for rr in ("11", "12"):
                url = DENMA.format(code=code + rr)
                soup = get(url)
                h = parse_head(page_text(soup)) if soup is not None else None
                if h is None:
                    if rr == "11":
                        print("EMPTY", url); miss += 1
                    continue
                if rr == "12" and "（G" not in h["race"] and "（J・G" not in h["race"]:
                    continue
                h["source_url"] = url
                races.append(h)
        if not races:
            continue
        ok += 1
        old = days.get(d)
        wd = old.get("weekday") if old else WD[dt.date.fromisoformat(d).weekday()]
        if old:   # 時刻が未発表なら、既にある時刻を残す
            prev = {(r["track"], r["race"]): r.get("post_time", "") for r in old["races"]}
            for r in races:
                if not r["post_time"]:
                    r["post_time"] = prev.get((r["track"], r["race"]), "")
        new = {"date": d, "weekday": wd, "races": races}
        if old != new:
            changed.append(d); days[d] = new
    print(f"fetched_days={ok} changed={changed} problems={miss}")
    if changed:
        data["days"] = [days[k] for k in sorted(days)]
        data["updated_at"] = today.isoformat()
        data["source"] = "スポーツナビ 開催日程・出馬表（2027-01 から。それより前は JRA 開催日程・競馬番組）"
        head = {k: v for k, v in data.items() if k != "days"}
        s = json.dumps(head, ensure_ascii=False, indent=2)[:-2]
        lines = ",\n".join("    " + json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in data["days"])
        PATH.write_text(s + ',\n  "days": [\n' + lines + "\n  ]\n}\n", encoding="utf-8")
    return 1 if (miss and not ok) else 0


if __name__ == "__main__":
    sys.exit(main())
