"""Reviewed event-detail adapters from the Dec 30 discovery audit.

No discovery from search snippets, generic recurrence prose, or lead-provided
metadata. Exact public hosts and routes; source-local visible event fields.
The venue/postcode mappings are reviewed physical addresses, not city guesses.
"""
import re
from datetime import datetime
from urllib.parse import urlsplit
from html.parser import HTMLParser
from extraction import Tree, nodes
from scan import TZ, clean, token

DETAIL_PATHS = {
    'tickettailor.com': r'/events/(?:metalesquereno|tahoephilharmonic)/\d+',
    'eventbrite.com': r'/e/[^/]+-tickets-\d+',
    'givebutter.com': r'/1227-a-warm-winter-welcome-st-johns-reno',
    'midnightcoffeeroasting.com': r'/event/[^/]+',
    'carsonnvmuseum.org': r'/event/[^/]+',
    'lastchancepresents.com': r'/events/[^/]+',
    'upside-down-universe.com': r'/events/[^/]+',
    'palisadestahoe.com': r'/events-and-activities/activity-finder/chalet-dinner',
    'axs.com': r'/events/1682803/alex-ramon-magic-tickets',
    'visitlaketahoe.com': r'/event/master-of-illusion-alex-ramon-magic-show-at-harrahs-lake-tahoe/2026-12-30',
    'thelofttahoe.com': r'/magic',
}
CALENDAR_URLS = (
    'https://midnightcoffeeroasting.com/events/',
    'https://www.carsonnvmuseum.org/upcoming-events/',
    'https://lastchancepresents.com/events/',
    'https://renoimprov.org/shows/',
    'https://www.upside-down-universe.com/events',
    'https://www.tickettailor.com/events/tahoephilharmonic/',
)
# Explicit reviewed address fields as displayed on organizer/venue and ticket
# pages. A zip alone (or arbitrary venue with the same zip) is insufficient.
TICKET_VENUES = (
    ("Shim's Tavern", r"Shim['’]s Tavern,?\s+89501\b", 'Reno', 'NV'),
    ("Saint Patrick's Episcopal Church", r"Saint Patrick['’]s Episcopal Church\s*\|\s*341 Village Blvd,?\s+Incline Village,?\s+89451\b", 'Incline Village', 'NV'),
    ('Assumption Catholic Church', r'Assumption Catholic Church\s*\|\s*10930 Alder Dr,?\s+Truckee,?\s+CA\s+96161\b', 'Truckee', 'CA'),
    ('Shepherd of the Mountains', r'Shepherd of the Mountains\s*\|\s*955 W Peckham Ln,?\s+Reno,?\s+NV,?\s+89509\b', 'Reno', 'NV'),
)
MONTH = r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
CLOCK = r'(\d{1,2}(?::\d{2})?\s*[AP]M)'
DATE = rf'({MONTH})\s+(\d{{1,2}}),?\s+(20\d{{2}})'
DAY = r'(?:Mon(?:day)?|Tue(?:sday)?|Wed(?:nesday)?|Thu(?:rsday)?|Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?),?\s*'
CANCEL = re.compile(r'\b(?:cancell?ed|postponed|rescheduled|moved online|sold out)\b',re.I)

class Visible(HTMLParser):
    def __init__(self):
        super().__init__(); self.skip=0; self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('head','script','style','template','noscript'): self.skip+=1
    def handle_endtag(self,tag):
        if tag in ('head','script','style','template','noscript'): self.skip=max(0,self.skip-1)
    def handle_data(self,s):
        if not self.skip and s.strip(): self.parts.append(s.strip())

def visible(html):
    p=Visible(); p.feed(html); return clean(' '.join(p.parts))

def host(url): return (urlsplit(url).hostname or '').removeprefix('www.')
def detail(url):
    u=urlsplit(url); p=DETAIL_PATHS.get(host(url))
    return bool(p and re.fullmatch(p,u.path.rstrip('/')))

def headings(html):
    tree=Tree(); tree.feed(html)
    return [clean(n.text()) for n in nodes(tree.root) if n.tag=='h1' and clean(n.text())]

def event_stamp(month,day,year,clock):
    clock=re.sub(r'\s+','',clock).upper()
    if ':' not in clock: clock=clock[:-2]+':00'+clock[-2:]
    for form in ('%B %d %Y %I:%M%p','%b %d %Y %I:%M%p'):
        try: return datetime.strptime(f'{month} {day} {year} {clock}',form).replace(tzinfo=TZ).isoformat()
        except ValueError: pass
    return None

