"""Bounded independent-search intake. Search results are leads, not publishable rows.

The scheduled search may edit only independent_leads.json. Every eligible
candidate is re-read on a reviewed HTTPS host and matched to local, dated
source evidence before joining the common feed.
"""
import hashlib
import json
import re
import urllib.request
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import ai_analyst
import investigator
import reviewed_sources as reviewed
from scan import (ROOT, TZ, REGIONS, blocked_performance, clean, combine,
                  event_key, matches, normalize, scrub_event, publication_rejection, repair_locality, promoter_alias, promoter_door, chalet_alias)
from storyteller import story
from weekly_scrub import HOSTS as WEEKLY_HOSTS, listings, save
from weekly_sources import CITY_STATE

VERSION = 1
MAX_LEADS = 60
MAX_BYTES = 3_000_000
MAX_INPUT = 200_000
# Only exact, reviewed public hosts, never a domain supplied by an intake row.
# The approved ticketing hosts require a specific event detail URL.
EXTRA_HOSTS = {
    'awesomeblossomfloraldesign.com', 'wethetheatre.com',
    'thelofttahoe.com', 'tixr.com', 'ticketmaster.com',
    'alexramonmagic.com', 'grandsierraresort.com', 'theballroomofreno.org',
    'picasso-wine.com', 'renopublicmarket.com', 'renotahoecarson.com',
}
BASE_HOSTS = {urlsplit(s[2]).hostname for s in json.loads((ROOT/'sources.json').read_text()) if s[2]}
HOSTS = WEEKLY_HOSTS | BASE_HOSTS | EXTRA_HOSTS | set(reviewed.DETAIL_PATHS)
HOSTS |= {h.removeprefix('www.') for h in HOSTS} | {'www.'+h.removeprefix('www.') for h in HOSTS}

# Text validation only on narrow, reviewed single-event detail paths. A calendar,
# search results page, or generic landing page cannot supply a text-only event.
DETAIL_PATHS = {
    'awesomeblossomfloraldesign.com': r'/workshops/[^/]+',
    'grandsierraresort.com': r'/entertainment/concerts-and-shows/[^/]+',
    'tixr.com': r'/groups/thelofttahoe/events/[^/]+',
    'ticketmaster.com': r'/(?:event/[^/]+|[^/]+/event/[^/]+)',
    'theballroomofreno.org': r'/all-events/[^/]+',
    'picasso-wine.com': r'/(?:event|class)/[^/]+',
    'renotahoecarson.com': r'/reno/nuggetcasinoresort/events/[^/]+',
    'visitrenotahoe.com': r'/events/[^/]+',
}
CANCEL = re.compile(r'\b(?:cancell?ed|postponed|rescheduled|moved online|sold out)\b', re.I)


def allowed(url):
    if not isinstance(url, str) or len(url)>900 or not investigator.allowed(url, HOSTS):
        return False
    u = urlsplit(url)
    if u.fragment or not u.path or u.path == '/':
        return False
    if u.hostname.removeprefix('www.') in reviewed.DETAIL_PATHS:
        return reviewed.detail(url)
    if u.hostname.removeprefix('www.') in ('tixr.com','ticketmaster.com'):
        return bool(re.fullmatch(DETAIL_PATHS[u.hostname.removeprefix('www.')],u.path.rstrip('/')))
    return True


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl) or urlsplit(newurl).hostname.removeprefix('www.') != urlsplit(req.full_url).hostname.removeprefix('www.'):
            raise ValueError('independent redirect blocked')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    if not allowed(url):
        raise ValueError('host or URL not approved')
    req = urllib.request.Request(url,headers={'User-Agent':'PersonalEventRadar/0.9 (bounded event detail reader)'})
    with urllib.request.build_opener(Redirect()).open(req,timeout=10) as response:
        body = response.read(MAX_BYTES+1)
        if len(body)>MAX_BYTES:
            raise ValueError('source too large')
        return body.decode('utf-8','replace')


