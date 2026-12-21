"""事前記録（combo_live）の失敗を GitHub の Issue で知らせる（理論の印と同じやり方。sim_v2.theory_fail_issue の部品を使う）。
  python3 -m combo_screen_v1.live.fail_issue --stage card|odds|summary --date D --report r.json --outcome success|failure
- 処理そのものが失敗した（outcome が success でない・report が無い）か、report の errors が空でないとき、
  「<日付> 事前記録（combo_live）の失敗」の Issue を立てる（同じ題名があれば立てない）。
- いつも終了コード0。--dry-run は立てる内容を表示するだけ。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from sim_v2.theory_fail_issue import REPO, _api, already_open

STAGE = {"card": "朝の出馬表（オッズなし）", "odds": "朝のオッズ", "summary": "集計"}


def title_for(date: str) -> str:
    return f"{date} 事前記録（combo_live）の失敗"


def decide(stage: str, date: str, outcome: str, report: dict | None, run_url: str | None = None) -> dict | None:
    errs = (report or {}).get("errors") or []
    if outcome == "success" and report is not None and not errs:
        return None
    L = [f"段階：{STAGE.get(stage, stage)}", f"処理の結果：{outcome}" + ("" if report is not None else "（集計の報告ファイルなし）")]
    for e in errs[:30]:
        L.append(f"- {e.get('code')}: {e.get('error')}")
    if len(errs) > 30:
        L.append(f"- ほか {len(errs) - 30} 件")
    if run_url:
        L.append(f"実行の記録：{run_url}")
    L.append("研究のみの記録です。正式の印・買い目・STEP1・STEP2・理論の印には影響しません。")
    return {"title": title_for(date), "body": "\n".join(L), "labels": ["combo-live-fail"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=list(STAGE))
    ap.add_argument("--date", required=True)
    ap.add_argument("--report")
    ap.add_argument("--outcome", default="success")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    rep = None
    if a.report and Path(a.report).exists():
        try:
            rep = json.loads(Path(a.report).read_text(encoding="utf-8"))
        except ValueError:
            rep = None
    run_url = (f'{os.environ["GITHUB_SERVER_URL"]}/{REPO}/actions/runs/{os.environ["GITHUB_RUN_ID"]}'
               if os.environ.get("GITHUB_RUN_ID") and os.environ.get("GITHUB_SERVER_URL") else None)
    it = decide(a.stage, a.date, a.outcome, rep, run_url)
    if it is None:
        print("事前記録：失敗なし"); return 0
    if a.dry_run:
        print(json.dumps({"would_open": it}, ensure_ascii=False, indent=1)); return 0
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    try:
        if not token:
            print(f"::warning::GH_TOKEN が無いため Issue を立てられない：{it['title']}"); return 0
        if already_open(it["title"], token):
            print(f"同じ日の Issue があるので立てない：{it['title']}"); return 0
        r = _api("POST", "/issues", token, it)
        print("Issue を立てた：", r.get("html_url"))
    except Exception as e:     # Issue が立てられなくても止めない
        print(f"::warning::Issue を立てられない：{e!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
