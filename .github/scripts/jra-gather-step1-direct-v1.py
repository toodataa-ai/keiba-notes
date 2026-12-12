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
 # Decode only the primary official card; keep odds collector decoding unchanged.
 (" raw,soup=load(race['official'])",
  " raw,soup=load_official_card(race['official'])"),
 # 2026-12-06 user-authorized execution-only current going fix; preserve sealed base.
 (r""" require('良' in text(tables[0]) or '稍重' in text(tables[0]) or '重' in text(tables[0]),'official going unavailable')
 m=re.search(r'(?:芝|ダート)\s*(良|稍重|重|不良)',text(tables[0]))
 return data,m.group(1) if m else '未確認',hashlib.sha256(raw).hexdigest()""",
  """ going=extract_official_going(soup,tables[0],race)
 return data,going,hashlib.sha256(raw).hexdigest()"""),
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
def decode_official_card(raw):
 # JRA legacy Shift_JIS/Windows-31J and UTF-8 must not be guessed by bs4
 # (the observed Nakayama response was interpreted as a non-Japanese codec).
 from bs4 import BeautifulSoup
 candidates={}
 for encoding in ('utf-8-sig','cp932','euc_jp'):
  try:decoded=raw.decode(encoding,errors='strict')
  except UnicodeDecodeError:continue
  if '出馬表' in decoded and '発走時刻' in decoded and '天候' in decoded:
   candidates[decoded]=encoding
 require(len(candidates)==1,'official Japanese card encoding missing or ambiguous')
 decoded,encoding=next(iter(candidates.items()))
 return BeautifulSoup(decoded,'html.parser'),encoding

def extract_official_going(soup, table, race):
 # Current race header only. Past-performance table cells are never a source.
 # NFKC handles full-width date, distance, punctuation and race numbers.
 import unicodedata
 def norm(t):return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',t)).strip()
 from bs4 import NavigableString, Tag, Comment
 pieces=[]
 first_number=table.select_one('td.num')
 require(first_number is not None,'official first horse row missing')
 anchor=first_number.find_parent('tr')
 require(anchor is not None,'official first horse row structure')
 # The JRA outer table can contain the current metadata before the actual horse rows.
 # Read only the prefix before the first horse row, excluding all historical runs.
 for x in reversed(list(anchor.previous_elements)):
  if isinstance(x,Comment):continue
  if isinstance(x,NavigableString):
   if x.parent.name not in ('script','style','noscript'):pieces.append(str(x))
  elif isinstance(x,Tag) and x.name=='img':
   # JRA sometimes renders the current race number as an image.
   label=norm(str(x.get('alt','')))
   if re.fullmatch(r'\d+\s*(?:レース|R)',label):pieces.append(label.replace('R','レース'))
 header=norm(' '.join(pieces))
 d=datetime.fromisoformat(race['start_at'])
 day=rf'{d.year}年\s*0?{d.month}月\s*0?{d.day}日'
 meeting=rf'\d+回\s*{re.escape(race["venue"])}\s*\d+日'
 # The dated current-race metadata must precede the race's conditions.
 # The heading or the race-number icon in this same metadata section must identify the race.
 identity=day+r'\s*(?:\([^)]*\))?\s*'+meeting+r'\s*(\d+)\s*レース'
 heading_numbers={int(x) for x in re.findall(identity,header)}
 block_re=day+r'\s*(?:\([^)]*\))?\s*'+meeting+r'\s*発走時刻\s*:?\s*(\d{1,2})時\s*(\d{1,2})分'
 hits=list(re.finditer(block_re,header))
 require(len(hits)==1,'official current race header missing or ambiguous')
 match=hits[0]
 # A changed post time must be reconciled, never silently accepted.
 require((int(match[1]),int(match[2]))==(d.hour,d.minute),'official post time differs from fixed race context')
 block=header[match.end():]
 surface=race['surface']
 require(surface in ('芝','ダート'),'unsupported official surface')
 course=re.findall(r'コース\s*:?\s*([0-9,]+)\s*メートル\s*\(\s*(芝|ダート)',block)
 require(len(course)==1 and (int(course[0][0].replace(',','')),course[0][1])==(race['distance_m'],surface),'official course or distance mismatch')
 condition=block.split('コース',1)[0]
 icon_numbers={int(x) for x in re.findall(r'(?<!\d)(\d{1,2})\s*レース',condition)}
 numbers=heading_numbers|icon_numbers
 require(numbers=={race['race_no']},'official card race number missing or ambiguous')
 require(race['name'].replace(' ','') in condition.replace(' ',''),'official race name mismatch')
 # Only labelled current weather/going in this bounded header qualifies.
 observations=re.findall(r'天候\s*:?\s*(?:晴|曇|小雨|雨|小雪|雪|霧)\s*(芝|ダート)\s*:?\s*(不良|稍重|重|良)(?![好重良])',condition)
 require(len(observations)==1 and observations[0][0]==surface,'official going unavailable or ambiguous')
 return observations[0][1]

