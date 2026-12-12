"""JRA の馬場ページが取れないとき（2026-12-08〜 403）の代わり：その日の開催場と朝の馬場状態を
Sportnavi の出馬表の見出し（「芝・右 1800m 天気： 曇 馬場： 良」）から読む。含水率は取れない（None）。

- 開催場：claude_track/inputs/<日付>-<場>-11/ にある出馬表（Claude用、オッズなし）から。
- 朝の馬場：その日の 1R〜12R の出馬表の見出しを順に読み、芝・ダートそれぞれ最初に見つかった馬場状態。
  （Sportnavi の見出しは JRA の発表中の馬場状態。朝のうちは朝の発表と同じ）
"""
from __future__ import annotations
import glob, json, re, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DENMA = 'https://sports.yahoo.co.jp/keiba/race/denma/{code}'
UA = 'keiba-notes claude-track research/1.0 (low rate, research only; contact: github.com/toodataa-ai/keiba-notes)'
VCODE = {'01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京', '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉'}
CNAME_RE = re.compile(r'pw01dde\d{2}(\d{2})(\d{4})(\d{2})(\d{2})\d{2}\d{8}')
HEAD_RE = re.compile(r'(\d{4})年(\d{1,2})月(\d{1,2})日（.）\s*\d+回\S+?\d+日\s*\d{1,2}:\d{2}発走\s*.+?\s+(芝|ダート|障害)\S*\s+[\d,]+m\s+天気：\s*(\S+)\s+馬場：\s*(良|稍重|重|不良)')


def venues_today(day: str) -> dict:
    """{'中山': '26060503'（YY+場+回+日目）}"""
    out = {}
    for d in sorted(glob.glob(str(ROOT / 'claude_track/inputs' / f'{day}-*-11'))):
        fs = sorted(glob.glob(d + '/*.json'))
        if not fs:
            continue
        c = json.loads(Path(fs[-1]).read_text(encoding='utf-8'))
        m = CNAME_RE.search(c.get('source_cname') or '')
        if m and c.get('date') == day:
            v, y, kai, nichi = m.groups()
            out[VCODE[v]] = y[2:] + v + kai + nichi
    return out


def parse_header(html: str):
    """-> (date, surface, weather, going) or None"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, 'html.parser')
    for b in soup(['script', 'style', 'noscript']):
        b.decompose()
    t = re.sub(r'\s+', ' ', soup.get_text(' ', strip=True))
    m = HEAD_RE.search(t)
    if not m:
        return None
    return '%04d-%02d-%02d' % (int(m.group(1)), int(m.group(2)), int(m.group(3))), m.group(4), m.group(5), m.group(6)


def going_page(venue: str, day: str, session=None, delay: float = 2.0):
    """JRA の parse_going_page と同じ形（含水率は None）。取れなければ None。"""
    import requests
    base = venues_today(day).get(venue)
    if not base:
        return None
    s = session or requests.Session(); s.headers['User-Agent'] = UA
    got, weather, used = {}, None, []
    for r in range(1, 13):
        time.sleep(delay)
        try:
            resp = s.get(DENMA.format(code=f'{base}{r:02d}'), timeout=30)
        except Exception:
            continue
        if resp.status_code != 200:
            continue
        h = parse_header(resp.text)
        if not h or h[0] != day:
            continue
        d_, surf, wx, g = h
        weather = weather or wx
        if surf in ('芝', 'ダート') and surf not in got:
            got[surf] = g; used.append(f'{r}R {surf} {g}')
        if len(got) == 2:
            break
    if not got:
        return None
    return {'venue': venue, 'date': day, 'turf_going': got.get('芝') or got.get('ダート'), 'dirt_going': got.get('ダート') or got.get('芝'),
            'weather': weather, 'moist_turf_goal': None, 'moist_turf_4c': None, 'moist_dirt_goal': None, 'moist_dirt_4c': None,
            'source': 'Sportnavi race card headers (JRA going page returned 403)', 'source_races': used,
            'note': '含水率は取得できず（未使用＝欠測としてモデルに渡す）。' + ('' if len(got) == 2 else '片方の芝/ダートの馬場が見つからず、もう一方で代用。')}
