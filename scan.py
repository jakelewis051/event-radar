"""Event Radar 0.8.5: structured discovery and conservative quality filters."""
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
    if re.search(r'\b(online|virtual only|webinar|commencement|convocation|student connect|conference|4-h)\b',title,re.I) or re.fullmatch(r'(?:online|virtual|zoom|virtual event)',clean(venue),re.I): return 'low relevance'
    if re.search(r'\b(?:trivia|karaoke|bingo|quiz night|quiz show)\b|^no show(?: or playground)?\b', title,re.I): return 'preference exclusion'
    # Explicit generic class series, not distinctive one-off workshops.
    if re.search(r'\b(?:intro(?:duction)? to|beginner|level [1-9])\b',title,re.I) and re.search(r'\b(?:improv|yoga|fitness|dance|wheel throwing)\b',title,re.I) and not re.search(r'\b(?:workshop|immersive|special|one.night|hands.on)\b',title,re.I): return 'preference exclusion'
    return None

def withdrawn_status(x):
    return bool(re.search(r'cancelled|canceled|postponed|movedonline', str(x.get('eventStatus','')), re.I))


def normalize(x,source,now,withdrawn=None):
    name,region,page=source
    if not isinstance(x.get('name'),str) or not isinstance(x.get('startDate'),str) or 'T' not in x['startDate']: return None,'missing date or title'
    if withdrawn_status(x):
        if withdrawn is not None:
            removed, _ = normalize(dict(x,eventStatus=''),source,now)
            if removed:
                withdrawn.append(list(event_key(removed)))
        return None,'status'
    if 'rescheduled' in str(x.get('eventStatus','')).lower(): return None,'status'
    try:
        dt=datetime.fromisoformat(x['startDate'].replace('Z','+00:00')); dt=dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt.astimezone(TZ)
    except ValueError: return None,'invalid date'
    if dt<now or dt.date()>now.date()+timedelta(days=30): return None,'date window'
    if dt.hour==dt.minute==0 and not re.search(r'\b(?:starts?|begins?|showtime|start time)\s*(?:at|:)\s*(?:midnight|12:00\s*am)\b',clean(x.get('description')),re.I): return None,'unconfirmed midnight'
    if dt.weekday()<5 and (dt.hour,dt.minute)<(17,30): return None,'weekday hours'
    title=clean(x['name']); desc=clean(x.get('description')); loc=x.get('location'); venue=clean(loc.get('name') or name) if isinstance(loc,dict) else name
    address=loc.get('address','') if isinstance(loc,dict) else ''
    # Explicit event locality outranks a calendar/venue's default city.
    # Local import avoids the weekly_sources -> scan import cycle.
    from weekly_sources import locality
    explicit_city,where=locality(address)
    if explicit_city: region=explicit_city
    elif where=='outside locality': return None,'outside locality'
    if isinstance(address,dict): address=' '.join(str(address.get(k,'')) for k in ('addressLocality','addressRegion','postalCode'))
    if isinstance(loc,dict) and 'VirtualLocation' in str(loc.get('@type','')): return None,'online'
    if re.fullmatch(r'(?i)(?:online|virtual|zoom|virtual event)',venue): return None,'online'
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
        req=urllib.request.Request(url,headers={'User-Agent':'PersonalEventRadar/0.8.5 (low frequency calendar reader)'})
        with urllib.request.urlopen(req,timeout=15) as r: html=r.read(2_000_000).decode('utf-8','replace')
        p=Parser(); p.feed(html); found=[]; raw=0; rejected=Counter()
        for block in p.blocks:
            try: data=json.loads(block)
            except ValueError: continue
            for x in walk(data):
                raw+=1; e,reason=normalize(x,source,now,status.setdefault('withdrawn',[]))
                if e: found.append(e)
                else: rejected[reason]+=1
        return found,dict(status,state='parsed' if found else 'no qualifying events' if raw else 'no structured events; manual review needed',count=len(found),raw=raw,rejected=dict(rejected))
    except Exception as e: return [],dict(status,state='fetch or parse failed',detail=type(e).__name__)

