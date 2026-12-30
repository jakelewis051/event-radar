"""Narrow weekly-source adapters for evidenced local listings.

No generic prose-to-event inference. Each HTML adapter requires explicit date,
start time, venue and city in the event's own fields; schedule summaries and
recurrence rules alone never authorize publication.
"""
import re
from datetime import datetime
from urllib.parse import urlsplit, urljoin
from extraction import Tree, nodes
from scan import REGIONS, clean, rejection

# Require an explicit city + matching state in a positional address field.
# A mention of Reno in a street name, description or another city's address
# does not prove locality. No inference from a venue name or source city.
CITY_STATE = {
    'reno': 'NV|Nevada', 'sparks': 'NV|Nevada', 'carson city': 'NV|Nevada',
    'truckee': 'CA|California', 'south lake tahoe': 'CA|California',
    'incline village': 'NV|Nevada', 'crystal bay': 'NV|Nevada',
    'tahoe city': 'CA|California', 'stateline': 'NV|Nevada',
    'kings beach': 'CA|California', 'olympic valley': 'CA|California',
    'verdi': 'NV|Nevada|CA|California', 'minden': 'NV|Nevada',
    'gardnerville': 'NV|Nevada', 'soda springs': 'CA|California',
}
ADDRESS_TAIL = re.compile(
    r'(?:^|,\s*)(?P<city>' + '|'.join(re.escape(c) for c in sorted(CITY_STATE,key=len,reverse=True)) +
    r'),?\s+(?P<state>NV|CA|Nevada|California)(?:,?\s+\d{5}(?:-\d{4})?)?'
    r'(?:,?\s+(?:USA|US|United States(?: of America)?))?\s*$', re.I)


def locality(address):
    if isinstance(address, dict):
        city = clean(address.get('addressLocality'))
        state = clean(address.get('addressRegion'))
        if city.casefold() not in REGIONS:
            return '', 'outside locality' if city else 'missing city'
        # Preserve existing structured localities when state is not present,
        # but reject a contradictory explicit state.
        if state and city.casefold() in CITY_STATE and not re.fullmatch(CITY_STATE[city.casefold()],state,re.I):
            return '', 'outside locality'
        return city.title(), None
    if isinstance(address, str):
        m = ADDRESS_TAIL.search(clean(address))
        if m:
            city, state = m.group('city','state')
            if re.fullmatch(CITY_STATE[city.casefold()],state,re.I):
                return city.title(), None
            return '', 'outside locality'
        if rejection('', '', address)=='outside region':
            return '', 'outside locality'
    return '', 'missing city'


def by_class(root, name):
    return [n for n in nodes(root) if name in (n.a.get('class') or '').split()]


def one(root, name):
    values = by_class(root,name)
    return values[0] if len(values)==1 else None


def text(node):
    return node.text() if node is not None else ''


def explicit_status(title):
    # The prefix is presentation, not part of the original event identity.
    m = re.match(r'^\s*(?:event\s+)?(cancell?ed|postponed)\s*[:—–-]\s*(.+)$', title, re.I)
    if m:
        return m.group(2).strip(), 'EventPostponed' if m.group(1).lower()=='postponed' else 'EventCancelled'
    return title, ''


def record(title,start,venue,city,state,description,url):
    title,status = explicit_status(title)
    if not status:
        notice = re.search(r'(?i)(?:^|[.!?]\s+)(?:this|the) event (?:has been|is|was) (cancell?ed|postponed)\b',description)
        if notice:
            status = 'EventPostponed' if notice[1].lower()=='postponed' else 'EventCancelled'
    return {'@type':'Event','name':title,'startDate':start,'location':{
        '@type':'Place','name':venue,'address':{'addressLocality':city,'addressRegion':state}},
        'description':description,'url':url,'eventStatus':status}


