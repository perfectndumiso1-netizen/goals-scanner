"""Synthetic/offline news tests: no real story, photo rights or Page publication claimed."""
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib
import json
from pathlib import Path

import pytest
import yaml
from PIL import Image
from facebook_feed.content import SAST
from facebook_feed.publisher import PublishError
from football_news import sources as s,engine as e
from football_news.graphic import approved_photo

ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,11,2,18,35,tzinfo=SAST)
SOURCE={'id':'arsenal','name':'Arsenal','league':'epl','url':'https://www.arsenal.com/news','article_prefix':'/news/'}
URL='https://www.arsenal.com/news/test-announcement'


def article(**changes):
    data={'@type':'NewsArticle','url':URL,'headline':'Example United confirm new manager appointment',
          'datePublished':(NOW-timedelta(hours=1)).isoformat(),
          'articleBody':'Example United confirm new manager appointment in their official club announcement. '+
                        'The club have published the details of the appointment and an introduction to the new manager. '+
                        'The manager will lead the first team in training on Tuesday.'}
    data.update(changes)
    return '<script type="application/ld+json">'+json.dumps(data)+'</script>'


def story():return s.verify(article(),URL,SOURCE,NOW)


def ledger():return {'schema':1,'namespace':'mr2odds-news-state-v1-','posts':[]}


@pytest.fixture
def cfg():
    # Keep the former photo workflow contracts covered without activating them.
    data=e.config();data.update(article_photos=False,live_enabled=False,allow_initial_preview_ledger=True,daily_news=False,link_posts_without_cleared_photo=False,max_posts_per_day=2,schedule_sast=['18:30','20:30'])
    data['sources']=[x for x in data['sources'] if x['id'] not in ('bbc','sky')]
    return data


def test_official_article_not_headline_or_publisher_claim_alone():
    value=story();assert value and value['topic']=='manager'
    assert value['source']=='Arsenal' and value['content_sha256']==hashlib.sha256(article().encode()).hexdigest()
    assert s.verify('<title>Confirmed news</title>',URL,SOURCE,NOW) is None
    assert s.verify(article(articleBody=''),URL,SOURCE,NOW) is None
    assert s.verify(article(),URL,dict(SOURCE,url='https://evil.example/news'),NOW) is None


@pytest.mark.parametrize('changes',[
    {'datePublished':(NOW-timedelta(hours=13)).isoformat()},
    {'datePublished':(NOW+timedelta(minutes=5)).isoformat()}, {'datePublished':'2026-11-02T17:00:00'},
    {'url':'https://www.arsenal.com/news/different'}, {'headline':'Example United could appoint new manager'},
    {'headline':'Example United reportedly confirm new manager'}, {'headline':'Example United betting odds update'},
    {'headline':'“A completely invented statement” says the new manager'}, {'@type':'Product'}, {'@type':123},
])
def test_unverified_old_speculative_or_mismatched_stories_are_skipped(changes):
    assert s.verify(article(**changes),URL,SOURCE,NOW) is None


@pytest.mark.parametrize('target',[
    'http://www.arsenal.com/news/test','https://www.arsenal.com.evil.example/news/test',
    'https://www.arsenal.com:443/news/test','https://user:pass@www.arsenal.com/news/test',
    'https://www.arsenal.com/news/test?token=private','https://127.0.0.1/news/test',
    'https://news.google.com/read/test','https://www.liverpoolfc.com/news/test',
])
def test_fetch_policy_rejects_wrappers_cross_hosts_credentials_and_private_targets(target):assert s.url(target,SOURCE) is None


def test_article_element_can_supply_body_but_metadata_description_alone_cannot():
    assert s.verify(article(articleBody='')+'<article>'+('Example United confirm new manager appointment. '*8)+'</article>',URL,SOURCE,NOW)
    assert s.verify(article(articleBody='',description='Example United confirm new manager appointment. '*8),URL,SOURCE,NOW) is None


def test_collection_is_bounded_and_gives_each_league_a_read_before_extra_clubs(cfg):
    cfg['max_article_reads']=6;calls=[]
    def reader(target,source):
        calls.append((target,source['league']))
        if target==source['url']:return '<a href="'+source['article_prefix']+'test-story">news</a>'
        return article(url=target)
    stories,report=s.collect(cfg,NOW,reader)
    assert len(stories)==6 and {x['league'] for x in stories}==set(s.LEAGUES)
    assert len(calls)==len(cfg['sources'])+6
    assert all(set(x)<= {'source','status','candidate_url','article_metadata'} for x in report)


def test_source_errors_do_not_print_or_persist_exception_details(cfg,capsys):
    def reader(*a):raise RuntimeError('synthetic-private-response')
    stories,report=s.collect(cfg,NOW,reader)
    assert stories==[] and all(x['status']=='source_unavailable' for x in report)
    assert 'synthetic-private-response' not in json.dumps(report)+capsys.readouterr().out