REGIONS = ('reno','sparks','carson city','truckee','tahoe','south lake tahoe','incline village','crystal bay','tahoe city','stateline','kings beach','olympic valley','verdi','minden','gardnerville','soda springs')


def token(value):
    return re.sub(r'[\W_]', '', clean(value).casefold())


def event_key(e):
    return token(e['name']), e['date'], e['time'], token(e['venue'])


# Exact, reviewed physical-venue alias: both source listings give
# 15275 Alder Creek Road, Truckee. Do not apply it to generic ski centers
# elsewhere, or use venue fuzzy matching to merge distinct performances.
TAHOE_DONNER_VENUES = {'crosscountryskicenter','tahoedonnercrosscountrycenter'}


def venue_identity(e):
    name = token(e['venue'])
    if name in TAHOE_DONNER_VENUES:
        try:
            u = urllib.parse.urlsplit(e.get('url',''))
        except ValueError:
            return name
        local = (clean(e.get('region')).casefold()=='truckee'
                 or (u.hostname=='hometownpost.events' and u.path.startswith('/truckee/events/')))
        if local:
            return 'tahoedonnercrosscountrycenter'
    return name


def folk_punk_alias(a, b):
    # Reviewed Dec 29 performance; don't treat arbitrary two-word prefixes
    # or simultaneous events at the same venue as interchangeable.
    return (a['date']==b['date']=='2026-12-29' and a['time']==b['time']=='18:00'
            and token(a['venue'])==token(b['venue'])=='leaddogbrewing'
            and {token(a['name']),token(b['name'])} <=
                {'folkpunk','folkpunknightwithlasttoleave'})



def chalet_alias(a,b):
    """Only the reviewed operator and tourism listings for this one activity:
    4:45 check-in is not a second performance of the 5 PM Chalet dinner."""
    if a.get('date')!=b.get('date') or a.get('region','').casefold()!='olympic valley' or b.get('region','').casefold()!='olympic valley': return False
    def signature(e):
        u=urllib.parse.urlsplit(e.get('url',''))
        return (token(e.get('name')),e.get('time'),token(e.get('venue')),u.hostname,u.path.rstrip('/'))
    return {signature(a),signature(b)}=={
        ('chaletdinnersnowshoetouratalpine','16:45','lastchairbarbaselodgethenguidedwalktothechaletatalpinemeadows','www.visittruckeetahoe.com','/things-to-do/events/chalet-dinner-snowshoe-tour-at-alpine'),
        ('chaletdinneratalpine','17:00','thechaletatalpine','www.palisadestahoe.com','/events-and-activities/activity-finder/chalet-dinner')}

