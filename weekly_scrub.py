"""Bounded weekly discovery from public dated evidence, plus daily reconciliation."""
import json
import os
import re
import urllib.request
import urllib.error
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import investigator
import reviewed_sources as reviewed
from discovery import Links
from extraction import microdata
from weekly_sources import locality, html_events, explicit_status, kunr_calendar_links
from scan import (ROOT, TZ, Parser, clean, combine, matches, merge_weekly_scrub,
                  normalize, quality, scrub_event, walk, event_key, withdrawn_status, blocked_performance)
from storyteller import story

CALENDARS = (
    'https://renonr.com/calendar',
    'https://renobrewerydistrict.com/events/',
    'https://hometownpost.events/reno',
    'https://hometownpost.events/truckee',
    'https://business.truckee.com/events/search',
    'https://www.visitrenotahoe.com/events',
    'https://www.kunr.org/community-calendar',
    'https://www.visittruckeetahoe.com/things-to-do/events-calendar',
    'https://www.renolittletheater.org/',
    'https://www.goodluckmacbeth.org/',
    'https://www.bruka.org/',
    'https://truckeetheatre.org/shows/',
    'https://www.nevadaart.org/calendar/',
    'https://www.cordillerafilmfestival.com/',
    'https://skirose.com/calendar-events/',
    'https://events.unr.edu/',
    'https://www.crystalbaycasino.com/entertainment/events/',
    'https://www.blackrabbitmeads.com/',
    'https://hollandreno.org/calendar/list/',
    'https://breweryarts.org/events/',
    'https://www.renopublicmarket.com/community-events',
    'https://www.therenogenerator.com/workshops',
    'https://www.kunr.org/community-calendar?p=2',
) + reviewed.CALENDAR_URLS
HOSTS = investigator.HOSTS | {urlsplit(url).hostname for url in CALENDARS}
HOSTS |= {host.removeprefix('www.') for host in HOSTS}
# Verified redirects from the old calendar URLs; no wildcard host additions.
HOSTS |= {'truckeecommunitytheater.com'}
HOSTS |= {'www.'+host for host in reviewed.DETAIL_PATHS if host in HOSTS or 'www.'+host in HOSTS}


class WeeklyRedirect(investigator.Redirect):
    hosts = HOSTS
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if host(newurl) in reviewed.DETAIL_PATHS and not (reviewed.detail(newurl) or any(detail_id(newurl)==detail_id(c) for c in reviewed.CALENDAR_URLS)):
            raise ValueError('redirect blocked')
        if host(req.full_url) in reviewed.DETAIL_PATHS and host(req.full_url)!=host(newurl):
            raise ValueError('redirect blocked')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


DETAIL_LIMIT = 32
MAX_BYTES = 3_000_000
COVERAGE_VERSION = 3
MIN_USABLE_HOSTS = 4
MIN_ASSESSED_HOSTS = 6
INTERESTS = {
    'Unusual': r'immersive|taxiderm|oddities|cabaret|burlesque|heist|magic|pinning|blacksmith|murder mystery',
    'Theater': r'theat(er|re)|musical|playhouse|stage production|pantomime|shakespeare',
    'Film festivals': r'film festival|film fest|short films|film screening|film premiere|mountainfilm|cinema|documentary',
    'Outdoor': r'hike|hiking|outdoor|trail|snowshoe|ski\b|kayak|climb|stargaz|wildlife',
    'Workshops': r'workshop|class\b|maker|pottery|printmaking|craft|tufting|hands.on',
    'Festivals': r'festival|street fair|carnival|art walk',
    'Comedy': r'comedy|stand.up|improv\b',
    'Interactive': r'interactive|game night|escape room|karaoke|trivia|dance lesson|scavenger',
    'Music': r'concert|music|band\b|jazz|orchestra|recital|punk|rock\b|live at',
}


def interest(text, fallback=""):
    text = str(text or '').lower().replace('-', ' ')
    for group, pattern in INTERESTS.items():
        if re.search(pattern, text):
            return group
    return interest(fallback) if fallback else 'Other'


def host(url):
    try:
        return (urlsplit(url).hostname or '').removeprefix('www.')
    except (ValueError,TypeError,AttributeError):
        return ''


def detail_id(url):
    """Canonical comparison only; preserve original fetchable URL."""
    try:
        u = urlsplit(url)
        return (host(url), u.path.rstrip('/'))
    except ValueError:
        return ('','')


