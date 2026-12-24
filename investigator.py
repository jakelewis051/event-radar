"""Bounded, structured-only investigation of Explorer leads."""
import json,re,urllib.parse,urllib.request
from pathlib import Path
from scan import event_key as key
from datetime import datetime,timezone
from scan import Parser,walk,normalize,TZ
ROOT=Path(__file__).parent
# Exact public hosts only; redirects must stay on this list.
HOSTS={'hometownpost.events','renonr.com','renobrewerydistrict.com','www.visitrenotahoe.com','business.truckee.com','chamber.truckee.com','www.visittruckeetahoe.com','www.truckeeculturaldistrict.org','www.kunr.org'}
def allowed(url, hosts=HOSTS):
    try:
        u=urllib.parse.urlsplit(url)
        return u.scheme=='https' and u.hostname in hosts and not u.username and not u.password and u.port in (None,443)
    except ValueError: return False
class Redirect(urllib.request.HTTPRedirectHandler):
    hosts = HOSTS
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not allowed(newurl, self.hosts): raise ValueError('redirect blocked')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def kind(c):
    p=urllib.parse.urlsplit(c['url']).path.rstrip('/').lower(); label=c.get('label','').lower()
    if re.search(r'host.an.event|export|outlook|cancel[el]|trivia|karaoke|/events/(month|today)$',p+' '+label): return 'ignore'
    if re.search(r'/events?/[^/]+$',p) and not re.search(r'/(search|list|venues|calendar)$',p): return 'event'
    if re.search(r'/(events|calendar|community-calendar|events-today|search|list)$',p): return 'calendar'
    if 'venue' in p or 'venue' in label: return 'venue'
    return 'other'
def priority(c):
    return sum(bool(re.search(x,c.get('label',''),re.I)) for x in ('beetle|pinning|taxiderm','workshop|class|doodle|pottery','dance|immersive|film|theater','art|music|concert|festival'))
def extract(html,c,now,withdrawn=None):
    p=Parser(); p.feed(html); rows=[]; raw=0
    for b in p.blocks:
        try: data=json.loads(b)
        except ValueError: continue
        for x in walk(data):
            raw+=1
            loc=x.get('location'); addr=loc.get('address',{}) if isinstance(loc,dict) else {}
            city=addr.get('addressLocality','') if isinstance(addr,dict) else str(addr)
            if not re.search(r'\b(reno|sparks|truckee|carson city|incline village|crystal bay|tahoe city|south lake tahoe|olympic valley|kings beach|verdi|minden|gardnerville|soda springs)\b',city,re.I): continue
            if not isinstance(loc,dict) or not loc.get('name'): continue
            e,_=normalize(x,(c.get('label','Explorer'),c.get('region_hint','Reno'),c['url']),now,withdrawn)
            if e:
                e['verification']='Explorer structured source; recheck organizer'; rows.append(e)
    return rows,raw
def main():
    path=ROOT/'feed.json'; f=json.loads(path.read_text()); oldpath=Path('/tmp/previous-feed.json'); old=json.loads(oldpath.read_text()) if oldpath.exists() else f
    now=datetime.now(TZ); day=datetime.now(timezone.utc).date().isoformat(); prev=old.get('investigator',{}); history=prev.get('history',{})
    candidates=f.get('explorer',{}).get('candidates',[]); counts={}
    for c in candidates:
        c['kind']=kind(c); counts[c['kind']]=counts.get(c['kind'],0)+1
    selected=[]
    for k,limit in [('event',15),('calendar',5)]:
        used=sum(v.get('day')==day and v.get('kind')==k for v in history.values())
        selected+=sorted([c for c in candidates if c['kind']==k and allowed(c['url']) and history.get(c['url'],{}).get('day')!=day],key=priority,reverse=True)[:max(0,limit-used)]
    opener=urllib.request.build_opener(Redirect()); errors=0
    for c in selected:
        record={'day':day,'kind':c['kind'],'rows':[],'raw':0,'status':'attempted'}
        try:
            req=urllib.request.Request(c['url'],headers={'User-Agent':'PersonalEventRadar/0.4.5.1'})
            with opener.open(req,timeout=8) as r: html=r.read(1000000).decode('utf-8','replace')
            rows,raw=extract(html,c,now,f.setdefault('withdrawn',[])); record.update(rows=rows,raw=raw,status='usable' if rows else 'no qualifying structured events')
        except Exception as e: record['status']=type(e).__name__; errors+=1
        history[c['url']]=record
    existing={key(e) for e in f['events']}; added=0
    for v in history.values():
        if v.get('day')!=day: continue
        for e in v.get('rows',[]):
            if datetime.fromisoformat(e['date']+'T'+e['time']).replace(tzinfo=TZ)<now or key(e) in existing: continue
            f['events'].append(e); existing.add(key(e)); added+=1
    f['events'].sort(key=lambda e:(e['date'],e['time']))
    f['investigator']={'version':'0.4.5.1','day':day,'types':counts,'checked_this_run':len(selected),'added':added,'errors':errors,'history':dict(sorted(history.items(),key=lambda x:x[1]['day'],reverse=True)[:200])}
    path.write_text(json.dumps(f,ensure_ascii=False,indent=2)); print('Investigator:',len(selected),'checked;',added,'added')
if __name__=='__main__': main()