def promoter_door(e):
    """A showtime alias may only originate in the reviewed promoter parser
    or a previously verified cache row, never from independent lead data."""
    try:
        u=urllib.parse.urlsplit(e.get('url',''))
        door=e.get('_reviewed_door_time','')
        if (u.scheme=='https' and u.hostname in ('lastchancepresents.com','www.lastchancepresents.com')
                and re.fullmatch(r'/events/[^/]+/?',u.path)
                and e.get('region','').casefold()=='reno' and token(e.get('venue'))=='clubundergroundreno'
                and isinstance(door,str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',door)
                and door<e['time']):
            return door
    except (ValueError,TypeError,KeyError,AttributeError): pass
    return ''


def promoter_alias(a,b):
    if a.get('date')!=b.get('date') or token(a.get('name'))!=token(b.get('name')) or token(a.get('venue'))!=token(b.get('venue')) or a.get('region','').casefold()!=b.get('region','').casefold(): return False
    if a.get('time')==b.get('time'): return False
    if a.get('url')!=b.get('url'): return False
    return promoter_door(a)==b.get('time') or promoter_door(b)==a.get('time')


def matches(a, b):
    if chalet_alias(a,b) or promoter_alias(a,b): return True
    if event_key(a)[1:3] != event_key(b)[1:3] or venue_identity(a) != venue_identity(b):
        return False
    if token(a['name']) == token(b['name']) or folk_punk_alias(a,b):
        return True
    # A shared calendar URL alone does not identify a performance.
    x, y = sorted((re.findall(r'\w+', e['name'].casefold()) for e in (a,b)), key=len)
    return (len(x) >= 3 and len(''.join(x)) >= 12 and y[:len(x)] == x
            and not any(word.isdigit() for word in y[len(x):]))


def blocked_performance(e, blocked):
    """Exact tombstones plus the reviewed Tahoe Donner physical-venue alias.
    Existing stored event keys/IDs remain unchanged. The alternate spelling
    must have the same time and title (or the same conservative title prefix).
    """
    key = event_key(e)
    if key in blocked:
        return True
    if e.get('region','').casefold()=='olympic valley':
        pair={('chaletdinnersnowshoetouratalpine',e['date'],'16:45','lastchairbarbaselodgethenguidedwalktothechaletatalpinemeadows'),('chaletdinneratalpine',e['date'],'17:00','thechaletatalpine')}
        if key in pair and pair & blocked: return True
    if (e['date'],e['time'],token(e['venue']))==('2026-12-29','18:00','leaddogbrewing') and token(e['name']) in {'folkpunk','folkpunknightwithlasttoleave'}:
        if any((n,d,t,v) in blocked for n in ('folkpunk','folkpunknightwithlasttoleave')
               for d,t,v in [key[1:]]):
            return True
    if venue_identity(e) != 'tahoedonnercrosscountrycenter':
        return False
    words = re.findall(r'\w+',e['name'].casefold())
    prefixes = {''.join(words[:i]) for i in range(3,len(words)+1)
                if len(''.join(words[:i]))>=12 and not any(w.isdigit() for w in words[i:])}
    for name, date, time, venue in blocked:
        if (date,time) != key[1:3] or venue not in TAHOE_DONNER_VENUES:
            continue
        if name == key[0] or name in prefixes or (len(words)>=3 and len(key[0])>=12
                and name.startswith(key[0]) and not any(ch.isdigit() for ch in name[len(key[0]):])):
            return True
    return False


def quality(e):
    text = clean(e.get('description'))
    if text.casefold() in ('see source for details.', '', e['name'].casefold()):
        return 0
    if re.search(r'cookie policy|privacy policy|accept all cookies|subscribe to our newsletter',text,re.I):
        return 0
    return len(text)


def combine(best, other):
    aliases = set(best.get('aliases', [])) | set(other.get('aliases', [])) | {other['id']}
    aliases.discard(best['id'])
    if aliases:
        best['aliases'] = sorted(aliases)
    # Correct the known dinner/check-in alias in the shared merge, not
    # only when an independently staged lead happens to be active.
    chalet=chalet_alias(best,other)
    if chalet and other['time']=='17:00':
        best.update(name=other['name'],time=other['time'],venue=other['venue'],region=other['region'],
                    description=other['description'],url=other['url'],source=other.get('source',other['url']),
                    checked_at=other.get('checked_at',best.get('checked_at')))
    if promoter_alias(best,other) and promoter_door(other):
        best.update(time=other['time'],_reviewed_door_time=other['_reviewed_door_time'])
    elif event_key(best)==event_key(other) and best.get('url')==other.get('url') and promoter_door(other):
        best['_reviewed_door_time']=other['_reviewed_door_time']
    if not chalet and quality(other) > quality(best):
        best['description'] = clean(other['description'])[:400]
    return best


def dedup(events):
    unique = {}
    for e in events:
        key = event_key(e)
        if key in unique:
            combine(unique[key], e)
        else:
            unique[key] = e
    return list(unique.values())



def publication_rejection(row, now):
    """Apply the same safety/preferences to *all* pipeline outputs, including
    cached rows. Do not change the row's stable ID or client feedback keys."""
    if not isinstance(row,dict) or not all(isinstance(row.get(k),str) and row[k].strip() for k in ('name','date','time','venue','region','url')):
        return 'invalid row'
    try:
        dt=datetime.strptime(row['date']+' '+row['time'],'%Y-%m-%d %H:%M').replace(tzinfo=TZ)
        if dt.strftime('%Y-%m-%d %H:%M')!=row['date']+' '+row['time']: return 'invalid row'
    except ValueError: return 'invalid row'
    if dt<=now or dt.date()>now.date()+timedelta(days=30): return 'outside window'
    if row['region'].casefold() not in REGIONS or row['region'].casefold()=='tahoe': return 'missing or outside locality'
    try:
        u=urllib.parse.urlsplit(row['url'])
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443): return 'invalid URL'
    except ValueError: return 'invalid URL'
    if withdrawn_status(row) or 'rescheduled' in str(row.get('eventStatus','')).lower(): return 'status'
    from weekly_sources import locality
    _, where=locality(row.get('address',''))
    if where=='outside locality': return 'missing or outside locality'
    if dt.weekday()<5 and (dt.hour,dt.minute)<(17,30): return 'weekday hours'
    if dt.hour==dt.minute==0 and not re.search(r'\b(?:starts?|begins?|showtime|start time)\s*(?:at|:)\s*(?:midnight|12:00\s*am)\b',clean(row.get('description')),re.I):
        return 'unconfirmed midnight'
    return rejection(row['name'],row['venue'],clean(row.get('address')))


