import json,re
from pathlib import Path
ROOT=Path(__file__).parent
RULES=[('Unusual experiences',r'taxiderm|specimen pinning|oddities|murder mystery|blacksmith|burlesque|shibari|rope art|immersive|heist|pantomime|cabaret|risograph|rug tufting|unsilent night|mug release|forged unveiling'),('Outdoor adventures',r'snowshoe|ski tuning|guided hike|hiking|trail run|kayak|wildlife|mountain bik|cross.country ski'),('Interactive workshops',r'interactive|escape room|scavenger hunt|workshop|(?:ski|bike|cycling|kayak|climbing) (?:tuning )?clinic|class\b|tufting|printmaking|hands.on|salsa night'),('Underground culture',r'punk|death metal|underground|experimental|independent music'),('Local live music',r'live music|concert|band\b|jazz|quartet|recital|orchestra|ensemble|live at|knot quite dead|ebony & not quite ivory'),('Independent theater',r'theater|theatre|stage production|pantomime|playhouse|musical\b'),('Comedy & storytelling',r'comedy|stand.up|storytelling|improv comedy'),('Cultural festivals',r'festival|cultural|heritage|arts & gifts'),('Adult-oriented experiences',r'burlesque|shibari|rope art|cabaret'),('Food & drink experiences',r'tasting|feast|dinner|brewery|cocktail|mug release'),('Mainstream concerts',r'arena concert|stadium concert'),('Spectator sports',r'basketball game|football game|hockey game'),('Traditional nightlife',r'dj\b|dance party|nightclub|tiki trader|thanksgiving night'),('Trivia & karaoke',r'trivia|karaoke')]
CATS={'Outdoor adventures':'Outdoor','Interactive workshops':'Workshop','Underground culture':'Music','Local live music':'Music','Independent theater':'Theater','Comedy & storytelling':'Comedy','Cultural festivals':'Culture','Mainstream concerts':'Music','Spectator sports':'Sports','Traditional nightlife':'Nightlife','Food & drink experiences':'Food & Drink'}

# Explicit title signals outrank incidental venue or description words.
TITLE_CATEGORIES=[
    ('Trivia',r'\b(?:trivia|quiz(?: show| night)?|karaoke|bingo)\b'),
    ('Outdoor',r'\b(?:trail run|mountain challenge|snowshoe|guided hike|hiking|ski tour|mountain biking|snowboard clinic)\b'),
    ('Workshop',r'\b(?:workshop|class|bachata|west coast swing|dance lesson|paint\s*&\s*sip|ceramics|hand building|printmaking|cookie decorating|photo walk|tufting|acrylic pendants?)\b'),
    ('Games',r'\b(?:skate party|nye skate|roller skat|game night|board games|escape room)\b'),
    ('Film',r'\b(?:film screening|film festival|film premiere|documentary|mountain film)\b'),
    ('Comedy',r'\b(?:comedy|stand.up|improv)\b'),
    ('Art',r'\b(?:art in conversation|art walk|exhibition|gallery|art show|winter pull toys)\b'),
    ('Theater',r'\b(?:theater|theatre|musical|magic show|magic after dark|magic fusion|illusion spectacular|holiday show|circus|magique|alex ramon magic|robert hall|murder mystery|stage production|playhouse|the loft theater)\b'),
    ('Music',r'\b(?:rock anthems|she.rock|folk punk|punk|live music|concert|band|jazz|quartet|quintet|recital|orchestra|ensemble|album release|the sponges|dopethrone|go 4 brrroque)\b'),
    ('Nightlife',r'\b(?:goth night|tiki trader|dance party|unholy night|house music|ritmo|the last dance|new year.s eve at dead ringer)\b'),
    ('Sports',r'\b(?:basketball|football|hockey)\b'),
    ('Culture',r'\b(?:festival|first friday)\b'),
    ('Food & Drink',r'\b(?:tasting|feast|dinner|wine walk|cocktail class)\b'),
]
PRIMARY_INTEREST={'Outdoor':'Outdoor adventures','Workshop':'Interactive workshops','Music':'Local live music','Theater':'Independent theater','Comedy':'Comedy & storytelling','Culture':'Cultural festivals','Sports':'Spectator sports','Nightlife':'Traditional nightlife','Food & Drink':'Food & drink experiences','Trivia':'Trivia & karaoke'}
def classify(title,desc,original):
    for cat,pattern in TITLE_CATEGORIES:
        if re.search(pattern,title): return cat
    # Dated production/participation evidence is more probative than incidental
    # "world-class" language in a stage show's marketing description.
    if re.search(r'\b(?:theatrical (?:adventure|production|performance)|circus performers|grand illusion performance)\b',desc):
        return 'Theater'
    if re.search(r'\bpainting\b',desc) and re.search(r'\b(?:artist|instructor) will guide you\b|\bpainting experience (?:needed|required)\b',desc):
        return 'Workshop'
    # Description fallback deliberately excludes incidental venue/music words.
    desc=re.sub(r'\b(?:world|first|top|high)[ -]class\b','',desc)
    for cat,pattern in TITLE_CATEGORIES:
        if cat in ('Outdoor','Workshop','Games','Film','Art','Trivia') and re.search(pattern,desc): return cat
    if re.search(r'\b(?:live performance|performing live|live music|rock band|disc jockey|dj set|post.rock|local bands|live concert|brass quintet)\b',desc): return 'Music'
    return original or 'Other'

