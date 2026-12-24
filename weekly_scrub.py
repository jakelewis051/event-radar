"""Weekly local discovery using only public structured listings, plus daily reconciliation."""
import json
import os
import re
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import investigator
from discovery import Links, fetch
from extraction import microdata
from scan import (ROOT, TZ, REGIONS, Parser, clean, combine, matches, merge_weekly_scrub,
                  normalize, quality, scrub_event, walk, event_key, withdrawn_status)
from storyteller import story

CALENDARS = (
    'https://renonr.com/calendar',
    'https://renobrewerydistrict.com/events/',
    'https://hometownpost.events/reno/events-today',
    'https://hometownpost.events/truckee/events-today',
    'https://business.truckee.com/events/search',
    'https://www.visitrenotahoe.com/events',
    'https://www.kunr.org/community-calendar',
    'https://www.visittruckeetahoe.com/things-to-do/events-calendar',
    'https://www.renolittletheater.org/',
    'https://www.goodluckmacbeth.org/',
    'https://www.bruka.org/',
    'https://truckeecommunitytheater.com/',
    'https://www.nevadaart.org/calendar/',
    'https://www.cordillerafilmfestival.com/',
    'https://skirose.com/calendar-events/',
    'https://events.unr.edu/',
    'https://www.crystalbaycasino.com/entertainment/events/',
    'https://blackrabbitmeads.com/',
)
HOSTS = investigator.HOSTS | {urlsplit(url).hostname for url in CALENDARS}
HOSTS |= {host.removeprefix('www.') for host in HOSTS}


class WeeklyRedirect(investigator.Redirect):
    hosts = HOSTS


DETAIL_LIMIT = 32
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
    text = text.lower().replace('-', ' ')
    for group, pattern in INTERESTS.items():
        if re.search(pattern, text):
            return group
    return interest(fallback) if fallback else 'Other'


def select(leads):
    groups = defaultdict(list)
    for url, label in leads.items():
        if not investigator.allowed(url, HOSTS):
            continue
        path = urlsplit(url).path.rstrip('/')
        if not re.search(r'/(events?|shows?|workshops?|performances?|productions?|plays?|films?|screenings?|festivals?|trails?|calendar-events|concerts?)/[^/]+$', path, re.I):
            continue
        if path.split('/')[-1] in ('create','search','list','month','calendar','today','submit','venues'):
            continue
        groups[interest(label, path.split('/')[-1])].append(url)
    # First give each venue a chance within its category, even for unlabeled shows.
    for group, urls in groups.items():
        first, rest, seen = [], [], set()
        for url in urls:
            host = urlsplit(url).hostname
            (rest if host in seen else first).append(url)
            seen.add(host)
        groups[group] = first + rest
    # Round robin prevents a prolific music calendar from filling the entire pass.
    for i in range(DETAIL_LIMIT):
        for group in (*INTERESTS, 'Other'):
            if i < len(groups[group]):
                yield groups[group][i]


def listings(html, url, now, withdrawn):
    parser = Parser()
    parser.feed(html)
    items = []
    for block in parser.blocks:
        try:
            items.extend(walk(json.loads(block)))
        except ValueError:
            continue
    items.extend(microdata(html))
    rows = []
    for item in items:
        loc = item.get('location')
        if not isinstance(loc, dict) or not clean(loc.get('name')):
            continue
        address = loc.get('address')
        city = clean(address.get('addressLocality')) if isinstance(address, dict) else ''
        if city.casefold() not in REGIONS:
            continue
        source = (loc['name'], city, url)
        event, _ = normalize(item, source, now, withdrawn)
        if not event or not event['name']:
            continue
        # Use the fetched evidence page, never follow arbitrary schema.org links.
        if not investigator.allowed(event['url'], HOSTS):
            event['url'] = url
        if not quality(event):
            event['description'] = 'See source for details.'
        rows.append(event)
    return rows, len(items)


