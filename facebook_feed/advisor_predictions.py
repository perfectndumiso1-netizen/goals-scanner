"""07:30 nine-selection image, sourced only from the published Bet Advisor.

No provider lookups, model changes, odds synthesis or accumulator calculation.
The legacy slot/topic are retained so this format change cannot cause a repost.
"""
from datetime import timedelta
import math
from pathlib import Path
import re
from . import content

SOURCE='published-bet-advisor'
INSUFFICIENT='Nine Bet Advisor selections unavailable (4 wins, 3 Over 2.5, 2 corners); no filler'
GROUPS=(('wins',4,'STRAIGHT WINS'),('o25',3,'OVER 2.5 GOALS'),('corners',2,'CORNERS'))


def category(sel):
    if sel in ('H','A'):return 'wins'
    if sel=='O25':return 'o25'
    if isinstance(sel,str) and re.fullmatch(r'C[HA]?O[1-9][0-9]*5',sel):return 'corners'
    return None


def selection_label(row):
    sel=row['sel']
    if sel=='H':return row['home']+' to win'
    if sel=='A':return row['away']+' to win'
    if sel=='O25':return 'Over 2.5 goals'
    match=re.fullmatch(r'C([HA]?)O([1-9][0-9]*5)',sel)
    if not match:raise ValueError('Unsupported Advisor selection')
    line=int(match[2])/10
    team={'H':row['home'],'A':row['away']}.get(match[1])
    return f'{team}: over {line:g} corners' if team else f'Over {line:g} match corners'


def is_post(post):
    rows=post.get('snapshot')
    return (post.get('kind')=='editorial' and post.get('topic','').startswith('advisor-1x2:')
            and post.get('slot_key','').endswith(':predictions') and isinstance(rows,list)
            and bool(rows) and all(isinstance(r,dict) and r.get('source')==SOURCE for r in rows))



def choose(eligible):
    """Highest published probabilities subject to the exact mix and distinct fixtures.

    A small bipartite feasibility check prevents a top win on a goals fixture
    from crowding out an otherwise complete nine-selection card.
    """
    def fixture(row):return tuple(row[k] for k in ('country','home','away','kickoff'))
    remaining={group:count for group,count,_ in GROUPS};used=set();rows=[]
    def possible(needs,excluded):
        slots=[group for group,_,_ in GROUPS for _ in range(needs[group])]
        assigned={}
        def assign(index,visited):
            for p in eligible:
                key=fixture(p)
                if p['category']!=slots[index] or key in excluded or key in visited:continue
                visited.add(key)
                if key not in assigned or assign(assigned[key],visited):
                    assigned[key]=index;return True
            return False
        return all(assign(index,set()) for index in range(len(slots)))
    if not possible(remaining,used):return None
    for group,count,_ in GROUPS:
        for p in eligible:
            key=fixture(p)
            if p['category']!=group or key in used or not remaining[group]:continue
            needs=dict(remaining);needs[group]-=1
            if not possible(needs,used|{key}):continue
            rows.append(p);used.add(key);remaining=needs
    return rows if len(rows)==9 else None

def build(root,now,cfg,state):
    from advisor_tracking import selections
    source=content.load(Path(root)/'latest.json',{})
    try:
        generated=content.local(source['meta']['generated'])
        if generated.date()!=now.date() or not timedelta(minutes=-5)<=now-generated<=timedelta(hours=cfg['max_source_age_hours']):
            return None,'Bet Advisor publication unavailable or stale; no predictions'
        pool=selections(source)
    except (KeyError,TypeError,ValueError,AttributeError):
        return None,'Bet Advisor publication unavailable or stale; no predictions'
    eligible=[]
    for p in pool:
        group=category(p.get('sel'))
        if group is None:continue
        try:
            kickoff=content.local(p['kickoff'])
            if kickoff.date()!=now.date() or kickoff<=now+timedelta(minutes=10):continue
            odds,prob=float(p['odds']),float(p['p'])
            if isinstance(p['odds'],bool) or isinstance(p['p'],bool) or not math.isfinite(odds) or not math.isfinite(prob) or not 1.16<=odds<1000 or not 0<prob<1:
                raise ValueError()
            if any(not isinstance(p.get(k),str) or not p[k].strip() or any(ord(c)<32 for c in p[k]) for k in ('home','away','country')):
                raise ValueError()
            eligible.append({**{k:p[k] for k in ('home','away','country','sel','odds','p')},'category':group,
                             'kickoff':kickoff.isoformat(),'source':SOURCE,'publication_at':generated.isoformat()})
        except (KeyError,TypeError,ValueError,OverflowError):
            continue  # Ignore unusable candidates; still require all nine valid rows.
    eligible.sort(key=lambda p:(-float(p['p']),p['kickoff'],p['country'],p['home'],p['away'],p['sel']))
    rows=choose(eligible)
    if rows is None:return None,INSUFFICIENT
    caption='\n'.join([f"Today's bet selections - {now:%d %B %Y}",'',
                        '4 straight wins · 3 Over 2.5 goals · 2 corners selections.','',
                        'Odds shown may change before you place your bet.',
                        "Don't put all 9 selections in one slip. Consider them individually.",'',
                        '18+ · No selection is guaranteed. Bet responsibly.',
                        '#BetAdvisor #FootballPredictions #TodaysBets #ResponsibleGambling'])
    key=f'editorial:{now.date()}:predictions'
    graphic={'kind':'advisor-selections','date':now.strftime('%d %B %Y'),'rows':rows}
    post=content.candidate('editorial',key,f'advisor-1x2:{now.date()}',caption,snapshot=rows,
                           fixture_ids=[],slot_key=key,graphic=graphic)
    post['expires_at']=min(now+timedelta(minutes=5),*(content.local(p['kickoff'])-timedelta(minutes=10) for p in rows)).isoformat()
    return post,'nine published Bet Advisor selections; one image; no football-data API calls'
