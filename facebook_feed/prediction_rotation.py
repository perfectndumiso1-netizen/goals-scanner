"""Three daily app-sourced prediction cards. Never fetch provider data or alter models."""
from datetime import timedelta
import math
from pathlib import Path
import re
from . import content

SLOTS=(('07:30','predictions'),('12:30','predictions-midday'),('18:30','predictions-evening'),('20:30','clubwatch'))
SOURCES={'published-bet-advisor','published-80-plus'}


def prediction_slot(slot):return isinstance(slot,str) and (slot=='predictions' or slot.startswith('predictions-'))


def market(sel):
    return isinstance(sel,str) and (sel in ('H','D','A') or bool(re.fullmatch(r'O[1-9][0-9]*5|C[HA]?O[1-9][0-9]*5',sel)))


def label(row):
    if row['sel']=='D':return 'Draw'
    if re.fullmatch(r'O[1-9][0-9]*5',row['sel']):return f"Over {int(row['sel'][1:])/10:g} goals"
    from .advisor_predictions import selection_label
    return selection_label(row)


def fixture_key(row):return (content.norm(row['country']),content.norm(row['home']),content.norm(row['away']),content.local(row['kickoff']).isoformat())


def eighty(payload):
    """Read Home's actual compact sels; filter at 80% BEFORE best-per-fixture ranking."""
    today=content.local(payload['meta']['generated']).date().isoformat()
    for f in payload.get('fixtures',[]):
        if f.get('data_ok') is not True or f.get('time_known') is not True or f.get('date')!=today:continue
        if str(f.get('country','')).casefold()=='australia':continue
        best=None;score=-1
        for raw in f.get('sels',[]):
            s=dict(zip(('sel','p','p_model','p_sb','odds','diff','diff_pp','ev'),raw)) if isinstance(raw,list) else raw
            if not isinstance(s,dict) or not market(s.get('sel')):continue
            try:
                p,odds=float(s['p']),float(s['odds'])
                if type(s['p']) is bool or type(s['odds']) is bool or not .80<=p<1 or not 1.16<=odds<1000:continue
                model,implied=s.get('p_model'),s.get('p_sb')
                if model is not None and float(model)>0:
                    if implied is not None and float(implied)>0:
                        if float(model)-float(implied)>=.15:continue
                    elif float(model)-1/odds>=.25:continue
                bar=.55 if s['sel'] in ('H','D','A','O25') else .65 if s['sel'].startswith('C') else .70
                strength=(p-bar)*100+p*10
                if strength>score:
                    best={**f,**s,'home':f['home'],'away':f['away'],'country':f['country'],'kickoff':f['kickoff']};score=strength
            except (KeyError,TypeError,ValueError,OverflowError):continue
        if best:yield best