def parse_lead(x, now):
    if not isinstance(x,dict):
        return None,'invalid lead'
    fields = ('name','date','time','venue','region','url')
    if not all(isinstance(x.get(k),str) and 0<len(x[k].strip())<= (900 if k=='url' else 200) for k in fields):
        return None,'invalid lead'
    if any(clean(x[k]) != x[k] for k in fields[:-1]):
        return None,'invalid lead'
    try:
        u = urlsplit(x['url'])
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443) or u.fragment:
            return None,'invalid URL'
        dt=datetime.strptime(x['date']+' '+x['time'],'%Y-%m-%d %H:%M').replace(tzinfo=TZ)
    except (ValueError,TypeError):
        return None,'invalid date or URL'
    if dt.strftime('%Y-%m-%d %H:%M') != x['date']+' '+x['time']:
        return None,'invalid date or URL'
    if x['region'].casefold() not in CITY_STATE:
        return None,'outside locality'
    if dt<=now or dt.date()>now.date()+timedelta(days=30):
        return None,'outside window'
    if dt.weekday()<5 and (dt.hour,dt.minute)<(17,30):
        return None,'weekday hours'
    from scan import rejection
    if dt.hour==dt.minute==0: return None,'unconfirmed midnight'
    if rejection(x['name'],x['venue']): return None,'preference exclusion'
    # The lead cannot specify a description, status, score, or identity.
    safe = {k:x[k] for k in fields}
    if isinstance(x.get('evidence'),str) and len(x['evidence'])<=1200:
        safe['evidence']=x['evidence']
    return safe,None


def text_fallback(html, lead, now):
    """Reuse the existing literal source-quote validator, not model inference.

    A single event detail must evidence all fields in one bounded contiguous
    quote from the live page. Structured events take precedence. Never expand
    recurrences, infer a year, or accept an ambiguous/cancelled quote.
    """
    u = urlsplit(lead['url'])
    path = DETAIL_PATHS.get(u.hostname.removeprefix('www.'))
    evidence = lead.get('evidence','')
    if not path or not re.fullmatch(path,u.path.rstrip('/')) or not evidence:
        return None
    parser=ai_analyst.Visible(); parser.feed(html)
    visible=' '.join(' '.join(parser.parts).split())
    # A visible explicit cancellation/reschedule notice anywhere on a detail
    # page is ambiguous enough to prevent text-only publication. Structured
    # cancellation tombstones are handled separately.
    if CANCEL.search(visible):
        return None
    dt=datetime.strptime(lead['date']+' '+lead['time'],'%Y-%m-%d %H:%M')
    # Require the full date, with year adjacent, not an unrelated footer year.
    month=r'(?:'+re.escape(dt.strftime('%B'))+'|'+re.escape(dt.strftime('%b'))+r')'
    date_re=rf'\b{month}\s+0?{dt.day}(?:st|nd|rd|th)?[,]?\s+{dt.year}\b|\b{dt.year}-{dt.month:02d}-{dt.day:02d}\b|\b0?{dt.month}/0?{dt.day}/{dt.year}\b'
    found_dates=list(re.finditer(date_re,evidence,re.I))
    if not found_dates:
        return None
    # The first explicitly displayed time after the full event date is the
    # start. An end time or a subsequent show time must not validate a lead.
    for match in found_dates:
        start = re.match(r'\s*(?:(?:at|@|[|·,:–—-])\s*)?(\d{1,2})(?::(\d{2}))?\s*([AP])\.?M\.?\b',
                         evidence[match.end():],re.I)
        if not start or not 1<=int(start[1])<=12:
            return None
        clock=(int(start[1])%12+(12 if start[3].upper()=='P' else 0),int(start[2] or 0))
        if clock!=(dt.hour,dt.minute):
            return None
    state_pattern=CITY_STATE.get(lead['region'].casefold())
    local = bool(state_pattern and re.search(r'\b'+re.escape(lead['region'])+r',?\s+(?:'+state_pattern+r')\b',evidence,re.I))
    # Reviewed studio's exact public address; its Squarespace event detail
    # explicitly prints Reno and street but omits the state in some layouts.
    if u.hostname.removeprefix('www.')=='awesomeblossomfloraldesign.com' and lead['region'].casefold()=='reno' and lead['venue'].casefold()=='awesome blossom floral design':
        local = local or bool(re.search(r'542 Plumas Street\s+Reno(?:,?\s+United States)?\b',evidence,re.I))
    if not local:
        return None
    x=dict(name=lead['name'],startDate=dt.isoformat(),venue=lead['venue'],city=lead['region'],evidence=evidence)
    row,_=ai_analyst.validate(x,visible,(lead['venue'],lead['region'],lead['url']),now)
    if row and not CANCEL.search(evidence):
        return row
    return None