def test_official_going():
 from bs4 import BeautifulSoup
 cases=[
  ('中山','ラピスラズリステークス','芝',1200,'良',20,5),
  ('阪神','りんくうステークス','ダート',1200,'不良',11,5),
  ('中京','チャンピオンズカップ','ダート',1800,'重',40,4),
  ('中京','チャンピオンズカップ','ダート',1800,'稍重',40,4)]
 for venue,name,surface,dist,going,minute,meeting in cases:
  race=dict(venue=venue,name=name,surface=surface,distance_m=dist,race_no=11,start_at=f'2026-12-06T15:{minute:02d}:00+09:00')
  heading=f'2026年12月6日（日曜）{meeting}回{venue}2日 11レース'
  html=f'<h1>出馬表{heading}</h1><div>2026年12月6日（日曜） {meeting}回{venue}2日 発走時刻：15時{minute}分</div><ul><li>天候<span>曇</span></li><li>{surface}<span>{going}</span></li></ul><h2>{name}</h2><p>コース：{dist:,}メートル（{surface}・右）</p><table><tr><td class="num">1</td><td>前走 芝 良 ダート 稍重</td></tr></table>'
  def check(markup,ctx):
   soup=BeautifulSoup(markup,'html.parser')
   return extract_official_going(soup,soup.select_one('table'),ctx)
  require(check(html,race)==going,'official going regression: '+venue)
  # Exercise UTF-8 and Windows-31J bytes, including a header inside the outer table.
  wrapped='<table><tr><td>'+html.split('<table>',1)[0]+'</td></tr>'+html.split('<table>',1)[1]
  for codec in ('utf-8','cp932'):
   decoded,detected=decode_official_card(wrapped.encode(codec))
   require(extract_official_going(decoded,decoded.select_one('table'),race)==going,'encoded outer-table header regression: '+venue+' '+codec)
  icon_html=html.replace(heading,heading.replace(' 11レース','')).replace('<h2>', '<img alt="11レース"><h2>')
  require(check(icon_html,race)==going,'official race icon regression: '+venue)
  try:check(icon_html.replace('alt="11レース"','alt="12レース"'),race)
  except RuntimeError:pass
  else:raise RuntimeError('BLOCKER wrong race icon accepted '+venue)
  negatives=[(html,dict(race,race_no=12)),(html,dict(race,venue='東京')),(html,dict(race,start_at=race['start_at'].replace('12-06','12-05'))),(html,dict(race,distance_m=999)),(html,dict(race,surface='芝' if surface=='ダート' else 'ダート')),(html.replace(f'<li>{surface}<span>{going}</span></li>',''),race),(html.replace('天候','過去の天候').replace('過去の天候','未掲載'),race),(html.replace('</ul>',f'<li>天候 曇 {surface} 良</li></ul>'),race)]
  for bad,ctx in negatives:
   try:check(bad,ctx)
   except RuntimeError:continue
   raise RuntimeError('BLOCKER going negative fixture accepted '+venue)
 print('PASS_STEP1_DIRECT_CURRENT_GOING_HEADER_FIXTURES 16 positives 36 negatives (UTF-8/CP932 and outer-table cases)',flush=True)

VENUE_JA={'nakayama':'中山','hanshin':'阪神','chukyo':'中京','tokyo':'東京','kyoto':'京都','kokura':'小倉','niigata':'新潟','fukushima':'福島','sapporo':'札幌','hakodate':'函館'}
def _klass(t):
 for pat,k in (('GIII','G3'),('GⅢ','G3'),('GII','G2'),('GⅡ','G2'),('GI','G1'),('GⅠ','G1'),(' L ','OP'),(' OP ','OP'),('3勝','3勝')):
  if pat in ' '+t+' ':return k
 return 'other'
