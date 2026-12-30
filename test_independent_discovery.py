"""Offline Dec 29 benchmark: synthetic markup using verified public event facts.
Text fixtures are minimal visible excerpts, not live retrieval evidence.
"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import independent_discovery as ind
from scan import TZ, matches, event_key, blocked_performance, normalize
from personality import enrich

NOW=datetime(2026,12,29,16,30,tzinfo=TZ)
DAY='2026-12-29'

def lead(name,time,venue,region,url,**kw):
    return dict(name=name,date=DAY,time=time,venue=venue,region=region,url=url,**kw)

FLORAL=lead('New Year’s Sparkle Centerpiece Floral Design Workshop','18:00','Awesome Blossom Floral Design','Reno',
 'https://www.awesomeblossomfloraldesign.com/workshops/new-years-sparkle-centerpiece-floral-design-workshop',
 evidence='New Year’s Sparkle Centerpiece Floral Design Workshop Tuesday, December 29, 2026 6:00 PM 8:00 PM Awesome Blossom Floral Design 542 Plumas Street Reno United States')
MAGIQUE=lead('Magique - The Show of Shows','20:00','Nugget Casino Resort','Sparks','https://www.visitrenotahoe.com/events/magique-the-show-of-shows-december')
LOFT=lead('The Loft Theater: David Goldrake','19:00','The Loft Tahoe','South Lake Tahoe','https://www.tixr.com/groups/thelofttahoe/events/the-loft-theater-david-goldrake-211123')
ALEX=lead('Alex Ramon Magic','19:30',"South Shore Room at Harrah's Lake Tahoe",'Stateline','https://www.ticketmaster.com/event/3900655AB948A04F')
COWBOY=lead('Cowboy Christmas','19:00','Grand Theatre','Reno','https://www.grandsierraresort.com/entertainment/concerts-and-shows/cowboy-christmas')
FOLK=lead('Folk Punk Night with Last to Leave','18:00','Lead Dog Brewing','Reno','https://renobrewerydistrict.com/event/folk-punk-night-with-last-to-leave/')
DANCE=lead('Advanced West Coast Swing','18:00','Ballroom of Reno','Reno','https://www.theballroomofreno.org/all-events/swing')
BACHATA=dict(DANCE,name='Bachata Tuesdays',url='https://www.theballroomofreno.org/all-events/bachata')

def item(l,**kw):
    return dict({'@type':'Event','name':l['name'],'startDate':l['date']+'T'+l['time']+':00-08:00',
        'location':{'name':l['venue'],'address':{'addressLocality':l['region'],'addressRegion':'CA' if l['region']=='South Lake Tahoe' else 'NV'}},
        'description':l['name']+' live performance or workshop'},**kw)

def structured(l,**kw):
    return '<script type="application/ld+json">'+json.dumps(item(l,**kw))+'</script>'

def row(l):
    return normalize(item(l),(l['venue'],l['region'],l['url']),NOW)[0]

def pages():
    return {
        FLORAL['url']:'<article>'+FLORAL['evidence']+'</article>',
        MAGIQUE['url']:'<h1>Magique - The Show of Shows</h1><p>Dec 5, 2026 - Dec 31, 2026</p><p>Nugget Casino Resort 1100 Nugget Ave, Sparks, NV 89431</p><h2>December Showtimes</h2><ul><li>Tuesday December 29, 8pm</li><li>Wednesday December 30, 8pm</li></ul>',
        **{l['url']:structured(l) for l in (LOFT,ALEX,COWBOY,FOLK,DANCE,BACHATA)}
    }

def state(events=()):
    return {'events':list(events),'weekly_scrub':{'active':0},'storyteller':{},'ai_budget':{'estimated_day_usd':0.08}}, {'events':[],'withdrawn':[]}

def batch(*leads):
    return {'version':1,'submitted_at':NOW.isoformat(),'leads':list(leads)}

class HybridTest(unittest.TestCase):
    def test_benchmark_five_new_and_one_matching_with_alias(self):
        old=row(dict(FOLK,name='Folk Punk'))
        f,s=state([old])
        r=ind.reconcile(f,s,batch(FLORAL,MAGIQUE,LOFT,ALEX,COWBOY,FOLK),'digest',NOW,{'events':[old]},pages().__getitem__)
        self.assertEqual((r['verified'],r['matched'],r['added']),(6,1,5))
        self.assertEqual(len(f['events']),6)
        folk=next(e for e in f['events'] if 'Folk Punk' in e['name'])
        self.assertEqual(folk['id'],old['id'])
        self.assertIn(row(FOLK)['id'],folk['aliases'])
        self.assertEqual(f['ai_budget'],{'estimated_day_usd':0.08})
        self.assertTrue(all(e['url'].startswith('https://') and e.get('story') for e in f['events']))

    def test_simultaneous_classes_not_merged(self):
        self.assertFalse(matches(DANCE,BACHATA))
        f,s=state([row(BACHATA)])
        r=ind.reconcile(f,s,batch(DANCE),'digest',NOW,{},pages().__getitem__)
        self.assertEqual(r['added'],1)
        self.assertEqual(len(f['events']),2)

    def test_wrong_date_city_unapproved_and_duplicate(self):
        wrong_date=dict(ALEX,time='19:45')
        wrong_city=dict(ALEX,region='Reno')
        wrong_domain=dict(ALEX,url='https://ticketmaster.com.attacker.example/event/abc')
        f,s=state()
        r=ind.reconcile(f,s,batch(ALEX,ALEX,wrong_date,wrong_city,wrong_domain),'digest',NOW,{},pages().__getitem__)
        self.assertEqual(r['added'],1)
        self.assertEqual(r['rejected'],{'duplicate intake':1,'no matching dated evidence':2,'source review required':1})
        self.assertEqual(r['pending_hosts'],['ticketmaster.com.attacker.example'])

    def test_cancel_suppresses_published_and_weekly(self):
        existing=row(FOLK)
        f,s=state([existing]); s['events']=[existing]
        r=ind.reconcile(f,s,batch(FOLK),'digest',NOW,{},lambda _:structured(FOLK,eventStatus='EventCancelled'))
        self.assertFalse(f['events']); self.assertFalse(s['events'])
        self.assertEqual(r['verified'],0)
        self.assertTrue(blocked_performance(dict(FOLK,name='Folk Punk'),{tuple(k) for k in s['withdrawn']}))

    def test_missing_year_unsupported_recurrence_and_quote_not_on_page(self):
        for l,html in [(FLORAL,FLORAL['evidence'].replace('2026','')), (FLORAL,'Something else'),
                       (FLORAL,FLORAL['evidence']+' This event is canceled.'),
                       (MAGIQUE,pages()[MAGIQUE['url']].replace('2026','2025')),
                       (MAGIQUE,pages()[MAGIQUE['url']].replace('Tuesday December 29, 8pm','Every Tuesday at 8pm'))]:
            with self.subTest(l=l['name'],html=html):
                f,s=state()
                r=ind.reconcile(f,s,batch(l),'digest',NOW,{},lambda _:html)
                self.assertEqual(r['verified'],0)

    def test_incomplete_metadata_can_use_verified_detail_quote(self):
        html=structured(FLORAL,location={})+FLORAL['evidence']
        f,s=state()
        self.assertEqual(ind.reconcile(f,s,batch(FLORAL),'digest',NOW,{},lambda _:html)['verified'],1)
        # Contradictory locality and status cannot use this escape hatch.
        html=structured(FLORAL,location={'name':FLORAL['venue'],'address':{'addressLocality':'Denver','addressRegion':'CO'}})+FLORAL['evidence']
        f,s=state()
        self.assertEqual(ind.reconcile(f,s,batch(FLORAL),'digest',NOW,{},lambda _:html)['verified'],0)

    def test_end_time_cannot_be_used_as_start(self):
        f,s=state()
        r=ind.reconcile(f,s,batch(dict(FLORAL,time='20:00')),'digest',NOW,{},pages().__getitem__)
        self.assertEqual(r['verified'],0)

    def test_gsr_schedule_specific_year_and_time(self):
        l=dict(COWBOY,name='Cowboy Christmas: A Wild & Whimsical Holiday Show')
        html='<h1>'+l['name']+'</h1><p>Venue Grand Theatre</p><h2>Showtimes & Tickets</h2><p>Tuesday December 29, 2026 7:00 PM</p><h2>A Wild & Whimsical Holiday Show</h2><footer>2500 E 2nd St Reno, NV 89595</footer>'
        f,s=state()
        self.assertEqual(ind.reconcile(f,s,batch(l),'digest',NOW,{},lambda _:html)['added'],1)
        f,s=state()
        self.assertEqual(ind.reconcile(f,s,batch(dict(l,time='20:00')),'digest',NOW,{},lambda _:html)['added'],0)

    def test_scope_and_preference_filters(self):
        f,s=state()
        r=ind.reconcile(f,s,batch(dict(FLORAL,region='Denver'),dict(FLORAL,time='17:00'),dict(FLORAL,date='2027-02-01')),'digest',NOW,{},lambda _:self.fail('should not fetch'))
        self.assertEqual(r['verified'],0)
        self.assertEqual(r['rejected'],{'outside locality':1,'weekday hours':1,'outside window':1})
        p=json.loads((Path(__file__).parent/'personality.json').read_text())
        self.assertEqual(enrich(row(FOLK),p)['category'],'Music')
        self.assertEqual(enrich(row(BACHATA),p)['category'],'Workshop')
        self.assertEqual(enrich(row(FLORAL),p)['category'],'Workshop')
        self.assertEqual(enrich(row(MAGIQUE),p)['category'],'Theater')
        self.assertGreaterEqual(enrich(row(MAGIQUE),p)['personality']['score'],65)
        cowboy=dict(row(COWBOY),name='Cowboy Christmas: A Wild & Whimsical Holiday Show',
                    description='A theatrical adventure with world-class circus performers.')
        self.assertEqual(enrich(cowboy,p)['category'],'Theater')
        self.assertNotIn('Interactive workshops',cowboy['personality']['interests'])
        painting=dict(row(COWBOY),name='Wine Wednesday | Cheers!',category='Other',
                      description='Our artist will guide you step-by-step. No painting experience needed!')
        self.assertEqual(enrich(painting,p)['category'],'Workshop')
        self.assertGreaterEqual(enrich(row(FLORAL),p)['personality']['score'],65)

    def test_stale_and_invalid_batches(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'independent_leads.json'
            p.write_text(json.dumps(batch(FLORAL)))
            self.assertIsNone(ind.read_batch(p,NOW)[2])
            self.assertIsNotNone(ind.read_batch(p,NOW+timedelta(days=15))[2])
            p.write_text(json.dumps(batch(*([FLORAL]*61))))
            self.assertIsNotNone(ind.read_batch(p,NOW)[2])
            p.write_text('{')
            self.assertIsNotNone(ind.read_batch(p,NOW)[2])

    def test_fetch_failure_keeps_previously_verified_only(self):
        old=dict(row(FLORAL),independent_discovery=True)
        f,s=state()
        def fail(_): raise TimeoutError()
        r=ind.reconcile(f,s,batch(FLORAL),'digest',NOW,{'events':[old]},fail)
        self.assertEqual(r['verified'],0)
        self.assertEqual(r['retained_stale'],1)
        self.assertEqual(f['events'][0]['verification'],'stale; independent source recheck failed')
        self.assertEqual(r['status'],'no verified leads')

    def test_reject_redirects_and_credentials(self):
        self.assertFalse(ind.allowed('https://ticketmaster.com@evil.example/event/a'))
        self.assertFalse(ind.allowed('https://www.ticketmaster.com/search'))
        with self.assertRaises(ValueError):
            import urllib.request
            ind.Redirect().redirect_request(urllib.request.Request(FLORAL['url']),None,302,'',{},ALEX['url'])