def enrich(e,p):
    title=e.get('name','').lower(); desc=e.get('description','').lower(); s=re.sub(r'\b(?:world|first|top|high)[ -]class\b','',title+' '+desc)
    primary=classify(title,desc,e.get('category','Other'))
    matches=[k for k,r in RULES if re.search(r,s)]
    if re.search(r'\bday hike\b',title) and re.search(r'punk|band|music',s):
        matches=[k for k in matches if k!='Outdoor adventures']; matches.append('Underground culture')
    if re.search(r'jazz|death metal|punk',s):
        matches=[k for k in matches if k not in ('Comedy & storytelling','Independent theater')]
    # Use title and venue context to distinguish attendance from participation.
    venue=e.get('venue','').lower()
    routine=bool(re.search(r'\b(?:pediatric|medical|women.s|health|general and pediatric) clinic\b|\b(?:screenings and diagnosis|patient appointments)\b',title+' '+desc))
    lecture=bool(re.search(r'\b(?:seminar|lecture|speaker series|garden talk|research talk)\b',title))
    neighborhood=bool(re.search(r'first fridays? on 4th|first friday.*(?:brewery|fourth street)',title))
    music=bool(re.search(r'\b(?:recital|quartet|quintet|album release|concert|orchestra|ensemble)\b',title))
    if music:
        matches=[k for k in matches if k not in ('Adult-oriented experiences','Unusual experiences','Outdoor adventures') or re.search(r'burlesque|shibari|rope art|cabaret|immersive',title)]
        matches.append('Local live music')
    if lecture: matches=[k for k in matches if k not in ('Outdoor adventures','Interactive workshops')]
    if neighborhood: matches.extend(['Cultural festivals','Underground culture','Local live music'])
    if re.search(r'photo walk',title): matches.extend(['Unusual experiences','Interactive workshops'])
    if re.search(r'unsilent night',title): matches.extend(['Local live music','Interactive workshops'])
    if re.search(r'tamale festival',title): matches.append('Food & drink experiences')
    if e.get('category')=='Theater' and not music: matches.append('Independent theater')
    if re.search(r'\b(?:basketball|football|hockey)\b',title): matches.append('Spectator sports')
    if primary!='Music' and not neighborhood and not re.search(r'live music|concert|band\b',title):
        matches=[k for k in matches if k not in ('Local live music','Underground culture','Mainstream concerts')]
    if primary in ('Art','Film','Games','Trivia','Workshop','Outdoor','Comedy') and not re.search(r'theater|theatre|musical',title):
        matches=[k for k in matches if k!='Independent theater']
    if primary!='Food & Drink' and not re.search(r'tasting|feast|dinner|cocktail',title):
        matches=[k for k in matches if k!='Food & drink experiences']
    if primary=='Art':
        matches=[k for k in matches if k!='Comedy & storytelling']
    if primary in PRIMARY_INTEREST: matches.append(PRIMARY_INTEREST[primary])
    if primary=='Theater' and re.search(r'\b(?:magique|magic show|magic fusion|illusion spectacular|alex ramon magic)\b', title):
        matches.append('Unusual experiences')
    if primary in ('Games','Trivia','Film'): matches.append('Interactive workshops' if primary=='Games' else 'Cultural festivals' if primary=='Film' else 'Trivia & karaoke')
    if routine: matches=[]
    matches=list(dict.fromkeys(matches)); affinity=max((p['interests'][k] for k in matches),default=50)
    unusual='Unusual experiences' in matches; interactive='Interactive workshops' in matches; adventure='Outdoor adventures' in matches
    culture=any(k in matches for k in ('Cultural festivals','Underground culture','Independent theater','Comedy & storytelling','Local live music'))
    side=unusual or bool(e.get('side'))
    dims={'uniqueness':95 if side else 55 if interactive or adventure else 35,'interactivity':95 if interactive else 75 if adventure else 35,'alignment':affinity,'adventure':95 if adventure else 60 if side else 25,'culture':90 if culture else 50}
    if neighborhood: dims.update(uniqueness=80,interactivity=75,culture=95,adventure=45)
    elif culture and not interactive and not adventure and not side: dims.update(uniqueness=55,interactivity=45)
    if music and re.search(r'\b(?:senior|student|studio|area) recital\b',title): dims.update(uniqueness=30,interactivity=25,adventure=20)
    if lecture: dims.update(interactivity=25,adventure=15)
    if routine: dims=dict.fromkeys(dims,10); side=False
    score=round(sum(dims[k]*v for k,v in p['weights'].items())/100)
    tier='Must Go' if score>=85 else 'Worth Considering' if score>=65 else 'Niche' if score>=40 else 'Low priority'
    category=primary
    if routine: category='Other'
    elif lecture: category='Other'
    elif neighborhood: category='Culture'
    
    e.update(category=category,side=side,rating=3 if tier=='Must Go' else 2 if tier=='Worth Considering' else 1,personality={'score':score,'tier':tier,'dimensions':dims,'interests':matches,'why':('Matched: '+', '.join(matches)) if matches else 'Limited evidence of a preference match','method':'contextual heuristic; not AI judgment','review_needed':not matches and not routine,'context': 'routine service' if routine else 'lecture' if lecture else 'neighborhood event' if neighborhood else 'recreation or unknown'})
    return e
if __name__=='__main__':
    path=ROOT/'feed.json'; f=json.loads(path.read_text()); p=json.loads((ROOT/'personality.json').read_text()); assert sum(p['weights'].values())==100
    f['events']=[enrich(e,p) for e in f['events']]; f['personality_version']='0.8.5'; f['personality_summary']={'count':len(f['events']),'api_requests':0}; tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(f,ensure_ascii=False,indent=2)); tmp.replace(path)

