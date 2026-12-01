import requests,re
from bs4 import BeautifulSoup
for d in ('1205','1204','1129'):
    u=f'https://www.jra.go.jp/keiba/calendar2026/2026/{d[:2] if d[0]=="1" and len(d)==4 and d[:2]!="11" else d[:2]}/{d}.html'
    u=f'https://www.jra.go.jp/keiba/calendar2026/2026/{d[:2]}/{d}.html'
    r=requests.get(u,timeout=30,headers={'User-Agent':'keiba-notes research (schedule check)'});r.encoding=r.apparent_encoding
    print('=====',u,r.status_code,len(r.text))
    if r.status_code!=200:continue
    s=BeautifulSoup(r.text,'html.parser')
    print('TITLE',s.title.get_text(strip=True) if s.title else None)
    hits=[t for t in s.find_all(string=re.compile(r'11R|11\s*レース'))]
    print('hits',len(hits))
    for t in hits[:3]:
        n=t.parent
        for _ in range(3):
            if n.parent:n=n.parent
        print('--- container',n.name,n.get('class'));print(str(n)[:1800])
    if not hits:print(s.get_text(' ',strip=True)[:800])