def make(name,stamp,venue,city,state,url,desc='',status='',**extra):
    return dict({'@type':'Event','name':name,'startDate':stamp,'location':{'@type':'Place','name':venue,
        'address':{'addressLocality':city,'addressRegion':state}},'url':url,'description':desc,
        'eventStatus':status},**extra)

def event_section(s,name,maxlen=1600):
    # A title and the nearby details, not a page-wide title/date/address bag.
    m=re.search(re.escape(name),s,re.I)
    return s[m.end():m.end()+maxlen] if m else ''

def ticket_tailor(html,url,s,name):
    # Ticket Tailor repeats the heading and start/end row. Both copies must
    # agree if present. The event's own location follows its time range.
    pat=rf'{re.escape(name)}\s+{DAY}{DATE}\s+{CLOCK}\s*[-–—]\s*{CLOCK}\s+'
    calls=list(re.finditer(pat,s,re.I)); out=[]
    for m in calls:
        stamp=event_stamp(*m.groups()[:4]); tail=s[m.end():m.end()+200]
        for venue,p,city,state in TICKET_VENUES:
            if re.match(p,tail,re.I) and stamp:
                out.append(make(name,stamp,venue,city,state,url,'Live performance at '+venue))
    # All displayed rows must identify one performance; an ambiguous detail
    # cannot be rescued by taking whichever date matches an intake lead.
    if not out or len({(v['startDate'],v['location']['name']) for v in out})!=1: return []
    return out[:1]

def squarespace(html,url,s,name):
    # Squarespace uses a single event heading followed by full date, start,
    # end and event address. The exact venue and street are independently
    # visible; structured fields, when present, must agree (caller checks).
    m=re.match(rf'\s*{DAY}{DATE}\s+{CLOCK}\s+{CLOCK}\s+(Potentialist Workshop / Savage Mystic Gallery)\s+836 East 2nd Street\s+Reno,?\s+NV,?\s+89502\b',event_section(s,name,700),re.I)
    if not m: return []
    stamp=event_stamp(*m.groups()[:4]); venue=m[6]
    return [make(name,stamp,venue,'Reno','NV',url,'Immersive art and cultural event at the Potentialist Workshop')] if stamp else []

def eventbrite(html,url,s,name):
    section=event_section(s,name,1800)
    # The venue/city immediately precede the actual dated ticket block; a
    # separate physical address must agree. No inferred locality from slug.
    m=re.search(rf'(Sierra View Library)\s+Reno,?\s+NV\s+{DAY}{DATE}\s*[•·@-]?\s*{CLOCK}\s*[-–—]\s*{CLOCK}',section,re.I)
    if not m or not re.search(r'Sierra View Library,?\s+4001 S Virginia St,?\s+Reno,?\s+NV\s+89502',section,re.I): return []
    stamp=event_stamp(*m.groups()[1:5])
    return [make(name,stamp,m[1],'Reno','NV',url,'Public documentary film screening')] if stamp else []

def givebutter(html,url,s,name):
    # This reviewed organizer campaign uses a numeric date in the title and
    # a matching weekday/month/day with explicit local start below it.
    pat=r'^1\.2\.27:\s*(A Warm Winter Welcome: Brass Quintet, Organ & New Year Sing-Alongs)\s*[—–-]\s*St\.\s*John[’\']s Presbyterian Church,\s*RENO$'
    m=re.fullmatch(pat,name,re.I)
    if not m or not re.search(r'Organized by Higher Elevation Music\b',s,re.I): return []
    if not re.search(r'Saturday, January 2\s*@\s*3\s*PM\s+PST\s+In Person\s+1070 W Plumb Ln,\s*Reno,\s*NV\s+89509',s,re.I): return []
    return [make(m[1],'2027-01-02T15:00:00-08:00',"St. John's Presbyterian Church",'Reno','NV',url,'Brass quintet and organ concert',_source_title=name)]

