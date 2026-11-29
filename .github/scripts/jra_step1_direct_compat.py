#!/usr/bin/env python3
"""STEP1直結経路（2026-11-29 承認B）の読み取り側の対応。

封印済みの正式プログラムはリポジトリ上で書き換えない。直結経路の実行中だけ、
作業コピーに下の置き換えを当てる（無印「－」、評価 C+、11R以外のレース番号）。
置き換え対象がちょうど1か所でなければ停止する。当てた状態はコミットしない。
"""
from pathlib import Path
import sys
HERE='.github/scripts/'
PATCHES={
 'jra-prestart-pipeline-v312.mjs':[
  ("const gradeOK=x=>['A+','A','B+','B','B-','C'].includes(x);",
   "const gradeOK=x=>['A+','A','B+','B','B-','C+','C'].includes(x);")],
 'jra-render-live-v312.py':[
  ("GRADE_CLASSES={'A+':'gAp','A':'gA','B+':'gBp','B':'gB','B-':'gBm','C':'gC'}",
   "GRADE_CLASSES={'A+':'gAp','A':'gA','B+':'gBp','B':'gB','B-':'gBm','C+':'gC','C':'gC'}"),
  ("{'◎':0,'○':1,'▲':2,'△':3,'×':4}[t['mark']]","{'◎':0,'○':1,'▲':2,'△':3,'×':4,'－':5}[t['mark']]"),
  ("{'A+':0,'A':1,'B+':2,'B':3,'B-':4,'C':5}[t['overall_grade']]",
   "{'A+':0,'A':1,'B+':2,'B':3,'B-':4,'C+':5,'C':6}[t['overall_grade']]"),
  ('{h(race["venue"])}11R ','{h(race["venue"])}{race["race_no"]}R ')],
 'jra_v315_horse_layout.py':[
  ("'B-':'g-Bminus','C':'g-C'}","'B-':'g-Bminus','C+':'g-C','C':'g-C'}"),
  ("MARK_ORDER = {'◎':0, '○':1, '▲':2, '△':3, '×':4}","MARK_ORDER = {'◎':0, '○':1, '▲':2, '△':3, '×':4, '－':5}")],
 'jra-render-formal-reader-v315.py':[
  ("GRADE=['A+','A','B+','B','B-','C']","GRADE=['A+','A','B+','B','B-','C+','C']"),
  ("MARK=['◎','○','▲','△','×']","MARK=['◎','○','▲','△','×','－']"),
  ('{e(ctx["venue"])}11R ','{e(ctx["venue"])}{ctx["race_no"]}R ')],
 **{name:[
  (r"([◎○▲△×])\s*(\d+)",r"([◎○▲△×－])\s*(\d+)"),
  ("'B-':('gBm','#4c6129','#d8e7ba'), 'C':('gC','#2a5570','#d1e7f0')}",
   "'B-':('gBm','#4c6129','#d8e7ba'), 'C+':('gC','#2a5570','#d1e7f0'), 'C':('gC','#2a5570','#d1e7f0')}"),
  (r"(A\+|A|B\+|B|B-|C)</span>",r"(A\+|A|B\+|B|B-|C\+|C)</span>")] for name in ('validate-jra-pdf-layout.py','validate-jra-pdf-layout-v312.py')},
}
def apply(root='.'):
 for name,changes in PATCHES.items():
  p=Path(root)/HERE/name;s=p.read_text(encoding='utf-8')
  for old,new in changes:
   if s.count(old)!=1:raise SystemExit(f'BLOCKER step1-direct compat: {name}: expected exactly one {old!r}, found {s.count(old)}')
   s=s.replace(old,new)
  p.write_text(s,encoding='utf-8')
 print('STEP1_DIRECT_COMPAT_APPLIED',sorted(PATCHES))
if __name__=='__main__':apply(sys.argv[1] if len(sys.argv)>1 else '.')
