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
                 URL:page(ITEM, ITEM, dict(ITEM,name='Pottery Workshop'))}
        scrub.run(self.root, NOW, {}, read=lambda u:pages.get(u,''))
        data = json.loads(self.path.read_text())
        self.assertEqual(len(data['events']), 2)
        self.assertEqual(data['attempt']['discoveries'], 1)
        self.assertEqual(data['attempt']['coverage'], {'Outdoor':1,'Workshops':1})
        feed = json.loads(self.feed.read_text())
        self.assertEqual(feed['ai_budget'], self.base['ai_budget'])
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