def build(root,now,cfg,state):
    from advisor_tracking import selections
    from .editorial import due
    slot=due(now,cfg)
    payload=content.load(Path(root)/'latest.json',{})
    try:
        generated=content.local(payload['meta']['generated'])
        if generated.date()!=now.date() or not -timedelta(minutes=5)<=now-generated<=timedelta(hours=cfg['max_source_age_hours']):raise ValueError()
        advisor=selections(payload)
        today=(payload.get('safe') or {}).get('today') or {}
        groups=today.get('groups') or []
        advisor += [p for group in groups for p in (group.get('bets') or [])[:7]] if groups else list(today.get('bets') or [])
    except (KeyError,TypeError,ValueError,AttributeError):return None,'Published prediction sources unavailable or stale'
    pools=[]
    for candidates,origin in ((advisor,'published-bet-advisor'),(eighty(payload),'published-80-plus')):
        rows=[]
        for p in candidates:
            try:
                if not market(p.get('sel')):continue
                ko=content.local(p['kickoff']);odds=float(p['odds']);prob=float(p['p'])
                if ko<=now+timedelta(minutes=10) or ko.date()!=now.date():continue
                if any(not isinstance(p.get(k),str) or not p[k].strip() or any(ord(c)<32 for c in p[k]) for k in ('home','away','country')):continue
                if content.norm(p['home'])==content.norm(p['away']) or content.norm(p['country'])=='australia':continue
                if type(p['odds']) is bool or type(p['p']) is bool or not math.isfinite(odds) or not math.isfinite(prob) or not 1.16<=odds<1000 or not 0<prob<1:continue
                rows.append({**{k:p[k] for k in ('home','away','country','sel','odds','p')},'kickoff':ko.isoformat(),'source':origin,'publication_at':generated.isoformat()})
            except (KeyError,TypeError,ValueError,OverflowError):continue
        pools.append(sorted(rows,key=lambda r:(-float(r['p']),r['kickoff'],r['home'],r['sel'])))
    # New fixtures first within EACH source; Advisor still wins over any fallback.
    earlier=set()
    for post in state.get('posts',[]):
        if post.get('status') in ('cancelled','rejected'):continue
        for row in post.get('snapshot',[]):
            try:
                if row.get('source') in SOURCES and content.local(row['kickoff']).date()==now.date():earlier.add(fixture_key(row))
            except (KeyError,TypeError,ValueError):pass
    chosen=[];seen=set()
    for pool in pools:
        for row in sorted(pool,key=lambda r:fixture_key(r) in earlier):
            key=fixture_key(row)
            if key in seen:continue
            seen.add(key);chosen.append(row)
            if len(chosen)==9:break
        if len(chosen)==9:break
    if not chosen:return None,'No valid upcoming Advisor or 80+ selections available'
    name={'predictions':'Morning','predictions-midday':'Midday','predictions-evening':'Evening'}[slot]
    caption='\n'.join([f"Today's bet selections - {now:%d %B %Y}",f'{name} edition · {len(chosen)} selections','',
        'Odds shown may change before you place your bet.',"Don't put all selections in one slip. Consider them individually.",'',
        '18+ · No selection is guaranteed. Bet responsibly.','#BetAdvisor #FootballPredictions #ResponsibleGambling'])
    key=f'editorial:{now.date()}:{slot}'
    topic=f'advisor-1x2:{now.date()}'+('' if slot=='predictions' else ':'+slot)
    post=content.candidate('editorial',key,topic,caption,snapshot=chosen,fixture_ids=[],slot_key=key,
        graphic={'kind':'prediction-rotation','date':now.strftime('%d %B %Y'),'edition':name,'rows':chosen})
    post['expires_at']=min(now+timedelta(minutes=5),*(content.local(r['kickoff'])-timedelta(minutes=10) for r in chosen)).isoformat()
    return post,'Published Advisor first; 80+ fallback; up to nine; no provider requests'


def is_post(post):
    rows=post.get('snapshot')
    return post.get('kind')=='editorial' and post.get('graphic',{}).get('kind')=='prediction-rotation' and isinstance(rows,list) and 1<=len(rows)<=9 and all(r.get('source') in SOURCES and market(r.get('sel')) for r in rows)


def render(spec,path):
    from football_artwork import background,brand,text,GOLD,MUTED
    rows=spec.get('rows',[])
    if not 1<=len(rows)<=9:raise ValueError('One to nine published selections required')
    seen=set()
    for row in rows:
        key=fixture_key(row)
        if key in seen or row.get('source') not in SOURCES or not market(row.get('sel')):raise ValueError('Invalid prediction card')
        seen.add(key)
        odds,prob=float(row['odds']),float(row['p'])
        if not math.isfinite(odds) or not math.isfinite(prob) or not 1.16<=odds<1000 or not 0<prob<1 or row['source']=='published-80-plus' and prob<.80:raise ValueError('Invalid published values')
        if content.local(row['kickoff']).strftime('%d %B %Y')!=spec['date']:raise ValueError('Wrong prediction date')
    image,draw=background(1350);brand(image,draw)
    text(draw,"TODAY'S BET SELECTIONS",540,145,38,True,fill=GOLD)
    text(draw,f"{spec['edition']} · {spec['date']}",540,207,28,fill=MUTED)
    for i,row in enumerate(rows):
        y=275+i*91
        draw.rounded_rectangle((50,y,1030,y+83),radius=12,fill=(7,23,32,240))
        text(draw,f"{row['home']} vs {row['away']}",540,y+6,28,True,width=930)
        text(draw,f"{content.local(row['kickoff']):%H:%M} SAST · {label(row)}",445,y+47,24,width=730)
        text(draw,f"@ {float(row['odds']):.2f}",940,y+46,26,True,fill=GOLD,width=130)
    text(draw,"Consider selections individually, not one combined slip.",540,1160,24,True,fill=GOLD)
    text(draw,'Odds may change · No guarantees · 18+',540,1210,25,fill=MUTED)
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);image.convert('RGB').save(path,quality=95)
    return path
