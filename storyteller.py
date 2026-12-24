"""Additive museum discovery + grounded event descriptions. Run after existing feed pipeline."""
import json, re, hashlib, urllib.request, urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from scan import event_key as key, withdrawn_status
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
ROOT=Path(__file__).parent
TZ=ZoneInfo('America/Los_Angeles')
SOURCES=[('Nevada Museum of Art','https://www.nevadaart.org/calendar/'),('The Discovery','https://nvdm.org/events/')]
HOSTS={'www.nevadaart.org','nevadaart.org','nvdm.org','www.nvdm.org'}
def allowed(u):
    p=urllib.parse.urlsplit(u)
    return p.scheme=='https' and p.hostname in HOSTS and not p.username and not p.password and p.port in (None,443)
class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not allowed(newurl): raise ValueError('redirect blocked')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def fetch(u):
    if not allowed(u): raise ValueError('host blocked')
    with urllib.request.build_opener(Redirect()).open(urllib.request.Request(u,headers={'User-Agent':'PersonalEventRadar/0.7.3'}),timeout=12) as r:
        return r.read(1500000).decode('utf-8','replace')
class Page(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]; self.links=[]; self.ld=[]; self.script=False; self.skip=0; self.buf=''
    def handle_starttag(self,t,a):
        a=dict(a)
        if t in ('script','style'): self.skip+=1; self.script=t=='script' and a.get('type')=='application/ld+json'; self.buf=''
        if t=='a' and a.get('href'): self.links.append(a['href'])
        if t in ('p','div','li','h1','h2','h3','h4','time','br','article'): self.parts.append('\n')
    def handle_endtag(self,t):
        if t in ('script','style'):
            if self.script:
                try: self.ld.append(json.loads(self.buf))
                except ValueError: pass
            self.skip=max(0,self.skip-1); self.script=False
        if t in ('p','div','li','h1','h2','h3','h4','time','article'): self.parts.append('\n')
    def handle_data(self,d):
        if self.script: self.buf+=d
        if not self.skip: self.parts.append(d)
    def text(self): return ' '.join(''.join(self.parts).split())
def parse(h): p=Page(); p.feed(h); return p
def walk(x):
    if isinstance(x,dict):
        t=x.get('@type',[]); t=[t] if isinstance(t,str) else t or []
        if any(str(v).endswith('Event') for v in t): yield x
        for v in x.values(): yield from walk(v)
    elif isinstance(x,list):
        for v in x: yield from walk(v)
def clean(s): return parse(str(s or '')).text()
def make(name,dt,venue,url,desc,now):
    if dt<now or dt.date()>now.date()+timedelta(days=30) or (dt.weekday()<5 and (dt.hour,dt.minute)<(17,30)): return None
    if re.search(r'\b(trivia|karaoke|conference|virtual|online|members only|camp|preschool|toddler|kids|family|youth)\b',name,re.I): return None
    cat='Film' if re.search(r'film|cinema|documentary',name,re.I) else 'Science' if re.search(r'science|galax|astronom',name,re.I) else 'Workshop' if re.search(r'workshop|class',name,re.I) else 'Art'
    return dict(id=hashlib.sha256((name+'|'+dt.isoformat()+'|'+venue).encode()).hexdigest()[:24],name=name,date=dt.date().isoformat(),time=dt.strftime('%H:%M'),venue=venue,region='Reno',category=cat,description=desc[:2400] or 'See source for details.',url=url,source=url,checked_at=now.isoformat(),verification='Official venue listing; availability not checked',rating=2,side=False)
def structured(p,venue,url,now,withdrawn=None):
    for x in walk(p.ld):
        if 'rescheduled' in str(x.get('eventStatus','')).lower(): continue
        try:
            v=x['startDate']; assert 'T' in v; dt=datetime.fromisoformat(v.replace('Z','+00:00')); dt=dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt.astimezone(TZ)
            name=clean(x['name']); assert name
        except (KeyError,ValueError,TypeError,AssertionError): continue
        link=urllib.parse.urljoin(url,str(x.get('url') or url)); link=link if allowed(link) else url
        e=make(name,dt,venue,link,clean(x.get('description')),now)
        if e and withdrawn_status(x):
            if withdrawn is not None:
                withdrawn.append(list(key(e)))
        elif e:
            yield e
