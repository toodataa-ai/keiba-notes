#!/usr/bin/env python3
"""C08 の発走前の判定（実際に買えたオッズでの記録）。研究のみ。定義：weekend_v1/C08_RECORD.md
  python3 -m weekend_v1.c08_live [--commit] [--max-minutes 340]
- 候補：今週末の一覧（docs/data/weekend_v1.json）で C08 に当てはまる馬（金曜、遅れたときは土曜の朝に公開）。
- 判定の時刻：各レースの発走 30分前〜10分前の間で、最初に取れた単勝オッズ（スポーツナビ）。人気はそのオッズの順位
  （同じオッズは馬番の小さい方が上。record.run_odds と同じ）。C08 ＝ 10番人気以下 × 単勝20〜50倍。
- 10分前までに取れなかったレースは「欠測」として残す（後から取り直さない）。
- 記録は docs/data/c08_live/<日付>.json に、レースごとに1回だけ書き足す（書き換えない）。--commit なら書くたびに commit・push
  （commit の時刻がレース前に公開した証拠）。
- 1回の実行で、その日の残りのレースを全部見る（GitHub の定時の遅れに備え、朝から最終レースまで動き続ける）。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from combo_screen_v1.live import record as R          # noqa: E402

PAGE = ROOT / "docs/data/weekend_v1.json"
OUT = ROOT / "docs/data/c08_live"
JST = timezone(timedelta(hours=9))
OPEN_MIN, CLOSE_MIN = 30, 10                           # 発走30分前から10分前まで


def candidates(page: dict, day: str) -> list[dict]:
    """その日の、C08 の候補がいるレース"""
    out = []
    for d in page.get("days", []):
        if d["date"] != day:
            continue
        for r in d["races"]:
            if r.get("status") != "ok":
                continue
            hs = [{"no": h["no"], "name": h.get("name")} for h in r.get("horses", []) if any(x["id"] == "C08" for x in h["hits"])]
            if hs:
                out.append({"code": r["code"], "venue": r.get("venue"), "race_no": r.get("race_no"), "race_name": r.get("race_name"),
                            "start_at": r["start_at"], "cands": hs})
    return out


def status(race: dict, now: datetime) -> str:
    s = datetime.fromisoformat(race["start_at"])
    if now >= s - timedelta(minutes=CLOSE_MIN):
        return "missed"
    if now >= s - timedelta(minutes=OPEN_MIN):
        return "due"
    return "wait"


def judge(race: dict, odds: dict, now: datetime) -> dict:
    hs = []
    for c in race["cands"]:
        o = odds.get(c["no"]) or {}
        w, p = o.get("win_odds"), o.get("pop")
        hs.append({**c, "win_odds": w, "pop": p, "match": bool(w is not None and "C08" in R.odds_match(["C08"], w, p)),
                   "missing": None if w is not None else "単勝オッズなし（取消・除外など）"})
    return {**{k: race[k] for k in ("code", "venue", "race_no", "race_name", "start_at")}, "status": "ok",
            "odds_at": now.isoformat(timespec="seconds"), "field_odds_n": len(odds), "horses": hs}


def missed(race: dict, now: datetime) -> dict:
    return {**{k: race[k] for k in ("code", "venue", "race_no", "race_name", "start_at")}, "status": "欠測",
            "noted_at": now.isoformat(timespec="seconds"), "why": "発走10分前までにオッズを取れなかった",
            "horses": [{**c, "win_odds": None, "pop": None, "match": None} for c in race["cands"]]}


def add_once(day: str, rec: dict) -> bool:
    """その日のファイルに、まだ無いレースだけ書き足す"""
    p = OUT / f"{day}.json"
    cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"schema": "c08_live_v1", "date": day,
                                                                         "rule": "weekend_v1/C08_RECORD.md", "races": {}}
    if rec["code"] in cur["races"]:
        return False
    cur["races"][rec["code"]] = rec
    OUT.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cur, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return True


def git(*a) -> int:
    return subprocess.run(["git", *a], cwd=ROOT).returncode


def publish(msg: str) -> None:
    git("add", str(OUT))
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
        return
    git("commit", "-q", "-m", msg)
    for i in range(5):
        if git("pull", "-q", "--rebase", "origin", "main") == 0 and git("push", "-q", "origin", "HEAD:main") == 0:
            return
        time.sleep(5 * (i + 1))
    raise RuntimeError("push に失敗")


def step(page: dict, day: str, now: datetime, get) -> list[str]:
    """1回分：取りに行くべきレースを処理。書いたレースのコードを返す"""
    p = OUT / f"{day}.json"
    done = set(json.loads(p.read_text(encoding="utf-8"))["races"]) if p.exists() else set()
    wrote = []
    for r in candidates(page, day):
        if r["code"] in done:
            continue
        st = status(r, now)
        if st == "wait":
            continue
        if st == "due":
            from weekend_v1.friday import pre_odds
            odds = pre_odds(get, r["code"])
            if odds is None:
                continue                                    # まだ読めない：次の回にもう一度（10分前まで）
            rec = judge(r, odds, now)
        else:
            rec = missed(r, now)
        if add_once(day, rec):
            wrote.append(r["code"])
    return wrote


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--max-minutes", type=float, default=340)
    ap.add_argument("--interval", type=float, default=60)
    ap.add_argument("--date", default=None)
    a = ap.parse_args(argv)
    t0 = time.time()
    get = R.Getter()
    while True:
        now = R.now_utc()
        day = a.date or now.astimezone(JST).date().isoformat()
        if a.commit:
            git("pull", "-q", "--rebase", "origin", "main")
        page = json.loads(PAGE.read_text(encoding="utf-8")) if PAGE.exists() else {}
        races = candidates(page, day)
        if not races:
            print(f"{day}: C08 の候補がいるレースなし（開催なし・一覧まだ）")
            return 0
        wrote = step(page, day, now, get)
        if wrote:
            print(now.isoformat(timespec="seconds"), "書いた", wrote)
            if a.commit:
                publish(f"C08 発走前の判定：{day} " + " ".join(wrote))
        p = OUT / f"{day}.json"
        done = set(json.loads(p.read_text(encoding="utf-8"))["races"]) if p.exists() else set()
        left = [r for r in races if r["code"] not in done]
        if not left:
            print(f"{day}: 全レース済み（{len(races)}）")
            return 0
        if time.time() - t0 > a.max_minutes * 60:
            print(f"時間切れ。残り {len(left)} レースは次の実行へ")
            return 0
        time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