def test_news_config_is_separate_and_defaults_to_unpublished_big_five_plus_psl(cfg):
    assert cfg['live_enabled'] is False
    assert {x['league'] for x in cfg['sources']}=={'psl','epl','laliga','seriea','bundesliga','ligue1'}
    assert cfg['max_posts_per_day']==2
    assert json.loads((ROOT/'config/football-news-images.json').read_text())['entries']==[]
    existing=json.loads((ROOT/'config/facebook-feed.json').read_text())
    assert existing['editorial']['match_posts_per_day']==0 and existing['authorized_kinds']==['editorial','results']


def test_typographic_preview_is_readable_and_not_a_photo_rights_claim(cfg,tmp_path):
    state=ledger();post,reason=e.prepare([story()],state,{'posts':[]},NOW,cfg,tmp_path,'1:1')
    assert reason=='unpublished_preview' and state['posts']==[]
    assert Image.open(post['image']).size==(1080,1350)
    assert 'Example United' in post['caption'] and 'Arsenal shared the update' in post['caption']
    assert 'sample' not in post['caption'].lower() and 'generated' not in post['caption'].lower()
    assert 'Photo:' not in post['caption']
    assert approved_photo(story(),[{'source_id':'arsenal','rights_verified':False}])==(None,None)


@pytest.mark.parametrize('clock,expected',[(18.29,False),(18.30,True),(19.14,True),(19.15,False),(20.30,True),(21.15,False)])
def test_news_slot_boundaries(cfg,clock,expected):
    hour=int(clock);minute=round((clock-hour)*100)
    assert bool(e.slot(NOW.replace(hour=hour,minute=minute),cfg))==expected


def test_duplicate_and_unresolved_outcomes_never_cause_a_resend(cfg,tmp_path):
    cfg['live_enabled']=True;state=ledger();value=story()
    post,reason=e.prepare([value],state,{'posts':[]},NOW,cfg,tmp_path,'1:1',True)
    assert post and reason=='reserved'
    assert e.admission(state,{'posts':[]},NOW,cfg)=='unresolved_news_no_resend'
    state['posts'][0]['status']='published'
    assert e.similar(dict(value,headline=value['headline']+'!'),state['posts'][0])
    post,reason=e.prepare([value],state,{'posts':[]},NOW+timedelta(hours=2),cfg,tmp_path,'2:1',True)
    assert post is None


def test_other_feed_unknowns_and_spacing_block_news_without_modifying_it(cfg):
    shared={'posts':[{'status':'unknown','at':NOW.isoformat()}]};before=deepcopy(shared)
    assert e.admission(ledger(),shared,NOW,cfg)=='unresolved_shared_feed'
    assert shared==before
    shared['posts'][0]['status']='published'
    assert e.admission(ledger(),shared,NOW,cfg)=='shared_feed_spacing'
    assert e.admission(ledger(),None,NOW,cfg)=='shared_feed_state_unavailable'


def live_plan(cfg,tmp_path,monkeypatch):
    cfg['live_enabled']=True;cfg['allow_initial_preview_ledger']=False;state=ledger()
    post,_=e.prepare([story()],state,{'posts':[]},NOW,cfg,tmp_path,'1:1',True)
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    monkeypatch.setattr(e,'datetime',Clock)
    return state,post


@pytest.mark.parametrize('bad',['checkpoint','owner','image','caption','expiry','config'])
def test_live_fail_closed_before_publisher_contact(cfg,tmp_path,monkeypatch,bad):
    state,post=live_plan(cfg,tmp_path,monkeypatch)
    if bad=='image':Path(post['image']).write_bytes(b'changed')
    if bad=='caption':
        post['caption']='changed';(tmp_path/'plan.json').write_text(json.dumps(post))
    if bad=='config':cfg['live_enabled']=False
    with pytest.raises(ValueError):
        e.send(tmp_path,state,'other:1' if bad=='owner' else '1:1',NOW+timedelta(minutes=6) if bad=='expiry' else NOW,
               cfg,bad!='checkpoint',publisher=lambda:pytest.fail('No Page contact'))


def test_single_send_marks_unknown_before_mutation_then_requires_photo_readback(cfg,tmp_path,monkeypatch):
    state,post=live_plan(cfg,tmp_path,monkeypatch);calls=[]
    class Page:
        photo_id='55'
        def send(self,post):
            saved=json.loads((tmp_path/'checkpoint/state.json').read_text())
            assert saved['posts'][0]['status']=='unknown'
            calls.append('send');return '123_45'
        def verify_news(self,*a):calls.append('verify')
    assert e.send(tmp_path,state,'1:1',NOW,cfg,True,Page)=='123_45'
    assert calls==['send','verify'] and state['posts'][0]['status']=='published'
    with pytest.raises(ValueError):e.send(tmp_path,state,'1:1',NOW,cfg,True,Page)
    assert calls==['send','verify']


