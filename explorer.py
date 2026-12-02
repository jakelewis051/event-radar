"""Free, bounded source discovery. Candidates are not automatically trusted."""
import json,re,urllib.request,urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).parent
class Links(HTMLParser):
    def __init__(self): super().__init__(); self.links=[]; self.href=None; self.words=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a': self.href=dict(attrs).get('href'); self.words=[]
    def handle_data(self,data):
        if self.href: self.words.append(data)
    def handle_endtag(self,tag):
        if tag=='a' and self.href:
            self.links.append((self.href,' '.join(' '.join(self.words).split()))); self.href=None

def host(url): return (urllib.parse.urlsplit(url).hostname or '').removeprefix('www.')
def discover(html,base,region,known):
    p=Links(); p.feed(html); out={}
    for href,label in p.links:
        u=urllib.parse.urlsplit(urllib.parse.urljoin(base,href))
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443): continue
        url=urllib.parse.urlunsplit((u.scheme,u.netloc,u.path.rstrip('/') or '/', '', ''))
        if url.rstrip('/') in known or re.search(r'\.(pdf|jpg|png|zip|ics)$',u.path,re.I): continue
        if re.search(r'facebook|instagram|youtube|twitter|tiktok|eventbrite|ticketmaster|google|mailto|linkedin',host(url),re.I): continue
        words=label+' '+u.path.replace('-',' ')
        if not re.search(r'\b(events?|calendar|concerts?|shows?|performances?|entertainment|theat(?:er|re)|workshops?|live music|festivals?)\b',words,re.I): continue
        if re.search(r'\b(past|archive|login|submit|privacy|tickets|single event)\b',words,re.I): continue
        same=host(url)==host(base)
        local=bool(re.search(r'reno|sparks|tahoe|truckee|carson|incline|crystal bay',label+' '+host(url),re.I))
        if not same and not local: continue
        # A calendar link is a lead, not proof of geographic relevance or usable events.
        out[url]={'url':url,'label':label[:160] or u.path,'region_hint':region,'found_on':base,'kind':'calendar link' if same else 'external local lead','status':'pending review'}
    return list(out.values())

def main():
    sources=json.loads((ROOT/'sources.json').read_text()); path=ROOT/'feed.json'; feed=json.loads(path.read_text()); oldpath=Path('/tmp/previous-feed.json'); old=json.loads(oldpath.read_text()) if oldpath.exists() else feed
    now=datetime.now(timezone.utc); day=now.date().isoformat(); prev=old.get('explorer',{})
    if prev.get('day')==day:
        feed['explorer']=dict(prev,reused=True)
    else:
        known={u.rstrip('/') for _,_,u in sources if u}; candidates={}; errors=[]; checked=0
        seeds=[s for s in sources if s[2] and s[0] in ('Visit Reno Tahoe','The Hometown Post','Reno News & Review','Visit Truckee Tahoe','Truckee Chamber','Truckee Cultural District','Brewery District','KUNR Community Calendar')]
        for name,region,url in seeds[:8]:
            checked+=1
            try:
                req=urllib.request.Request(url,headers={'User-Agent':'PersonalEventRadar/0.4.5 (low frequency calendar reader)'})
                with urllib.request.urlopen(req,timeout=10) as r: html=r.read(750000).decode('utf-8','replace')
                for c in discover(html,url,region,known): candidates[c['url']]=c
            except Exception as e: errors.append({'source':name,'error':type(e).__name__})
        prior={c['url']:c for c in prev.get('candidates',[]) if c['url'].rstrip('/') not in known}
        for u,c in candidates.items(): prior[u]=dict(c,first_seen=prior.get(u,{}).get('first_seen',day),last_seen=day)
        rows=sorted(prior.values(),key=lambda c:(c['last_seen'],c['kind']=='external local lead',bool(re.search(r'beetle|pinning|workshop|class|doodle|pottery|dance|calendar|venue',c['label'],re.I))),reverse=True)[:100]
        feed['explorer']={'version':'0.4.5','day':day,'checked':checked,'new':sum(u not in {c['url'] for c in prev.get('candidates',[])} for u in candidates),'candidates':rows,'errors':errors,'reused':False}
    path.write_text(json.dumps(feed,ensure_ascii=False,indent=2)); print('Explorer candidates:',len(feed['explorer']['candidates']))
if __name__=='__main__': main()
