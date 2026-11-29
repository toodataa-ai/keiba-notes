#!/usr/bin/env bash
# STEP1直結の正式処理（2026-11-29 承認B）。1レース分: v3.13 固定 → 公開 → v3.15 購入 → 公開。
# 手順は jra-generic-formal-only-v314 と jra-prerace-formal-3action-formal-only-v315 の流れに合わせる。
# 使い方: jra-step1-direct-run-v1.sh <request.json> <publish|dry>
#   dry は同じ処理を最後まで行うが、push しない（公開されない）。
set -euo pipefail
REQ="$1"; MODE="$2"
[[ "$MODE" == publish || "$MODE" == dry ]] || { echo '::error::mode';exit 1; }
RUN="${GITHUB_RUN_ID:?}"; ATT="${GITHUB_RUN_ATTEMPT:?}"
S=.github/scripts
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'

compat_on(){ python3 $S/jra_step1_direct_compat.py .; }
compat_off(){ python3 - <<'PY'
import subprocess,sys
sys.path.insert(0,'.github/scripts')
from jra_step1_direct_compat import PATCHES
subprocess.run(['git','checkout','--',*['.github/scripts/'+n for n in PATCHES]],check=True)
PY
}
push_main(){
  if [[ "$MODE" == dry ]]; then echo "DRY_RUN: not pushed: $(git log -1 --format=%s)"; return 0; fi
  for i in 1 2 3 4 5; do
    git fetch --no-tags origin main
    if ! git rebase origin/main; then git rebase --abort || true; echo '::error::Unmergeable concurrent publication; no force push'; return 1; fi
    if git push origin HEAD:main; then return 0; fi
    sleep 5
  done
  echo '::error::push retries exhausted'; return 1
}
verify_public(){
  [[ "$MODE" == dry ]] && return 0
  for i in $(seq 1 32); do
    ok=1
    for f in "$@"; do
      if ! curl -LfsS --max-time 20 "https://toodataa-ai.github.io/keiba-notes/${f#docs/}" -o /tmp/s1d-public || ! cmp -s "$f" /tmp/s1d-public; then ok=0; break; fi
    done
    [[ "$ok" == 1 ]] && { echo "PUBLIC_VERIFIED $*"; return 0; }
    sleep 12
  done
  echo '::warning::public HTTP not yet matching (files are committed)'; return 0
}

# --- 事前確認（無変更の正式プログラムで） ---
python3 $S/jra-gather-step1-direct-v1.py --request "$REQ" --validate-only
node $S/validate-jra-v313-current-e2e-v1.mjs
node $S/test-jra-balanced-v311.mjs
node $S/test-jra-purchase-audit-v312.mjs
node $S/test-jra-v313-formal-real.mjs
node $S/test-jra-portfolio-v311.mjs
node $S/test-jra-strategy-v39.mjs
node $S/test-jra-three-command-v1.mjs
node $S/test-jra-ticket-notation-v1.mjs
node $S/test-jra-exacta-wheel-comparison-v1.mjs
node $S/test-jra-three-plus-ana-v1.mjs

RACE_ID=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['race']['slug'])" "$REQ")
INPUT="e2e_validation/inputs/v313/$RACE_ID.json"
REPAIRED="e2e_validation/inputs/v313-recovered/${RACE_ID}-run${RUN}.json"
EVIDENCE="e2e_validation/quote-evidence/${RACE_ID}/v313-repair-run${RUN}"
SNAP="e2e_validation/snapshots/$RACE_ID/v3.13-run${RUN}-attempt${ATT}.json"
PRED="e2e_validation/predictions/$RACE_ID/v3.13-run${RUN}-attempt${ATT}.json"
REPORT="docs/reports/$RACE_ID.html"; PDF="docs/pdfs/$RACE_ID.pdf"
SETR="docs/data/jra-set-preference/$RACE_ID.json"
for f in "$SNAP" "$PRED" "$REPORT" "$PDF" "$INPUT"; do [[ ! -e "$f" ]] || { echo "::error::output exists $f"; exit 1; }; done

# --- v3.13: 入力 → オッズ → 固定 → 公開 ---
python3 $S/jra-gather-step1-direct-v1.py --request "$REQ"
python3 $S/jra-odds-full-refresh-v313-exec.py --refresh-all --input "$INPUT" --output "$REPAIRED" --evidence-dir "$EVIDENCE" --max-capture-spread-seconds 180
python3 $S/jra-check-fresh-quotes-v313-exec.py --input "$REPAIRED" --fresh-seconds 600 --max-spread-seconds 180
compat_on
node $S/jra-prestart-pipeline-v313.mjs --input "$REPAIRED" --output "$SNAP"
python3 - "$SNAP" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]));d['stage']='formal_prestart';d['proof_commit']='a'*40
json.dump(d,open('/tmp/s1d-layout.json','w'),ensure_ascii=False)
PY
OK=0
for ROWS in 14:12:14:6 12:10:14:6 10:9:14:6 10:8:14:6 10:7:14:6 8:5:10:4 6:4:8:3 4:3:6:2 2:2:4:1 1:1:2:1; do
  IFS=: read -r A B C D <<< "$ROWS"
  export JRA_SELECTED_ROWS_PER_PAGE=$A JRA_REJECTED_ROWS_PER_PAGE=$B JRA_AUDIT_ROWS_PER_PAGE=$C JRA_COVER_BETS_PER_TYPE=$D
  if python3 $S/jra-render-live-v313.py /tmp/s1d-layout.json "$REPORT" &&
     python3 $S/jra-pdf-presentation-overlay-v2.py "$REPORT" --prediction /tmp/s1d-layout.json &&
     python3 -m weasyprint "$REPORT" /tmp/s1d-layout.pdf &&
     python3 $S/validate-jra-pdf-content-v313.py --html "$REPORT" --pdf /tmp/s1d-layout.pdf --prediction /tmp/s1d-layout.json; then OK=1; break; fi
