# -*- coding: utf-8 -*-
import json, os, re, urllib.request
from bs4 import BeautifulSoup
UA={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64)','Referer':'https://www.wjx.cn/vj/O0GHQPu.aspx'}
html=open('data/evals/wjx_raw.html',encoding='utf-8').read()
soup=BeautifulSoup(html,'lxml')
os.makedirs('data/thumbs',exist_ok=True)
ok=fail=0
for img in soup.find_all('img'):
    src=img.get('src') or ''
    if not src.startswith('//'): continue
    rel=(img.get('rel') or ['x'])[0]
    p=f'data/thumbs/{rel}.jpg'
    if os.path.exists(p) and os.path.getsize(p)>500: ok+=1; continue
    try:
        b=urllib.request.urlopen(urllib.request.Request('https:'+src,headers=UA),timeout=20).read()
        if b[:2]==b'\xff\xd8':
            open(p,'wb').write(b); ok+=1
        else: fail+=1
    except Exception as e:
        fail+=1
print('ok',ok,'fail',fail)
