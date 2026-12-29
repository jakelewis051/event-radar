"""Offline fixtures only. Never invoke production scanning or AI services."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import weekly_scrub as scrub
from scan import TZ, matches, scrub_event

NOW = datetime(2027, 1, 2, 10, tzinfo=TZ)
URL = 'https://renonr.com/event/snowshoe'
ROW = dict(name='Moonlight Snowshoe Walk', date='2027-01-16', time='19:00', venue='The Lodge',
           region='Truckee', description='See source for details.', url=URL)
ITEM = {'@type':'Event', 'name':ROW['name'], 'startDate':'2027-01-16T19:00:00-08:00',
        'location':{'name':'The Lodge', 'address':{'addressLocality':'Truckee'}},
        'description':'<p>Join us for a guided snowshoe walk. Bring your own gear.</p>'}


def page(*items):
    return '<script type="application/ld+json">'+json.dumps(items)+'</script>'


def unavailable(url):
    raise TimeoutError()


class WeeklyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root/'weekly_scrub.json'
        self.feed = self.root/'feed.json'
        self.base = dict(events=[], storyteller={}, ai_budget={'days':{'2027-01-02':123}})
        scrub.save(self.feed, self.base)
        scrub.save(self.path, dict(scrub_date='2026-12-26',events=[ROW]))

    def test_discovery_and_daily_reuse(self):
        pages = {scrub.CALENDARS[0]:'<a href="/event/snowshoe">Snowshoe walk</a>',
                 URL:page(ITEM, ITEM), scrub.CALENDARS[1]:page(dict(ITEM,name='Pottery Workshop'))}
        # A healthy pass needs actual evidence from several distinct hosts.
        for url in (scrub.CALENDARS[2], scrub.CALENDARS[5], scrub.CALENDARS[6], scrub.CALENDARS[7]):
            pages[url] = page(ITEM)
        scrub.run(self.root, NOW, {}, read=lambda u:pages.get(u,''))
        data = json.loads(self.path.read_text())
        self.assertEqual(len(data['events']), 2)
        self.assertEqual(data['attempt']['discoveries'], 1)
        self.assertEqual(data['attempt']['coverage'], {'Outdoor':1,'Workshops':1})
        feed = json.loads(self.feed.read_text())
        self.assertEqual(feed['ai_budget'], self.base['ai_budget'])
        self.assertEqual(feed['weekly_scrub']['attempt'],data['attempt'])
        self.assertEqual(feed['weekly_scrub']['status'],data['status'])
        self.assertIn('Bring your own gear.', feed['events'][0]['story']['summary'])
        scrub.save(self.feed,self.base)
        calls = []
        scrub.run(self.root,NOW+timedelta(days=6),feed,read=calls.append)
        self.assertEqual(calls,[])
        self.assertEqual(json.loads(self.path.read_text()),data)
        self.assertEqual(len(json.loads(self.feed.read_text())['events']),2)

    def test_failure_preserves_upcoming_and_retries(self):
        old = dict(scrub_date='2026-12-26',events=[ROW, dict(ROW,date='2027-01-01'),
                   dict(ROW,url='javascript:alert()'), dict(ROW,date='2028-01-02'),None])
        data = scrub.refresh(old,self.base,NOW,unavailable)
        self.assertEqual(len(data['events']),1)
        self.assertEqual(data['events'][0]['checked_at'],old['scrub_date'])
        self.assertEqual(data['status'],'failed')
        self.assertTrue(scrub.due(data,NOW.date()))
        self.assertEqual(data['attempt']['failures'],len(scrub.CALENDARS))

    def test_rejected_and_withdrawn(self):
        bad = [dict(ITEM, eventStatus='https://schema.org/EventCancelled'),
               dict(ITEM, location={'name':'Hall','address':{'addressLocality':'Seattle'}}),
               dict(ITEM, startDate='2027-01-04T09:00'),dict(ITEM, startDate='invalid')]
        scrub.run(self.root,NOW,{},read=lambda url:page(*bad))
        self.assertEqual(json.loads(self.path.read_text())['events'],[])

    def test_feedback_and_distinct_performances(self):
        original, _ = scrub_event(ROW,NOW)
        live = dict(original,id='current',weekly_scrub=False,description='A guided walk in the snow.')
        other = dict(live,id='other',venue='Elsewhere')
        later = dict(live,id='later',time='20:00')
        self.assertFalse(matches(live,other))
        self.assertFalse(matches(live,later))
        scrub.save(self.feed,dict(self.base,events=[live,other,later]))
        previous = dict(events=[dict(live,id='previous',aliases=['saved'])])
        scrub.run(self.root,NOW,previous,read=unavailable)
        feed = json.loads(self.feed.read_text())
        self.assertEqual(len(feed['events']),3)
        self.assertEqual(set(feed['events'][0]['aliases']),{'previous','saved',original['id']})
        self.assertEqual(feed['events'][0]['description'],live['description'])
        self.assertEqual(feed['weekly_scrub']['matched'],1)

    def test_diversity_and_request_bound(self):
        labels = ['immersive','theatre','hiking','pottery','festival','improv','escape-room','jazz']
        leads = {URL+str(i):'concert' for i in range(80)}
        leads.update({'https://renonr.com/event/'+k:k for k in labels})
        leads['https://example.org/event/blocked']='immersive'
        chosen = list(scrub.select(leads))[:8]
        self.assertEqual(len(chosen),8)
        self.assertFalse(any('blocked' in u for u in chosen))
        self.assertEqual(len({scrub.interest(leads[u]) for u in chosen}),8)
        calls = []
        def read(url):
            calls.append(url)
            return ''
        feed = {'events':[], 'explorer':{'candidates':[dict(url=u,label=k) for u,k in leads.items()]}}
        data = scrub.refresh({},feed,NOW,read)
        self.assertEqual(len(calls),len(scrub.CALENDARS)+scrub.DETAIL_LIMIT)
        self.assertEqual(data['status'],'failed')

    def test_partial_refresh_and_force(self):
        def read(url):
            return page(ITEM) if url==scrub.CALENDARS[0] else unavailable(url)
        scrub.run(self.root,NOW,{},read=read)
        report = json.loads(self.feed.read_text())['weekly_scrub']
        self.assertEqual(report['status'],'partial')
        self.assertEqual(report['attempt']['structured'],1)
        scrub.run(self.root,NOW,{},force=True,read=unavailable)
        self.assertEqual(json.loads(self.path.read_text())['status'],'failed')

    def test_recover_broken_scrub_and_keep_verified_only(self):
        event,_ = scrub_event(ROW,NOW)
        self.path.write_text('{broken')
        previous = dict(events=[event,dict(event,name='Unverified',weekly_scrub=False)])
        scrub.run(self.root,NOW,previous,read=unavailable)
        data = json.loads(self.path.read_text())
        self.assertEqual([e['name'] for e in data['events']],[ROW['name']])
        self.assertIsNone(data['scrub_date'])

    def test_description(self):
        row = dict(ROW,description="Moonlight Snowshoe Walk. Bring a hat. Bring a hat. Buy tickets here.")
        self.assertEqual(scrub.story(row)['summary'],'Bring a hat.')

    def test_recent_manual_import_runs_immediately(self):
        scrub.save(self.path,dict(scrub_date=NOW.date().isoformat(),events=[ROW]))
        calls = []
        def read(url):
            calls.append(url)
            return page(ITEM,dict(ITEM,name='Outdoor Film Festival'))
        scrub.run(self.root,NOW,{},read=read)
        data = json.loads(self.path.read_text())
        self.assertEqual(len(calls),len(scrub.CALENDARS))
        self.assertEqual(data['status'],'complete')
        self.assertFalse(scrub.due(data,NOW.date()))
        self.assertTrue(scrub.due(data,(NOW+timedelta(days=7)).date()))

    def test_expired_or_unusable_only_does_not_advance_success(self):
        old = dict(scrub_date='2027-01-01',status='complete',attempt={'verified':3},events=[ROW])
        for item in [dict(ITEM,startDate='2026-12-01T19:00'),dict(ITEM,location={}),
                     dict(ITEM,startDate='2027-02-20T20:00'),dict(ITEM,name='Webinar')]:
            with self.subTest(item=item):
                data = scrub.refresh(old,self.base,NOW,lambda url:page(item))
                self.assertEqual(data['status'],'failed')
                self.assertEqual(data['scrub_date'],old['scrub_date'])
                self.assertEqual(data['attempt']['verified'],0)
                self.assertEqual(len(data['events']),1)
                self.assertTrue(scrub.due(data,NOW.date()))

    def test_inadequate_coverage_retries_even_after_recent_success(self):
        old = dict(scrub_date='2027-01-01',status='complete',attempt={'verified':3},events=[ROW])
        rich = page(ITEM,dict(ITEM,name='Theater Night'))
        for read in [lambda url:rich if url==scrub.CALENDARS[0] else '',
                     lambda url:rich if url in scrub.CALENDARS[:2] else unavailable(url),
                     lambda url:page(ITEM)]:
            data = scrub.refresh(old,self.base,NOW,read)
            self.assertEqual(data['status'],'partial')
            self.assertEqual(data['scrub_date'],old['scrub_date'])
            self.assertTrue(scrub.due(data,NOW.date()))

    def test_withdrawals_override_daily_and_cached_copies(self):
        event,_ = scrub_event(ROW,NOW)
        later,_ = scrub_event(dict(ROW,time='20:00'),NOW)
        for status in ['EventCancelled','EventPostponed','EventCanceled']:
            with self.subTest(status=status):
                scrub.save(self.path,dict(events=[ROW,dict(ROW,time='20:00')]))
                daily = dict(self.base,events=[event,later])
                scrub.save(self.feed,daily)
                scrub.run(self.root,NOW,daily,read=lambda url:page(ITEM,dict(ITEM,eventStatus=status)))
                for path in (self.feed,self.path):
                    self.assertEqual([e['time'] for e in json.loads(path.read_text())['events']],['20:00'])
                scrub.save(self.feed,daily)
                scrub.run(self.root,NOW+timedelta(days=1),daily,read=unavailable)
                self.assertEqual([e['time'] for e in json.loads(self.feed.read_text())['events']],['20:00'])

    def test_daily_withdrawal_between_scrubs(self):
        from scan import normalize
        scrub.run(self.root,NOW,{},read=lambda url:page(ITEM,dict(ITEM,name='Comedy Night')))
        withdrawals = []
        normalize(dict(ITEM,eventStatus='https://schema.org/EventPostponed'),
                  ('Lodge','Truckee',URL),NOW,withdrawals)
        feed = json.loads(self.feed.read_text())
        feed['coverage'] = [{'withdrawn':withdrawals}]
        scrub.save(self.feed,feed)
        calls = []
        scrub.run(self.root,NOW+timedelta(days=1),feed,read=calls.append)
        self.assertFalse(calls)
        for path in (self.feed,self.path):
            self.assertEqual([e['name'] for e in json.loads(path.read_text())['events']],['Comedy Night'])

    def test_venue_detail_links_and_host_limits(self):
        paths = ['www.bruka.org/productions/hamlet','www.cordillerafilmfestival.com/films/shorts',
                 'skirose.com/calendar-events/snowshoe','events.unr.edu/event/recital',
                 'www.crystalbaycasino.com/entertainment/events/jazz',
                 'renobrewerydistrict.com/event/paint']
        urls = {'https://'+path:'Show' for path in paths}
        leads = dict(urls)
        leads['https://events.unr.edu.example.org/event/recital'] = 'Concert'
        self.assertEqual(set(scrub.select(leads)),set(urls))
        self.assertEqual(scrub.interest('Outdoor film festival'),'Film festivals')
        for path in paths:
            self.assertTrue(any(path.split('/')[0] in url for url in scrub.CALENDARS))

    def test_publication_guard(self):
        data = scrub.refresh({},self.base,NOW,lambda url:page(ITEM,dict(ITEM,name='Concert')))
        feed = dict(self.base,weekly_scrub={'status':'complete','attempt':data['attempt']})
        scrub.validate_publication(data,feed)
        with self.assertRaisesRegex(ValueError,'coverage'):
            scrub.validate_publication(dict(data,attempt={'verified':0}),feed)
        key = list(scrub.event_key(ROW))
        with self.assertRaisesRegex(ValueError,'Withdrawn'):
            scrub.validate_publication(dict(data,withdrawn=[key]),feed)
        with self.assertRaisesRegex(ValueError,'Withdrawn'):
            scrub.validate_publication(dict(data,events=[],withdrawn=[key]),dict(feed,events=[ROW]))

    def test_daily_expired_only_source_and_previous_valid_event(self):
        import io
        from unittest.mock import patch
        from scan import scan
        expired = page(dict(ITEM,startDate='2026-12-01T19:00')).encode()
        with patch('scan.urllib.request.urlopen',return_value=io.BytesIO(expired)):
            rows,status = scan(('Lodge','Truckee',URL),NOW)
        self.assertFalse(rows)
        self.assertEqual(status['state'],'no qualifying events')
        valid,_ = scrub_event(dict(ROW,name='Film Festival'),NOW)
        expired = dict(valid,name='Old Show',date='2026-12-01',id='expired')
        scrub.run(self.root,NOW,dict(events=[valid,expired]),read=unavailable)
        feed = json.loads(self.feed.read_text())
        self.assertEqual({e['name'] for e in feed['events']},{ROW['name'],'Film Festival'})
