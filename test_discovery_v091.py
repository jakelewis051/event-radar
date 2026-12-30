"""Synthetic offline fixtures based on Dec 30 reviewed page layouts.
They test evidence rules, not the availability of future network responses.
"""
import json
import unittest
from datetime import datetime
from urllib.request import Request
import independent_discovery as ind
import reviewed_sources as rev
import weekly_scrub as weekly
from scan import TZ, normalize, matches, event_key, publication_rejection, repair_locality
from personality import enrich
from test_independent_discovery import state, item, structured
from pathlib import Path

NOW=datetime(2026,12,30,8,0,tzinfo=TZ)
# Test constants are snapshots, not dependent on the next pilot intake file.
MET=dict(name='Metalesque New Year',date='2026-12-31',time='19:00',venue="Shim's Tavern",region='Reno',url='https://www.tickettailor.com/events/metalesquereno/2525748')
INCL=dict(name='Go 4 BRRRoque | Incline Village | Jan 7th',date='2027-01-07',time='18:30',venue="Saint Patrick's Episcopal Church",region='Incline Village',url='https://www.tickettailor.com/events/tahoephilharmonic/2597601')
TRUCK=dict(name='Go 4 BRRRoque |Truckee | Jan 9th',date='2027-01-09',time='14:00',venue='Assumption Catholic Church',region='Truckee',url='https://www.tickettailor.com/events/tahoephilharmonic/2597627')
FAIR=dict(name='Fairy Fair: A Mystical Market .~* Pixilated *~.',date='2027-01-16',time='12:00',venue='Potentialist Workshop / Savage Mystic Gallery',region='Reno',url='https://www.upside-down-universe.com/events/fairy-fair-a-mystical-market-pixilated-')
DOP=dict(name='Dopethrone',date='2027-01-08',time='19:00',venue='Club Underground Reno',region='Reno',url='https://lastchancepresents.com/events/dopethrone/')
MUSE=dict(name='Mine Exhibit Expansion Grand Opening Event',date='2027-01-16',time='10:00',venue='Nevada State Museum, Carson City',region='Carson City',url='https://www.carsonnvmuseum.org/event/mine-exhibit-expansion-grand-opening-event/')
MID=dict(name="New Year's Eve Party with Charity Kiss, No One Good, and Next Question",date='2026-12-31',time='20:00',venue='Midnight Coffee Roasting',region='Reno',url='https://midnightcoffeeroasting.com/event/nye/')
FILM=dict(name='People vs. Politics | Reno Film Screening',date='2027-01-02',time='13:00',venue='Sierra View Library',region='Reno',url='https://www.eventbrite.com/e/people-vs-politics-reno-film-screening-tickets-2004988895760?aff=ebdssbcitybrowse')
WARM=dict(name='A Warm Winter Welcome: Brass Quintet, Organ & New Year Sing-Alongs',date='2027-01-02',time='15:00',venue="St. John's Presbyterian Church",region='Reno',url='https://givebutter.com/1227-a-warm-winter-welcome-st-johns-reno')
LOFT=dict(name='Magic After Dark starring Robert Hall (18+)',date='2027-01-01',time='21:00',venue='The Loft Tahoe',region='South Lake Tahoe',url='https://www.tixr.com/groups/thelofttahoe/events/magic-after-dark-starring-robert-hall-18--215181')
ALEX=dict(name='Alex Ramon Magic',date='2026-12-30',time='19:30',venue="South Shore Room at Harrah's Lake Tahoe",region='Stateline',url=rev.ALEX_TICKET)
CHALET=dict(name='Chalet Dinner at Alpine',date='2027-01-02',time='17:00',venue='The Chalet at Alpine',region='Olympic Valley',url=rev.CHALET_URL)
CHECKIN=dict(CHALET,name='Chalet Dinner + Snowshoe Tour at Alpine',time='16:45',venue='Last Chair Bar base lodge, then guided walk to The Chalet at Alpine Meadows',url=rev.CHALET_DMO)