def magique_listing(html,lead,now):
    # Exact reviewed tourism detail, listing its year-bounded December range
    # AND explicit individual December showtimes. No recurrence inference.
    u=urlsplit(lead['url'])
    if (u.hostname.removeprefix('www.')!='visitrenotahoe.com'
            or u.path.rstrip('/')!='/events/magique-the-show-of-shows-december'
            or lead['name']!='Magique - The Show of Shows' or lead['venue']!='Nugget Casino Resort'
            or lead['region']!='Sparks'):
        return None
    parser=ai_analyst.Visible(); parser.feed(html)
    text=' '.join(' '.join(parser.parts).split())
    if CANCEL.search(text) or not re.search(r'Magique - The Show of Shows',text,re.I):
        return None
    date_range=re.search(r'\bDec(?:ember)? (\d{1,2}), (\d{4})\s*[-–—]\s*Dec(?:ember)? (\d{1,2}), (\d{4})\b',text,re.I)
    dt=datetime.strptime(lead['date']+' '+lead['time'],'%Y-%m-%d %H:%M')
    if not date_range or date_range[2]!=str(dt.year) or date_range[4]!=str(dt.year) or dt.month!=12 or not int(date_range[1])<=dt.day<=int(date_range[3]):
        return None
    if not re.search(r'Nugget Casino Resort\s+1100 Nugget Ave,?\s+Sparks,?\s+NV\s+89431',text,re.I):
        return None
    section=re.search(r'December Showtimes\b(.{1,1200})',text,re.I)
    start=dt.strftime('%I:%M').lstrip('0') if dt.minute else str(dt.hour%12 or 12)+r'(?::00)?'
    clock=(r'AM' if dt.hour<12 else r'PM')
    if not section or not re.search(r'\b'+dt.strftime('%A')+r'\s+December\s+'+str(dt.day)+r',?\s+'+start+r'\s*'+clock+r'\b',section[1],re.I):
        return None
    return normalize(dict(name=lead['name'],startDate=dt.isoformat(),
        location={'name':lead['venue'],'address':{'addressLocality':'Sparks','addressRegion':'NV'}},
        description='Live theatrical grand illusion performance at the Nugget.',url=lead['url']),
        (lead['venue'],'Sparks',lead['url']),now)[0]


def gsr_listing(html,lead,now):
    # Reviewed exact event page with an explicit titled performance schedule
    # and the venue's public address. No parsing of unrelated footer events.
    u=urlsplit(lead['url'])
    if (u.hostname.removeprefix('www.')!='grandsierraresort.com'
            or u.path.rstrip('/')!='/entertainment/concerts-and-shows/cowboy-christmas'
            or lead['name']!='Cowboy Christmas: A Wild & Whimsical Holiday Show'
            or lead['venue']!='Grand Theatre' or lead['region']!='Reno'):
        return None
    parser=ai_analyst.Visible(); parser.feed(html)
    text=' '.join(' '.join(parser.parts).split())
    if CANCEL.search(text) or lead['name'] not in text:
        return None
    if not re.search(r'Venue\s+Grand Theatre\b',text,re.I) or not re.search(r'2500 E 2nd St\s+Reno,?\s+NV\s+89595',text,re.I):
        return None
    dt=datetime.strptime(lead['date']+' '+lead['time'],'%Y-%m-%d %H:%M')
    section=re.search(r'Showtimes & Tickets\s+(.{1,1800}?)A Wild & Whimsical Holiday Show',text,re.I)
    stamp=dt.strftime('%A %B')+' '+str(dt.day)+', '+str(dt.year)+' '+dt.strftime('%I:%M %p').lstrip('0')
    if not section or not re.search(r'\b'+re.escape(stamp)+r'\b',section[1],re.I):
        return None
    return normalize(dict(name=lead['name'],startDate=dt.isoformat(),
        location={'name':lead['venue'],'address':{'addressLocality':'Reno','addressRegion':'NV'}},
        description='Holiday theatrical variety production with circus performers and music.',url=lead['url']),
        (lead['venue'],'Reno',lead['url']),now)[0]