@pytest.mark.parametrize('failure',['send','verify'])
def test_uncertain_mutation_or_readback_retains_reservation_no_retry(cfg,tmp_path,monkeypatch,failure):
    state,_=live_plan(cfg,tmp_path,monkeypatch);calls=[]
    class Page:
        photo_id='55'
        def send(self,post):
            calls.append('send')
            if failure=='send':raise PublishError('uncertain')
            return '123_45'
        def verify_news(self,*a):raise PublishError('unverified')
    with pytest.raises(PublishError):e.send(tmp_path,state,'1:1',NOW,cfg,True,Page)
    assert state['posts'][0]['status']=='unknown' and calls==['send']
    with pytest.raises(ValueError):e.send(tmp_path,state,'1:1',NOW,cfg,True,Page)
    assert calls==['send']


def test_new_workflow_is_preview_first_and_checkpoints_before_posting():
    text=(ROOT/'.github/workflows/football-news.yml').read_text();wf=yaml.safe_load(text)
    assert wf['permissions']=={'contents':'read','actions':'read'}
    assert wf['concurrency']['group']=='facebook-feed-${{ github.repository }}-${{ github.ref_name }}'
    assert text.index('Durably reserve BEFORE')<text.index('python -m football_news.cli send')
    assert "vars.FACEBOOK_FEED_PUBLISH || 'false'" in text
    steps=wf['jobs']['news']['steps']
    prepare=next(x for x in steps if x.get('id')=='prepare')
    assert not any('FACEBOOK_PAGE' in k for k in prepare.get('env',{}))
    assert 'facebook-watchdog' not in text and 'STATE_DIR' not in text


@pytest.mark.parametrize('photo', ['55','99'])
def test_actual_news_photo_readback_requires_exact_attachment(photo):
    page=e.NewsPage.__new__(e.NewsPage);page.page='123'
    def call(method,path,fields=None):
        return {'id':'123_45','message':'News caption','is_published':True,
                'attachments':{'data':[{'target':{'id':photo}}]}}
    page.call=call
    if photo=='55':page.verify_news('123_45',{'caption':'News caption'},'55')
    else:
        with pytest.raises(PublishError):page.verify_news('123_45',{'caption':'News caption'},'55')


def test_news_scope_does_not_label_academy_or_womens_story_as_premier_league():
    assert s.verify(article(headline='Academy manager appointment confirmed'),URL,SOURCE,NOW) is None
    assert s.verify(article(headline="Women sign a new contract"),URL,SOURCE,NOW) is None


def test_preview_cannot_reset_history_after_initialization_gate_is_removed(cfg,tmp_path,monkeypatch):
    from football_news import cli
    cfg['allow_initial_preview_ledger']=False
    monkeypatch.setattr(e,'config',lambda:cfg)
    monkeypatch.delenv('GITHUB_REPOSITORY',raising=False)
    monkeypatch.delenv('GH_READ_TOKEN',raising=False)
    monkeypatch.setattr(cli,'collect',lambda *a:pytest.fail('No collection/reset'))
    with pytest.raises(ValueError,match='never reset'):cli.main(['prepare','--work',str(tmp_path)])
    assert not (tmp_path/'checkpoint/state.json').exists()


def test_cli_report_never_calls_uncertain_send_zero_mutations(cfg,tmp_path,monkeypatch,capsys):
    from football_news import cli
    state,_=live_plan(cfg,tmp_path,monkeypatch)
    e.storage.write(tmp_path/'checkpoint/state.json',state)
    e.storage.write(tmp_path/'report.json',{'mode':'live_requested','page_mutations':0})
    monkeypatch.setattr(e,'config',lambda:cfg)
    for key,value in {'GITHUB_REPOSITORY':'perfectndumiso1-netizen/goals-scanner','GITHUB_REF_NAME':'main',
                      'GITHUB_RUN_ID':'1','GITHUB_RUN_ATTEMPT':'1','FOOTBALL_NEWS_PUBLISH':'true',
                      'NEWS_REQUEST_PUBLISH':'true'}.items():monkeypatch.setenv(key,value)
    def uncertain(work,restored,*a):
        restored['posts'][0]['status']='unknown'
        raise PublishError('placeholder-private-response')
    monkeypatch.setattr(e,'send',uncertain)
    assert cli.main(['send','--work',str(tmp_path),'--checkpoint'])==1
    report=json.loads((tmp_path/'report.json').read_text())
    assert report['status']=='unconfirmed_no_retry' and report['page_mutations']=='unknown'
    assert json.loads((tmp_path/'checkpoint/state.json').read_text())['posts'][0]['status']=='unknown'
    assert 'placeholder-private-response' not in capsys.readouterr().out


