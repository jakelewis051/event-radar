"""Offline regression fixtures for the December 24 weekly discovery gaps."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.request import Request
from urllib.error import HTTPError

import weekly_scrub as scrub
from scan import event_key, scrub_event, matches, blocked_performance, merge_weekly_scrub
from test_weekly_scrub import NOW, ITEM, ROW, URL, page

KUNR = 'https://www.kunr.org/community-calendar/event/example'
TRUCKEE = 'https://www.visittruckeetahoe.com/things-to-do/events/example'
RPM = 'https://www.renopublicmarket.com/events/example'
UNR = 'https://events.unr.edu/'
KUNR_HTML = '''
<h1 class="EventPage-name">Winter Concert</h1>
<div class="EventPage-description">An evening of live music.</div>
<div class="EventPage-information-venueName">The Lodge</div>
<div class="EventPage-information-time">07:00 PM - 09:00 PM on Sat, 16 Jan 2027</div>
<div class="VenueInformation">
<span class="VenueInformation-name">The Lodge</span>
<span class="VenueInformation-address-city">Truckee</span>
<span class="VenueInformation-address-state">California</span>
</div>
'''
TRUCKEE_HTML = '''
<h1>Moonlight Snowshoe Walk</h1>
<div class="node-details">
<div class="field--name-field-date-recur"><div class="next_instance">
<time datetime="2027-01-16T19:00:00-08:00">January 16, 2027 7pm</time>
<time datetime="2027-01-16T21:00:00-08:00">9pm</time>
</div></div>
<div class="field--name-field-address">
<span class="organization">The Lodge</span><span class="locality">Truckee</span>
<span class="administrative-area">CA</span>
</div></div>
<div class="field--name-body">A guided snowshoe walk.</div>
<div class="related"><time datetime="2027-01-17T19:00:00-08:00">Different event</time></div>
'''


class SourceTests(unittest.TestCase):
    def rows(self,html,url=URL,withdrawn=None):
        stats={}
        rows,_=scrub.listings(html,url,NOW,[] if withdrawn is None else withdrawn,stats)
        return rows,stats

    def test_unr_and_wix_text_addresses(self):
        for address,region in [('999 Lake Tahoe Boulevard, Incline Village, Nevada 89451','Incline Village'),
                               ('299 E Plumb Ln, Reno, NV 89502, USA','Reno')]:
            rows,stats=self.rows(page(dict(ITEM,location={'name':'Actual Venue','address':address})),UNR)
            self.assertEqual(rows[0]['region'],region)
            self.assertEqual(stats['assessed'],1)
        for address in ('','Reno Road, Seattle, WA 98101','123 Reno, NV, Seattle, WA 98101',
                        '123 Main St, Reno, CA 90210','8050 Paradise Road Las Vegas, NV 89123'):
            with self.subTest(address=address):
                rows,stats=self.rows(page(dict(ITEM,location={'name':'Venue','address':address})),UNR)
                self.assertFalse(rows)
                self.assertEqual(sum(stats['rejected'].values()),1)

    def test_html_adapters_exact_title_location_and_start(self):
        for html,url in [(TRUCKEE_HTML,TRUCKEE),(KUNR_HTML,KUNR)]:
            rows,stats=self.rows(html,url)
            self.assertEqual(len(rows),1)
            self.assertEqual((rows[0]['venue'],rows[0]['region'],rows[0]['time']),('The Lodge','Truckee','19:00'))
            self.assertEqual(stats['structured'],0)
            self.assertEqual(stats['html_listings'],1)
            self.assertFalse(self.rows(html,'https://renonr.com/event/other')[0])

    def test_missing_city_unknown_time_and_recurring_not_inferred(self):
        for html,url in [
            (KUNR_HTML.replace('class="EventPage-information-time"','class="EventPage-information-time" data-recurring'),KUNR),
            (KUNR_HTML.replace('Truckee','Seattle'),KUNR),
            (KUNR_HTML.replace('>The Lodge</span>','>Conflicting Hall</span>'),KUNR),
            (TRUCKEE_HTML.replace('2027-01-16T19:00:00-08:00','2027-01-16'),TRUCKEE),
            (TRUCKEE_HTML.replace('>Truckee<','><'),TRUCKEE),
            (TRUCKEE_HTML.replace('2027-01-16T19:00:00-08:00','2027-01-04T09:00:00-08:00'),TRUCKEE)
        ]:
            with self.subTest(url=url):
                self.assertFalse(self.rows(html,url)[0])

    def test_source_status_withdraws_performance(self):
        blocked=[]
        rows,stats=self.rows(TRUCKEE_HTML.replace('<h1>','<h1>Cancelled: '),TRUCKEE,blocked)
        self.assertFalse(rows)
        self.assertEqual(blocked,[list(event_key(ROW))])
        self.assertEqual(stats['rejected']['status'],1)
        blocked=[]
        rows,stats=self.rows(TRUCKEE_HTML.replace('A guided snowshoe walk.','This event has been postponed.'),TRUCKEE,blocked)
        self.assertFalse(rows)
        self.assertEqual(blocked,[list(event_key(ROW))])
        # Structured cancellation wins: HTML fallback cannot resurrect it.
        withdrawn=page(dict(ITEM,eventStatus='EventCancelled'))+TRUCKEE_HTML
        self.assertFalse(self.rows(withdrawn,TRUCKEE)[0])

    def test_selection_excludes_navigation_and_balances_hosts(self):
        leads={f'https://events.unr.edu/event/concert-{i}':'concert' for i in range(80)}
        leads.update({
            'https://www.kunr.org/show/all-things-considered':'concert',
            'https://www.kunr.org/community-calendar/event/example':'concert',
            'https://hollandreno.org/events/concert':'concert',
            'https://www.crystalbaycasino.com/event/concert/':'concert',
            'https://www.crystalbaycasino.com/event/concert':'concert',
            'https://skirose.com/rose-events/snowshoe':'snowshoe',
            'https://www.renopublicmarket.com/events/dance':'dance',
            'https://www.blackrabbitmeads.com/event/paint':'workshop',
            'https://truckeetheatre.org/shows/theatre':'theatre',
            'https://www.blackrabbitmeads.com.attacker.invalid/event/paint':'workshop',
        })
        chosen=list(scrub.select(leads,known={scrub.detail_id('https://events.unr.edu/event/concert-0')}))
        self.assertNotIn('https://www.kunr.org/show/all-things-considered',chosen)
        self.assertNotIn('https://www.blackrabbitmeads.com.attacker.invalid/event/paint',chosen)
        self.assertEqual(sum(scrub.detail_id(u)==scrub.detail_id('https://www.crystalbaycasino.com/event/concert') for u in chosen),1)
        self.assertGreaterEqual(len({scrub.host(u) for u in chosen[:8]}),6)
        self.assertIn('https://skirose.com/rose-events/snowshoe',chosen)
        self.assertGreater(chosen.index('https://events.unr.edu/event/concert-0'),chosen.index('https://events.unr.edu/event/concert-1'))

    def test_false_complete_fixture_and_duplicate_only_healthy_pass(self):
        legacy={'status':'complete','scrub_date':'2027-01-01','attempt':{
            'verified':14,'discoveries':0,'usable_hosts':['a','b','c'],'calendars_reached':13,'failures':7}}
        self.assertTrue(scrub.due(legacy,NOW.date()))
        thin=scrub.refresh(legacy,{'events':[]},NOW,lambda u:page(ITEM,dict(ITEM,name='Concert')) if u in scrub.CALENDARS[:3] else '')
        self.assertEqual(thin['status'],'partial')
        self.assertGreater(thin['attempt']['page_outcomes']['no_event_data'],10)
        self.assertTrue(scrub.due(thin,NOW.date()))
        prior=[ROW,dict(ROW,name='Concert')]
        daily=[scrub_event(row,NOW)[0] for row in prior]
        data=scrub.refresh({'events':prior},{'events':daily},NOW,lambda u:page(ITEM,dict(ITEM,name='Concert')))
        self.assertEqual(data['status'],'complete')
        self.assertEqual(data['attempt']['discoveries'],0)
        self.assertEqual(data['attempt']['overlap'],{'new':0,'daily_only':0,'prior_only':0,'daily_and_prior':2})
        eligible=[u for u in scrub.CALENDARS if scrub.host(u) not in ('tickettailor.com','lastchancepresents.com')]
        self.assertEqual(data['attempt']['within_pass_duplicates'],2*len(eligible)-2)
        self.assertFalse(scrub.due(data,NOW.date()))

    def test_duplicate_buckets_and_cross_host_evidence_title_variant(self):
        prior=[dict(ROW,name='Only Prior'),dict(ROW,name='Both Sources')]
        daily=[scrub_event(dict(ROW,name=n),NOW)[0] for n in ('Only Daily','Both Sources')]
        items=[dict(ITEM,name=n) for n in ('Only Prior','Only Daily','Both Sources','Moonlight Snowshoe Walk')]
        def reader(u):
            if u==scrub.CALENDARS[0]:
                return page(*items)
            if u==scrub.CALENDARS[1]:
                return page(dict(ITEM,name='Moonlight Snowshoe Walk Guided'))
            return ''
        data=scrub.refresh({'events':prior},{'events':daily},NOW,reader)
        self.assertEqual(data['attempt']['overlap'],{'new':1,'daily_only':1,'prior_only':1,'daily_and_prior':1})
        self.assertEqual(data['attempt']['within_pass_duplicates'],1)
        self.assertIn('renobrewerydistrict.com',data['attempt']['usable_hosts'])

    def test_kunr_page_two_single_occurrence_leads(self):
        from weekly_sources import kunr_calendar_links
        html='''<div class="PromoEvent"><h3 class="PromoEvent-title"><a href="/community-calendar/event/old">Old Trivia</a></h3>
        <div class="PromoEvent-time" data-recurring>Every week</div></div>
        <div class="PromoEvent"><h3 class="PromoEvent-title"><a href="/community-calendar/event/new">Storytelling</a></h3>
        <div class="PromoEvent-time">07:00 PM - 09:00 PM on Sat, 16 Jan 2027</div></div>'''
        links,skipped=kunr_calendar_links(html,'https://www.kunr.org/community-calendar?p=2')
        self.assertEqual(links,[('https://www.kunr.org/community-calendar/event/new','Storytelling')])
        self.assertEqual(skipped,{'unsupported recurrence':1})
        self.assertTrue(any('community-calendar?p=2' in u for u in scrub.CALENDARS))

    def test_reviewed_tahoe_donner_alias_preserves_identity_and_withdrawals(self):
        import tempfile
        from pathlib import Path
        short, _=scrub_event(dict(ROW,name='New Year’s Eve Guided Snowshoe Tour',venue='Cross Country Ski Center',
                                  url='https://hometownpost.events/truckee/events/example'),NOW)
        long, _=scrub_event(dict(ROW,name='New Year’s Eve Guided Snowshoe Tour at Tahoe Donner',
                                 venue='Tahoe Donner Cross Country Center',url=TRUCKEE),NOW)
        # The daily investigator currently supplies a Reno region hint, but
        # its source path explicitly identifies Truckee.
        short['region']='Reno'
        self.assertTrue(matches(short,long))
        self.assertFalse(matches(dict(short,region='Reno',url=URL),long))
        self.assertFalse(matches(short,dict(long,time='20:00')))
        for a,b in ((short,long),(long,short)):
            self.assertTrue(blocked_performance(a,{event_key(b)}))
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'weekly_scrub.json'
            scrub.save(path,{'events':[long]})
            events={short['id']:short}
            report=merge_weekly_scrub(events,NOW,path,previous=[long])
            self.assertEqual(report['matched'],1)
            self.assertEqual(len(events),1)
            self.assertIn(long['id'],events[short['id']]['aliases'])
            self.assertEqual(events[short['id']]['region'],'Truckee')

    def test_request_bound_and_diagnostics(self):
        class Opener:
            def open(self,req,timeout):
                return io.BytesIO(b'12345')
        with patch.object(scrub,'MAX_BYTES',4):
            with self.assertRaisesRegex(ValueError,'byte limit'):
                scrub.fetch_weekly(Opener(),URL)
        with self.assertRaisesRegex(ValueError,'host blocked'):
            scrub.fetch_weekly(Opener(),'https://renonr.com.attacker.invalid/event/example')
        redirect=scrub.WeeklyRedirect()
        for u in ('https://www.blackrabbitmeads.com/','https://truckeetheatre.org/shows/'):
            self.assertEqual(redirect.redirect_request(Request(URL),None,302,'',{},u).full_url,u)
        with self.assertRaisesRegex(ValueError,'redirect blocked'):
            redirect.redirect_request(Request(URL),None,302,'',{},'https://attacker.invalid/')
        def fail(u):
            raise HTTPError(u,403,'Forbidden',{},None)
        data=scrub.refresh({}, {'events':[]},NOW,fail)
        self.assertEqual(data['status'],'failed')
        self.assertTrue(all(p['http_status']==403 for p in data['attempt']['pages']))


if __name__=='__main__':
    unittest.main()
