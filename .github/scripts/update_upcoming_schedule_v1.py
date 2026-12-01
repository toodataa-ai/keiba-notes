#!/usr/bin/env python3
"""JRA開催日程ページから、これからの開催日のメインレース(11R)を docs/data/upcoming_schedule.json に登録する。
今日以降の日だけ追加・更新。過去の日は触らない。取れなかった日は既存のまま残す。"""
import datetime as dt, json, re, sys, time
import requests
from bs4 import BeautifulSoup

PATH = "docs/data/upcoming_schedule.json"
WD = "月火水木金土日"
JST = dt.timezone(dt.timedelta(hours=9))
GRADE = re.compile(r"（(?:GⅠ|GⅡ|GⅢ|G[123]|L|Jpn[123])）")


def day_url(d):
    return f"https://www.jra.go.jp/keiba/calendar{d.year}/{d.year}/{d.month:02d}/{d.month:02d}{d.day:02d}.html"


def clean_name(cell):
    p = cell.find("p", class_="stakes")
    if p:
        for br in p.find_all("br"):
            br.replace_with("\n")
        segs = [re.sub(r"^第\d+回\s*", "", s.strip()) for s in p.get_text().split("\n") if s.strip()]
        for s in segs:
            if GRADE.search(s):
                return s
        return segs[-1]
    rc = cell.find("p", class_="race_class")
    return rc.get_text(strip=True) if rc else ""


def parse(html):
    """返り値: [{track,race,post_time}]（11R。12RにG格があれば12Rも）"""
    out = []
    for tb in BeautifulSoup(html, "html.parser").find_all("table", class_="basic"):
        cap = tb.find("caption")
        m = re.search(r"\d+回(\D+?)\d+日", cap.get_text(strip=True)) if cap else None
        if not m:
            continue
        track = m.group(1)
        rows = {}
        for tr in tb.find_all("tr"):
            th, name, tm = tr.find("th", class_="num"), tr.find("td", class_="name"), tr.find("td", class_="time")
            if not (th and name and tm):
                continue
            n = re.match(r"\d+", th.get_text(strip=True))
            t = re.match(r"(\d+)時(\d+)分", tm.get_text(strip=True))
            if n and t:
                rows[int(n.group())] = (clean_name(name), f"{int(t.group(1)):02d}:{t.group(2)}")
        for r in (11, 12):
            if r in rows and (r == 11 or GRADE.search(rows[r][0])):
                out.append({"track": track, "race": rows[r][0], "post_time": rows[r][1]})
    return out


def main(today=None, horizon=14):
    today = today or dt.datetime.now(JST).date()
    data = json.load(open(PATH, encoding="utf-8"))
    days = {x["date"]: x for x in data["days"]}
    changed, ok, miss = [], 0, 0
    for i in range(horizon + 1):
        d = today + dt.timedelta(days=i)
        url = day_url(d)
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "keiba-notes schedule check"})
        except Exception as e:
            print("ERR", url, e); miss += 1; continue
        time.sleep(1)
        if r.status_code != 200:
            continue  # 開催なし（403/404）
        r.encoding = r.apparent_encoding
        races = parse(r.text)
        if not races:
            print("EMPTY", url); miss += 1; continue
        ok += 1
        for x in races:
            x["source_url"] = url
        wd = WD[d.weekday()]
        old = days.get(d.isoformat())
        if old:
            wd = old.get("weekday", wd)
        new = {"date": d.isoformat(), "weekday": wd, "races": races}
        if old != new:
            changed.append(d.isoformat())
            days[d.isoformat()] = new
    print(f"fetched_days={ok} changed={changed} problems={miss}")
    if changed:
        data["days"] = [days[k] for k in sorted(days)]
        data["updated_at"] = today.isoformat()
        head = {k: v for k, v in data.items() if k != "days"}
        s = json.dumps(head, ensure_ascii=False, indent=2)[:-2]
        lines = ",\n".join("    " + json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in data["days"])
        open(PATH, "w", encoding="utf-8").write(s + ',\n  "days": [\n' + lines + "\n  ]\n}\n")
    return 1 if (miss and not ok) else 0


if __name__ == "__main__":
    sys.exit(main())
