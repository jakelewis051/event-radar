"""Event Radar 0.4.1: structured discovery and conservative quality filters."""
import json, re, hashlib, urllib.request, urllib.parse, concurrent.futures
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
ROOT = Path(__file__).parent
TZ = ZoneInfo('America/Los_Angeles')
class Parser(HTMLParser):
    def __init__(self):
        super().__init__(); self.active=False; self.blocks=[]; self.buf=''
    def handle_starttag(self,tag,attrs):
        if tag=='script' and dict(attrs).get('type','').lower()=='application/ld+json': self.active=True; self.buf=''
    def handle_data(self,data):
        if self.active: self.buf+=data
    def handle_endtag(self,tag):
        if tag=='script' and self.active: self.blocks.append(self.buf); self.active=False

def walk(x):
    if isinstance(x,dict):
        t=x.get('@type',[]); t=[t] if isinstance(t,str) else t or []
        if isinstance(t,list) and any(isinstance(v,str) and v.endswith('Event') for v in t): yield x
        for v in x.values(): yield from walk(v)
    elif isinstance(x,list):
        for v in x: yield from walk(v)

def clean(v):
    return ' '.join(re.sub(r'<[^>]+>', ' ', unescape(unescape(str(v or '')))).split())

def rejection(title,venue,address=''):
    if re.search(r'\b(las vegas|mesquite|henderson|clark county|pahrump|boulder city|elko|winnemucca|ely)\b',venue+' '+address,re.I) or re.search(r'\((?:[^)]*\b(?:las vegas|mesquite|henderson|mojave desert)\b[^)]*)\)',title,re.I): return 'outside region'
    if re.search(r'\b(online|virtual only|webinar|commencement|convocation|student connect|conference|4-h)\b',title,re.I): return 'low relevance'
    return None

def normalize(x,source,now):
    name,region,page=source
    if not isinstance(x.get('name'),str) or not isinstance(x.get('startDate'),str) or 'T' not in x['startDate']: return None,'missing date or title'
    if any(s in str(x.get('eventStatus','')) for s in ('Cancelled','Postponed','Rescheduled')): return None,'status'
    try:
        dt=datetime.fromisoformat(x['startDate'].replace('Z','+00:00')); dt=dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt.astimezone(TZ)
    except ValueError: return None,'invalid date'
    if dt<now or dt.date()>now.date()+timedelta(days=30): return None,'date window'
    if dt.weekday()<5 and (dt.hour,dt.minute)<(17,30): return None,'weekday hours'
    title=clean(x['name']); desc=clean(x.get('description')); loc=x.get('location'); venue=clean(loc.get('name') or name) if isinstance(loc,dict) else name
    address=loc.get('address','') if isinstance(loc,dict) else ''
    if isinstance(address,dict): address=' '.join(str(address.get(k,'')) for k in ('addressLocality','addressRegion','postalCode'))
    if isinstance(loc,dict) and 'VirtualLocation' in str(loc.get('@type','')): return None,'online'
    reason=rejection(title,venue,str(address))
    if reason: return None,reason
    original=title
    title=re.sub(r'\s*\|\s*(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)s?\s*\|\s*(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:st|nd|rd|th)?\s+\d{4}\s*$', '', title, flags=re.I)
    words=(title+' '+desc).lower()
    side=bool(re.search(r'\b(immersive|burlesque|shibari|heist|interactive|risograph|pantomime|cabaret|rug tufting|unsilent night|photo walk)\b',words))
    cat=next((c for c,p in [('Workshop','workshop|printmaking|tufting|paint & sip'),('Comedy','comedy|improv'),('Theater','theat|musical|stage production|christmas carol'),('Art','gallery|exhibition|photo walk'),('Outdoor','hike|outdoor'),('Music','concert|music|band|recital|quartet|orchestra|ensemble')] if re.search(p,words)), 'Other')
    url=urllib.parse.urljoin(page,str(x.get('url') or page)); url=url if urllib.parse.urlparse(url).scheme in ('https','http') else page
    key='|'.join([re.sub(r'\W','',x['name'].strip().casefold()),dt.isoformat(),re.sub(r'\W','',str(loc.get('name',name) if isinstance(loc,dict) else name).casefold())])
    return dict(id=hashlib.sha256(key.encode()).hexdigest()[:24],name=title,date=dt.date().isoformat(),time=dt.strftime('%H:%M'),venue=venue,region=region,category=cat,rating=3 if side else 2,side=side,description=desc[:400] or 'See source for details.',url=url,source=page,checked_at=now.isoformat(),verification='structured source; not independently confirmed',address=str(address)),None

def scan(source,now):
    name,region,url=source; status=dict(venue=name,url=url,checked_at=now.isoformat())
    if not url: return [],dict(status,state='manual source needed')
    try:
        req=urllib.request.Request(url,headers={'User-Agent':'PersonalEventRadar/0.4.1 (low frequency calendar reader)'})
        with urllib.request.urlopen(req,timeout=15) as r: html=r.read(2_000_000).decode('utf-8','replace')
        p=Parser(); p.feed(html); found=[]; raw=0; rejected=Counter()
        for block in p.blocks:
            try: data=json.loads(block)
            except ValueError: continue
            for x in walk(data):
                raw+=1; e,reason=normalize(x,source,now)
                if e: found.append(e)
                else: rejected[reason]+=1
        return found,dict(status,state='parsed' if raw else 'no structured events; manual review needed',count=len(found),raw=raw,rejected=dict(rejected))
    except Exception as e: return [],dict(status,state='fetch or parse failed',detail=type(e).__name__)

