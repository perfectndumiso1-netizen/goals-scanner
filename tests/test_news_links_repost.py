"""Synthetic offline short links and exact, owner-authorized single-repost guards."""
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib
import io
import json
from urllib.error import HTTPError
from urllib.parse import parse_qs,urlsplit
import pytest
from football_news import engine,links,photos,editorial,cli
from test_manual_news_story import AT,fresh
from test_football_news import ledger,URL
from test_current_news_photos import image

SHORT='https://is.gd/abc123'
PRIOR='123_456'


class Response:
    status=200
    def __init__(self,value):self.raw=json.dumps(value).encode()
    def read(self,n):return self.raw[:n]
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def close(self):pass


class Opener:
    def __init__(self,*values):self.values=list(values);self.calls=[]
    def open(self,request,**kwargs):
        self.calls.append(request)
        value=self.values.pop(0)
        if isinstance(value,Exception):raise value
        return value


def redirect(destination=URL):return HTTPError(SHORT,301,'',{'Location':destination},io.BytesIO())


def published():
    state=ledger();state['posts']=[dict(status='published',post_id=PRIOR,photo_id='700',
        at=(AT-timedelta(minutes=10)).isoformat(),verified_at=(AT-timedelta(minutes=9)).isoformat(),
        slot=engine.manual_slot(URL),evidence=fresh(),caption_hash=hashlib.sha256(b'Old short headline').hexdigest())]
    return state


def test_genuine_short_link_creation_exact_redirect_and_cached_reverification():
    state={};opener=Opener(Response({'shorturl':SHORT}),redirect())
    result=links.obtain(URL,state,AT,opener)
    assert result['short_url']==SHORT and result['article_url']==URL
    assert state['news_source_links'][URL]==result and len(opener.calls)==2
    assert parse_qs(urlsplit(opener.calls[0].full_url).query)['url']==[URL]
    assert all(not any(k.lower() in ('authorization','x-api-key') for k in r.headers) for r in opener.calls)
    opener=Opener(redirect())
    assert links.obtain(URL,state,AT,opener)['short_url']==SHORT
    assert len(opener.calls)==1  # No second creation or other shortener.


@pytest.mark.parametrize('value',[
    'http://is.gd/abc123','https://is.gd.evil.example/abc123','https://user@is.gd/abc123',
    'https://is.gd/abc123?x=1','https://tinyurl.com/abc123'])
def test_other_or_malformed_short_urls_refused_without_network(value):
    opener=Opener()
    with pytest.raises(ValueError):links.verify(value,URL,opener)
    assert not opener.calls


def test_wrong_destination_error_response_and_html_interstitial_never_accepted():
    for response in (redirect('https://evil.example/'),Response({'html':'interstitial'})):
        with pytest.raises(ValueError):links.verify(SHORT,URL,Opener(response))
    for value in ({'errorcode':1,'errormessage':'private response'},{'shorturl':'https://evil.example/'},{}):
        state={};opener=Opener(Response(value))
        with pytest.raises(ValueError,match='Source link unavailable'):links.obtain(URL,state,AT,opener)
        assert len(opener.calls)==1 and not state['news_source_links']


def test_source_link_selective_same_paragraph_and_not_url_truncation():
    s=fresh();source_link={'short_url':SHORT,'article_url':URL}
    plain=engine.caption(s);linked=engine.caption(s,source_link=source_link)
    assert 'https://' not in plain and linked==plain+' Read more: '+SHORT
    assert '\n' not in linked and URL not in linked
    with pytest.raises(ValueError):engine.caption(s,source_link=dict(source_link,article_url=URL+'-wrong'))


def test_repost_target_requires_exact_verified_published_story_and_id():
    state=published()
    assert engine.repost_target(state,URL,'456')['post_id']==PRIOR
    assert engine.admission(state,{'posts':[]},AT,engine.config(),URL,PRIOR)=='eligible'
    assert engine.admission(state,{'posts':[]},AT,engine.config(),URL)=='news_spacing'
    for status in ('unknown','reserved','cancelled'):
        changed=deepcopy(state);changed['posts'][0]['status']=status
        with pytest.raises(ValueError):engine.repost_target(changed,URL,PRIOR)
    with pytest.raises(ValueError):engine.repost_target(state,URL+'-wrong',PRIOR)
    state['posts'][0].pop('verified_at')
    with pytest.raises(ValueError):engine.repost_target(state,URL,PRIOR)