# Museum pages sometimes display the date and time as plain text, without Event JSON-LD.
DATE=re.compile(r'(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s+)?(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s+(20\d\d)\s+(\d{1,2})(?::(\d\d))?\s*([ap]m)?\s*[–—-]\s*\d{1,2}(?::\d\d)?\s*([ap]m)',re.I)
def plain_museum(p,venue,url,now):
    if venue!='Nevada Museum of Art': return
    # Only use an event detail page with a clear title and explicit date range.
    text=p.text(); m=DATE.search(text)
    if not m: return
    slug=urllib.parse.urlsplit(url).path.strip('/').split('/')[-1]
    if not slug: return
    # Title must be present as an actual heading, not inferred from URL.
    lines=[' '.join(s.split()) for s in ''.join(p.parts).split('\n') if s.strip()]
    title=next((s for s in lines if re.sub(r'[^a-z0-9]','',s.lower())==re.sub(r'[^a-z0-9]','',re.sub(r'-\d+$','',slug).lower())),None)
    if not title: return
    mo,d,y,h,minute,ap,endap=m.groups()
    if not ap: return  # Do not infer ambiguous start meridiem from end time.
    try:
        dt=datetime.strptime(f'{mo} {d} {y} {h}:{minute or "00"} {ap or endap}','%B %d %Y %I:%M %p').replace(tzinfo=TZ)
    except ValueError: return
    desc=next((s for s in lines if len(s)>90 and not re.search(r'cookie|privacy policy|copyright|subscribe',s,re.I)), '')
    e=make(title,dt,venue,url,desc,now)
    if e: yield e
# Grounded, human-readable writing without an API or invented claims.
def story(e):
    raw=clean(e.get('description')); name=e.get('name',''); words=(name+' '+raw).lower()
    rules=[(r'mountainfilm', 'Adventure and cultural discovery through documentary shorts.', 'A way to experience exploration on the big screen.'),(r'dark skies|distant galaxies','Explore the night sky and the science behind distant galaxies.','A curious, low-key evening for anyone drawn to space and exploration.'),(r'burlesque|cabaret','An alternative live stage experience.','A change of pace from an ordinary night out.'),(r'pinning|taxidermy|specimen preservation','Get a closer look at an unusual craft.','A distinctive side quest for the naturally curious.'),(r'workshop|tufting|make your own','A hands-on creative experience.','Worth a look if you prefer doing something to simply watching.'),(r'improv','Live comedy built around improvisation.','A night where the performance can change every time.'),(r'film festival|documentary|short films','A screening centered on film and storytelling.','An alternative to a standard movie outing.')]
    match=next(((a,b) for p,a,b in rules if re.search(p,words)),None)
    if raw.lower() in ('see source for details.',''):
        return {'summary':name+' at '+e.get('venue','the listed venue')+'. Check the source for the program details.','why':'','quality':'limited source details'}
    # Keep factual source text, trim only at sentence boundaries where possible.
    raw=re.sub(r'^(?:join us for|come join us for)\s+', '',raw,flags=re.I); raw=raw[:1].upper()+raw[1:]
    sentences=re.split(r'(?<=[.!?])\s+',raw)
    summary=''
    seen_sentences=set()
    for s in sentences:
        key_text=s.casefold().strip(' .!')
        if key_text in seen_sentences or key_text==name.casefold().strip(' .!'):
            continue
        if re.match(r'^(?:buy tickets|click here|subscribe to|accept cookies|share this event)\b',s,re.I):
            continue
        seen_sentences.add(key_text)
        if len(summary)+len(s)>360: break
        summary=(summary+' '+s).strip()
    if not summary: summary=raw[:350].rsplit(' ',1)[0]+'…' if len(raw)>350 else raw
    return {'summary':summary,'why':match[1] if match else '', 'quality':'source-based'}
def main():
    path=ROOT/'feed.json'; f=json.loads(path.read_text()); now=datetime.now(TZ); events=f['events']; seen={key(e) for e in events}; report=[]
    withdrawn=f.setdefault('withdrawn',[])
    for venue,url in SOURCES:
        r={'venue':venue,'url':url,'checked_at':now.isoformat(),'added':0,'detail_errors':0,'pages':0,'matched':0}
        try:
            p=parse(fetch(url)); r['pages']+=1; rows=list(structured(p,venue,url,now,withdrawn)); links=[]
            for href in p.links:
                u=urllib.parse.urljoin(url,href).split('#')[0].split('?')[0]
                if allowed(u) and re.search(r'/events?/[^/]+/?$',urllib.parse.urlsplit(u).path) and u not in links: links.append(u)
            # Favor film and unusual museum programming within a bounded request budget.
            links.sort(key=lambda u: not bool(re.search(r'film|cinema|science|galax|workshop|lecture|talk',u,re.I)))
            for u in links[:12]:
                try:
                    q=parse(fetch(u)); r['pages']+=1; found=list(structured(q,venue,u,now,withdrawn)); rows.extend(found or list(plain_museum(q,venue,u,now)))
                except Exception: r['detail_errors']+=1
            r['matched']=len(rows)
            for e in rows:
                if key(e) not in seen: events.append(e); seen.add(key(e)); r['added']+=1
            r['state']='parsed' if rows else 'no qualifying events extracted; review needed'
        except Exception as ex: r['state']='fetch or parse failed'; r['error']=type(ex).__name__
        report.append(r)
    for e in events: e['story']=story(e)
    f['events']=sorted(events,key=lambda e:(e['date'],e['time'])); f['storyteller']={'version':'0.7.3','sources':report,'enriched':len(events)}
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(f,ensure_ascii=False,indent=2)); tmp.replace(path)
    print(json.dumps(f['storyteller'],ensure_ascii=False))
if __name__=='__main__': main()
