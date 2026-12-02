"""Source performance telemetry; advisory only, no network or API calls."""
import json
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).parent

def build(feed, previous):
    day=feed['generated_at'][:10]
    history=previous.get('strategist',{}).get('history',{})
    events=feed['events']; records={}
    for s in feed['coverage']:
        url=s.get('url')
        if not url: continue
        rows=[e for e in events if e.get('source')==url]
        fresh=[e for e in rows if not e.get('verification','').startswith('stale')]
        records[url]={'name':s.get('venue',url),'state':s.get('state','unknown'),'events':len(fresh),'high_quality':sum(e.get('personality',{}).get('score',0)>=65 for e in fresh),'ai_state':s.get('ai_state','not used'),'ai_added':s.get('ai_added',0)}
    for url,s in feed.get('investigator',{}).get('history',{}).items():
        if url in records or not s.get('rows'): continue
        rows=[e for e in events if e.get('source')==url]
        records[url]={'name':url,'state':'investigator '+s.get('status','unknown'),'events':len(rows),'high_quality':sum(e.get('personality',{}).get('score',0)>=65 for e in rows),'ai_state':'not used','ai_added':0}
    history[day]=records
    history={d:history[d] for d in sorted(history)[-30:]}
    report=[]
    for url in sorted({u for r in history.values() for u in r}):
        obs=[r[url] for r in history.values() if url in r]; n=len(obs)
        productive=sum(x['events']>0 for x in obs); quality=sum(x['high_quality'] for x in obs); failures=sum('failed' in x['state'] for x in obs)
        priority='collect evidence' if n<7 else 'prioritize' if productive/n>=.5 and quality else 'review extraction' if productive==0 else 'maintain'
        report.append(dict(url=url,name=obs[-1]['name'],observed_days=n,productive_days=productive,high_quality_event_day_count=quality,failed_days=failures,latest_events=obs[-1]['events'],recommendation=priority))
    report.sort(key=lambda x:(x['high_quality_event_day_count'],x['productive_days']),reverse=True)
    return dict(version='0.4.5.3',mode='advisory only',day=day,history=history,sources=report,summary=dict(tracked=len(report),recommendations=dict(Counter(x['recommendation'] for x in report))))

def main():
    path=ROOT/'feed.json'; feed=json.loads(path.read_text()); prev=Path('/tmp/previous-feed.json'); old=json.loads(prev.read_text()) if prev.exists() else feed
    feed['strategist']=build(feed,old)
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(feed,ensure_ascii=False,indent=2)); tmp.replace(path)
    print('Strategist:',feed['strategist']['summary'])
if __name__=='__main__': main()