def wp_detail(html,url,s,name,h):
    section=event_section(s,name,2700)
    if h=='carsonnvmuseum.org':
        m=re.match(rf'\s*{DATE}\s*@\s*{CLOCK}\s*[-–—]\s*{CLOCK}',section,re.I)
        addr=re.search(r'Nevada State Museum, Carson City,\s*600 North Carson St,\s*Carson City,\s*NV\s+89701',section,re.I)
        if not m or not addr: return []
        stamp=event_stamp(*m.groups()[:4]); venue='Nevada State Museum, Carson City';city='Carson City'
    else:
        # The Events Calendar detail gives a date with ISO year in Details,
        # not an arbitrary date in a post or footer. The start is first.
        m=re.search(rf'Date:\s*{MONTH}\s+\d{{1,2}}\s*\((20\d{{2}}-\d{{2}}-\d{{2}})\)\s*Time:\s*{CLOCK}\s*[-–—]\s*{CLOCK}',section,re.I)
        # Some TEC pages render the ISO date only as accessibility text;
        # do not manufacture a year if the raw HTML omits it. JSON-LD is preferred.
        if not m or not re.search(r'Venue\s+Midnight Coffee Roasting\s+1401 South Virginia St\.?\s+Reno,?\s+NV',section,re.I): return []
        d=datetime.fromisoformat(m[1]); stamp=event_stamp(d.strftime('%B'),d.day,d.year,m[2]);venue='Midnight Coffee Roasting';city='Reno'
    return [make(name,stamp,venue,city,'NV',url,'Local event at '+venue)] if stamp else []

def promoter(html,url,s,name):
    section=event_section(s,name,1800).split('More Events',1)[0]
    # The top event header is the door time; the actual performance and
    # door times are individually labeled inside the same event detail.
    m=re.search(rf'{DAY}(\d{{1,2}})\s+({MONTH})\s+(20\d{{2}}),?\s+{CLOCK}\s*[-–—]\s*{CLOCK}\s+P[SD]T\s+Doors open\s+{CLOCK}\s+P[SD]T',section,re.I)
    venue=re.search(r'(Club Underground Reno)\s+555 E 4th St,\s*Reno,\s*NV,?\s*89512',section,re.I)
    if not m or not venue: return []
    stamp=event_stamp(m[2],m[1],m[3],m[4]); door=event_stamp(m[2],m[1],m[3],m[6]);
    if not stamp or not door or door>stamp: return []
    return [make(name,stamp,venue[1],'Reno','NV',url,'Live concert at Club Underground Reno',_door_start=door)]

def axs(html,url,s,name):
    if token(name)!='alexramonmagic': return []
    m=re.search(rf'(?:Wed\s*\(Wednesday\)\s*)?Dec(?:\s*\(December\))?\s+(\d{{1,2}}),\s+(20\d{{2}})\s*[-–—]\s*{CLOCK}\s+Alex Ramon\s*[-–—]\s*Magic\s+South Shore Showroom\s*[-–—]\s*Harrah[’\']s Lake Tahoe,\s*Stateline,\s*NV',s,re.I)
    if not m or not re.search(r'15 Highway 50,\s*Stateline,\s*NV',s,re.I): return []
    stamp=event_stamp('Dec',m[1],m[2],m[3])
    return [make('Alex Ramon Magic',stamp,"South Shore Room at Harrah's Lake Tahoe",'Stateline','NV',url,'Live magic show')] if stamp else []

def notice(s):
    if re.search(r'(?i)\b(?:this|the) (?:event|show|performance) (?:has been|is|was) (?:cancell?ed|postponed|rescheduled|moved online)\b',s):
        return 'EventCancelled'
    return ''


def records(html,url):
    """Return well-scoped alternate structured records from reviewed pages."""
    if not detail(url): return []
    h=host(url); s=visible(html); hs=headings(html)
    if not hs or len({token(x) for x in hs})!=1: return []
    name=hs[0]
    if h=='tickettailor.com': out=ticket_tailor(html,url,s,name)
    elif h=='upside-down-universe.com': out=squarespace(html,url,s,name)
    elif h=='eventbrite.com': out=eventbrite(html,url,s,name)
    elif h=='givebutter.com': out=givebutter(html,url,s,name)
    elif h in ('midnightcoffeeroasting.com','carsonnvmuseum.org'): out=wp_detail(html,url,s,name,h)
    elif h=='lastchancepresents.com': out=promoter(html,url,s,name)
    elif h=='axs.com': out=axs(html,url,s,name)
    else: return []
    # Do not override cancellation with fallback, including an explicit
    # cancellation notice outside the parsed section. Refund/cancellation
    # policy phrases do not match these past-tense status words unless ambiguous.
    if notice(s):
        return [dict(r,eventStatus=notice(s)) for r in out]
    # Ambiguous status words never create a tombstone. Generic refund terms
    # are not an event-specific cancellation notice.
    status_text=re.sub(r'(?i)no refunds for postponed events', '',s)
    if CANCEL.search(status_text): return []
    return out