def detail(l,stamp): return f'<head><title>{l["name"]} - organizer</title></head><h1>{l["name"]}</h1><p>{stamp}</p>'
PAGES={
 MET['url']:detail(MET,"Thu Dec 31, 2026 7:00 PM - 1:00 AM Shim's Tavern, 89501"),
 INCL['url']:detail(INCL,"Thu Jan 7, 2027 6:30 PM - 8:30 PM Saint Patrick's Episcopal Church | 341 Village Blvd, Incline Village, 89451"),
 TRUCK['url']:detail(TRUCK,'Sat Jan 9, 2027 2:00 PM - 4:00 PM Assumption Catholic Church | 10930 Alder Dr, Truckee, CA 96161, 96161'),
 FAIR['url']:detail(FAIR,'Saturday, January 16, 2027 12:00 PM 8:00 PM Potentialist Workshop / Savage Mystic Gallery 836 East 2nd Street Reno, NV, 89502 United States'),
 DOP['url']:detail(DOP,'January 8, 2027 6:00 pm - 8:00 pm Club Underground Reno 555 E 4th St, Reno, NV, 89512 Club Underground presents Dopethrone Fri, 8 January 2027, 7:00 PM – 8:00 PM PST Doors open 6:00 PM PST Age Limit All Ages More Events'),
 MUSE['url']:detail(MUSE,'January 16, 2027 @ 10:00 am - 2:00 pm Details: Where: Nevada State Museum, Carson City, 600 North Carson St, Carson City, NV 89701'),
 MID['url']:detail(MID,'December 31 @ 8:00 pm - 11:30 pm Details Date: December 31 (2026-12-31) Time: 8:00 pm - 11:30 pm Venue Midnight Coffee Roasting 1401 South Virginia St. Reno, NV 89502'),
 FILM['url']:detail(FILM,'By Veterans for Nevada Voters Sierra View Library Reno, NV Saturday, January 2, 2027 • 1 PM - 3:30 PM Sierra View Library, 4001 S Virginia St, Reno, NV 89502'),
 WARM['url']:'<h1>1.2.27: A Warm Winter Welcome: Brass Quintet, Organ & New Year Sing-Alongs — St.John\'s Presbyterian Church, RENO</h1><p>Organized by Higher Elevation Music Saturday, January 2 @ 3 PM PST In Person 1070 W Plumb Ln, Reno, NV 89509, USA</p>',
 rev.LOFT_URL:f'<h1>Show Calendar</h1><p>The Loft Theatre is South Lake Tahoe’s premier magic and comedy destination.</p><article><a href="{LOFT["url"]}">GET tickets</a><div>{LOFT["name"]}</div><div>January 1, 2027</div><div>9:00 pm</div></article>',
 rev.ALEX_ALT:'<div>Wed (Wednesday) Dec (December) 30, 2026 - 7:30 PM</div><h1>Alex Ramon - Magic</h1><p>South Shore Showroom - Harrah\'s Lake Tahoe, Stateline, NV, United States</p><p>15 Highway 50, Stateline, NV, United States 89449</p><p>There are no refunds for postponed events.</p>',
 rev.CHALET_URL:'<h1>Chalet Dinner at Alpine</h1><p>2026/27 Chalet Dinner Dates December January February December 26 January 2 February 12 January 22 February 13 January 23 February 27 Your Evening at The Chalet</p><p>Time: 5:00–8:30 PM Check-In: Last Chair Bar by 4:45 PM Location: The Chalet at Alpine</p>',
 rev.CHALET_DMO:'<h1>Chalet Dinner + Snowshoe Tour at Alpine</h1><p>January 2, 2027 4:45 - 8:30pm Last Chair Bar base lodge, then guided walk to The Chalet at Alpine Meadows 2600 Alpine Meadows Rd. Olympic Valley, CA 96145</p>',
}

def source(l, **kwargs):
    city=l['region']; state='CA' if city in ('Truckee','Olympic Valley','South Lake Tahoe') else 'NV'
    return dict({'@type':'Event','name':l['name'],'startDate':l['date']+'T'+l['time']+':00-08:00','description':'Local performance','location':{'name':l['venue'],'address':{'addressLocality':city,'addressRegion':state}}},**kwargs)

def schema(l,**kw): return '<script type="application/ld+json">'+json.dumps(source(l,**kw))+'</script>'
def row(l): return normalize(source(l),(l['venue'],l['region'],l['url']),NOW)[0]
def run(leads, pages=PAGES, events=(), previous=None):
    f,s=state(events)
    r=ind.reconcile(f,s,{'leads':list(leads),'submitted_at':NOW.isoformat()},'digest',NOW,previous or {},pages.__getitem__)
    return f,s,r