def fallback_form(race):
 """JRA の出馬表の代わり：docs/data/race_cards/<日付>_<競馬場>[_<R>R].json（オッズなし）。"""
 date=race['slug'][:10];venue=VENUE_JA.get(race['venue'],race['venue'])
 name='%s_%s.json'%(date,venue) if race['race_no']==11 else '%s_%s_%dR.json'%(date,venue,race['race_no'])
 p=Path('docs/data/race_cards')/name
 require(p.exists(),'JRA card 403 and shared price-blind card missing: '+str(p))
 raw=p.read_bytes();card=json.loads(raw)
 require(card.get('date')==date and card.get('race_no')==race['race_no'] and card.get('venue')==venue,'shared card does not match the race')
 require(card.get('price_blind') is True,'shared card is not price-blind')
 data={}
 for h in card['horses']:
  past=[]
  for x in h.get('past') or []:
   t=x.get('excerpt') or '';parts=t.split(' ')
   where=parts[1] if len(parts)>1 else ''
   tm=re.search(r'(\d+:\d+\.\d+)',t)
   past.append(dict(date=x.get('date'),course=where,distance_m=x.get('distance_m'),surface=x.get('surface'),finish=x.get('finish'),
     class_name=_klass(t),time=tm.group(1) if tm else None,
     same_condition=bool(where==venue and x.get('distance_m')==race['distance_m'] and x.get('surface')==race['surface']),
     source_excerpt=('(Sportnavi) '+t)[:260]))
  data[h['number']]=dict(number=h['number'],name=h['name'],jockey='%s %skg'%(h.get('jockey') or '',h.get('weight_kg')),
    weight_kg=h.get('weight_kg'),past=past,source_url=card.get('source_url') or race['official'])
 require(len(data)>=9,'shared card unexpectedly few horses')
 going=None
 try:
  import requests
  sys.path.insert(0,'baba_models_v2');import going_sportnavi
  r=requests.get('https://sports.yahoo.co.jp/keiba/race/denma/'+race['race_code'],timeout=25,headers={'User-Agent':going_sportnavi.UA})
  hdr=going_sportnavi.parse_header(r.text) if r.status_code==200 else None
  if hdr and hdr[0]==date and hdr[1]==race['surface']:going=hdr[3]
 except Exception as exc:print('SPORTNAVI_GOING_FAILED',exc,flush=True)
 if going is None:
  m=re.search(r'(?:芝|ダート)\s*(良|稍重|重|不良)',' '.join(card.get('going_cells') or []))
  going=m.group(1) if m else '未確認'
 print('OFFICIAL_CARD_FALLBACK',p,'going',going,flush=True)
 return data,going,hashlib.sha256(raw).hexdigest()
def load_base():
 test_official_going()
 s=BASE.read_text(encoding='utf-8')
 for old,new in REPLACE:
  require(s.count(old)==1,'base adapter changed: '+old[:60])
  s=s.replace(old,new)
 m=types.ModuleType('jra_gather_step1_direct_base');m.__file__=str(BASE)
 exec(compile(s,str(BASE),'exec'),m.__dict__)
 m.extract_official_going=extract_official_going
 def load_official_card(url):
  raw,_=m.load(url)
  soup,encoding=decode_official_card(raw)
  print('OFFICIAL_CARD_ENCODING_VERIFIED',encoding,flush=True)
  return raw,soup
 m.load_official_card=load_official_card
 jra_form=m.official_form
 def official_form(race):
  # 2026-12-12 ユーザー了承：JRA の出馬表が 403 のときは、オッズ除去済みの共通出馬表
  # （docs/data/race_cards/、Sportnavi由来）と Sportnavi の出馬表見出しの現在の馬場を使う。
  try:return jra_form(race)
  except Exception as exc:
   if '403' not in str(exc):raise
   print('OFFICIAL_CARD_JRA_403_FALLBACK',exc,flush=True)
   return fallback_form(race)
 m.official_form=official_form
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
