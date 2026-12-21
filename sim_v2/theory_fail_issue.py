"""理論の印の計算失敗を GitHub の Issue で知らせる（2026-12-20 の scipy 不足を受けて追加）。

- `--preflight`：補助データの作成の最初に、理論の印に要る部品（theory_eval_v1.live → market_residual_v1.model → scipy など）が読めるか確かめる。
- 既定：補助データ（docs/data/step1_factors/<日付>_*.json）に theory_note がある＝理論の印を空にする経路に入った日を探す。
どちらも、失敗があれば「<日付> 理論の印の計算失敗」の Issue を立てる（同じ日の同じ題名がすでにあれば立てない）。
**いつも終了コード0**：Issue を立てても立てられなくても、ほかの補正と予想の流れは止めない。
`--dry-run`：Issue を立てずに、立てる内容を JSON で出す（テスト・確認用）。
"""
from __future__ import annotations
import argparse, importlib, json, os, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = os.environ.get("GITHUB_REPOSITORY", "toodataa-ai/keiba-notes")
REQUIRED = ("numpy", "scipy", "theory_eval_v1.live")


def preflight(modules=REQUIRED) -> str | None:
    """部品が読めなければ、最初のエラーを1行で返す"""
    for m in modules:
        try:
            importlib.import_module(m)
        except Exception as e:     # ModuleNotFoundError ほか、読み込み時の失敗すべて
            return f"{m} を読めない: {e!r}"
    return None


def failures(out_dir: Path, dates: list[str]) -> list[dict]:
    out = []
    for d in dates:
        for f in sorted(Path(out_dir).glob(f"{d}_*.json")):
            try:
                x = json.loads(f.read_text(encoding="utf-8"))
            except Exception as e:
                out.append({"date": d, "file": f.name, "race": "?", "error": f"補助データを読めない: {e!r}"}); continue
            if x.get("theory_note"):
                out.append({"date": d, "file": f.name, "race": f'{x.get("venue", "?")} {x.get("race_no", 11)}R {x.get("race_name") or ""}'.strip(),
                            "error": str(x["theory_note"]).splitlines()[0]})
    return out


def title_for(date: str) -> str:
    return f"{date} 理論の印の計算失敗"


def issue_body(date: str, fails: list[dict], pre: str | None, run_url: str | None = None) -> str:
    first = (pre or (fails[0]["error"] if fails else "")).splitlines()[0]
    lines = [f"補助データの作成（step1-factors-v1）で、{date} の理論の印が計算できませんでした（自動で立てた Issue）。", "",
             f"**エラーの1行目**：`{first}`", "", "**対象のレース**："]
    lines += [f"- {x['race']}（`docs/data/step1_factors/{x['file']}`）" for x in fails] or ["- （補助データを作る前の部品の確認で失敗。対象はこの日の全レース）"]
    lines += ["", "**影響**：理論の倍率は1.0になり、この日の予想は**理論の印なし**で作られます（調教師・上がり・距離帯の補正と予想の流れは止めていません）。",
              "成績の集計では、予想自身の記録で `pre_theory_fallback` に分かれます（印入りに数えない）。",
              "", "**直し方の例**：部品の不足なら `.github/workflows/step1-factors-v1.yml` の pip install に足し、補助データの作成を手動で起動し直す。発走前に間に合えば、予想を印入りで作り直せます（発走前に保存した一番新しい版が正式）。"]
    if run_url:
        lines += ["", f"実行の記録：{run_url}"]
    return "\n".join(lines)


def _api(method: str, path: str, token: str, data: dict | None = None):
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}{path}", method=method,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "step1-factors-theory-check"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def already_open(title: str, token: str) -> bool:
    """同じ題名の Issue（開いている・閉じたものとも）が直近にあれば True"""
    for page in (1, 2, 3):
        xs = _api("GET", f"/issues?state=all&per_page=100&page={page}", token) or []
        if any(x.get("title") == title for x in xs):
            return True
        if len(xs) < 100:
            break
    return False


def decide(date: str, fails: list[dict], pre: str | None, run_url: str | None = None) -> dict | None:
    if not fails and not pre:
        return None
    return {"title": title_for(date), "body": issue_body(date, fails, pre, run_url), "labels": ["theory-fail"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dates", required=True)
    ap.add_argument("--out-dir", default=str(ROOT / "docs/data/step1_factors"))
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    dates = [d.strip() for d in a.dates.split(",") if d.strip()]
    pre = preflight() if a.preflight else None
    fails = [] if a.preflight else failures(Path(a.out_dir), dates)
    run_url = (f'{os.environ["GITHUB_SERVER_URL"]}/{REPO}/actions/runs/{os.environ["GITHUB_RUN_ID"]}'
               if os.environ.get("GITHUB_RUN_ID") and os.environ.get("GITHUB_SERVER_URL") else None)
    if a.preflight and pre:
        print(f"::warning::理論の印の部品が足りない：{pre}（補助データの作成は続ける。理論の倍率は1.0になる）")
    issues = [x for x in (decide(d, [f for f in fails if f["date"] == d], pre, run_url) for d in dates) if x]
    if not issues:
        print("理論の印：失敗なし" if not a.preflight else "理論の印の部品：すべて読める")
        return 0
    if a.dry_run:
        print(json.dumps({"would_open": issues}, ensure_ascii=False, indent=1))
        return 0
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    for it in issues:
        try:
            if not token:
                print(f"::warning::GH_TOKEN が無いため Issue を立てられない：{it['title']}"); continue
            if already_open(it["title"], token):
                print(f"同じ日の Issue があるので立てない：{it['title']}"); continue
            r = _api("POST", "/issues", token, it)
            print("Issue を立てた：", r.get("html_url"))
        except Exception as e:     # Issue が立てられなくても流れは止めない
            print(f"::warning::Issue を立てられない：{e!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
