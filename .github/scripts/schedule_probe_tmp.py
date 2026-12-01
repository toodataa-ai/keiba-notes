import requests,re
from bs4 import BeautifulSoup
for d in ('1205','1129'):
    u=f'https://www.jra.go.jp/keiba/calendar2026/2026/{d[:2]}/{d}.html'
    r=requests.get(u,timeout=30);r.encoding=r.apparent_encoding
    s=BeautifulSoup(r.text,'html.parser')
    key='ステイヤーズ' if d=='1205' else 'ジャパンカップ'
    t=s.find(string=re.compile(key))
    print('=====',d,bool(t))
    if not t:continue
    n=t.parent
    for _ in range(6):
        if n.parent and n.parent.name not in('body','html'):n=n.parent
    print(n.name,n.get('class'),n.get('id'));print(re.sub(r'\s+',' ',str(n))[:5000])