def detail_link(url):
    if not investigator.allowed(url, HOSTS):
        return False
    p = urlsplit(url).path.rstrip('/')
    h = host(url)
    # NPR radio programme links are navigation, not calendar event pages.
    if h in reviewed.DETAIL_PATHS:
        return reviewed.detail(url)
    if h == 'kunr.org':
        return bool(re.fullmatch(r'/community-calendar/event/[^/]+', p))
    if h == 'visittruckeetahoe.com':
        return bool(re.fullmatch(r'/things-to-do/events/[^/]+', p))
    if h == 'hometownpost.events':
        return bool(re.fullmatch(r'/(reno|sparks|truckee)/events/[^/]+', p))
    if not re.search(r'/(events?|shows?|workshops?|performances?|productions?|plays?|films?|screenings?|festivals?|trails?|calendar-events|rose-events|concerts?)/[^/]+$',p,re.I):
        return False
    return p.split('/')[-1].lower() not in (
        'create','search','list','month','calendar','today','submit','venues','photo','category','ical')


def select(leads, known=(), current=()):
    """Category rotation plus global host fairness, with novel URLs first.
    Known URLs remain eligible for re-verification, not silently suppressed.
    """
    known, current = set(known), set(current)
    groups = defaultdict(list)
    seen = set()
    for url,label in leads.items():
        if not detail_link(url) or detail_id(url) in seen:
            continue
        if re.search(r'\b(trivia|karaoke|bingo|quiz night)\b',str(label or ''),re.I) and not re.match(r'^\s*(?:event\s+)?(?:cancell?ed|postponed)\b',str(label or ''),re.I):
            continue
        seen.add(detail_id(url))
        groups[interest(label, urlsplit(url).path.split('/')[-1])].append(url)
    served = Counter()
    # Explicit withdrawal leads get checked first even if already published.
    cancelled = [u for urls in groups.values() for u in urls
                 if re.match(r'^\s*(?:event\s+)?(?:cancell?ed|postponed)\b',str(leads[u] or ''),re.I)]
    for url in cancelled[:8]:
        groups[interest(leads[url],urlsplit(url).path.split('/')[-1])].remove(url)
        served[host(url)] += 1
        yield url
    while any(groups.values()):
        for group in (*INTERESTS, 'Other'):
            urls = groups[group]
            if not urls:
                continue
            # Prefer the current calendar over old Explorer leads only
            # after balancing hosts and novelty.
            url = min(urls, key=lambda u:(served[host(u)],detail_id(u) in known,detail_id(u) not in current))
            urls.remove(url)
            served[host(url)] += 1
            yield url


def fetch_weekly(opener, url):
    if not investigator.allowed(url, HOSTS):
        raise ValueError('host blocked')
    if host(url) in reviewed.DETAIL_PATHS and not (reviewed.detail(url) or any(detail_id(url)==detail_id(c) for c in reviewed.CALENDAR_URLS)):
        raise ValueError('host blocked')
    req = urllib.request.Request(url,headers={'User-Agent':'PersonalEventRadar/0.8.6 (low frequency calendar reader)'})
    with opener.open(req,timeout=12) as response:
        data = response.read(MAX_BYTES+1)
        if len(data)>MAX_BYTES:
            raise ValueError('response exceeds weekly byte limit')
        return data.decode('utf-8','replace')