def compatible(raw, alt):
    """Repair missing fields only. Never override wrong date/city/status.
    One exception is the reviewed promoter's explicitly labeled door time.
    """
    if token(raw.get('name')) not in {token(alt['name']),token(alt.get('_source_title') or alt['name'])}: return False
    try:
        dt=datetime.fromisoformat(raw['startDate'].replace('Z','+00:00'))
        dt=dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt.astimezone(TZ)
        options=[alt['startDate'],alt.get('_door_start')]
        if not any(v and datetime.fromisoformat(v)==dt for v in options): return False
    except (ValueError,TypeError,KeyError,AttributeError): return False
    loc=raw.get('location')
    if not isinstance(loc,dict): return False
    if 'VirtualLocation' in str(loc.get('@type')): return False
    va=alt['location']; addr=loc.get('address')
    locname=clean(loc.get('name'))
    ticket_match=host(alt['url'])=='tickettailor.com' and any(v==va['name'] and re.fullmatch(p+r'(?:,?\s+\d{5})?',locname,re.I) for v,p,_,_ in TICKET_VENUES)
    if locname and token(locname)!=token(va['name']) and not ticket_match: return False
    if isinstance(addr,dict):
        if addr.get('addressLocality') and token(addr['addressLocality'])!=token(va['address']['addressLocality']): return False
        if host(alt['url'])=='tickettailor.com' and addr.get('postalCode'):
            zips={"Shim's Tavern":'89501',"Saint Patrick's Episcopal Church":'89451','Assumption Catholic Church':'96161','Shepherd of the Mountains':'89509'}
            if clean(addr['postalCode'])!=zips.get(va['name']): return False
        addresses={
            "Saint Patrick's Episcopal Church":'341 Village Blvd',
            'Assumption Catholic Church':'10930 Alder Dr',
            'Shepherd of the Mountains':'955 W Peckham Ln',
            'Potentialist Workshop / Savage Mystic Gallery':'836 East 2nd Street',
            'Sierra View Library':'4001 S Virginia St',
            "St. John's Presbyterian Church":'1070 W Plumb Ln',
            'Nevada State Museum, Carson City':'600 North Carson St',
            'Midnight Coffee Roasting':'1401 South Virginia St',
            'Club Underground Reno':'555 E 4th St',
            "South Shore Room at Harrah's Lake Tahoe":'15 Highway 50',
        }
        if addr.get('streetAddress') and va['name'] in addresses and token(addr['streetAddress'])!=token(addresses[va['name']]): return False
        if addr.get('addressRegion') and token(addr['addressRegion']) not in (token(va['address']['addressRegion']), 'nevada' if va['address']['addressRegion']=='NV' else 'california'): return False
    elif addr:
        # Nonempty raw text is evidence, not an empty field. Only replace it
        # when it is the same reviewed physical address or venue+zip.
        if host(alt['url'])=='tickettailor.com':
            if not any(v==va['name'] and (re.fullmatch(p+r'(?:,?\s+\d{5})?',clean(addr),re.I) or (re.fullmatch(r'\d{5}',clean(addr)) and p.endswith(clean(addr)+r'\b'))) for v,p,_,_ in TICKET_VENUES): return False
        elif host(alt['url'])=='upside-down-universe.com':
            if not re.fullmatch(r'836 East 2nd Street(?:,?\s+Reno,?\s+NV,?\s+89502(?:\s+United States)?)?',clean(addr),re.I): return False
        else:
            from weekly_sources import locality
            city,reason=locality(addr)
            if reason or token(city)!=token(va['address']['addressLocality']): return False
    return True


