"""Bounded second-pass discovery from approved local calendars; no paid API."""
import json, re, urllib.request, urllib.parse
from pathlib import Path
from datetime import datetime
from html.parser import HTMLParser
import investigator as inv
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
        if inv.kind(c)=='event' and not re.search(r'/(month|today|venues|search|list|calendar)$',u.path): out[url]=c
    return list(out.values())

def fetch(opener,url):
    if not inv.allowed(url): raise ValueError('host blocked')
    req=urllib.request.Request(url,headers={'User-Agent':'PersonalEventRadar/0.6.0'})
    with opener.open(req,timeout=8) as r: return r.read(1000000).decode('utf-8','replace')

def main():
    path=ROOT/'feed.json'; f=json.loads(path.read_text()); oldpath=Path('/tmp/previous-feed.json'); old=json.loads(oldpath.read_text()) if oldpath.exists() else f
    now=datetime.now(TZ); day=now.date().isoformat(); prev=old.get('discovery',{}); same=prev.get('day')==day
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
    candidates=[c for u,c in pool.items() if u not in history and u not in existing_history]
    for c in sorted(candidates,key=inv.priority,reverse=True)[:max(0,LIMIT-len(history))]:
        checked+=1; rec={'rows':[],'status':'attempted'}
        try:
            rows,raw=inv.extract(fetch(opener,c['url']),c,now); rec.update(rows=rows,raw=raw,status='usable' if rows else 'no qualifying structured events')
        except Exception as e: rec['status']=type(e).__name__
        history[c['url']]=rec
    existing={inv.key(e) for e in f['events']}; added=0
    for rec in history.values():
        for e in rec['rows']:
            if datetime.fromisoformat(e['date']+'T'+e['time']).replace(tzinfo=TZ)<now or inv.key(e) in existing: continue
            e=dict(e,verification='Discovery structured source; recheck organizer'); f['events'].append(e); existing.add(inv.key(e)); added+=1
    f['events'].sort(key=lambda e:(e['date'],e['time'])); f['discovery']={'version':'0.6.0','day':day,'candidate_count':len(pool),'checked_this_run':checked,'added':added,'history':history,'calendar_errors':errors if not same else prev.get('calendar_errors',[])}
    path.write_text(json.dumps(f,ensure_ascii=False,indent=2)); print('Discovery:',checked,'checked;',added,'added')
if __name__=='__main__': main()