def listings(html, url, now, withdrawn, diagnostics=None):
    parser = Parser()
    parser.feed(html)
    items = []
    rejected = Counter()
    for block in parser.blocks:
        try:
            items.extend(walk(json.loads(block)))
        except ValueError:
            rejected['malformed JSON-LD'] += 1
    items.extend(microdata(html))
    raw = len(items)
    # Ticketing and promoter calendars may expose door-time or incomplete
    # event summaries. Verify through specific detail pages instead.
    if host(url) in ('tickettailor.com','lastchancepresents.com') and not reviewed.detail(url):
        items=[]
    extra, adapter_rejected = html_events(html,url) if not items else ([],{})
    items.extend(extra)
    reviewed_extra=reviewed.records(html,url)
    items,repaired=reviewed.reconcile_records(items,reviewed_extra,html,url)
    rejected.update(adapter_rejected)
    if not items and (reviewed_extra or (reviewed.detail(url) and host(url)=='lastchancepresents.com')):
        rejected['conflicting or missing reviewed event fields'] += 1
    rows = []
    assessed = 0
    for item in items:
        loc = item.get('location')
        if isinstance(loc,dict) and 'VirtualLocation' in str(loc.get('@type','')):
            rejected['online'] += 1
            assessed += 1
            continue
        if not isinstance(loc, dict) or not clean(loc.get('name')):
            rejected['missing venue'] += 1
            continue
        city, reason = locality(loc.get('address'))
        if reason:
            rejected[reason] += 1
            if reason=='outside locality':
                assessed += 1
            continue
        title = item.get('name')
        if isinstance(title,str):
            title,status=explicit_status(title)
            if status:
                item=dict(item,name=title,eventStatus=status)
        source = (loc['name'], city, url)
        event, reason = normalize(item, source, now, withdrawn)
        if not event or not event['name']:
            rejected[reason or 'missing title'] += 1
            if reason in ('date window','weekday hours','outside region','low relevance','online','status','unconfirmed midnight','preference exclusion'):
                assessed += 1
            continue
        assessed += 1
        # Use the fetched evidence page, never follow arbitrary schema.org links.
        if not investigator.allowed(event['url'], HOSTS):
            event['url'] = url
        if item.get('_door_start') and reviewed.detail(url) and host(url)=='lastchancepresents.com':
            door=datetime.fromisoformat(item['_door_start']).astimezone(TZ)
            if door.date().isoformat()==event['date'] and door.strftime('%H:%M')<event['time']:
                event['_reviewed_door_time']=door.strftime('%H:%M')
        if not quality(event):
            event['description'] = 'See source for details.'
        rows.append(event)
    if diagnostics is not None:
        diagnostics.update(structured=raw, html_listings=len(extra)+repaired, qualifying=len(rows),
                           assessed=assessed, rejected=dict(rejected))
    return rows, raw


def adequate(attempt):
    # New schema intentionally retries legacy "complete" reports immediately.
    return (isinstance(attempt,dict) and attempt.get('coverage_version')==COVERAGE_VERSION
            and attempt.get('verified',0) >= 2
            and len(set(attempt.get('usable_hosts',[]))) >= MIN_USABLE_HOSTS
            and len(set(attempt.get('assessed_hosts',[]))) >= MIN_ASSESSED_HOSTS
            and attempt.get('calendars_reached',0)*2 >= len(CALENDARS))


def validate_publication(data, feed):
    blocked = {tuple(key) for key in data['withdrawn']}
    for row in data['events'] + feed['events']:
        if withdrawn_status(row) or blocked_performance(row, blocked):
            raise ValueError('Withdrawn performance in publication')
    if data['status'] == 'complete' and not adequate(data['attempt']):
        raise ValueError('Insufficient weekly coverage')
    if data['status'] != feed['weekly_scrub']['status']:
        raise ValueError('Inconsistent weekly status')
    attempt=data.get('attempt') or {}
    if attempt.get('coverage_version')==COVERAGE_VERSION:
        if attempt != feed['weekly_scrub'].get('attempt'):
            raise ValueError('Inconsistent weekly diagnostics')
        if (sum(attempt.get('overlap',{}).values()) != attempt.get('verified')
                or attempt.get('overlap',{}).get('new') != attempt.get('discoveries')):
            raise ValueError('Inconsistent discovery accounting')


def due(old, today):
    # Imported files have no automated attempt. A forced bad pass must retry
    # even when an earlier successful pass is less than a week old.
    attempt = old.get('attempt') or {}
    if old.get('status') != 'complete' or not adequate(attempt):
        return True
    try:
        age = (today - date.fromisoformat(old.get('scrub_date'))).days
        return age < 0 or age >= 7
    except (ValueError, TypeError):
        return True


def withdrawals(old, feed, now):
    keys = list(old.get('withdrawn', [])) + list(feed.get('withdrawn', []))
    for source in feed.get('coverage', []):
        keys.extend(source.get('withdrawn', []))
    for row in old.get('events', []) + feed['events']:
        if isinstance(row,dict) and withdrawn_status(row) and all(row.get(k) for k in ('name','date','time','venue')):
            keys.append(list(event_key(row)))
    current = (now.date().isoformat(), now.strftime('%H:%M'))
    valid = {tuple(k) for k in keys if isinstance(k,(tuple,list)) and len(k)==4
             and all(isinstance(v,str) for v in k) and (k[1],k[2]) >= current}
    return [list(key) for key in sorted(valid)]