done
[[ $OK == 1 ]] || { echo '::error::PDF audit failed in all densities'; exit 1; }
python3 $S/jra-check-fresh-quotes-v313-exec.py --input "$REPAIRED" --fresh-seconds 600 --max-spread-seconds 180
compat_off
rm -f "$REPORT"
git add -- "$INPUT" "$SNAP" "$REPAIRED" "e2e_validation/quote-evidence/$RACE_ID"
git commit -m "Freeze step1-direct v3.13 prestart market evidence $RACE_ID"
push_main
PROOF=$(git rev-parse HEAD)
compat_on
node $S/jra-prestart-pipeline-v313.mjs --seal "$SNAP" --proof-commit "$PROOF" --output "$PRED"
node $S/validate-jra-portfolio-v313.mjs "$PRED"
node $S/jra-set-preference-v1.mjs --input "$PRED" --output "$SETR"
python3 $S/jra-render-live-v313.py "$PRED" "$REPORT"
python3 $S/jra-pdf-presentation-overlay-v2.py "$REPORT" --prediction "$PRED"
python3 -m weasyprint "$REPORT" "$PDF"
python3 $S/validate-jra-pdf-content-v313.py --html "$REPORT" --pdf "$PDF" --prediction "$PRED"
python3 $S/jra-publish-live-v313.py "$PRED"
compat_off
git add -- "$PRED" "$REPORT" "$PDF" "$SETR" docs/data/races.json
git commit -m "Publish step1-direct v3.13 JRA prediction $RACE_ID"
push_main
echo "V313_PUBLISHED $RACE_ID"

# --- v3.15: 購入操作 → 固定 → 公開（直前に取ったオッズを使う） ---
LABEL="v3.15-run${RUN}-attempt${ATT}"
SNAP15="e2e_validation/snapshots/$RACE_ID/$LABEL.json"
PRED15="e2e_validation/predictions/$RACE_ID/$LABEL-sealed.json"
REPORT15="docs/reports/$RACE_ID-$LABEL-v315.html"; PDF15="docs/pdfs/$RACE_ID-$LABEL-v315.pdf"
MAN="docs/data/jra-v315-revision-manifest-$RACE_ID-$LABEL.json"
node $S/jra-build-formal-3action-v315.mjs --source "$PRED" --output "$SNAP15"
git add -- "$SNAP15"
git commit -m "Freeze step1-direct v3.15 purchase recommendation $RACE_ID"
push_main
PROOF15=$(git rev-parse HEAD)
python3 - "$SNAP15" "$PRED15" "$PROOF15" <<'PY'
import json,sys
from datetime import datetime,timezone
from pathlib import Path
a,b,proof=sys.argv[1:]
p=json.loads(Path(a).read_text())
assert p['status']=='pending_git_proof' and p['proof_commit'] is None
assert datetime.now(timezone.utc)<datetime.fromisoformat(p['race_context']['start_at'])
p['status']='formal_prestart';p['proof_commit']=proof
Path(b).write_text(json.dumps(p,ensure_ascii=False,indent=2)+'\n')
PY
compat_on
python3 $S/jra-render-formal-reader-v315.py --plan "$PRED15" --source "$PRED" --html "$REPORT15" --pdf "$PDF15"
python3 $S/jra-v315-value-column-v1.py --plan "$PRED15" --source "$PRED" --html-input "$REPORT15" --pdf-input "$PDF15" \
  --html-output "${REPORT15%.html}-value-preflight.html" --pdf-output "${PDF15%.pdf}-value-preflight.pdf"
mv -- "${REPORT15%.html}-value-preflight.html" "$REPORT15"; mv -- "${PDF15%.pdf}-value-preflight.pdf" "$PDF15"
python3 $S/validate-jra-pdf-layout.py --html "$REPORT15" --pdf "$PDF15" --policy docs/data/jra_pdf_layout_policy_v1.json
python3 $S/jra-promote-formal-3action-v315.py "$PRED15" "$PRED" "$REPORT15" "$PDF15" "$MAN"
compat_off
git add -- "$PRED15" "$REPORT15" "$PDF15" "$MAN" docs/data/races.json docs/data/jra_publication_revision_log.json
git commit -m "Publish step1-direct v3.15 purchase and full A4 $RACE_ID"
push_main
echo "V315_PUBLISHED $RACE_ID"
verify_public docs/data/races.json "$REPORT15" "$PDF15"