def repair_locality(row):
    """Correct cached rows only from explicit structured address evidence or
    a narrowly reviewed, city-scoped Hometown Post listing URL. Never infer a
    city from a title alone; retain the original performance ID."""
    from weekly_sources import locality, CITY_STATE
    address=clean(row.get('address'))
    city,_=locality(address)
    if not city:
        # normalize previously flattened structured city/state/ZIP without a
        # comma. locality() accepts this form when it is the complete address.
        for c,state in CITY_STATE.items():
            if re.fullmatch(re.escape(c)+r'\s+(?:'+state+r')(?:\s+\d{5})?',address,re.I): city=c.title(); break
    if city: row['region']=city.title()
    elif row.get('url'):
        try: u=urllib.parse.urlsplit(row['url'])
        except ValueError: return row
        m=re.fullmatch(r'/(reno|sparks|truckee)/events/[^/]+/?',u.path)
        if u.hostname=='hometownpost.events' and m and m[1]!='reno':
            # The city-scoped Truckee event URL alone is not physical locality
            # for arbitrary venues; only the exact downtown Truckee venue.
            if token(row['venue'])=='downtowntruckeemultiplevenues' and m[1]=='truckee': row['region']='Truckee'
    if clean(row.get('region')).casefold() in REGIONS: row['region']=clean(row['region']).title()
    return row

def scrub_event(row, now):
    required = ('name','date','time','venue','region','description','url')
    if not isinstance(row,dict) or not all(isinstance(row.get(k),str) and row[k].strip() for k in required):
        return None, 'invalid'
    try:
        url = urllib.parse.urlsplit(row['url'])
        if (row['region'].strip().casefold() not in REGIONS or url.scheme != 'https'
                or not url.hostname or url.username or url.password or url.port not in (None,443)):
            return None, 'invalid'
        dt = datetime.strptime(row['date']+' '+row['time'], '%Y-%m-%d %H:%M').replace(tzinfo=TZ)
    except ValueError:
        return None, 'invalid'
    if dt < now:
        return None, 'expired'
    if dt.date() > now.date()+timedelta(days=30):
        return None, 'outside_window'
    listing = dict(name=row['name'], startDate=dt.isoformat(), location={'name':row['venue'],'address':row['region']},
                   description=row['description'], url=row['url'], eventStatus=row.get('eventStatus'))
    e, _ = normalize(listing, (row['venue'],row['region'],row['url']), now)
    if not e or not e['name'] or not e['venue'] or 'MovedOnline' in str(row.get('eventStatus')):
        return None, 'invalid'
    if promoter_door(row): e['_reviewed_door_time']=row['_reviewed_door_time']
    e.update(weekly_scrub=True, verification='Weekly scrub dated listing · recheck organizer',
             checked_at=row.get('checked_at'))
    return e, None


