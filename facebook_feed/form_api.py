"""Factual club form from documented APIs, entirely independent of today's fixtures.

One shared Highlightly account/UTC ledger. No odds, forecasts or prediction use.
Worldwide league discovery is bounded and complete-or-refused; daily screening
rotates across domestic leagues. This is NOT an exhaustive world ranking.
"""
from datetime import datetime, timedelta
import hashlib
import re
from .highlightly import Highlightly, pair
from .provider import ProviderError
from . import content

MAX_REQUESTS=28
MAX_LEAGUE_PAGES=14


def integer(value):return type(value) is int and value>0


def name(value):
    return isinstance(value,str) and 1<=len(value)<=100 and not re.search(r'[\r\n<>]|https?://|www\.',value,re.I)


class FormAPI(Highlightly):
    form_routes=True

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.form_requests=0

    def request(self,path,params=None):
        if path not in ('leagues','standings','last-five-games'):raise ProviderError('Unsupported club form route')
        if self.form_requests>=MAX_REQUESTS:raise ProviderError('Club form preparation request bound reached')
        self.form_requests+=1
        return super().request(path,params)

    def league_page(self,offset):
        result=self.request('leagues',{'limit':100,'offset':offset})
        try:
            rows=result['data'];p=result['pagination']
            if result['plan']['tier'] not in ('BASIC','FREE'):raise ValueError()
            if not isinstance(rows,list) or any(type(p[k]) is not int for k in ('offset','limit','totalCount')):raise ValueError()
            if p['offset']!=offset or p['limit']!=100 or not 0<=p['totalCount']<=100*MAX_LEAGUE_PAGES:raise ValueError()
            if len(rows)!=min(100,max(0,p['totalCount']-offset)):raise ValueError()
            for r in rows:
                if not integer(r['id']) or not name(r['name']) or not name(r['country']['name']):raise ValueError()
                if not isinstance(r['seasons'],list) or not all(type(v['season']) is int for v in r['seasons']):raise ValueError()
            self.budget['plan_verified_at']=self.at
            return rows,p['totalCount']
        except (KeyError,TypeError,ValueError):
            raise ProviderError('Club form league catalog/Free coverage unverified') from None


def catalog(api,state,now):
    first,total=api.league_page(0)  # Reverify Free plan/header allowance every day, even with a cached catalog.
    cached=state.get('club_form_catalog',{})
    try:
        values=cached['leagues']
        valid=(timedelta(0)<=now-content.local(cached['at'])<timedelta(days=7) and
               len(values)==total and values[:100]==first and len({v['id'] for v in values})==total)
        if valid:return values
    except (KeyError,TypeError,ValueError):pass
    values=list(first)
    for offset in range(100,total,100):
        rows,count=api.league_page(offset)
        if count!=total:raise ProviderError('Club form league catalog changed during pagination')
        values.extend(rows)
    if len(values)!=total or len({v['id'] for v in values})!=total:
        raise ProviderError('Club form league catalog incomplete or duplicated')
    state['club_form_catalog']={'at':now.isoformat(),'leagues':values}
    return values


def candidates(leagues,now):
    eligible=[]
    for league in leagues:
        country=league['country']['name']
        if country.casefold() in ('world','europe','international','africa','asia','south america','north america','oceania'):continue
        if re.search(r'\b(women|youth|reserve|friendly|friendlies|nations|national|u[- ]?\d+|under[- ]?\d+)\b',league['name'],re.I):continue
        seasons=[v['season'] for v in league['seasons'] if v['season'] in (now.year,now.year-1)]
        if seasons:eligible.append(dict(league,season=max(seasons)))
    # Stable rotating daily sample, distinct countries first, not fixture-based.
    eligible.sort(key=lambda r:hashlib.sha256(f"{now.date()}:{r['id']}".encode()).hexdigest())
    chosen=[];countries=set()
    for league in eligible:
        if league['country']['name'] in countries:continue
        chosen.append(league);countries.add(league['country']['name'])
        if len(chosen)==4:break
    return chosen


def leaders(api,league):
    data=api.request('standings',{'leagueId':league['id'],'season':league['season']})
    try:
        if data['league']['id']!=league['id'] or data['league']['season']!=league['season']:raise ValueError()
        groups=data['groups']
        if not isinstance(groups,list) or len(groups)>40:raise ValueError()
        rows=[r for g in groups for r in g['standings']]
        if len(rows)>500:raise ValueError()
        for row in rows:
            if not integer(row['team']['id']) or not name(row['team']['name']) or not integer(row['position']):raise ValueError()
        ordered=sorted(rows,key=lambda r:(r['position'],r['team']['id']))
        result=[];seen=set()
        for row in ordered:
            team=row['team']
            if team['id'] not in seen:result.append(team);seen.add(team['id'])
            if len(result)==2:break
        return result
    except (KeyError,TypeError,ValueError):
        raise ProviderError('Club form standings identity/schema unverified') from None