def read_batch(path,now):
    try:
        raw=path.read_bytes()
        if len(raw)>MAX_INPUT:
            raise ValueError('oversized intake')
        batch=json.loads(raw)
        if not isinstance(batch,dict) or batch.get('version')!=VERSION or not isinstance(batch.get('leads'),list) or len(batch['leads'])>MAX_LEADS:
            raise ValueError('invalid intake schema')
        if batch.get('submitted_at') is None and not batch['leads']:
            return batch,hashlib.sha256(raw).hexdigest(),'not submitted'
        stamp=datetime.fromisoformat(batch['submitted_at'])
        if stamp.tzinfo is None or stamp>now+timedelta(minutes=5) or stamp<now-timedelta(days=14):
            raise ValueError('stale or invalid timestamp')
        return batch,hashlib.sha256(raw).hexdigest(),None
    except (OSError,ValueError,TypeError,KeyError):
        return {},None,'invalid or stale intake'



def alternative(lead, read, now, blocked):
    """Only reviewed, deterministic alternates after retrieval failure. A
    cancellation or wrong performance on the primary source is never bypassed."""
    url=lead['url']; actual=None; row=None
    if url==reviewed.ALEX_TICKET:
        actual=reviewed.ALEX_ALT
        try: html=read(actual)
        except Exception:
            # The visitor authority's exact dated detail is allowed only with
            # a live corroborating artist venue listing. Structured dated
            # evidence is mandatory here; no year inference from page prose.
            actual=reviewed.ALEX_DMO
            html=read(actual)
            official=reviewed.visible(read(reviewed.ALEX_ORG))
            if not re.search(r"Harrah['’]s Lake Tahoe,?\s+15 Highway 50,?\s+Stateline,?\s+NV\s+89449",official,re.I) or reviewed.CANCEL.search(official): return None,actual
        withdrawn=[]; diag={}
        rows,_=listings(html,actual,now,withdrawn,diag)
        # AXS and Ticketmaster use two titles for the same exact showroom.
        # Require the event-specific reviewed URL plus exact date/time/city.
        from scan import token
        candidates=[e for e in rows if token(e['name']) in ('alexramonmagic','alexramonmagicshowatharrahslaketahoe') and e['date']==lead['date'] and e['time']==lead['time'] and e['region'].casefold()=='stateline' and token(e['venue']) in ('southshoreshowroomharrahslaketahoe','southshoreroomatharrahslaketahoe','harrahslaketahoesouthshoreroom')]
        if len(candidates)==1 and lead['region']=='Stateline' and lead['name']=='Alex Ramon Magic' and lead['venue']=="South Shore Room at Harrah's Lake Tahoe":
            row=dict(candidates[0],name=lead['name'],venue=lead['venue'])
        blocked.update(tuple(k) for k in withdrawn)
        if any(k[0] in ('alexramonmagic','alexramonmagicshowatharrahslaketahoe') and tuple(k[1:3])==(lead['date'],lead['time']) and k[3] in ('southshoreshowroomharrahslaketahoe','southshoreroomatharrahslaketahoe','harrahslaketahoesouthshoreroom') for k in withdrawn):
            blocked.add(event_key(lead))
        if withdrawn or diag.get('rejected',{}).get('status'): return None,actual
    elif reviewed.host(url)=='tixr.com':
        actual=reviewed.LOFT_URL
        record=reviewed.loft_record(read(actual),lead)
        withdrawn=[]
        if record: row,_=normalize(record,(lead['venue'],lead['region'],actual),now,withdrawn)
        blocked.update(tuple(k) for k in withdrawn)
    return row,actual