def test_repost_never_bypasses_unknown_holds_caps_or_other_posts_spacing():
    cfg=engine.config();state=published()
    assert engine.admission(state,{'posts':[{'status':'unknown'}]},AT,cfg,URL,PRIOR)=='unresolved_shared_feed'
    state['posts'].append(dict(status='unknown',evidence=fresh()))
    assert engine.admission(state,{'posts':[]},AT,cfg,URL,PRIOR)=='unresolved_news_no_resend'
    state=published();state['posts']*=3
    assert engine.admission(state,{'posts':[]},AT,cfg,URL,PRIOR)=='news_daily_cap'
    shared={'posts':[{'status':'published','at':AT.isoformat()}]}
    assert engine.admission(published(),shared,AT,cfg,URL,PRIOR)=='shared_feed_spacing'


@pytest.mark.parametrize('readback_ok',[True,False])
def test_requested_repost_sends_once_verifies_old_and_new_and_holds_unknown(tmp_path,monkeypatch,readback_ok):
    cfg=engine.config();state=published();original=deepcopy(state['posts'][0]);calls=[]
    monkeypatch.setattr(photos,'read',lambda u:(image(),u))
    monkeypatch.setattr(links,'obtain',lambda *a,**kw:{'short_url':SHORT,'article_url':URL,'verified_at':AT.isoformat()})
    monkeypatch.setattr(links,'verify',lambda *a:calls.append('verify-link') or True)
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return AT
    monkeypatch.setattr(engine,'datetime',Clock)
    post,reason=engine.prepare([fresh()],state,{'posts':[]},AT,cfg,tmp_path,'2:1',True,
                              manual_story_url=URL,repost_of=PRIOR,include_source_link=True)
    assert reason=='reserved' and post['source_link']['short_url']==SHORT
    assert state['posts'][0]==original and state['posts'][1]['repost_of']==PRIOR
    class Page:
        photo_id='701'
        def verify_hash(self,identity,caption_hash):
            assert identity==PRIOR and caption_hash==original['caption_hash'];calls.append('verify-prior')
        def send(self,post):
            saved=json.loads((tmp_path/'checkpoint/state.json').read_text())
            assert saved['posts'][1]['status']=='unknown';calls.append('create');return '123_457'
        def verify_news(self,*args):
            calls.append('verify-new')
            if not readback_ok:raise RuntimeError('Readback unavailable')
    kwargs=dict(publisher=Page,manual_story_url=URL,repost_of=PRIOR,include_source_link=True)
    if readback_ok:
        assert engine.send(tmp_path,state,'2:1',AT,cfg,True,**kwargs)=='123_457'
        assert engine.admission(state,{'posts':[]},AT,cfg,URL,PRIOR)=='repost_already_attempted'
    else:
        with pytest.raises(RuntimeError):engine.send(tmp_path,state,'2:1',AT,cfg,True,**kwargs)
        assert state['posts'][1]['status']=='unknown'
    with pytest.raises(ValueError):engine.send(tmp_path,state,'2:1',AT,cfg,True,**kwargs)
    assert calls==['verify-link','verify-prior','create','verify-new'] and state['posts'][0]==original


def test_editorial_review_requires_every_live_source_support_span(monkeypatch,tmp_path):
    path=tmp_path/'registry.json';paragraph=fresh()['paragraph'];support=['Example United','new manager','training on Tuesday']
    path.write_text(json.dumps({'version':1,'entries':[{'url':URL,'paragraph':paragraph,'support':support}]}))
    monkeypatch.setattr(editorial,'REGISTRY',path)
    assert editorial.reviewed(URL,paragraph)['support_verified']
    assert not editorial.reviewed(URL,paragraph.replace('Tuesday','Wednesday'))['support_verified']
    assert editorial.reviewed(URL+'-other',paragraph) is None


def test_untrusted_repository_dispatch_cannot_select_a_manual_story(monkeypatch,tmp_path):
    for k,v in {'GITHUB_REF_NAME':'main','GITHUB_REPOSITORY':'perfectndumiso1-netizen/goals-scanner',
                'GITHUB_RUN_ID':'2','GITHUB_RUN_ATTEMPT':'1','GITHUB_EVENT_NAME':'repository_dispatch',
                'NEWS_DISPATCH_ACTION':'wrong-event','FOOTBALL_NEWS_PUBLISH':'true',
                'NEWS_REQUEST_PUBLISH':'true','NEWS_MANUAL_STORY_URL':URL}.items():monkeypatch.setenv(k,v)
    monkeypatch.setattr(cli.storage,'restore',lambda *a:pytest.fail('No state access'))
    with pytest.raises(ValueError):cli.main(['prepare','--work',str(tmp_path)])
