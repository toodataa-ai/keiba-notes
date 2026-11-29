#!/usr/bin/env python3
"""STEP1直結の入力作成（2026-11-29 承認B）。

保存済みの正式STEP1（e2e_validation/step1/）の勝率・印・能力評価をそのまま v3.13 の
入力に引き渡す。出馬表の確認と実オッズの取得は、既存の正式処理（jra-gather-live-v314-formal-only.py）
をそのまま使い、下の置き換えだけを読み込み時に当てる。STEP1ファイルは読むだけ。
"""
import argparse,hashlib,json,math,re,sys,types
from datetime import datetime
from pathlib import Path
HERE=Path(__file__).resolve().parent
BASE=HERE/'jra-gather-live-v314-formal-only.py'
UNMARKED='－'
MARKS=('◎','○','▲','△','×',UNMARKED)
GRADES=('A+','A','B+','B','B-','C+','C')
REPLACE=[
 # 勝率: 評価と印からの再計算をやめ、保存値を使う
 (""" vals=[gradew[h['overall_grade']]*markw[h['mark']] for h in scored]
 total=sum(vals)
 for h,w in zip(scored,vals):h['win_probability']=w/total
 fixed_at=now()""",
  """ for h in scored:h['win_probability']=old[h['horse_number']]['win_prob']
 fixed_at=STEP1_FIXED_AT"""),
 # 候補順: ◎○▲△×の順、そのあと無印。同じ印の中は保存した勝率の高い順
 (""" rank=sorted(scored,key=lambda h:({'◎':0,'○':1,'▲':2,'△':3,'×':4}[h['mark']],-gradew[h['overall_grade']],h['horse_number']))""",
  """ rank=sorted(scored,key=lambda h:({'◎':0,'○':1,'▲':2,'△':3,'×':4,'－':5}[h['mark']],-h['win_probability'],h['horse_number']))"""),
 ("official_going=going,going_observed_at=fixed_at","official_going=going,going_observed_at=plan_at"),
 ("probability_method='uncalibrated published frozen overall grade × immutable mark hierarchy normalized; zero market involvement',",
  "probability_method=PROBABILITY_METHOD,source_step1_sha256=STEP1_SHA,"),
 ("input_source='Official JRA form and pre-market frozen mark research; independently scraped current Sportnavi JRA middle odds; records are not calibrated')",
  "input_source='Saved price-blind formal STEP1 passed through unchanged (step1-direct-v1); official JRA form; independently scraped current Sportnavi JRA odds; not calibrated')"),
]
def require(ok,msg):
 if not ok:raise RuntimeError('BLOCKER step1-direct: '+msg)
def load_base():
 s=BASE.read_text(encoding='utf-8')
 for old,new in REPLACE:
  require(s.count(old)==1,'base adapter changed: '+old[:60])
  s=s.replace(old,new)
 m=types.ModuleType('jra_gather_step1_direct_base');m.__file__=str(BASE)
 exec(compile(s,str(BASE),'exec'),m.__dict__)
 original=m.rating_for
 def rating_for(p,prev,grade):
  # 9軸の評価は従来と同じ作り方。9番目（基礎能力）は保存した総合評価をそのまま使う
  grades,cp,good=original(p,prev,'C' if grade=='C+' else grade)
  grades[8]=grade
  return grades,cp,good
 m.rating_for=rating_for
 return m