def chalet_correction(html,lead,read,now,blocked):
    if lead['url']!=reviewed.CHALET_URL: return None
    r=reviewed.chalet_record(html,lead,read(reviewed.CHALET_DMO))
    if not r: return None
    withdrawn=[]
    row,_=normalize(r,(lead['venue'],lead['region'],lead['url']),now,withdrawn)
    blocked.update(tuple(k) for k in withdrawn)
    if withdrawn:
        blocked.add(('chaletdinnersnowshoetouratalpine',lead['date'],'16:45','lastchairbarbaselodgethenguidedwalktothechaletatalpinemeadows'))
    return row

def reconcile(feed,scrub,batch,digest,now,previous,read=fetch,problem=None):
    # All producers, including cached same-day discovery rows, must pass
    # current preference/time/location rules. Keep IDs and aliases unchanged.
    removed=Counter()
    before=[]
    for e in feed['events']:
        e=repair_locality(e)
        reason=publication_rejection(e,now)
        if reason: removed[reason]+=1
        else: before.append(e)
    feed['publication_quality']={'removed':dict(removed),'retained':len(before)}
    report=dict(version=VERSION,submitted_at=batch.get('submitted_at'),intake_sha256=digest,
                checked_at=now.isoformat(),status='pending' if problem else 'complete',
                submitted=len(batch.get('leads',[])),verified=0,matched=0,added=0,
                coverage_pct=None,outcomes=[],pending_hosts=[],rejected={})
    rejects=Counter()
    if problem:
        report['reason']=problem
    # Never trust candidate metadata or a previous intake result as source evidence.
    # Keep the existing normal/weekly feed on failure; retry staged URLs next run.
    cache={}; blocked={tuple(k) for k in scrub.get('withdrawn',[])+feed.get('withdrawn',[])}
    verified=[]; pending=set(); retry_leads=[]
    report['alternate_verified']=0
    alternate_cache={}
    def read_alternate(url):
        if url not in alternate_cache:
            if len(alternate_cache)>=6: raise ValueError('alternate fetch limit')
            try: alternate_cache[url]=(read(url),None)
            except Exception as exc: alternate_cache[url]=(None,exc)
        html,error=alternate_cache[url]
        if error: raise error
        return html
    for raw in batch.get('leads',[]):
        lead,reason=parse_lead(raw,now)
        label={'name':raw.get('name','')[:200] if isinstance(raw,dict) and isinstance(raw.get('name'),str) else '',
               'date':raw.get('date','')[:10] if isinstance(raw,dict) and isinstance(raw.get('date'),str) else '',
               'time':raw.get('time','')[:5] if isinstance(raw,dict) and isinstance(raw.get('time'),str) else ''}
        outcome=label
        if lead is not None:
            outcome['url']=lead['url']
            if not allowed(lead['url']):
                pending.add(urlsplit(lead['url']).hostname)
                reason='source review required'
            else:
                url=lead['url']
                if url not in cache:
                    try:
                        html=read(url); withdrawn=[]; diagnostics={}
                        rows,_=listings(html,url,now,withdrawn,diagnostics)
                        cache[url]=(html,rows,withdrawn,diagnostics,None)
                    except Exception as exc:  # isolate a failed source, not the full feed
                        cache[url]=('',[],[],{},type(exc).__name__)
                html,rows,withdrawn,diagnostics,error=cache[url]
                blocked.update(tuple(k) for k in withdrawn)
                if error:
                    reason='source fetch failed'
                    outcome['failure_type']=error
                    try:
                        alternate,actual=alternative(lead,read_alternate,now,blocked)
                    except Exception as exc:
                        alternate,actual=None,None
                        outcome['alternate_failure_type']=type(exc).__name__
                    if alternate and not blocked_performance(alternate,blocked):
                        # Publication points to the evidence that was actually fetched.
                        outcome['verified_url']=actual
                        alternate.update(independent_discovery=True,source=actual,url=actual,verification='Independent search; alternate live source evidence matched; recheck organizer')
                        if any(matches(alternate,e) and e['region'].casefold()==alternate['region'].casefold() for e in verified):
                            reason='duplicate intake'
                        else:
                            outcome['state']='verified';verified.append(alternate);reason=None;report['alternate_verified']+=1
                    elif blocked_performance(lead,blocked):
                        reason='withdrawn source event'
                    elif actual:
                        reason='alternate no matching dated evidence'
                        outcome['alternate_url']=actual
                    else:
                        retry_leads.append(lead)
                elif blocked_performance(lead,blocked):
                    reason='withdrawn source event'
                else:
                    candidates=[e for e in rows if e['region'].casefold()==lead['region'].casefold() and e['time']==lead['time'] and matches(e,lead)]
                    # Identical copies of the same physical performance are
                    # duplicate source records, not conflicting evidence.
                    # Distinct keys still fail closed.
                    unique={}
                    for candidate in candidates:
                        key=event_key(candidate)
                        if key in unique: combine(unique[key],candidate)
                        else: unique[key]=candidate
                    # Don't override explicit structured evidence with a quote.
                    row=next(iter(unique.values())) if len(unique)==1 else None
                    if not row and not candidates and not withdrawn and not diagnostics.get('rejected',{}).get('status'):
                        row=magique_listing(html,lead,now) or gsr_listing(html,lead,now)
                        # Incomplete schema.org metadata (e.g., missing venue
                        # or city) is not contradictory evidence. A live exact
                        # event-detail quote can repair it. Never override a
                        # valid but different performance or a status/date conflict.
                        conflicting={'status','date window','weekday hours','outside locality','outside region','online','conflicting or missing reviewed event fields'}
                        if not row and not rows and not (conflicting & set(diagnostics.get('rejected',{}))):
                            row=text_fallback(html,lead,now)
                    if url==reviewed.CHALET_URL and (row or (not rows and not withdrawn and not diagnostics.get('rejected',{}).get('status') and not ({'date window','weekday hours','outside locality','outside region','online'} & set(diagnostics.get('rejected',{}))))):
                        # The two exact sources must agree for a positive
                        # dinner correction, or produce a dated withdrawal.
                        try: row=chalet_correction(html,lead,read_alternate,now,blocked)
                        except Exception as exc:
                            row=None
                            outcome['corroboration_failure_type']=type(exc).__name__

                    if row and not blocked_performance(row,blocked):
                        row.update(independent_discovery=True,source=url,url=url,
                                   verification='Independent search; live source evidence matched; recheck organizer')
                        if any(matches(row,e) and e['region'].casefold()==row['region'].casefold() for e in verified):
                            reason='duplicate intake'
                        else:
                            outcome['state']='verified'
                            verified.append(row)
                    else:
                        reason='withdrawn source event' if blocked_performance(lead,blocked) else 'no matching dated evidence'
                        outcome['extraction']=diagnostics
        if reason:
            rejects[reason]+=1
            outcome['state']=reason
        report['outcomes'].append(outcome)
    # Cancellation evidence wins across both feeds, including existing events.
    # An explicit structured withdrawal can arrive before the corroboration
    # branch; persist both reviewed identities regardless of its source.
    for key in tuple(blocked):
        if key==('chaletdinneratalpine',key[1],'17:00','thechaletatalpine'):
            blocked.add(('chaletdinnersnowshoetouratalpine',key[1],'16:45','lastchairbarbaselodgethenguidedwalktothechaletatalpinemeadows'))
        elif key==('chaletdinnersnowshoetouratalpine',key[1],'16:45','lastchairbarbaselodgethenguidedwalktothechaletatalpinemeadows'):
            blocked.add(('chaletdinneratalpine',key[1],'17:00','thechaletatalpine'))
    scrub['withdrawn']=[list(k) for k in sorted(blocked)]
    feed['withdrawn']=scrub['withdrawn']
    scrub['events']=[e for e in map(repair_locality,scrub['events']) if not blocked_performance(e,blocked) and not publication_rejection(e,now)]
    before=[e for e in before if not blocked_performance(e,blocked)]
    merged=list(before)
    # A transient retrieval failure is different from a source disproving the
    # listing. Retain only previously verified, still-eligible rows for a
    # matching staged lead; mark stale, never count them as fresh evidence.
    for old in previous.get('events',[]):
        if (old.get('independent_discovery') and scrub_event(old,now)[0] and not publication_rejection(old,now) and
                not blocked_performance(old,blocked) and
                any(matches(old,lead) and old['region'].casefold()==lead['region'].casefold() and (old.get('source')==lead['url'] or (lead['url']==reviewed.ALEX_TICKET and old.get('source') in (reviewed.ALEX_ALT,reviewed.ALEX_DMO)) or (reviewed.host(lead['url'])=='tixr.com' and old.get('source')==reviewed.LOFT_URL)) for lead in retry_leads)
                and not any(matches(old,e) for e in merged)):
            merged.append(dict(old,verification='stale; independent source recheck failed'))
    report['retained_stale']=len(merged)-len(before)
    for row in verified:
        if blocked_performance(row,blocked):
            rejects['withdrawn source event']+=1
            continue
        matched=[e for e in merged if matches(e,row) and e['region'].casefold()==row['region'].casefold()]
        existing=matched[0] if matched else None
        if existing:
            combine(existing,row)
            if chalet_alias(existing,row):
                existing.update(name=row['name'],time=row['time'],venue=row['venue'],region=row['region'],description=row['description'])
            # Merge all obsolete copies of the same confirmed occurrence.
            for duplicate in matched[1:]:
                combine(existing,duplicate)
                merged.remove(duplicate)
            existing.update(independent_discovery=True,source=row['source'],url=row['url'],
                            checked_at=row['checked_at'],verification=row['verification'])
            report['matched']+=1
        else:
            merged.append(row)
            report['added']+=1
    # Preserve previous IDs/aliases even if a candidate changes source.
    live_ids={e['id'] for e in merged}
    for e in merged:
        for old in previous.get('events',[]):
            if old['id']==e['id'] or (old['id'] not in live_ids and matches(old,e)):
                aliases=set(e.get('aliases',[]))|set(old.get('aliases',[]))|{old['id']}
                aliases.difference_update(live_ids)
                if aliases: e['aliases']=sorted(aliases)
        if e.get('independent_discovery'): e['story']=story(e)
    for e in merged:
        for old in scrub['events']:
            if (chalet_alias(e,old) and e['time']=='17:00') or (promoter_alias(e,old) and promoter_door(e)):
                old.update(name=e['name'],time=e['time'],venue=e['venue'],region=e['region'],description=e['description'],url=e['url'],checked_at=e['checked_at'])
                if promoter_door(e): old['_reviewed_door_time']=e['_reviewed_door_time']
    # Corrected cache rows may now have identical performance keys.
    cache_rows={}
    for e in scrub['events']:
        key=(event_key(e),e['region'].casefold())
        if key not in cache_rows or promoter_door(e): cache_rows[key]=e
    scrub['events']=list(cache_rows.values())
    feed['events']=sorted(merged,key=lambda e:(e['date'],e['time'],e['name']))
    feed['weekly_scrub']['active']=sum(bool(e.get('weekly_scrub')) for e in merged)
    if 'storyteller' in feed:
        feed['storyteller']['enriched']=len(merged)
    report['verified']=report['matched']+report['added']
    if report['verified']:
        report['coverage_pct']=round(100*report['matched']/report['verified'],1)
    report['pending_hosts']=sorted(pending)
    report['rejected']=dict(rejects)
    if not problem and (not report['verified'] or any(k not in ('duplicate intake','outside window','weekday hours') for k in rejects)):
        report['status']='partial' if report['verified'] else 'no verified leads'
    feed['independent_discovery']=report
    return report


def run(root,now,previous,read=fetch):
    batch,digest,problem=read_batch(root/'independent_leads.json',now)
    feed=json.loads((root/'feed.json').read_text())
    scrub=json.loads((root/'weekly_scrub.json').read_text())
    report=reconcile(feed,scrub,batch,digest,now,previous,read,problem)
    save(root/'weekly_scrub.json',scrub)
    save(root/'feed.json',feed)
    return report


if __name__=='__main__':
    backup=Path('/tmp/previous-feed.json')
    print(json.dumps(run(ROOT,datetime.now(TZ),json.loads(backup.read_text()) if backup.exists() else {}),indent=2))