class DiscoveryAuditTests(unittest.TestCase):
    def test_reviewed_detail_routes_and_nine_verified(self):
        leads=(MET,INCL,TRUCK,FAIR,DOP,MUSE,MID,FILM,WARM)
        f,_,r=run(leads)
        self.assertEqual(r['verified'],len(leads),r['outcomes'])
        self.assertEqual(len(f['events']),len(leads))
        self.assertFalse(r['pending_hosts'])
        for l in leads: self.assertTrue(ind.allowed(l['url']))
        for url in ('https://tickettailor.com/events/unreviewed/1','https://tickettailor.com/events/tahoephilharmonic/', 'https://givebutter.com/random-fundraiser','https://eventbrite.com/d/reno/events','https://lastchancepresents.com.evil.example/events/dopethrone/','https://palisadestahoe.com/other','https://eventbrite.com@evil.example/e/a-tickets-123'):
            self.assertFalse(ind.allowed(url),url)
        self.assertFalse(matches(INCL,TRUCK))

    def test_missing_city_repair_not_wrong_city_or_date(self):
        incomplete=source(FAIR,location={'name':FAIR['venue'],'address':{'streetAddress':'836 East 2nd Street'}})
        make=lambda x:'<script type="application/ld+json">'+json.dumps(x)+'</script>'+PAGES[FAIR['url']]
        self.assertEqual(run([FAIR],{FAIR['url']:make(incomplete)})[2]['verified'],1)
        for raw in (dict(incomplete,startDate='2027-01-17T12:00:00-08:00'),dict(incomplete,location={'name':FAIR['venue'],'address':{'addressLocality':'Denver','addressRegion':'CO'}}),dict(incomplete,eventStatus='EventCancelled')):
            self.assertEqual(run([FAIR],{FAIR['url']:make(raw)})[2]['verified'],0)
        f,_,r=run([FAIR],{FAIR['url']:PAGES[FAIR['url']].replace('2027','2026')})
        self.assertFalse(f['events'])
        self.assertEqual(r['verified'],0)

    def test_doors_not_show_and_no_end_time(self):
        html=schema(dict(DOP,time='18:00'))+PAGES[DOP['url']]
        f,_,r=run([DOP],{DOP['url']:html})
        self.assertEqual(r['verified'],1,r['outcomes']); self.assertEqual(f['events'][0]['time'],'19:00')
        f,_,r=run([DOP],{DOP['url']:schema(dict(DOP,time='18:00'))+schema(DOP)+PAGES[DOP['url']]})
        # Multiple compatible records must resolve to one performance, not
        # ambiguity from duplicate evidence rows.
        self.assertEqual(r['verified'],1,r['outcomes'])
        self.assertEqual(len(f['events']),1)
        for time in ('18:00','20:00'):
            self.assertEqual(run([dict(DOP,time=time)],{DOP['url']:html})[2]['verified'],0)
        self.assertEqual(run([dict(TRUCK,time='16:00')])[2]['verified'],0)

    def test_cancellation_corrects_both_door_and_performance_tombstones(self):
        door=dict(DOP,time='18:00')
        for html in (PAGES[DOP['url']]+' This event has been cancelled.',
                     PAGES[DOP['url']]+' This event has been postponed.',
                     schema(door,eventStatus='EventCancelled')+PAGES[DOP['url']],
                     schema(door)+PAGES[DOP['url']]+' This event has been cancelled.',
                     schema(door)+schema(door,eventStatus='EventCancelled')+PAGES[DOP['url']]):
            f,s,r=run([DOP],{DOP['url']:html},events=[row(DOP),row(door)])
            self.assertFalse(f['events'],r)
            self.assertEqual(r['verified'],0)
            self.assertIn(list(event_key(row(DOP))),s['withdrawn'])
            self.assertIn(list(event_key(row(door))),s['withdrawn'])
        # The promoter header alone cannot be labeled a confirmed showtime.
        f,_,r=run([door],{DOP['url']:schema(door)})
        self.assertEqual(r['verified'],0)
        self.assertFalse(f['events'])

    def test_alternate_success_not_counted_as_stale_match(self):
        prior=dict(row(LOFT),independent_discovery=True,source=rev.LOFT_URL,url=rev.LOFT_URL)
        f,_,r=run([LOFT],previous={'events':[prior]})
        self.assertEqual((r['matched'],r['added'],r['retained_stale']),(0,1,0),r)
        f,_,r=run([LOFT],{rev.LOFT_URL:PAGES[rev.LOFT_URL].replace('2027','2028')},previous={'events':[prior]})
        self.assertEqual(r['retained_stale'],0)
        self.assertFalse(f['events'])

    def test_promoter_live_showtime_retires_cached_door_and_preserves_ids(self):
        door=row(dict(DOP,time='18:00')); show=row(DOP)
        html=schema(dict(DOP,time='18:00'))+PAGES[DOP['url']]
        f,s=state([door.copy(),show.copy()]); s['events']=[door.copy(),show.copy()]
        r=ind.reconcile(f,s,{'leads':[DOP],'submitted_at':NOW.isoformat()},'digest',NOW,{'events':[door,show]}, {DOP['url']:html}.__getitem__)
        self.assertEqual((r['verified'],r['matched'],r['added']),(1,1,0),r)
        self.assertEqual(len(f['events']),1)
        self.assertEqual(f['events'][0]['time'],'19:00')
        self.assertEqual(f['events'][0]['id'],door['id'])
        self.assertIn(show['id'],f['events'][0]['aliases'])
        self.assertEqual([e['time'] for e in s['events']],['19:00'])
        self.assertTrue(matches(f['events'][0],door))
        self.assertFalse(matches(f['events'][0],dict(door,time='18:30')))
        self.assertFalse(matches(f['events'][0],dict(door,url='https://lastchancepresents.com/events/different/')))
        self.assertFalse(matches(f['events'][0],dict(door,region='Sparks')))
        self.assertEqual(run([dict(DOP,time='18:00')],{DOP['url']:html})[2]['verified'],0)
        # Weekly cache replay retains the verified door relation.
        from scan import scrub_event
        cached,_=scrub_event(s['events'][0],NOW)
        self.assertTrue(matches(cached,door))
        import tempfile
        from scan import merge_weekly_scrub
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'weekly_scrub.json'
            path.write_text(json.dumps({'events':s['events'],'status':'complete'}))
            events={door['id']:door.copy(),show['id']:show.copy()}
            merge_weekly_scrub(events,NOW,path,[door,show])
            self.assertEqual(len(events),1)
            self.assertEqual(list(events.values())[0]['time'],'19:00')

    def test_chalet_explicit_withdrawal_suppresses_dinner_and_checkin(self):
        for url in (rev.CHALET_URL,rev.CHALET_DMO):
            for word in ('cancelled','postponed'):
                p=dict(PAGES);p[url]+=' This event has been '+word+'.'
                for structured_primary in (False,True):
                    pages=dict(p)
                    if structured_primary:pages[rev.CHALET_URL]=schema(CHALET)+pages[rev.CHALET_URL]
                    f,s=state([row(CHALET),row(CHECKIN)])
                    s['events']=[row(CHALET),row(CHECKIN)]
                    r=ind.reconcile(f,s,{'leads':[CHALET],'submitted_at':NOW.isoformat()},'digest',NOW,{'events':[row(CHALET)]},pages.__getitem__)
                    self.assertEqual(r['verified'],0,r)
                    self.assertFalse(f['events'],r)
                    self.assertFalse(s['events'],r)
                    self.assertIn(list(event_key(row(CHALET))),s['withdrawn'])
                    self.assertIn(list(event_key(row(CHECKIN))),s['withdrawn'])

    def test_alternates_confirm_exact_performance_not_calendar_recurrence(self):
        f,_,r=run([LOFT,ALEX])
        self.assertEqual(r['alternate_verified'],2,r['outcomes']); self.assertEqual(r['verified'],2)
        self.assertEqual({e['url'] for e in f['events']},{rev.LOFT_URL,rev.ALEX_ALT})
        for html in (PAGES[rev.LOFT_URL].replace('January 1, 2027','Every Friday'), PAGES[rev.LOFT_URL].replace('9:00 pm','7:00 pm'),PAGES[rev.LOFT_URL].replace('215181','999999')):
            self.assertEqual(run([LOFT],{rev.LOFT_URL:html})[2]['verified'],0)
        p=dict(PAGES); p[LOFT['url']]=schema(LOFT,eventStatus='EventCancelled')
        self.assertEqual(run([LOFT],p)[2]['verified'],0)

    def test_chalet_exact_checkin_correction_preserves_id_and_alias(self):
        old=row(CHECKIN); self.assertTrue(matches(old,row(CHALET)))
        f,_,r=run([CHALET],events=[old])
        self.assertEqual((r['matched'],r['added']),(1,0),r['outcomes']); self.assertEqual(len(f['events']),1)
        self.assertEqual(f['events'][0]['id'],old['id']); self.assertEqual(f['events'][0]['time'],'17:00')
        self.assertFalse(matches(dict(old,time='16:30'),row(CHALET)))
        self.assertEqual(run([CHALET],{rev.CHALET_URL:PAGES[rev.CHALET_URL]})[2]['verified'],0)
        self.assertEqual(run([CHALET],dict(PAGES,**{rev.CHALET_DMO:PAGES[rev.CHALET_DMO].replace('2027','2028')}))[2]['verified'],0)

    def test_chalet_shared_weekly_merge_corrects_both_orders_without_intake(self):
        import tempfile
        from scan import merge_weekly_scrub
        for daily,weekly_row in ((row(CHECKIN),row(CHALET)),(row(CHALET),row(CHECKIN))):
            with tempfile.TemporaryDirectory() as root:
                path=Path(root)/'weekly_scrub.json'
                path.write_text(json.dumps({'events':[weekly_row],'status':'complete'}))
                events={daily['id']:daily.copy()}
                merge_weekly_scrub(events,NOW,path,[daily,weekly_row])
                self.assertEqual(len(events),1)
                result=list(events.values())[0]
                self.assertEqual(result['id'],daily['id'])
                self.assertIn(weekly_row['id'],result['aliases'])
                self.assertEqual((result['name'],result['time'],result['venue'],result['url']),(CHALET['name'],'17:00',CHALET['venue'],rev.CHALET_URL))

    def test_publication_quality_and_locality(self):
        base=row(MUSE)
        rows=[dict(base,name='DJ Trivia'),dict(base,name='Karaoke Tuesday'),dict(base,name='Blues Cruz Challenge',time='00:00'),dict(base,name='Character Development 101',venue='Online'),dict(base,name='Truckee Art Walk',venue='Downtown Truckee · multiple venues',region='Reno',address='Truckee CA 96161',url='https://hometownpost.events/truckee/events/truckee-art-walk'),dict(base,name='Immersive Art Workshop')]
        f,_,r=run([],events=rows)
        self.assertEqual(len(f['events']),2); self.assertEqual(next(e for e in f['events'] if e['name']=='Truckee Art Walk')['region'],'Truckee')
        self.assertEqual(sum(f['publication_quality']['removed'].values()),4)
        event,_=normalize(source(TRUCK),(TRUCK['venue'],'Reno',TRUCK['url']),NOW)
        self.assertEqual(event['region'],'Truckee')
        event,_=normalize(source(MUSE,location={'name':MUSE['venue'],'address':{'addressLocality':'CARSON CITY','addressRegion':'NV'}}),(MUSE['venue'],'Reno',MUSE['url']),NOW)
        self.assertEqual(event['region'],'Carson City')
        self.assertEqual(repair_locality(dict(base,address='CARSON CITY NV 89701'))['region'],'Carson City')
        self.assertIsNone(normalize(source(TRUCK,location={'name':TRUCK['venue'],'address':{'addressLocality':'Denver','addressRegion':'CO'}}),(TRUCK['venue'],'Reno',TRUCK['url']),NOW)[0])
        p=json.loads((Path(__file__).parent/'personality.json').read_text())
        self.assertEqual(enrich(dict(base,name='Art with Dana Childs | Acrylic Pendants',description='Create jewelry',category='Other'),p)['category'],'Workshop')
        self.assertEqual(enrich(dict(base,name='Screenshot, Frank Futility, Rotten Heights, Cat Warriors (solo)',description='Screenshot, pdx post rock. With locals Frank Futility.',category='Other'),p)['category'],'Music')

    def test_cancel_and_scope_no_fallback_from_wrong_host(self):
        f,s,r=run([FAIR],{FAIR['url']:PAGES[FAIR['url']]+' This event has been postponed.'},events=[row(FAIR)])
        self.assertFalse(f['events']);self.assertEqual(r['verified'],0);self.assertIn(list(event_key(row(FAIR))),s['withdrawn'])
        with self.assertRaises(ValueError): ind.Redirect().redirect_request(Request(MET['url']),None,302,'',{},'https://www.tickettailor.com/events/other/999')
        with self.assertRaises(ValueError): weekly.WeeklyRedirect().redirect_request(Request(MET['url']),None,302,'',{},'https://www.tickettailor.com/events/other/999')
        self.assertTrue(all(u in weekly.CALENDARS for u in rev.CALENDAR_URLS))

if __name__=='__main__': unittest.main()