def merge_weekly_scrub(events, now, path=None, previous=()):
    path = path or ROOT/'weekly_scrub.json'
    report = dict(active=0, added=0, matched=0, expired=0, invalid=0, outside_window=0,
                  duplicates_removed=0, status='missing')
    if not path.exists():
        return report
    try:
        data = json.loads(path.read_text())
        if not isinstance(data['events'], list):
            raise ValueError()
    except (ValueError, KeyError, OSError, TypeError):
        report['status'] = 'invalid'
        return report
    report.update(status=data.get('status','loaded'), scrub_date=data.get('scrub_date'),
                  attempt=data.get('attempt', {}))
    rows = []
    for row in data['events']:
        e, reason = scrub_event(row, now)
        if reason:
            report[reason] += 1
            continue
        e['checked_at'] = e['checked_at'] or data.get('scrub_date')
        rows.append(e)
    merged = []
    for e in events.values():
        e.pop('weekly_scrub',None)
    for e in [*events.values(), *rows]:
        best = next((v for v in merged if matches(v,e)), None)
        if best is None:
            merged.append(e)
            if e.get('weekly_scrub'):
                report['added'] += 1
            continue
        was_chalet_alias=chalet_alias(best,e)
        combine(best,e)
        report['duplicates_removed'] += 1
        if e.get('weekly_scrub'):
            if not best.get('weekly_scrub'):
                report['matched'] += 1
            best.update(weekly_scrub=True, verification=e['verification'])
            # The old Hometown investigator labels this Truckee venue Reno.
            # Keep the surviving ID/feedback but use the verified locality.
            if (venue_identity(best)==venue_identity(e)=='tahoedonnercrosscountrycenter'
                    and clean(e.get('region')).casefold()=='truckee'):
                best['region']=e['region']
            if not was_chalet_alias and best.get('url') == best.get('source') and e.get('url') != best.get('url'):
                best['url'] = e['url']
    # A later verified correction may collapse two rows that had already
    # been emitted in the same merge (door and actual showtime).
    distinct_by_key={}
    for e in merged:
        key=(event_key(e),e['region'].casefold())
        if key in distinct_by_key: combine(distinct_by_key[key],e)
        else: distinct_by_key[key]=e
    distinct=list(distinct_by_key.values())
    report['duplicates_removed']+=len(merged)-len(distinct)
    merged=distinct
    surviving = {e["id"] for e in merged}
    events.clear()
    for e in merged:
        # Clients may skip several feeds. Keep aliases across daily refreshes.
        for old in previous:
            if old['id'] == e['id'] or (old['id'] not in surviving and matches(old,e)):
                aliases = set(e.get('aliases',[])) | set(old.get('aliases',[])) | {old['id']}
                aliases.difference_update(surviving)
                if aliases:
                    e['aliases'] = sorted(aliases)
        events[e['id']] = e
    report['active'] = sum(bool(e.get('weekly_scrub')) for e in merged)
    return report


def main():
    now=datetime.now(TZ); sources=json.loads((ROOT/'sources.json').read_text()); events={}; coverage=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for rows,status in pool.map(lambda s:scan(s,now),sources):
            coverage.append(status)
            for e in rows:
                if e['id'] in events:
                    combine(events[e['id']],e)
                else:
                    events[e['id']]=e
    path=ROOT/'feed.json'; old=json.loads(path.read_text()) if path.exists() else {}; failed={s['url'] for s in coverage if s['state']!='parsed' and s['url']}
    for e in old.get('events',[]):
        if e.get('source') in failed and (e['date'],e['time'])>(now.date().isoformat(),now.strftime('%H:%M')) and e['id'] not in events and not rejection(e['name'],e['venue'],e.get('address','')):
            events[e['id']]=dict(e,name=clean(e['name']),description=clean(e.get('description')),verification='stale; recheck source')
    rows=dedup(events.values()); feed=dict(generated_at=now.isoformat(),events=sorted(rows,key=lambda e:(e['date'],e['time'])),coverage=coverage,scanner_version='0.8.5',duplicates_removed=len(events)-len(rows))
    path.write_text(json.dumps(feed,ensure_ascii=False,indent=2)); print(f'{len(rows)} events; {len(coverage)} source checks')
if __name__=='__main__': main()