def load_request(path,now=None):
 p=Path(path)
 require(p.as_posix().startswith('.github/requests/jra-step1-direct-v1/') and '..' not in p.parts,'unsafe request path')
 req=json.loads(p.read_text(encoding='utf-8'));race=req['race']
 sp=Path(req['step1_path'])
 require(sp.as_posix().startswith('e2e_validation/step1/') and '..' not in sp.parts,'unsafe STEP1 path')
 raw=sp.read_bytes();sha=hashlib.sha256(raw).hexdigest()
 require(sha==req['step1_sha256'],'saved STEP1 content differs from the pinned SHA256')
 d=json.loads(raw);c=d['race_context']
 require(d['stage']=='STEP1_FINAL_FIXED' and d['no_market_inputs_in_step1'] is True,'STEP1 is not a final price-blind record')
 require(d['race_id']==race['slug'] and re.fullmatch(r'20\d\d-\d\d-\d\d-[a-z0-9-]+',race['slug']),'race id mismatch')
 surface={'turf':'芝','dirt':'ダート','芝':'芝','ダート':'ダート'}[c['surface']]
 require((c['venue'],c['race_no'],c['distance_m'],c['start_at'],surface,c['date'])==
         (race['venue'],race['race_no'],race['distance_m'],race['start_at'],race['surface'],race['slug'][:10]),'race context mismatch')
 require(1<=race['race_no']<=12,'race number')
 code=race['race_code']
 require(re.fullmatch(r'\d{10}',code) and int(code[-2:])==race['race_no'],'odds race code mismatch')
 require(race['official'].startswith('https://www.jra.go.jp/JRADB/accessD.html?CNAME=pw01dde'),'official JRA card URL required')
 start=datetime.fromisoformat(race['start_at']);fixed=datetime.fromisoformat(d['fixed_at'])
 now=now or datetime.now(start.tzinfo)
 require(fixed<start and fixed<=now<start,'STEP1 must be fixed before now, and now before post')
 horses=[]
 for r in d['runners']:
  mark=r['mark'] if r['mark'] is not None else UNMARKED
  require(mark in MARKS and r['overall_grade'] in GRADES,'unsupported mark or grade: horse %s'%r['horse_number'])
  require(isinstance(r['win_prob'],(int,float)) and 0<r['win_prob']<1,'invalid saved win probability')
  note=str(r.get('step1_reason') or r.get('reason') or '')
  require(len(note)>=8,'missing horse-specific reason')
  horses.append(dict(number=r['horse_number'],name=r['horse_name'],weight_kg=r['weight_kg'],mark=mark,
    overall_grade=r['overall_grade'],judgement=note.rstrip('。'),win_prob=r['win_prob']))
 require(all(sum(h['mark']==m for h in horses)==1 for m in '◎○▲'),'unique ◎○▲ required')
 require(len({h['number'] for h in horses})==len(horses)>=9,'full field required')
 require(math.isclose(sum(h['win_prob'] for h in horses),1,abs_tol=1e-9),'saved win probabilities do not sum to 1')
 return req,race,d,sha,{'id':race['slug'],'horses':horses}
def run(path,base=None):
 req,race,d,sha,preview=load_request(path)
 registry=json.loads(Path('docs/data/races.json').read_text(encoding='utf-8'))
 require(not any(x['id']==race['slug'] for x in registry['races']),'race already published')
 m=base or load_base()
 m.DATE=race['slug'][:10];m.PREVIEW=Path(req['step1_path']);m.RACES=[race]
 m.STEP1_FIXED_AT=d['fixed_at'];m.STEP1_SHA=sha
 m.PROBABILITY_METHOD='saved formal STEP1 win_prob passed through unchanged (shared procedure); uncalibrated; zero market involvement'
 out=m.build(race,preview)
 require(hashlib.sha256(Path(req['step1_path']).read_bytes()).hexdigest()==sha,'STEP1 changed during run')
 return out
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--request',required=True);ap.add_argument('--validate-only',action='store_true')
 a=ap.parse_args()
 try:
  if a.validate_only:
   load_base();r=load_request(a.request);print('STEP1_DIRECT_REQUEST_OK',r[1]['slug'],len(r[4]['horses']))
  else:print('STEP1_DIRECT_INPUT',run(a.request)[0])
 except Exception as exc:
  print('JRA_STEP1_DIRECT_BLOCKER:',exc,file=sys.stderr);sys.exit(1)
