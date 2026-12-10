"""Bounded event-specific JSON-LD image enrichment; no paid API."""
import json, re, urllib.request, urllib.parse, time
from html.parser import HTMLParser
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).parent
HOSTS={'events.unr.edu','hollandreno.org','breweryarts.org','skirose.com','hometownpost.events','renobrewerydistrict.com','www.nevadaart.org','nevadaart.org','nvdm.org','www.nvdm.org','www.bruka.org','www.renolittletheater.org','www.crystalbaycasino.com','renoimprov.org','pioneercenter.com'}
def allowed(url):
    try:
        p=urllib.parse.urlsplit(url); return p.scheme=='https' and p.hostname in HOSTS and not p.username and not p.password and p.port in (None,443)
    except (ValueError,TypeError): return False
class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not allowed(newurl): raise ValueError('redirect blocked')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
class Parser(HTMLParser):
    def __init__(self): super().__init__(); self.active=False; self.parts=[]; self.blocks=[]
    def handle_starttag(self,t,a):
        if t=='script' and dict(a).get('type','').lower()=='application/ld+json': self.active=True; self.parts=[]
    def handle_data(self,d):
        if self.active: self.parts.append(d)
    def handle_endtag(self,t):
        if t=='script' and self.active: self.blocks.append(''.join(self.parts)); self.active=False
def walk(x):
    if isinstance(x,dict):
        yield x
        for v in x.values(): yield from walk(v)
    elif isinstance(x,list):
        for v in x: yield from walk(v)
def norm(s): return re.sub(r'[^\w]','',str(s).casefold())
def extract(html,event,url):
    p=Parser(); p.feed(html)
    for block in p.blocks:
        try: data=json.loads(block)
        except ValueError: continue
        for x in walk(data):
            types=x.get('@type',[]); types=[types] if isinstance(types,str) else types
            if not isinstance(types,list) or not any(str(t).endswith('Event') for t in types): continue
            if norm(x.get('name',''))!=norm(event['name']): continue
            if not str(x.get('startDate','')).startswith(event['date']): continue
            imgs=x.get('image',[]); imgs=imgs if isinstance(imgs,list) else [imgs]
            for im in imgs:
                if isinstance(im,dict): im=im.get('contentUrl') or im.get('url')
                if not isinstance(im,str): continue
                u=urllib.parse.urljoin(url,im); q=urllib.parse.urlsplit(u)
                if q.scheme=='https' and q.hostname and not q.username and not q.password and not re.search(r'logo|placeholder|default[-_]?image|favicon',q.path,re.I): return u
    return None
def main():
    path=ROOT/'feed.json'; f=json.loads(path.read_text()); prev=Path('/tmp/previous-feed.json'); old=json.loads(prev.read_text()) if prev.exists() else f
    cache=old.get('photography',{}).get('cache',{}); now=time.time(); checked=0; errors=0; hits=0; result={}; opener=urllib.request.build_opener(Redirect())
    for e in sorted(f['events'],key=lambda e:e.get('personality',{}).get('score',0),reverse=True):
        url=e.get('url',''); k='|'.join([url,e['name'],e['date']]); rec=cache.get(k,{})
        if rec and now-rec.get('at',0)<(7*86400 if rec.get('image') else 2*86400): hits+=1
        elif allowed(url) and checked<20:
            checked+=1; rec={'at':now,'image':None}
            try:
                with opener.open(urllib.request.Request(url,headers={'User-Agent':'PersonalEventRadar/0.7.3'}),timeout=8) as r: rec['image']=extract(r.read(1000000).decode('utf-8','replace'),e,r.geturl())
            except Exception: errors+=1
        else: rec={}
        if rec:
            result[k]=rec
            if rec.get('image'): e['image_url']=rec['image']; e['image_source']='event JSON-LD'
    f['photography']={'version':'0.7.3','checked':checked,'cache_hits':hits,'errors':errors,'with_images':sum(bool(e.get('image_url')) for e in f['events']),'cache':result}; path.write_text(json.dumps(f,ensure_ascii=False,indent=2)); print('Photography:',checked,'checked;',f['photography']['with_images'],'with images;',errors,'errors')
if __name__=='__main__': main()