def reconcile_records(items, extra, html='', url=''):
    # On an exact single-event detail, an explicit event-status notice wins
    # even when the visible layout cannot be parsed. Do not tombstone a
    # calendar, unrelated item, or merely sold-out show.
    if url and detail(url) and notice(visible(html)):
        hs=headings(html)
        if len({token(x) for x in hs})==1:
            items=[dict(r,eventStatus=notice(visible(html))) if token(r.get('name'))==token(hs[0]) else r for r in items]
    if not extra:
        # Promoter schema may expose doors rather than the true start.
        # Keep explicit cancellation evidence but require showtime evidence
        # for positive verification on this source.
        if url and host(url)=='lastchancepresents.com':
            items=[r for r in items if re.search('cancel|postpon|reschedul|movedonline',str(r.get('eventStatus')),re.I)]
        return items,0
    if not items:
        # Visible-only promoter pages must retire both identities too.
        door_withdrawals=[dict(a,startDate=a['_door_start']) for a in extra if a.get('_door_start') and a['_door_start']!=a['startDate'] and re.search('cancel|postpon|movedonline',str(a.get('eventStatus')),re.I)]
        return extra+door_withdrawals,len(extra)
    out=list(items); repaired=0; contradicted=set(); extra_withdrawals=[]
    for a in extra:
        same=[i for i,r in enumerate(items) if compatible(r,a)]
        # For compatible schema copies of the exact same performance,
        # repair every copy; withdrawal evidence wins over positive copies.
        withdrawals=[i for i in same if re.search('cancel|postpon|reschedul|movedonline',str(items[i].get('eventStatus')),re.I)]
        for i in same:
            r=items[i]
            location=dict(a['location'])
            if isinstance(r.get('location',{}).get('address'),dict):
                location['address']=dict(r['location']['address'],**location['address'])
            replacement=dict(r,name=a['name'],location=location)
            if a.get('_door_start'): replacement.update(startDate=a['startDate'],_door_start=a['_door_start'])
            if a.get('eventStatus') and not r.get('eventStatus'): replacement['eventStatus']=a['eventStatus']
            if a.get('eventStatus') and r.get('eventStatus') and not re.search('cancel|postpon|reschedul|movedonline',str(r['eventStatus']),re.I):
                replacement['eventStatus']=a['eventStatus']
            if re.search('cancel|postpon|movedonline',str(replacement.get('eventStatus')),re.I) and a.get('_door_start') and r['startDate']!=replacement['startDate']:
                # Also retire the formerly published door-time identity.
                extra_withdrawals.append(dict(r,eventStatus=replacement['eventStatus'],location=location,name=a['name']))
            if not r.get('description'): replacement['description']=a['description']
            out[i]=replacement; repaired+=1
        if withdrawals and a.get('_door_start'):
            contradicted.update(i for i in same if i not in withdrawals)
        # Conflicting records for the *same* named event detail are not
        # positive evidence. Keep explicit status records for withdrawal.
        for i,r in enumerate(items):
            if i not in same and token(r.get('name')) in {token(a['name']),token(a.get('_source_title') or a['name'])} and not re.search('cancel|postpon|reschedul|movedonline',str(r.get('eventStatus')),re.I):
                contradicted.add(i)
    return [r for i,r in enumerate(out) if i not in contradicted]+extra_withdrawals,repaired

# Alternate public evidence for two ticket URLs whose direct retrieval failed.
# Only these exact relationships are reviewed; never follow links supplied by
# the lead, nor fall back after an explicit cancellation or contradictory date.
ALEX_TICKET='https://www.ticketmaster.com/event/3900655AB94DA060'
ALEX_ALT='https://www.axs.com/events/1682803/alex-ramon-magic-tickets'
ALEX_DMO='https://visitlaketahoe.com/event/master-of-illusion-alex-ramon-magic-show-at-harrahs-lake-tahoe/2026-12-30/'
ALEX_ORG='https://www.alexramonmagic.com/tahoe'
LOFT_URL='https://www.thelofttahoe.com/magic'
CHALET_URL='https://www.palisadestahoe.com/events-and-activities/activity-finder/chalet-dinner'
CHALET_DMO='https://www.visittruckeetahoe.com/things-to-do/events/chalet-dinner-snowshoe-tour-at-alpine'


