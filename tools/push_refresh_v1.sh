#!/usr/bin/env bash
# 週次処理の保存。共有の記録 docs/data/derived_refresh_v1.json は git の rebase にかけず、
# 毎回 main の最新版を取り直して、自分の job の分だけ書き戻してから保存する。
# 使い方: tools/push_refresh_v1.sh "コミット文" "job_id1,job_id2" [--top] -- 保存するファイル...
set -euo pipefail
msg=$1; ids=$2; shift 2
top=""; if [ "${1:-}" = "--top" ]; then top="--top"; shift; fi
[ "${1:-}" = "--" ] && shift
LOG=docs/data/derived_refresh_v1.json
mine=$(mktemp)
if [ -e "$LOG" ]; then cp "$LOG" "$mine"; else echo '{"jobs":[]}' > "$mine"; fi
git checkout -q -- "$LOG" 2>/dev/null || rm -f "$LOG"
git add -- "$@"
git diff --cached --quiet || git commit -q -m "$msg"
ok=0
for i in 1 2 3 4 5; do
  git fetch -q origin main
  if git rebase -q --autostash origin/main; then
    python3 tools/merge_refresh_log_v1.py "$mine" "$LOG" "$ids" $top
    logc=0
    git add -- "$LOG"
    if ! git diff --cached --quiet; then git commit -q -m "$msg（更新の記録）"; logc=1; fi
    if [ "$(git rev-list --count origin/main..HEAD)" = 0 ]; then echo 'no change'; ok=1; break; fi
    if git push -q origin HEAD:main; then ok=1; break; fi
    [ "$logc" = 1 ] && git reset -q --hard HEAD~1
  else
    git rebase --abort || true
  fi
  sleep $((i*3))
done
rm -f "$mine"
[ "$ok" = 1 ] || { echo 'push failed'; exit 1; }
