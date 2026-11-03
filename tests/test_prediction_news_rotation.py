"""Current owner-approved production scope; synthetic/offline, never Page requests."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path
import pytest
from PIL import Image
from facebook_feed import cli,content,editorial,storage,watchdog,graphics
from facebook_feed import prediction_rotation as r,club_watch
from football_news import engine as n,sources
from test_advisor_bulletin_accumulators import source,pick
from test_football_news import article

NOW=datetime(2026,11,3,12,30,tzinfo=content.SAST)


@pytest.fixture
def cfg():return cli.config('config/facebook-feed.json')


def make(root,advisor=2,fallback=10,prob=.80):
    picks=[{**pick(i),'sel':'O15','p':.76,'kickoff':NOW.replace(hour=22).isoformat()} for i in range(advisor)]
    source(root,NOW,picks)
    data=content.load(root/'latest.json')
    data['fixtures']=[dict(id=f'fx{i}',date=str(NOW.date()),country='Japan',home=f'J {i}',away=f'K {i}',
        kickoff=NOW.replace(hour=23).isoformat(),data_ok=True,time_known=True,
        sels=[['O15',prob,prob,.8,1.2,0,None,None]]) for i in range(fallback)]
    storage.write(root/'latest.json',data);return root


def test_production_pauses_stats_and_all_four_app_slots_have_zero_factual_quota(cfg,monkeypatch,tmp_path):
    assert cfg['editorial']['match_posts_per_day']==0
    assert dict(editorial.schedule(cfg))==dict(r.SLOTS)
    monkeypatch.setattr(editorial,'Source',lambda *a:pytest.fail('No factual provider for predictions or club watch'))
    for clock,slot in r.SLOTS:
        at=NOW.replace(hour=int(clock[:2]),minute=int(clock[3:]))
        assert editorial.due(at,cfg)==slot
        state={'posts':[],'highlightly_api':{'requests':100,'remaining':0,'utc_date':at.astimezone(timezone.utc).date().isoformat()}}
        watchdog.book(state,at,editorial.schedule(cfg))
        assert watchdog.assess(state,at,'1-1')[0]
        assert state['editorial_delivery']['slots'][watchdog.current_slot(state,at)[0]]['quota_hold']['amount']==0
        assert state['highlightly_api']['requests']==100
    assert cli.build('editorial',make(tmp_path/'app'),NOW.replace(hour=9,minute=0),cfg,{})[0] is None
    assert editorial.build(cfg,{},NOW)[1]=='Match stats image posts paused'


def test_advisor_first_then_actual_eighty_tab_compact_rows_max_nine(cfg,tmp_path):
    post,reason=cli.build('editorial',make(tmp_path/'app'),NOW,cfg,{'posts':[]})
    assert post,reason
    rows=post['snapshot'];assert len(rows)==9 and r.is_post(post)
    assert [x['source'] for x in rows]==['published-bet-advisor']*2+['published-80-plus']*7
    assert all(x['p']==.80 for x in rows[2:])
    assert len({r.fixture_key(x) for x in rows})==9
    assert 'Midday edition' in post['caption']


@pytest.mark.parametrize('count',[1,3,8,9,15])
def test_partial_real_cards_are_not_skipped_for_missing_nine_or_mix(cfg,tmp_path,count):
    post,_=r.build(make(tmp_path/'app',advisor=0,fallback=count),NOW,cfg,{})
    assert len(post['snapshot'])==min(count,9)
    image=graphics.render(post['graphic'],tmp_path/'card.jpg')
    assert Image.open(image).size==(1080,1350)


@pytest.mark.parametrize('prob',[.7999,.79,float('nan'),1,True])
def test_fallback_never_lowers_or_rounds_eighty_threshold(cfg,tmp_path,prob):
    post,_=r.build(make(tmp_path/'app',advisor=0,fallback=3,prob=prob),NOW,cfg,{})
    assert post is None


def test_fallback_checks_published_model_outlier_and_keeps_best_market_as_home_does(cfg,tmp_path):
    root=make(tmp_path/'app',advisor=0,fallback=1)
    data=content.load(root/'latest.json');f=data['fixtures'][0]
    f['sels']=[['O15',.9,.9,.89,1.2],['H',.8,.8,.79,1.25]]
    storage.write(root/'latest.json',data)
    post,_=r.build(root,NOW,cfg,{})
    assert post['snapshot'][0]['sel']=='H'  # Home's market-relative strength, not highest raw p.
    f['sels']=[['O15',.85,.99,.70,1.2]];storage.write(root/'latest.json',data)
    assert r.build(root,NOW,cfg,{})[0] is None


def test_started_matches_are_removed_but_eligible_earlier_picks_can_fill_next_slot(cfg,tmp_path):
    root=make(tmp_path/'app',advisor=1,fallback=0);first,_=r.build(root,NOW,cfg,{})
    state={'posts':[{**first,'status':'published','at':NOW.isoformat()}]}
    at=NOW.replace(hour=18,minute=30)
    later,_=r.build(root,at,cfg,state)
    assert later and later['key']!=first['key'] and later['snapshot']==first['snapshot']
    data=content.load(root/'latest.json');data['safe']['today']['bets'][0]['kickoff']=at.isoformat()
    storage.write(root/'latest.json',data)
    assert r.build(root,at,cfg,state)[0] is None


def test_new_source_staleness_and_missing_data_never_make_fake_selections(cfg,tmp_path):
    root=make(tmp_path/'app');data=content.load(root/'latest.json')
    data['meta']['generated']=(NOW-timedelta(days=1)).isoformat();storage.write(root/'latest.json',data)
    assert r.build(root,NOW,cfg,{})[0] is None


def test_morning_keeps_original_dedupe_key_and_later_editions_are_distinct(cfg,tmp_path):
    root=make(tmp_path/'app')
    data=content.load(root/'latest.json');data['meta']['generated']=NOW.replace(hour=7,minute=30).isoformat();storage.write(root/'latest.json',data)
    posts=[r.build(root,NOW.replace(hour=h,minute=30),cfg,{})[0] for h in (7,12,18)]
    assert posts[0]['key']==f'editorial:{NOW.date()}:predictions'
    assert posts[0]['topic']==f'advisor-1x2:{NOW.date()}'
    assert len({p['key'] for p in posts})==3 and len({p['caption_hash'] for p in posts})==3


def test_news_is_on_in_midday_to_midnight_window_and_no_synthetic_photo_fallback(tmp_path,monkeypatch):
    cfg=n.config();assert cfg['live_enabled'] and not cfg['allow_initial_preview_ledger']
    assert cfg['max_posts_per_day']==3 and cfg['schedule_sast'][0]=='12:00' and cfg['schedule_sast'][-1]=='23:30'
    story=dict(url='https://www.arsenal.com/news/example-story',source_id='arsenal',source='Arsenal',league='epl',
        headline='Arsenal confirm manager appointment',published_at=NOW.isoformat(),topic='manager')
    monkeypatch.setattr(n,'render',lambda *a:pytest.fail('No synthetic news card'))
    at=NOW.replace(hour=13,minute=30)
    post,_=n.prepare([story],{'schema':1,'posts':[]},{'posts':[]},at,cfg,tmp_path,'1:1')
    assert post and post['image'] is None and post['image_sha256'] is None
    assert story['url'] in post['caption'] and 'MR 2 ODDS' not in post['caption']


def test_news_target_three_preserves_dedupe_spacing_and_unresolved_holds():
    cfg=n.config();state={'schema':1,'posts':[]};shared={'posts':[]}
    for hour,minute in ((13,30),(19,30),(23,0)):
        at=NOW.replace(hour=hour,minute=minute)
        assert n.admission(state,shared,at,cfg)=='eligible'
        state['posts'].append(dict(status='published',at=at.isoformat(),slot=n.slot(at,cfg),evidence={'url':str(hour)}))
    assert n.admission(state,shared,NOW.replace(hour=23,minute=30),cfg)=='news_daily_cap'
    state['posts'][0]['status']='unknown'
    assert n.admission(state,shared,NOW.replace(hour=23,minute=30),cfg)=='unresolved_news_no_resend'
    assert n.slot(NOW.replace(hour=0,minute=0),cfg) is None


def test_credible_transfer_rumour_is_labelled_not_confirmed_and_wrong_scope_is_blocked():
    cfg=n.config();bbc=next(s for s in cfg['sources'] if s['id']=='bbc');url='https://www.bbc.com/sport/football/articles/example-gossip'
    title='Arsenal reportedly linked with new transfer signing'
    body=(title+' The Premier League club is mentioned in this report, but there is no confirmed agreement. ')*3
    html=article(url=url,headline=title,articleBody=body,datePublished=NOW.isoformat())
    story=sources.verify(html,url,bbc,NOW)
    assert story and story['topic']=='rumour'
    assert n.caption(story).startswith('TRANSFER RUMOUR — UNCONFIRMED')
    assert sources.verify(article(url=url,headline='Example United reportedly sign new player',articleBody='Foreign competition transfer rumours. '*20,datePublished=NOW.isoformat()),url,bbc,NOW) is None


def test_news_text_readback_requires_exact_public_caption():
    page=n.NewsPage.__new__(n.NewsPage);page.page='123'
    caption='A credited news update'
    post={'caption_hash':hashlib.sha256(caption.encode()).hexdigest()}
    page.call=lambda *a,**k:{'id':'123_456','message':caption,'is_published':True}
    assert page.verify_news('123_456',post,None)
    page.call=lambda *a,**k:{'id':'123_456','message':'changed','is_published':True}
    with pytest.raises(Exception):page.verify_news('123_456',post,None)


def test_club_watch_uses_recent_completed_form_not_predictions_or_world_ranking(cfg,tmp_path,monkeypatch):
    matches=[dict(gf=2,ga=1,date=str((NOW-timedelta(days=i+1)).date())) for i in range(5)]
    item={'fixture':{'country':'Japan','competition':'J1 League','home':'Club A','away':'Club B','kickoff':NOW.replace(hour=23).isoformat()},
          'home':{'form':'WWWWW','matches':matches},'away':{'form':'LLLLL','matches':[dict(gf=0,ga=2,date=m['date']) for m in matches]}}
    monkeypatch.setattr(content,'verified_fixtures',lambda *a:[item])
    post,_=club_watch.build(tmp_path,NOW,cfg,{})
    assert club_watch.is_post(post)
    assert 'unbeaten in the latest 5' in post['caption'] and 'over 2.5 match goals in the latest 5' in post['caption']
    assert 'not an exhaustive global ranking' in post['caption']
    assert len(post['snapshot'])==1


def test_production_prediction_prepare_send_keeps_checkpoint_image_and_readback_safeguards(cfg,tmp_path,monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    monkeypatch.setattr(cli,'datetime',Clock)
    for k,v in {'GITHUB_REF_NAME':'main','GITHUB_REPOSITORY':'owner/repo','GITHUB_RUN_ID':'123',
                'GITHUB_RUN_ATTEMPT':'1','FACEBOOK_FEED_PUBLISH':'true','GH_READ_TOKEN':'placeholder'}.items():monkeypatch.setenv(k,v)
    state={'schema':1,'namespace':storage.namespace('owner/repo','main',True),'posts':[]}
    monkeypatch.setattr(storage,'restore',lambda *a:deepcopy(state))
    root=make(tmp_path/'app');work=tmp_path/'work'
    args=['--kind','editorial','--publish','--source',str(root),'--work',str(work)]
    assert cli.main(['prepare',*args])==0
    saved=content.load(work/'checkpoint/state.json');assert saved['posts'][0]['status']=='reserved'
    calls=[]
    class Page:
        def send(self,post):
            assert content.load(work/'checkpoint/state.json')['posts'][0]['status']=='unknown'
            calls.append('send');return '123_456'
        def verify(self,identity,caption):calls.append('readback')
    monkeypatch.setattr(cli,'PageFeed',Page)
    assert cli.main(['send',*args,'--checkpoint'])==0
    assert calls==['send','readback'] and content.load(work/'checkpoint/state.json')['posts'][0]['status']=='published'
    with pytest.raises(ValueError):cli.main(['send',*args,'--checkpoint'])
    assert calls==['send','readback']


def test_predicted_image_tampering_and_oversize_never_pass_renderer(cfg,tmp_path):
    post,_=r.build(make(tmp_path/'app'),NOW,cfg,{})
    spec=deepcopy(post['graphic']);spec['rows'].append(spec['rows'][0])
    with pytest.raises(ValueError):r.render(spec,tmp_path/'bad.jpg')
    spec=deepcopy(post['graphic']);spec['rows'][-1]['p']=.799
    with pytest.raises(ValueError):r.render(spec,tmp_path/'bad.jpg')


def test_paused_stats_history_is_preserved_but_does_not_consume_new_prediction_quota(cfg,tmp_path):
    from facebook_feed import policy
    post,_=r.build(make(tmp_path/'app'),NOW,cfg,{})
    old=[{'kind':'editorial','key':f'old{i}','topic':f'feature:{i}','caption_hash':str(i),
          'status':'published','at':(NOW-timedelta(hours=2)).isoformat()} for i in range(9)]
    state={'posts':deepcopy(old)}
    assert policy.allowed(post,state,NOW,cfg)[0]
    assert state['posts']==old
    state['posts'][0]['status']='unknown'
    assert not policy.allowed(post,state,NOW,cfg)[0]


def test_already_prepared_unsubmitted_stats_package_is_cancelled_without_page_access(cfg,tmp_path,monkeypatch):
    from facebook_feed import policy
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    monkeypatch.setattr(cli,'datetime',Clock)
    for k,v in {'GITHUB_REF_NAME':'main','GITHUB_REPOSITORY':'owner/repo','GITHUB_RUN_ID':'123','GITHUB_RUN_ATTEMPT':'1',
                'FACEBOOK_FEED_PUBLISH':'true'}.items():monkeypatch.setenv(k,v)
    work=tmp_path/'work'
    post=content.candidate('editorial','old-stats','feature:123','Old match statistics',snapshot=[],fixture_ids=['123'],
        slot_key=f'editorial:{NOW.date()}:match05',graphic={'kind':'team-comparison'})
    state={'posts':[],'highlightly_api':{'requests':100,'remaining':0}}
    entry=policy.reserve(post,state,NOW);entry['run_key']='123-1'
    storage.write(work/'checkpoint/state.json',state);storage.write(work/'plans.json',[post])
    monkeypatch.setattr(cli,'PageFeed',lambda:pytest.fail('Paused stats cannot reach Page'))
    assert cli.main(['send','--kind','editorial','--publish','--checkpoint','--work',str(work)])==0
    saved=content.load(work/'checkpoint/state.json')
    assert saved['posts'][0]['status']=='cancelled' and saved['highlightly_api']['requests']==100


def test_club_watch_reads_bounded_existing_data_commit_without_api_calls(tmp_path,monkeypatch):
    from types import SimpleNamespace
    root=tmp_path/'data/app';root.mkdir(parents=True);(tmp_path/'.git').mkdir()
    key='abcdef123456';detail={'id':'test','generated':NOW.isoformat()}
    storage.write(root/'latest.json',{'meta':{'generated':NOW.isoformat()},'fixtures':[
        {'d':key,'data_ok':True,'kickoff':(NOW+timedelta(days=1)).isoformat()}]})
    calls=[]
    def git(args,**kw):
        calls.append(args)
        storage.write(root/'fx'/f'{key}.json',detail)
        return SimpleNamespace(stdout=b'')
    monkeypatch.setattr(club_watch.subprocess,'run',git)
    club_watch.hydrate(root,NOW)
    assert content.load(root/'fx'/f'{key}.json')==detail
    assert len(calls)==1 and calls[0][3:6]==['sparse-checkout','add','--no-cone']
    assert calls[0][-1]==f'data/app/fx/{key}.json'


@pytest.mark.parametrize('sel,valid',[('O35',True),('O45',True),('O05',False),('BTTS',False),('1X',False),('HO15',False),('CU85',False),('KO35',False)])
def test_rotation_uses_approved_published_market_families_without_legacy_mix_limits(cfg,tmp_path,sel,valid):
    root=make(tmp_path/'app',advisor=0,fallback=1);data=content.load(root/'latest.json')
    data['fixtures'][0]['sels'][0][0]=sel;storage.write(root/'latest.json',data)
    post,_=r.build(root,NOW,cfg,{})
    assert bool(post) is valid
    if valid:assert r.label(post['snapshot'][0])==f'Over {int(sel[1:])/10:g} goals'


def test_sky_relative_canonical_is_resolved_only_on_the_same_trusted_host():
    sky=next(s for s in n.config()['sources'] if s['id']=='sky')
    target='https://www.skysports.com/football/news/13607320/example-interview'
    title='Premier League manager interview before the weekend'
    body=(title+' This was the press conference and the manager discussed the current squad and upcoming fixture. ')*4
    html=article(url='/football/news/13607320/example-interview',headline=title,articleBody=body,datePublished=NOW.isoformat())
    story=sources.verify(html,target,sky,NOW)
    assert story and story['url']==target and story['topic']=='interview'
    assert sources.verify(article(url='//evil.example/football/news/13607320/example-interview',headline=title,articleBody=body,datePublished=NOW.isoformat()),target,sky,NOW) is None


def test_bbc_native_article_ids_and_second_candidate_share_the_same_global_read_cap():
    cfg=n.config();reads=[]
    def reader(target,source):
        if target==source['url']:
            return '<main><a href="/sport/football/articles/c1234567890a">First</a><a href="/sport/football/articles/c1234567890b">Second</a></main>' if source['id']=='bbc' else '<main></main>'
        reads.append(target)
        title='Premier League manager interview before the weekend'
        return article(url=target,headline=title,articleBody=(title+' This press conference discusses the current squad and latest team updates. ')*4,datePublished=NOW.isoformat())
    stories,report=sources.collect(cfg,NOW,reader)
    assert len(stories)==2 and len(reads)==2 and len(reads)<=cfg['max_article_reads']
    assert all(s['source_id']=='bbc' and s['topic']=='interview' for s in stories)


def test_daily_news_does_not_fill_with_award_votes_or_match_result_bulletins(tmp_path):
    cfg=n.config()
    story=dict(url='https://www.bundesliga.com/en/bundesliga/news/example-story',source='Bundesliga',source_id='bundesliga',
        league='bundesliga',headline='Vote for the goal of the month',topic='match',published_at=NOW.isoformat())
    assert n.prepare([story],{'schema':1,'posts':[]},{'posts':[]},NOW,cfg,tmp_path,'1:1')[0] is None