def loft_record(html,lead):
    # Organizer's calendar lists separate cards, each with the exact Tixr
    # destination. Match the dated title/start in that same card, not a
    # generic recurring show schedule. The reviewed official theater is
    # in South Lake Tahoe; this card must still carry its own exact ticket ID.
    if host(lead['url'])!='tixr.com' or lead['venue']!='The Loft Tahoe' or lead['region']!='South Lake Tahoe': return None
    s=visible(html)
    if not re.search(r'The Loft Theatre is South Lake Tahoe[’\']s',s,re.I): return None
    tree=Tree();tree.feed(html)
    href=urlsplit(lead['url']); dt=datetime.strptime(lead['date']+' '+lead['time'],'%Y-%m-%d %H:%M')
    stamp=dt.strftime('%B')+' '+str(dt.day)+', '+str(dt.year)
    clock=str(dt.hour%12 or 12)+':'+dt.strftime('%M')+' '+('PM' if dt.hour>=12 else 'AM')
    card_re=re.compile(re.escape(lead['name'])+r'\s+'+re.escape(stamp)+r'\s+'+re.escape(clock)+r'\b',re.I)
    def visit(node):
        if node.tag not in ('head','script','style','template','noscript'):
            for c in node.children:
                if hasattr(c,'tag'): yield from visit(c)
            txt=clean(node.text())
            if len(txt)>550 or not card_re.search(txt): return
            links=[urlsplit(n.a.get('href','')) for n in nodes(node) if n.tag=='a' and n.a.get('href')]
            ticket_links=[u for u in links if (u.hostname or '').removeprefix('www.')=='tixr.com']
            if len(ticket_links)==1 and ticket_links[0].scheme=='https' and ticket_links[0].path.rstrip('/')==href.path.rstrip('/'):
                yield txt
    cards=list(visit(tree.root))
    if not cards: return None
    status='EventCancelled' if any(re.search(r'(?i)\b(?:cancell?ed|postponed|rescheduled|moved online)\b',c) for c in cards) else ''
    if any(re.search(r'(?i)\bsold out\b',c) for c in cards): return None
    if re.search(r'(?i)\b(?:all shows|all performances|the theater|the theatre) (?:are|is|have been) (?:closed|cancell?ed|postponed)\b',s): status='EventCancelled'
    return make(lead['name'],dt.replace(tzinfo=TZ).isoformat(),'The Loft Tahoe','South Lake Tahoe','CA',LOFT_URL,'Live theatrical magic performance',status)


def chalet_record(html,lead,other):
    # Two authorities: the operator's exact season schedule and explicit
    # start, plus the destination authority's full dated occurrence with
    # public physical address/check-in. January belongs to the explicit
    # second year of the displayed 2026/27 season, no recurrence expansion.
    if lead['url']!=CHALET_URL or lead['name']!='Chalet Dinner at Alpine' or lead['venue']!='The Chalet at Alpine' or lead['region']!='Olympic Valley' or lead['time']!='17:00': return None
    s=visible(html); d=visible(other); dt=datetime.strptime(lead['date'],'%Y-%m-%d')
    status='EventCancelled' if re.search(r'(?i)\b(?:this|the) (?:event|dinner) (?:has been|is|was) (?:cancell?ed|postponed|rescheduled)\b',s+' '+d) else ''
    section=re.search(r'\b(20\d{2})/(\d{2}) Chalet Dinner Dates\s+(.{1,500}?)Your Evening at The Chalet\b',s,re.I)
    if not section or dt.year!=int(section[1])+(dt.month<7) or int(section[2])!=(int(section[1])+1)%100: return None
    if not re.search(r'\b'+dt.strftime('%B')+r'\s+'+str(dt.day)+r'\b',section[3],re.I): return None
    if not re.search(r'Time:\s*5:00\s*[–—-]\s*8:30\s*PM\s+Check-In:\s*Last Chair Bar by 4:45\s*PM\s+Location:\s*The Chalet at Alpine',s,re.I): return None
    full=dt.strftime('%B')+' '+str(dt.day)+', '+str(dt.year)
    if not re.search(re.escape(full)+r'\s+4:45\s*[-–—]\s*8:30\s*pm',d,re.I): return None
    if not re.search(r'Last Chair Bar base lodge, then guided walk to The Chalet at Alpine Meadows\s+2600 Alpine Meadows Rd\.?\s+Olympic Valley,?\s+CA\s+96145',d,re.I): return None
    return make(lead['name'],dt.replace(hour=17,tzinfo=TZ).isoformat(),lead['venue'],'Olympic Valley','CA',CHALET_URL,'Guided winter walk and dinner at The Chalet. Check in by 4:45 PM at Last Chair Bar.',status)