def truckee(root,url):
    """Drupal event detail, not the date-only calendar teasers."""
    detail = one(root,'node-details')
    if not detail:
        return [], {'missing event fields':1}
    title = [n for n in nodes(root) if n.tag=='h1']
    address = one(detail,'field--name-field-address')
    schedule = one(detail,'field--name-field-date-recur')
    description = text(one(root,'field--name-body'))
    if len(title)!=1 or not address or not schedule:
        return [], {'missing event fields':1}
    venue,city,state = (text(one(address,c)) for c in ('organization','locality','administrative-area'))
    # Each next_instance contains start and optional end; never parse end
    # as another performance or expand a recurring rule.
    rows=[]
    for instance in by_class(schedule,'next_instance'):
        times = [n.a.get('datetime','') for n in nodes(instance) if n.tag=='time']
        if times:
            rows.append(record(text(title[0]),times[0],venue,city,state,description,url))
    return rows, {} if rows else {'missing explicit start':1}


def kunr(root,url):
    """NPR/Brightspot event detail. Recurrence summaries can contradict
    individual dates (e.g. multi-performance theatre); leave those unparsed."""
    schedule = one(root,'EventPage-information-time')
    if schedule is None:
        return [], {'missing event fields':1}
    if 'data-recurring' in schedule.a:
        return [], {'unsupported recurrence':1}
    m = re.fullmatch(r'(\d{1,2}:\d{2}\s+[AP]M)\s*[-–—]\s*\d{1,2}:\d{2}\s+[AP]M\s+on\s+(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),\s*(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})',text(schedule),re.I)
    if not m:
        return [], {'missing explicit start':1}
    try:
        start = datetime.strptime(m[2]+' '+m[1],'%d %b %Y %I:%M %p').isoformat()
    except ValueError:
        return [], {'invalid date':1}
    name = text(one(root,'EventPage-name'))
    venue = text(one(root,'VenueInformation-name'))
    displayed_venue = text(one(root,'EventPage-information-venueName'))
    if not (name and venue and displayed_venue and clean(venue).casefold()==clean(displayed_venue).casefold()):
        return [], {'missing or conflicting venue':1}
    return [record(name,start,venue,text(one(root,'VenueInformation-address-city')),
                   text(one(root,'VenueInformation-address-state')),
                   text(one(root,'EventPage-description')),url)], {}


def html_events(html,url):
    """Dispatch by exact host AND exact event-detail path."""
    u = urlsplit(url)
    path = u.path.rstrip('/')
    adapter = None
    if u.hostname in ('www.visittruckeetahoe.com','visittruckeetahoe.com') and re.fullmatch(r'/things-to-do/events/[^/]+',path):
        adapter=truckee
    elif u.hostname in ('www.kunr.org','kunr.org') and re.fullmatch(r'/community-calendar/event/[^/]+',path):
        adapter=kunr
    if adapter is None:
        return [], {}
    tree=Tree()
    tree.feed(html)
    return adapter(tree.root,url)


def kunr_calendar_links(html,url):
    """Read only event cards; skip recurrence-only summaries before spending
    detail requests. A second observed calendar page exposes one-offs that
    the first page's repeat entries obscure.
    """
    if urlsplit(url).hostname not in ('www.kunr.org','kunr.org'):
        return None, {}
    tree=Tree()
    tree.feed(html)
    cards=by_class(tree.root,'PromoEvent')
    if not cards:
        return None, {}
    links=[]
    skipped={}
    for card in cards:
        title=one(card,'PromoEvent-title')
        time=one(card,'PromoEvent-time')
        if not title or not time:
            skipped['missing calendar card fields']=skipped.get('missing calendar card fields',0)+1
            continue
        if 'data-recurring' in time.a:
            skipped['unsupported recurrence']=skipped.get('unsupported recurrence',0)+1
            continue
        anchors=[n for n in nodes(title) if n.tag=='a' and n.a.get('href')]
        if len(anchors)==1:
            links.append((urljoin(url,anchors[0].a['href']),text(title)))
    return links,skipped
