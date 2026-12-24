"""Bounded second-pass discovery from approved local calendars; no paid API."""
import json, re, urllib.request, urllib.parse
from pathlib import Path
from datetime import datetime
from html.parser import HTMLParser
import investigator as inv
from extraction import microdata
from scan import normalize, merge_weekly_scrub
from collections import Counter
from scan import TZ
ROOT=Path(__file__).parent
LIMIT=12
class Links(HTMLParser):
    def __init__(self): super().__init__(); self.links=[]; self.current=None
    def handle_starttag(self,tag,attrs):
        if tag=='a': self.current=[dict(attrs).get('href',''),'']
    def handle_data(self,data):
        if self.current is not None: self.current[1]+=data
    def handle_endtag(self,tag):
        if tag=='a' and self.current is not None: self.links.append(self.current); self.current=None

def leads(html,base):
    p=Links(); p.feed(html); out={}
    for href,label in p.links:
        u=urllib.parse.urlsplit(urllib.parse.urljoin(base,href)); url=urllib.parse.urlunsplit((u.scheme,u.netloc,u.path.rstrip('/'),'',''))
        if not inv.allowed(url): continue
        c={'url':url,'label':' '.join(label.split())[:160] or u.path,'region_hint':'Reno','found_on':base}
        if inv.kind(c)=='event' and not re.search(r'/(month|today|venues|search|list|calendar|create|submit|host-an-event)$',u.path): out[url]=c
    return list(out.values())

def fetch(opener,url):
    if not inv.allowed(url): raise ValueError('host blocked')
    req=urllib.request.Request(url,headers={'User-Agent':'PersonalEventRadar/0.6.0'})
    with opener.open(req,timeout=8) as r: return r.read(1000000).decode('utf-8','replace')

def extract(html,c,now):
    rows,raw=inv.extract(html,c,now)
    reasons=Counter(); extra=microdata(html) if not rows else []
    for x in extra:
        loc=x.get('location'); addr=loc.get('address') if isinstance(loc,dict) else None
        city=addr.get('addressLocality','') if isinstance(addr,dict) else ''
        if not isinstance(city,str) or not re.fullmatch(r'reno|sparks|truckee|carson city|incline village|crystal bay|tahoe city|south lake tahoe|olympic valley|kings beach|verdi|minden|gardnerville|soda springs',city.strip(),re.I):
            reasons['missing or outside local city']+=1; continue
        if not loc.get('name'): reasons['missing venue']+=1; continue
        e,reason=normalize(x,(c.get('label','Discovery'),city,c['url']),now)
        if e: rows.append(dict(e,verification='Discovery HTML microdata; recheck organizer'))
        else: reasons[reason or 'unknown']+=1
    return rows,raw,len(extra),dict(reasons)

def candidate_group(c):
    t=(c.get('label','')+' '+c.get('url','')).lower()
    for name,pat in [('outdoor',r'outdoor|hike|mountain|trail|ski|snowshoe'),('interactive',r'workshop|class|craft|paint|maker|pottery'),('culture',r'film|theat|magic|museum|art.walk|festival'),('games',r'trivia|quiz|bingo|karaoke|game|comedy'),('music',r'concert|music|band|jazz|dj|rock')]:
        if re.search(pat,t): return name
    return 'other'
def diverse_candidates(candidates,prior):
    buckets={}
    for c in sorted(candidates,key=lambda c:(c['url'] in prior,-inv.priority(c))):
        buckets.setdefault(candidate_group(c),[]).append(c)
    while any(buckets.values()):
        for k in ('outdoor','interactive','culture','games','music','other'):
            if buckets.get(k): yield buckets[k].pop(0)

def main():
    path=ROOT/'feed.json'; f=json.loads(path.read_text()); oldpath=Path('/tmp/previous-feed.json'); old=json.loads(oldpath.read_text()) if oldpath.exists() else f
    now=datetime.now(TZ); day=now.date().isoformat(); prev=old.get('discovery',{}); same=prev.get('day')==day and prev.get('version')=='0.6.1'
    history=prev.get('history',{}) if same else {}; errors=[]; checked=0; pool={}; opener=urllib.request.build_opener(inv.Redirect())
    existing_history=f.get('investigator',{}).get('history',{})
    for c in f.get('explorer',{}).get('candidates',[]):
        if inv.allowed(c['url']) and inv.kind(c)=='event': pool[c['url']]=c
    calendars=['https://renonr.com/calendar','https://hometownpost.events/reno/events-today','https://hometownpost.events/truckee/events-today','https://business.truckee.com/events/search']
    if not same:
        for url in calendars:
            try:
                for c in leads(fetch(opener,url),url): pool[c['url']]=c
            except Exception as e: errors.append({'url':url,'reason':type(e).__name__})
    candidates=[c for u,c in pool.items() if u not in history and (u not in existing_history or (not existing_history[u].get('rows') and existing_history[u].get('raw',0)==0))]
    for c in list(diverse_candidates(candidates,prev.get("history",{})))[:max(0,LIMIT-len(history))]:
        checked+=1; rec={'rows':[],'status':'attempted'}
        try:
            rows,raw,micro,rejected=extract(fetch(opener,c['url']),c,now); rec.update(rows=rows,raw=raw,microdata=micro,rejected=rejected,status='usable' if rows else 'no qualifying events')
        except Exception as e: rec['status']=type(e).__name__
        history[c['url']]=rec
    existing={inv.key(e) for e in f['events']}; added=0
    for rec in history.values():
        for e in rec['rows']:
            if datetime.fromisoformat(e['date']+'T'+e['time']).replace(tzinfo=TZ)<now or inv.key(e) in existing: continue
            e=dict(e,verification=e.get('verification','Discovery structured source; recheck organizer')); f['events'].append(e); existing.add(inv.key(e)); added+=1
    merged={e['id']:e for e in f['events']}; f['weekly_scrub']=merge_weekly_scrub(merged,now); f['events']=list(merged.values())
    f['events'].sort(key=lambda e:(e['date'],e['time'])); f['discovery']={'version':'0.6.1','day':day,'candidate_count':len(pool),'checked_this_run':checked,'added':added,'history':history,'calendar_errors':errors if not same else prev.get('calendar_errors',[])}
    path.write_text(json.dumps(f,ensure_ascii=False,indent=2)); print('Discovery:',checked,'checked;',added,'added')
if __name__=='__main__': main()

