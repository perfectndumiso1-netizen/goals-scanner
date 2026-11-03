"""API form/watchdog failure injection, synthetic offline provider responses only."""
from copy import deepcopy
from datetime import timedelta,timezone
import io
from urllib.error import HTTPError
from urllib.parse import urlsplit,parse_qs
import pytest
from facebook_feed import cli,content,club_watch,form_api,watchdog
from facebook_feed.highlightly import Highlightly
from facebook_feed.provider import ProviderError
from test_prediction_news_rotation import NOW
from test_highlightly import Response
from test_event_monitor import Opener


@pytest.fixture
def cfg():return cli.config('config/facebook-feed.json')


def league(i=90,country='Japan'):
    return {'id':i,'name':'Synthetic Premier League','country':{'name':country},'seasons':[{'season':NOW.year}]}


def envelope(rows=None,tier='BASIC',total=None,offset=0):
    rows=[league()] if rows is None else rows
    return {'data':rows,'pagination':{'totalCount':len(rows) if total is None else total,'limit':100,'offset':offset},'plan':{'tier':tier}}


def table():
    return {'league':{'id':90,'season':NOW.year},'groups':[{'name':'League','standings':[
        {'position':1,'team':{'id':10,'name':'Club No Fixture'}},
        {'position':2,'team':{'id':20,'name':'Club Also Resting'}}]}]}


def games(tid=10):
    own={'id':tid,'name':'Club No Fixture' if tid==10 else 'Club Also Resting','type':'club'}
    return [{'id':tid*100+i,'date':(NOW-timedelta(days=i+1)).isoformat(),
             'homeTeam':own,'awayTeam':{'id':30+i,'name':'Opponent','type':'club'},
             'league':{'name':'Synthetic Premier League'},
             'state':{'description':'Finished','score':{'current':'2 - 0' if i<4 else '1 - 1'}}} for i in range(5)]


def api(cfg,monkeypatch,values=None,state=None):
    monkeypatch.setenv('HIGHLIGHTLY_API_KEY','synthetic-private-highlightly')
    values=values or [envelope(),table(),games(),games(20)]
    opener=Opener(*(Response(v,remaining=99-i,stamp=NOW) for i,v in enumerate(values)))
    state={} if state is None else state
    return form_api.FormAPI(cfg,state,NOW,opener),opener,state


def test_api_form_has_no_today_or_upcoming_fixture_dependency(cfg,monkeypatch,tmp_path):
    client,opener,state=api(cfg,monkeypatch)
    monkeypatch.setattr(content,'verified_fixtures',lambda *a:pytest.fail('No upcoming app histories'))
    assert not hasattr(club_watch,'hydrate')  # The fixture-indexed production path was removed.
    post,reason=form_api.build(tmp_path,NOW,cfg,state,api=client)
    assert club_watch.is_post(post) and len(post['snapshot'])==2
    assert 'Club No Fixture' in post['caption'] and 'WWWWD' in post['caption']
    assert '13/15 points' in post['caption'] and 'not an exhaustive global ranking' in post['caption'].lower()
    assert 'Next:' not in post['caption'] and post['fixture_ids']==[]
    paths=[urlsplit(r.full_url).path for r in opener.calls]
    assert paths==['/leagues','/standings','/last-five-games','/last-five-games']
    assert parse_qs(urlsplit(opener.calls[2].full_url).query)=={'teamId':['10']}
    assert state['highlightly_api']['requests']==4
    assert club_watch.build is form_api.build


def test_factual_routes_do_not_expand_prediction_or_match_client(cfg,monkeypatch):
    monkeypatch.setenv('HIGHLIGHTLY_API_KEY','synthetic-private-highlightly')
    for path in ('leagues','standings','last-five-games','odds','predictions'):
        client=Highlightly(cfg,{},NOW,Opener())
        with pytest.raises(ProviderError,match='Unsupported'):client.request(path)
    client,_,_=api(cfg,monkeypatch)
    for path in ('matches','odds','teams','predictions'):
        with pytest.raises(ProviderError,match='Unsupported'):client.request(path)


@pytest.mark.parametrize('change',[
    lambda v:v.pop(),lambda v:v.append(deepcopy(v[0])),
    lambda v:v[0].update(id=v[1]['id']),
    lambda v:v[0]['homeTeam'].update(id=999),
    lambda v:v[0]['homeTeam'].update(name='Wrong club'),
    lambda v:v[0]['homeTeam'].update(type='national'),
    lambda v:v[0]['state'].update(description='Not started'),
    lambda v:v[0]['state'].update(description='Finished after extra time'),
    lambda v:v[0]['state'].update(description='Finished after penalties'),
    lambda v:v[0]['state']['score'].update(current=None),
    lambda v:v[0]['state']['score'].update(current='2.2 - 0.9'),
    lambda v:v[0]['league'].update(name='Club Friendlies'),
    lambda v:v[0].update(date=(NOW+timedelta(days=1)).isoformat()),
    lambda v:v[0].update(date='2026-11-02T15:30:00'),
    lambda v:[m.update(date=(NOW-timedelta(days=70+i)).isoformat()) for i,m in enumerate(v)]])
def test_invalid_finished_history_never_becomes_form(change):
    values=games();change(values)
    assert form_api.recent(values,{'id':10,'name':'Club No Fixture'},league(),NOW) is None