def adequate(attempt):
    return (isinstance(attempt,dict) and attempt.get('verified',0) >= 2
            and len(set(attempt.get('usable_hosts',[]))) >= 2
            and attempt.get('calendars_reached',0)*2 >= len(CALENDARS))


def validate_publication(data, feed):
    blocked = {tuple(key) for key in data['withdrawn']}
    for row in data['events'] + feed['events']:
        if withdrawn_status(row) or event_key(row) in blocked:
            raise ValueError('Withdrawn performance in publication')
    if data['status'] == 'complete' and not adequate(data['attempt']):
        raise ValueError('Insufficient weekly coverage')
    if data['status'] != feed['weekly_scrub']['status']:
        raise ValueError('Inconsistent weekly status')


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

    def visit(url, calendar=False):
        page = dict(url=url, kind='calendar' if calendar else 'detail')
        pages.append(page)
        try:
            html = read(url)
            if calendar:
                links = Links()
                links.feed(html)
                for href, label in links.links:
                    if href:
                        target = urljoin(url, href).split('#')[0].split('?')[0]
                        leads[target] = label
            rows, raw = listings(html, url, now, withdrawn)
            page.update(structured=raw, qualifying=len(rows))
            for e in rows:
                evidence[event_key(e)].add(urlsplit(url).hostname.removeprefix("www."))
                existing = next((v for v in fresh if matches(v,e)), None)
                if existing:
                    combine(existing,e)
                else:
                    fresh.append(e)
        except Exception as exc:
            page['error'] = type(exc).__name__

    for url in CALENDARS:
        visit(url, True)
    for candidate in feed.get('explorer', {}).get('candidates', []):
        leads.setdefault(candidate['url'], candidate.get('label',''))
    for url in islice(select(leads), DETAIL_LIMIT):
        visit(url)

    blocked = {tuple(k) for k in withdrawn}

    def active(event):
        return event_key(event) not in blocked

    fresh = [e for e in fresh if active(e)]
    previous = []
    for row in old.get('events', []):
        event, _ = scrub_event(row, now)
        if event and active(event):
            event['checked_at'] = event['checked_at'] or old.get('scrub_date')
            previous.append(event)
    discovered = sum(not any(matches(e,v) for v in previous + feed['events']) for e in fresh)
    coverage = Counter(interest(e['name'], e['description']) for e in fresh)
    events = fresh.copy()
    for e in previous:
        existing = next((v for v in events if matches(v,e)), None)
        if not existing:
            events.append(e)
        elif not quality(existing):
            combine(existing,e)
    failures = sum('error' in p for p in pages)
    structured = sum(bool(p.get('structured')) for p in pages)
    hosts = {host for e in fresh for host in evidence[event_key(e)]}
    reached = sum(p['kind']=='calendar' and 'error' not in p for p in pages)
    attempt = dict(at=now.isoformat(), discoveries=discovered, verified=len(fresh),
                   retained=len(events)-len(fresh), failures=failures, checked=len(pages),
                   structured=structured, usable_hosts=sorted(hosts), calendars_reached=reached,
                   coverage=dict(coverage), pages=pages)
    status = 'complete' if adequate(attempt) else 'partial' if fresh else 'failed'
    fields = ('name','date','time','venue','region','description','url','checked_at')
    last_success = old.get('scrub_date') if old.get('attempt') else None
    return dict(scrub_date=now.date().isoformat() if status == 'complete' else last_success,
                withdrawn=[list(key) for key in sorted(blocked)],
                status=status, attempt=attempt,
                events=[{k:e[k] for k in fields} for e in sorted(events,key=lambda e:(e['date'],e['time']))])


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
        data = refresh(old, feed, now, read or (lambda url: fetch(opener,url,HOSTS)))
    else:
        data = dict(old, withdrawn=withdrawals(old,feed,now))
    blocked = {tuple(k) for k in data['withdrawn']}

    def active(e):
        return (e['date'],e['time']) > (now.date().isoformat(),now.strftime('%H:%M')) and event_key(e) not in blocked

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