def dedup(events):
    unique={}
    for e in events:
        # Same source, title and start time; different sources/performances remain separate.
        k=(e.get('source'),re.sub(r'\W','',e['name'].casefold()),e['date'],e['time'])
        if k not in unique or len(e['description'])>len(unique[k]['description']): unique[k]=e
    return list(unique.values())

def merge_weekly_scrub(events,now,path=None):
    """Merge explicitly verified dated scrub entries; never carry expired events."""
    path=path or ROOT/'weekly_scrub.json'
    report={'active':0,'added':0,'matched':0,'expired':0,'invalid':0,'outside_window':0,'duplicates_removed':0,'status':'missing'}
    if not path.exists(): return report
    try:
        data=json.loads(path.read_text()); rows=data['events']
        if not isinstance(rows,list): raise ValueError('events must be a list')
    except (ValueError,KeyError,OSError,TypeError):
        report['status']='invalid'; report['error']='invalid weekly scrub file'; return report
    report['scrub_date']=data.get('scrub_date')
    report['status']='loaded'
    def words(v):
        return re.findall(r'\w+', str(v or '').casefold())
    def venue(e):
        return ''.join(words(e.get('venue')))
    def link(e):
        u=urllib.parse.urlsplit(e.get('url',''))
        # A homepage is not an event identifier.
        return (u.hostname or '',u.path.rstrip('/'),u.query) if u.path.rstrip('/') else None
    def matches(a,b):
        if (a['date'],a['time'])!=(b['date'],b['time']) or venue(a)!=venue(b): return False
        x,y=words(a['name']),words(b['name'])
        if x==y: return True
        if link(a) and link(a)==link(b): return True
        short,long=sorted((x,y),key=len)
        # A distinctive multiword title with an appended subtitle, at the exact same venue and time.
        return len(short)>=3 and len(''.join(short))>=12 and long[:len(short)]==short
    seen=set()
    for row in rows:
        try:
            required=('name','date','time','venue','region','description','url')
            if not all(isinstance(row.get(k),str) and row[k].strip() for k in required): raise ValueError('missing fields')
            if row['region'].casefold() not in ('reno','sparks','carson city','truckee','tahoe','south lake tahoe','incline village','crystal bay','tahoe city','stateline','kings beach','olympic valley','verdi','minden','gardnerville','soda springs'): raise ValueError('region')
            url=urllib.parse.urlsplit(row['url'])
            if url.scheme!='https' or not url.hostname or url.username or url.password: raise ValueError('invalid URL')
            dt=datetime.fromisoformat(row['date']+'T'+row['time']).replace(tzinfo=TZ)
            if dt<now: report['expired']+=1; continue
            if dt.date()>now.date()+timedelta(days=30): report['outside_window']+=1; continue
            e,reason=normalize(dict(name=row['name'],startDate=dt.isoformat(),location={'name':row['venue'],'address':row['region']},description=row['description'],url=row['url']),(row['venue'],row['region'],row['url']),now)
            if not e: report['invalid']+=1; continue
            identity=(tuple(words(e['name'])),e['date'],e['time'],venue(e))
            if identity in seen: continue
            seen.add(identity)
            report['active']+=1
            candidates=[v for v in events.values() if matches(v,e)]
            e['verification']='Weekly scrub; dated listing verified; recheck organizer'
            e['weekly_scrub']=True
            if candidates:
                # Prefer the exact event URL, then exact title. Preserve existing ID and category.
                best=max(candidates,key=lambda v:(link(v)==link(e),words(v['name'])==words(e['name']),len(v.get('description',''))))
                aliases=set(best.get('aliases',[]))
                for other in candidates:
                    if other['id']==best['id']: continue
                    aliases.add(other['id']); aliases.update(other.get('aliases',[]))
                    del events[other['id']]
                    report['duplicates_removed']+=1
                best.update(description=e['description'],url=e['url'],verification=e['verification'],weekly_scrub=True)
                if aliases: best['aliases']=sorted(aliases-{best['id']})
                report['matched']+=1
            else:
                events[e['id']]=e
                report['added']+=1
        except (ValueError,TypeError,KeyError,AttributeError): report['invalid']+=1
    return report

def main():
    now=datetime.now(TZ); sources=json.loads((ROOT/'sources.json').read_text()); events={}; coverage=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for rows,status in pool.map(lambda s:scan(s,now),sources):
            coverage.append(status)
            for e in rows: events[e['id']]=e
    path=ROOT/'feed.json'; old=json.loads(path.read_text()) if path.exists() else {}; failed={s['url'] for s in coverage if s['state']!='parsed' and s['url']}
    for e in old.get('events',[]):
        if e.get('source') in failed and e['date']>=now.date().isoformat() and e['id'] not in events and not rejection(e['name'],e['venue'],e.get('address','')):
            events[e['id']]=dict(e,name=clean(e['name']),description=clean(e.get('description')),verification='stale; recheck source')
    rows=dedup(events.values()); feed=dict(generated_at=now.isoformat(),events=sorted(rows,key=lambda e:(e['date'],e['time'])),coverage=coverage,scanner_version='0.4.1',duplicates_removed=len(events)-len(rows))
    path.write_text(json.dumps(feed,ensure_ascii=False,indent=2)); print(f'{len(rows)} events; {len(coverage)} source checks')
if __name__=='__main__': main()