def refresh(old, feed, now, read):
    leads = {}
    pages = []
    fresh = []
    withdrawn = withdrawals(old,feed,now)
    evidence = defaultdict(set)
    within_pass_duplicates = 0
    current_leads = set()
    current_card_hosts = set()

    def visit(url, calendar=False):
        nonlocal within_pass_duplicates
        page = dict(url=url, kind='calendar' if calendar else 'detail')
        pages.append(page)
        try:
            html = read(url)
            if calendar:
                # KUNR page 1 repeats old recurring entries; only an exact
                # one-off card can be verified by our detail adapter.
                candidates, skipped = kunr_calendar_links(html,url)
                if candidates is not None:
                    current_card_hosts.add(host(url))
                if candidates is None:
                    links = Links()
                    links.feed(html)
                    candidates = links.links
                if skipped:
                    page['skipped_leads'] = skipped
                for href, label in candidates:
                    if not href:
                        continue
                    target = urljoin(url, href).split('#')[0].split('?')[0]
                    if not detail_link(target):
                        continue
                    label = ' '.join(label.split())
                    previous_label = leads.get(target,'')
                    if label and label.lower() not in ('more info','read more','info','rsvp','register','tickets','save'):
                        leads[target] = label
                    elif not previous_label:
                        leads[target] = urlsplit(target).path.rstrip('/').split('/')[-1]
                    current_leads.add(detail_id(target))
                page['detail_links'] = len({detail_id(urljoin(url,h)) for h,l in candidates
                                           if h and detail_link(urljoin(url,h))})
            rows, _ = listings(html, url, now, withdrawn, page)
            page['outcome'] = ('qualifying' if rows else 'filtered' if page['assessed']
                               else 'unparsed' if page['structured'] or page['html_listings'] or page['rejected']
                               else 'links_only' if page.get('detail_links') or page.get('skipped_leads') else 'no_event_data')
            for e in rows:
                existing = next((v for v in fresh if matches(v,e)), None)
                if existing:
                    within_pass_duplicates += 1
                    # Evidence belongs to the retained canonical performance,
                    # including title variants matched by scan.matches().
                    old_key=event_key(existing)
                    combine(existing,e)
                    new_key=event_key(existing)
                    if old_key!=new_key: evidence[new_key].update(evidence.pop(old_key,set()))
                    evidence[new_key].add(host(url))
                else:
                    fresh.append(e)
                    evidence[event_key(e)].add(host(url))
        except Exception as exc:
            page.update(error=type(exc).__name__, outcome='fetch_or_parse_error')
            # Safe public diagnostics differentiate blocked redirects, HTTP
            # status and oversized responses without dumping page bodies.
            if isinstance(exc,urllib.error.HTTPError):
                page['http_status'] = exc.code
            elif isinstance(exc,ValueError) and str(exc) in ('redirect blocked','host blocked','response exceeds weekly byte limit'):
                page['error_detail'] = str(exc)

    for url in CALENDARS:
        visit(url, True)
    for candidate in feed.get('explorer', {}).get('candidates', []):
        if host(candidate['url']) not in current_card_hosts:
            leads.setdefault(candidate['url'], candidate.get('label',''))
    known = {detail_id(e['url']) for e in [*old.get('events',[]), *feed['events'], *fresh]
             if isinstance(e,dict) and isinstance(e.get('url'),str)}
    for index,url in enumerate(select(leads,known,current_leads)):
        if index >= DETAIL_LIMIT:
            break
        visit(url)

    blocked = {tuple(k) for k in withdrawn}

    def active(event):
        return not blocked_performance(event, blocked)

    withdrawn_fresh = sum(not active(e) for e in fresh)
    fresh = [e for e in fresh if active(e)]
    previous = []
    for row in old.get('events', []):
        event, _ = scrub_event(row, now)
        if event and active(event):
            event['checked_at'] = event['checked_at'] or old.get('scrub_date')
            previous.append(event)
    overlap = Counter()
    for e in fresh:
        daily = any(matches(e,v) for v in feed['events'])
        prior = any(matches(e,v) for v in previous)
        overlap['daily_and_prior' if daily and prior else 'daily_only' if daily else 'prior_only' if prior else 'new'] += 1
    coverage = Counter(interest(e['name'], e['description']) for e in fresh)
    events = fresh.copy()
    for e in previous:
        existing = next((v for v in events if matches(v,e)), None)
        if not existing:
            events.append(e)
        else:
            old_key=event_key(existing)
            combine(existing,e)
            new_key=event_key(existing)
            if old_key!=new_key: evidence[new_key].update(evidence.pop(old_key,set()))
    failures = sum('error' in p for p in pages)
    structured = sum(bool(p.get('structured')) for p in pages)
    hosts = {h for e in fresh for h in evidence[event_key(e)]}
    assessed_hosts = {host(p['url']) for p in pages if p.get('assessed')}
    reached = sum(p['kind']=='calendar' and 'error' not in p for p in pages)
    counts = Counter(p['outcome'] for p in pages)
    rejection_counts = Counter()
    for p in pages:
        rejection_counts.update(p.get('rejected',{}))
    attempt = dict(at=now.isoformat(), coverage_version=COVERAGE_VERSION,
                   discoveries=overlap['new'], verified=len(fresh),
                   overlap={key:overlap[key] for key in ('new','daily_only','prior_only','daily_and_prior')},
                   within_pass_duplicates=within_pass_duplicates, withdrawn_fresh=withdrawn_fresh,
                   retained=len(events)-len(fresh), failures=failures, checked=len(pages),
                   structured=structured, event_data_pages=sum(bool(p.get('structured') or p.get('html_listings')) for p in pages),
                   usable_hosts=sorted(hosts), assessed_hosts=sorted(assessed_hosts), calendars_reached=reached,
                   page_outcomes=dict(counts), rejected=dict(rejection_counts),
                   coverage=dict(coverage), pages=pages)
    status = 'complete' if adequate(attempt) else 'partial' if fresh else 'failed'
    fields = ('name','date','time','venue','region','description','url','checked_at')
    last_success = old.get('scrub_date') if old.get('attempt') else None
    return dict(scrub_date=now.date().isoformat() if status == 'complete' else last_success,
                withdrawn=[list(key) for key in sorted(blocked)],
                status=status, attempt=attempt,
                events=[{k:e[k] for k in (*fields,'_reviewed_door_time') if k in e} for e in sorted(events,key=lambda e:(e['date'],e['time']))])


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')
    tmp.replace(path)


