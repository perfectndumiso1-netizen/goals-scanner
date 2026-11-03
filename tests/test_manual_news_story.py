"""Explicit owner-triggered story: no broad scheduling or safety override."""
from copy import deepcopy
from datetime import datetime,timedelta
import json
from pathlib import Path
import pytest
from football_news import engine,photos,cli
from test_football_news import story,ledger,URL,NOW
from test_current_news_photos import image,IMAGE

AT=NOW.replace(hour=4,minute=40)


def fresh():
    s=story();s['published_at']=(AT-timedelta(hours=1)).isoformat()
    s['image_candidates']=[{'url':IMAGE,'article_url':URL}]
    return s


def test_manual_story_only_overrides_timing_not_caps_spacing_holds_or_daily_schedule(tmp_path,monkeypatch):
    cfg=engine.config();original=deepcopy(cfg)
    assert engine.admission(ledger(),{'posts':[]},AT,cfg)!='eligible'
    assert engine.admission(ledger(),{'posts':[]},AT,cfg,URL)=='eligible'
    s=ledger();s['posts']=[dict(status='unknown',at=AT.isoformat(),evidence=fresh())]
    assert engine.admission(s,{'posts':[]},AT,cfg,URL)=='unresolved_news_no_resend'
    assert engine.admission(ledger(),{'posts':[{'status':'reserved'}]},AT,cfg,URL)=='unresolved_shared_feed'
    s['posts'][0]['status']='published'
    assert engine.admission(s,{'posts':[]},AT,cfg,URL)=='news_spacing'
    s['posts']*=3
    assert engine.admission(s,{'posts':[]},AT,cfg,URL)=='news_daily_cap'
    assert cfg==original


def test_manual_exact_story_send_readback_and_no_retry_outside_normal_window(tmp_path,monkeypatch):
    cfg=engine.config();state=ledger();calls=[]
    monkeypatch.setattr(photos,'read',lambda u:(image(),u))
    wrong=dict(fresh(),url=URL+'-other')
    post,reason=engine.prepare([wrong],state,{'posts':[]},AT,cfg,tmp_path,'1:1',True,manual_story_url=URL)
    assert post is None and not state['posts']
    post,reason=engine.prepare([fresh()],state,{'posts':[]},AT,cfg,tmp_path,'1:1',True,manual_story_url=URL)
    assert reason=='reserved' and post['manual_story_url']==URL
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return AT
    monkeypatch.setattr(engine,'datetime',Clock)
    class Page:
        photo_id='789'
        def send(self,post):calls.append('send');return '123_456'
        def verify_news(self,*args):calls.append('readback')
    for manual in (None,URL+'-other'):
        with pytest.raises(ValueError,match='scope changed'):
            engine.send(tmp_path,state,'1:1',AT,cfg,True,publisher=Page,manual_story_url=manual)
    assert not calls
    assert engine.send(tmp_path,state,'1:1',AT,cfg,True,publisher=Page,manual_story_url=URL)=='123_456'
    assert state['posts'][0]['status']=='published' and calls==['send','readback']
    assert engine.admission(state,{'posts':[]},AT+timedelta(hours=3),cfg,URL)=='slot_already_attempted'
    with pytest.raises(ValueError,match='ownership/status'):
        engine.send(tmp_path,state,'1:1',AT,cfg,True,publisher=Page,manual_story_url=URL)


@pytest.mark.parametrize('event,live,url',[
    ('schedule',True,URL),('workflow_dispatch',False,URL),
    ('workflow_dispatch',True,'https://evil.example/news/article'),
    ('workflow_dispatch',True,'https://www.arsenal.com/news')])
def test_cli_manual_url_and_dispatch_gates_precede_state_access(tmp_path,monkeypatch,event,live,url):
    monkeypatch.setenv('GITHUB_REF_NAME','main')
    monkeypatch.setenv('GITHUB_REPOSITORY','perfectndumiso1-netizen/goals-scanner')
    monkeypatch.setenv('GITHUB_RUN_ID','123')
    monkeypatch.setenv('GITHUB_EVENT_NAME',event)
    monkeypatch.setenv('FOOTBALL_NEWS_PUBLISH','true' if live else 'false')
    monkeypatch.setenv('NEWS_REQUEST_PUBLISH','true')
    monkeypatch.setenv('NEWS_MANUAL_STORY_URL',url)
    monkeypatch.setattr(cli.storage,'restore',lambda *a:pytest.fail('No state access for invalid dispatch'))
    with pytest.raises(ValueError):cli.main(['prepare','--work',str(tmp_path)])
    assert not list(tmp_path.rglob('state.json'))