def recent(data,team,league,now):
    """Five distinct completed competitive results; regulation FT only, no fabricated gaps."""
    try:
        if not isinstance(data,list) or len(data)!=5:raise ValueError()
        matches=[];ids=set()
        for row in data:
            mid=row['id'];home=row['homeTeam'];away=row['awayTeam'];phase=row['state']
            if not integer(mid) or mid in ids or not integer(home['id']) or not integer(away['id']) or home['id']==away['id']:raise ValueError()
            if any(t.get('type','club')!='club' for t in (home,away)):raise ValueError()
            if team['id'] not in (home['id'],away['id']):raise ValueError()
            own=home if home['id']==team['id'] else away
            if own['name']!=team['name']:raise ValueError()
            if phase['description']!='Finished':raise ValueError()  # AET/PEN need a separate 90-minute field.
            if re.search(r'\b(friendly|friendlies|testimonial)\b',row['league']['name'],re.I):raise ValueError()
            stamp=datetime.fromisoformat(row['date'].replace('Z','+00:00'))
            if stamp.tzinfo is None:raise ValueError()
            date=content.local(stamp);score=pair(phase['score']['current'])
            if score is None or not timedelta(0)<=now-date<=timedelta(days=60):raise ValueError()
            gf,ga=score if own is home else score[::-1]
            matches.append({'id':f'highlightly:{mid}','date':date.isoformat(),'gf':gf,'ga':ga})
            ids.add(mid)
        matches.sort(key=lambda r:r['date'],reverse=True)
        if now-content.local(matches[0]['date'])>timedelta(days=14):raise ValueError()
        form=''.join('W' if m['gf']>m['ga'] else 'D' if m['gf']==m['ga'] else 'L' for m in matches)
        wins=form.count('W');points=wins*3+form.count('D')
        if wins<3:return None
        unbeaten=0
        for m in matches:
            if m['gf']<m['ga']:break
            unbeaten+=1
        return dict(id=f"highlightly:{team['id']}",name=team['name'],country=league['country']['name'],
                    competition=league['name'],form=form,matches=matches,points=points,wins=wins,
                    unbeaten=unbeaten,scored=sum(m['gf'] for m in matches),
                    goal_difference=sum(m['gf']-m['ga'] for m in matches),source='highlightly')
    except (KeyError,TypeError,ValueError,ProviderError):return None


def build(root,now,cfg,state,api=None):
    h=cfg['highlightly']
    if not (h['rights_confirmed'] and h['account_coverage_verified'] and not h['verification_only']):
        return None,'Club form API editorial approval unavailable'
    api=api or FormAPI(cfg,state,now)
    try:
        leagues=candidates(catalog(api,state,now),now)
        rows=[];seen=set();screened=0
        for league in leagues:
            for team in leaders(api,league):
                if re.search(r'\b(women|youth|reserve|u[- ]?\d+|under[- ]?\d+)\b',team['name'],re.I):continue
                if team['id'] in seen:continue
                seen.add(team['id']);screened+=1
                row=recent(api.request('last-five-games',{'teamId':team['id']}),team,league,now)
                if row:rows.append(row)
        # Any access/quota/schema failure aborts this preparation; no partial "global top".
    except ProviderError as error:return None,str(error)
    ranked=sorted(rows,key=lambda r:(-r['points'],-r['goal_difference'],-r['scored'],r['name']))[:5]
    if not ranked:return None,'No verified club form available'
    lines=['Clubs in strong form',f'{now:%d %B %Y}','Latest five competitive results · newest first','']
    sections=[]
    for r in ranked:
        detail=f"{r['wins']} wins · {r['points']}/15 points · {r['scored']} goals"
        lines.extend([f"{r['name']} · {r['country']} · {r['competition']}",r['form']+' · '+detail,
                      f"Unbeaten in the latest {r['unbeaten']}" if r['unbeaten']>=3 else '', ''])
        sections.append(f"{r['name']} | {r['form']}\n{detail}")
    lines.extend([f"Best recent form among {screened} clubs screened across {len(leagues)} leagues in today's rotating worldwide watch.",
                  'Not an exhaustive global ranking. No fixture today is required.','#ClubsToWatch #FootballForm'])
    key=f'editorial:{now.date()}:clubwatch'
    post=content.candidate('editorial',key,'clubwatch:'+str(now.date()),'\n'.join(lines),slot_key=key,
        snapshot=ranked,fixture_ids=[],graphic={'kind':'club-watch','title':'CLUBS IN STRONG FORM',
            'subtitle':now.strftime('%d %B %Y'),'context':'Recent competitive results · not today’s fixtures',
            'rows':sections,'notes':['Latest five results · rotating worldwide watch, not a global ranking.'],
            'question':'Which club stands out?', 'footer':'Recent competitive form · no fixture today required'})
    post['expires_at']=(now+timedelta(minutes=5)).isoformat()
    return post,'Verified API results; independent of upcoming fixtures'