def test_source_preview_never_restores_or_reserves_even_with_publishing_env(cfg,tmp_path,monkeypatch):
    from football_news import cli
    cfg['live_enabled']=True;cfg['allow_initial_preview_ledger']=False
    monkeypatch.setattr(e,'config',lambda:cfg)
    monkeypatch.setenv('NEWS_REQUEST_PUBLISH','true')
    monkeypatch.setenv('FOOTBALL_NEWS_PUBLISH','true')
    monkeypatch.setattr(e.storage,'restore',lambda *a:pytest.fail('No durable state access'))
    monkeypatch.setattr(e,'send',lambda *a:pytest.fail('No publisher'))
    monkeypatch.setattr(cli,'collect',lambda *a:([story()],[{'source':'arsenal','status':'verified'}]))
    assert cli.main(['source-preview','--work',str(tmp_path)])==0
    report=json.loads((tmp_path/'source-preview/report.json').read_text())
    assert report['page_mutations']==0 and report['mode']=='unpublished_source_preview'
    assert not list(tmp_path.rglob('state.json'))


def test_semantic_article_requires_explicit_type_canonical_original_date_and_body():
    html=('<link rel="canonical" href="'+URL+'"><meta property="og:type" content="article">'
          '<meta property="og:title" content="Example United confirm new manager appointment">'
          '<meta property="article:published_time" content="'+(NOW-timedelta(hours=1)).isoformat()+'">'
          '<main>'+('Example United confirm new manager appointment in the official announcement. '*5)+'</main>')
    assert s.verify(html,URL,SOURCE,NOW)
    assert s.verify(html.replace('article:published_time','article:modified_time'),URL,SOURCE,NOW) is None
    assert s.verify(html.replace('content="article"','content="website"'),URL,SOURCE,NOW) is None
    assert s.verify(html.replace('<main>','<div>').replace('</main>','</div>'),URL,SOURCE,NOW) is None


def test_discovery_ignores_navigation_and_equivalent_canonicals_allow_www_and_slash():
    page=s.Page('<nav><a href="/news/navigation-category">category</a></nav><main><a href="/news/actual-news-story">story</a></main>')
    assert page.links==['/news/actual-news-story']
    assert s.verify(article(url=URL.replace('www.','')+'/'),URL,SOURCE,NOW)


def test_hydration_scripts_or_styles_are_not_article_body_evidence():
    filler='Example United confirm new manager appointment. '*10
    for tag in ('script','style'):
        html=article(articleBody='')+'<main><'+tag+'>'+filler+'</'+tag+'></main>'
        assert s.verify(html,URL,SOURCE,NOW) is None


def test_jsonld_internal_webpage_node_is_not_a_different_article():
    assert s.verify(article(url=None,mainEntityOfPage={'@id':URL+'#webpage'}),URL,SOURCE,NOW)
    assert s.verify(article(url=None,mainEntityOfPage={'@id':URL+'-different#webpage'}),URL,SOURCE,NOW) is None


def test_liverpool_english_canonical_alias_does_not_allow_unrelated_articles():
    source=dict(SOURCE,id='liverpool',name='Liverpool FC',url='https://www.liverpoolfc.com/news')
    target=URL.replace('www.arsenal.com','www.liverpoolfc.com')
    canonical=target.replace('/news/','/en/news/')
    assert s.verify(article(url=canonical),target,source,NOW)
    assert s.verify(article(url=canonical+'-other'),target,source,NOW) is None


def test_semantic_article_div_captures_body_not_following_footer():
    body='Example United confirm new manager appointment in their official announcement. '*5
    html=article(articleBody='')+'<div class="entry-content"><div>'+body+'</div></div><footer>NOT BODY</footer>'
    assert s.verify(html,URL,SOURCE,NOW)
    assert 'NOT BODY' not in ' '.join(s.Page(html).body)


def test_main_content_links_take_precedence_over_calendar_and_footer(cfg):
    cfg=deepcopy(cfg);cfg['sources']=[SOURCE];cfg['max_article_reads']=1
    called=[]
    def reader(target,source):
        called.append(target)
        if target==source['url']:
            return ('<a href="/news/calendar-import-2025">Calendar</a>'
                    '<main><a href="/news/test-announcement">News</a></main>'
                    '<a href="/news/another-footer-story">footer</a>')
        return article()
    values,_=s.collect(cfg,NOW,reader)
    assert values and called==[SOURCE['url'],URL]
