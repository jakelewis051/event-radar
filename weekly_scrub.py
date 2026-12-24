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
                  normalize, quality, scrub_event, walk)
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
)
DETAIL_LIMIT = 32
INTERESTS = {
    'Unusual': r'immersive|taxiderm|oddities|cabaret|burlesque|heist|magic|pinning|blacksmith|murder mystery',
    'Theater': r'theat(er|re)|musical|playhouse|stage production|pantomime|shakespeare',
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
        if not investigator.allowed(url):
            continue
        path = urlsplit(url).path.rstrip('/')
        if not re.search(r'/(events?|shows?|workshops?|performances?)/[^/]+$', path, re.I):
            continue
        if path.split('/')[-1] in ('create','search','list','month','calendar','today','submit','venues'):
            continue
        groups[interest(label, path.split('/')[-1])].append(url)
    # Round robin prevents a prolific music calendar from filling the entire pass.
    for i in range(DETAIL_LIMIT):
        for group in INTERESTS:
            if i < len(groups[group]):
                yield groups[group][i]
    yield from groups['Other']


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
        status = str(item.get('eventStatus'))
        if re.search('Cancelled|Postponed|Rescheduled|MovedOnline', status, re.I):
            removed, _ = normalize(dict(item, eventStatus=''), source, now)
            if removed:
                withdrawn.append(removed)
            continue
        event, _ = normalize(item, source, now)
        if not event or not event['name']:
            continue
        # Use the fetched evidence page, never follow arbitrary schema.org links.
        if not investigator.allowed(event['url']):
            event['url'] = url
        if not quality(event):
            event['description'] = 'See source for details.'
        rows.append(event)
    return rows, len(items)


def due(old, today):
    try:
        age = (today - date.fromisoformat(old.get('scrub_date'))).days
        return age < 0 or age >= 7
    except (ValueError, TypeError):
        return True


def refresh(old, feed, now, read):
    leads = {}
    pages = []
    fresh = []
    withdrawn = []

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

    def active(event):
        return not any(matches(event, row) for row in withdrawn)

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
    status = 'failed' if not structured else 'partial' if failures else 'complete'
    attempt = dict(at=now.isoformat(), discoveries=discovered, verified=len(fresh),
                   retained=len(events)-len(fresh), failures=failures, checked=len(pages),
                   structured=structured, coverage=dict(coverage), pages=pages)
    fields = ('name','date','time','venue','region','description','url','checked_at')
    return dict(scrub_date=now.date().isoformat() if structured else old.get('scrub_date'),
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
        opener = urllib.request.build_opener(investigator.Redirect())
        data = refresh(old, feed, now, read or (lambda url: fetch(opener,url)))
        save(path, data)
    events = {}
    for e in feed['events']:
        if e['id'] in events:
            combine(events[e['id']],e)
        else:
            events[e['id']] = e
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