def run(root, now, previous, force=False, read=None):
    path = root/'weekly_scrub.json'
    feed = json.loads((root/'feed.json').read_text())
    try:
        old = json.loads(path.read_text())
        if not isinstance(old['events'], list):
            raise ValueError('Invalid scrub')
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        # Recover only previously published scrub listings, never unverified leads.
        old = {'events': [e for e in previous.get('events', []) if e.get('weekly_scrub')]}
    if force or due(old, now.date()):
        opener = urllib.request.build_opener(WeeklyRedirect())
        data = refresh(old, feed, now, read or (lambda url: fetch_weekly(opener,url)))
    else:
        data = dict(old, withdrawn=withdrawals(old,feed,now))
    blocked = {tuple(k) for k in data['withdrawn']}

    def active(e):
        return (e['date'],e['time']) > (now.date().isoformat(),now.strftime('%H:%M')) and not blocked_performance(e, blocked)

    data['events'] = [e for e in data['events'] if scrub_event(e,now)[0] and active(e)]
    if data != old or not path.exists():
        save(path, data)
    events = {}
    for e in feed['events']:
        if not active(e) or withdrawn_status(e):
            continue
        if e['id'] in events:
            combine(events[e['id']],e)
        else:
            events[e['id']] = e
    if data['status'] != 'complete':
        # A thin pass should not evict verified listings absent from today's sources.
        for e in previous.get('events', []):
            if (e.get('verification') and e.get('id') not in events and scrub_event(e,now)[0]
                    and active(e) and not withdrawn_status(e)
                    and not any(matches(e,v) for v in events.values())):
                events[e['id']] = dict(e, verification='stale; recheck source')
    feed['weekly_scrub'] = merge_weekly_scrub(events, now, path, previous.get('events',[]))
    feed['events'] = sorted(events.values(), key=lambda e:(e['date'],e['time']))
    for e in feed['events']:
        e['story'] = story(e)
    feed['storyteller']['enriched'] = len(events)
    save(root/'feed.json', feed)


if __name__ == '__main__':
    backup = Path('/tmp/previous-feed.json')
    run(ROOT, datetime.now(TZ), json.loads(backup.read_text()) if backup.exists() else {},
        force=os.getenv('FORCE_SCRUB') == 'true')
