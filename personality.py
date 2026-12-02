import json,re
from pathlib import Path
ROOT=Path(__file__).parent
RULES=[('Unusual experiences',r'blacksmith|burlesque|shibari|rope art|immersive|heist|pantomime|cabaret|risograph|rug tufting|unsilent night|mug release|forged unveiling'),('Outdoor adventures',r'snowshoe|ski tuning|guided hike|hiking|trail run|kayak|wildlife|mountain bik|cross.country ski'),('Interactive workshops',r'workshop|clinic|class\b|tufting|printmaking|hands.on|salsa night'),('Underground culture',r'punk|death metal|underground|experimental|independent music'),('Local live music',r'live music|concert|band\b|jazz|quartet|recital|orchestra|ensemble|live at|knot quite dead|ebony & not quite ivory'),('Independent theater',r'theater|theatre|stage production|pantomime|playhouse|musical\b'),('Comedy & storytelling',r'comedy|stand.up|storytelling|improv comedy'),('Cultural festivals',r'festival|cultural|heritage|arts & gifts'),('Adult-oriented experiences',r'burlesque|shibari|rope art|cabaret'),('Food & drink experiences',r'tasting|feast|dinner|brewery|cocktail|mug release'),('Mainstream concerts',r'arena concert|stadium concert'),('Spectator sports',r'basketball game|football game|hockey game'),('Traditional nightlife',r'dj\b|dance party|nightclub|tiki trader|thanksgiving night'),('Trivia & karaoke',r'trivia|karaoke')]
CATS={'Outdoor adventures':'Outdoor','Interactive workshops':'Workshop','Underground culture':'Music','Local live music':'Music','Independent theater':'Theater','Comedy & storytelling':'Comedy','Cultural festivals':'Culture','Mainstream concerts':'Music','Spectator sports':'Sports','Traditional nightlife':'Nightlife','Food & drink experiences':'Food & Drink'}
def enrich(e,p):
    title=e.get('name','').lower(); desc=e.get('description','').lower(); s=title+' '+desc
    matches=[k for k,r in RULES if re.search(r,s)]
    if re.search(r'\bday hike\b',title) and re.search(r'punk|band|music',s):
        matches=[k for k in matches if k!='Outdoor adventures']; matches.append('Underground culture')
    if re.search(r'jazz|death metal|punk',s):
        matches=[k for k in matches if k not in ('Comedy & storytelling','Independent theater')]
    matches=list(dict.fromkeys(matches)); affinity=max((p['interests'][k] for k in matches),default=50)
    unusual='Unusual experiences' in matches; interactive='Interactive workshops' in matches; adventure='Outdoor adventures' in matches
    culture=any(k in matches for k in ('Cultural festivals','Underground culture','Independent theater','Local live music'))
    side=unusual or bool(e.get('side'))
    dims={'uniqueness':95 if side else 55 if interactive or adventure else 35,'interactivity':95 if interactive else 75 if adventure else 35,'alignment':affinity,'adventure':95 if adventure else 60 if side else 25,'culture':90 if culture else 50}
    score=round(sum(dims[k]*v for k,v in p['weights'].items())/100)
    tier='Must Go' if score>=85 else 'Worth Considering' if score>=65 else 'Niche' if score>=40 else 'Low priority'
    category=next((CATS[k] for k in matches if k in CATS),e.get('category','Other'))
    if re.search(r'jazz|death metal|punk',s): category='Music'
    e.update(category=category,side=side,rating=3 if tier=='Must Go' else 2 if tier=='Worth Considering' else 1,personality={'score':score,'tier':tier,'dimensions':dims,'interests':matches,'why':('Matched: '+', '.join(matches)) if matches else 'Limited evidence of a preference match','method':'heuristic; not AI judgment'})
    return e
if __name__=='__main__':
    path=ROOT/'feed.json'; f=json.loads(path.read_text()); p=json.loads((ROOT/'personality.json').read_text()); assert sum(p['weights'].values())==100
    f['events']=[enrich(e,p) for e in f['events']]; f['personality_version']='0.4.4'; f['personality_summary']={'count':len(f['events']),'api_requests':0}; tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(f,ensure_ascii=False,indent=2)); tmp.replace(path)