def test_latest_five_sort_home_away_and_points_are_factual():
    values=games()
    values[0]['homeTeam'],values[0]['awayTeam']=values[0]['awayTeam'],values[0]['homeTeam']
    values[0]['state']['score']['current']='0 - 2'
    result=form_api.recent(values[::-1],{'id':10,'name':'Club No Fixture'},league(),NOW)
    assert result['form']=='WWWWD' and result['points']==13 and result['unbeaten']==5
    assert result['scored']==9 and result['goal_difference']==8


def test_unverified_free_plan_and_partial_catalog_block_before_histories(cfg,monkeypatch,tmp_path):
    for value in (envelope(tier='PRO'),envelope(total=101),envelope(total=2000)):
        client,opener,state=api(cfg,monkeypatch,[value])
        post,reason=form_api.build(tmp_path,NOW,cfg,state,api=client)
        assert post is None and 'unverified' in reason and len(opener.calls)==1
        assert state['highlightly_api']['requests']==1


def test_catalog_full_pagination_then_cached_plan_recheck(cfg,monkeypatch):
    rows=[league(i,country='Country '+str(i)) for i in range(1,102)]
    client,opener,state=api(cfg,monkeypatch,[envelope(rows[:100],total=101),envelope(rows[100:],total=101,offset=100)])
    assert len(form_api.catalog(client,state,NOW))==101 and len(opener.calls)==2
    client,opener,_=api(cfg,monkeypatch,[envelope(rows[:100],total=101)],state)
    assert len(form_api.catalog(client,state,NOW))==101 and len(opener.calls)==1
    assert state['highlightly_api']['plan_verified_at']


def test_discovery_rotates_across_countries_excludes_nationals_youth_and_future_seasons():
    values=[league(i,'Country '+str(i)) for i in range(1,30)]
    values.extend([dict(league(90),name='U21 League'),dict(league(91),country={'name':'World'}),
                   dict(league(92),seasons=[{'season':NOW.year+1}])])
    a=form_api.candidates(values,NOW);b=form_api.candidates(values,NOW+timedelta(days=1))
    assert len(a)==4 and len({v['country']['name'] for v in a})==4
    assert {v['id'] for v in a}!={v['id'] for v in b}
    assert all(v['id']<30 for v in a+b)


def test_access_rejection_stops_collection_and_preserves_shared_cooldown(cfg,monkeypatch,tmp_path):
    monkeypatch.setenv('HIGHLIGHTLY_API_KEY','synthetic-private-highlightly')
    error=HTTPError('https://soccer.highlightly.net/standings',403,'private',{},io.BytesIO())
    opener=Opener(Response(envelope(),stamp=NOW),error)
    state={'posts':[{'status':'unknown','post_id':'keep'}],'event_api':{'keep':17}}
    client=form_api.FormAPI(cfg,state,NOW,opener)
    post,_=form_api.build(tmp_path,NOW,cfg,state,api=client)
    assert post is None and len(opener.calls)==2 and state['highlightly_api']['requests']==2
    assert state['highlightly_api']['last_failure']=='access_restriction' and state['event_api']=={'keep':17}
    with pytest.raises(ProviderError,match='cooldown'):client.request('leagues')
    assert len(opener.calls)==2 and state['posts'][0]['post_id']=='keep'


def test_100th_call_valid_no_101st_and_form_preparation_has_28_bound(cfg,monkeypatch):
    day=NOW.astimezone(timezone.utc).date().isoformat()
    state={'highlightly_api':{'utc_date':day,'requests':99,'remaining':1}}
    client,opener,_=api(cfg,monkeypatch,[envelope()],state)
    assert client.league_page(0)
    assert state['highlightly_api']['requests']==100
    with pytest.raises(ProviderError,match='budget'):client.league_page(0)
    assert len(opener.calls)==1
    client,opener,_=api(cfg,monkeypatch)
    client.form_requests=form_api.MAX_REQUESTS
    with pytest.raises(ProviderError,match='bound'):client.league_page(0)
    assert not opener.calls


def test_club_watch_durable_admission_is_not_zero_quota_and_crash_hold_stays_spent(cfg):
    at=NOW.replace(hour=20,minute=30);state={'posts':[]}
    from facebook_feed.editorial import schedule
    watchdog.book(state,at,schedule(cfg))
    assert watchdog.assess(state,at,'1-1')[0]
    row=state['editorial_delivery']['slots'][watchdog.current_slot(state,at)[0]]
    assert row['quota_hold']['amount']==form_api.MAX_REQUESTS
    assert state['highlightly_api']['requests']==form_api.MAX_REQUESTS
    copy=deepcopy(state)
    watchdog.release_quota_hold(state,row)
    assert state['highlightly_api']['requests']==0
    assert copy['highlightly_api']['requests']==28  # Persisted admission survives a hard kill.
    with pytest.raises(Exception):watchdog.release_quota_hold(state,row)


def test_form_approval_gate_precedes_network_access(cfg,monkeypatch,tmp_path):
    cfg['highlightly']['rights_confirmed']=False
    monkeypatch.setattr(form_api,'FormAPI',lambda *a:pytest.fail('No unapproved access'))
    assert form_api.build(tmp_path,NOW,cfg,{})[0] is None
    assert not cli.editorial_source_approved(cfg,NOW.replace(hour=20,minute=30))
