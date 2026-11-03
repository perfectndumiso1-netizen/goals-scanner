"""Offline synthetic article/photo fixtures. No rights or live delivery claimed."""
from copy import deepcopy
from datetime import timedelta
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

from PIL import Image
import pytest
from football_news import engine,photos,sources
from test_football_news import article,SOURCE,URL,NOW,ledger

IMAGE='https://www.arsenal.com/media/current-interview.jpg'


def story():
    return sources.verify(article(image={'@type':'ImageObject','url':IMAGE}),URL,SOURCE,NOW)


def image(size=(1200,800)):
    stream=io.BytesIO();Image.new('RGB',size,(20,100,70)).save(stream,'JPEG');return stream.getvalue()


def test_current_article_image_is_bound_to_verified_canonical_and_no_registry_required(tmp_path):
    s=story();assert s['image_candidates']==[{'url':IMAGE,'article_url':URL}]
    raw=image();e=photos.acquire(s,tmp_path/'photo.jpg',reader=lambda u:(raw,u))
    assert e['article_url']==URL and e['selection']=='article-primary-image'
    assert e['original_sha256']==hashlib.sha256(raw).hexdigest()
    assert e['sha256']==hashlib.sha256((tmp_path/'photo.jpg').read_bytes()).hexdigest()
    assert e['rights_status']=='owner_requested_editorial_use_licence_not_verified'
    assert Image.open(tmp_path/'photo.jpg').size==(1200,800)  # No cropping/credit removal.


def test_og_primary_image_supported_but_related_story_images_not_scraped():
    html=article()+f'<meta property="og:image" content="{IMAGE}"><img src="https://www.arsenal.com/other-news.jpg">'
    s=sources.verify(html,URL,SOURCE,NOW)
    assert s['image_candidates']==[{'url':IMAGE,'article_url':URL}]
    assert s['context'] and len(s['context'].split())<=40


@pytest.mark.parametrize('value',['http://www.arsenal.com/photo.jpg','https://127.0.0.1/x.jpg',
    'https://www.arsenal.com.evil.example/x.jpg','https://user:password@www.arsenal.com/x.jpg',
    'https://www.arsenal.com:444/x.jpg','https://www.arsenal.com/logos/generic.jpg',
    'https://www.arsenal.com/placeholder.jpg','https://untrusted.example/photo.jpg'])
def test_untrusted_or_generic_image_not_downloaded(value,tmp_path):
    s=story();s['image_candidates'][0]['url']=value
    assert photos.acquire(s,tmp_path/'p.jpg',reader=lambda u:pytest.fail('Untrusted fetch')) is None


def test_no_cross_story_image_and_no_search_stock_fallback(tmp_path):
    s=story();s['image_candidates'][0]['article_url']='https://www.arsenal.com/news/other'
    assert photos.acquire(s,tmp_path/'p.jpg',reader=lambda u:pytest.fail('Wrong story fetch')) is None
    s['image_candidates']=[]
    assert photos.acquire(s,tmp_path/'p.jpg',reader=lambda u:pytest.fail('No image search')) is None


@pytest.mark.parametrize('raw',[b'<html>Access denied</html>',image((200,200)),b'not an image'])
def test_photo_content_and_resolution_must_be_verified(raw,tmp_path):
    assert photos.acquire(story(),tmp_path/'p.jpg',reader=lambda u:(raw,u)) is None


def test_download_bound_shared_across_stories_and_no_retries(tmp_path):
    budget={'remaining':2};calls=[]
    def unavailable(u):calls.append(u);raise ValueError('unavailable')
    for _ in range(5):assert photos.acquire(story(),tmp_path/'p.jpg',reader=unavailable,budget=budget) is None
    assert len(calls)==2 and budget['remaining']==0


def test_dns_private_address_is_rejected_before_connection(monkeypatch):
    monkeypatch.setattr(photos.socket,'getaddrinfo',lambda *a,**k:[(2,1,6,'',('10.0.0.1',443))])
    monkeypatch.setattr(photos,'build_opener',lambda *a:SimpleNamespace(open=lambda *a,**k:pytest.fail('Private connection')))
    with pytest.raises(ValueError,match='Non-public'):photos.read(IMAGE)


def test_redirect_revalidates_host_without_forwarding_auth(monkeypatch):
    monkeypatch.setattr(photos.socket,'getaddrinfo',lambda *a,**k:[(2,1,6,'',('8.8.8.8',443))])
    calls=[]
    def redirect(req,**kwargs):
        calls.append(req)
        raise HTTPError(req.full_url,302,'',{'Location':'https://untrusted.example/x.jpg'},None)
    monkeypatch.setattr(photos,'build_opener',lambda *a:SimpleNamespace(open=redirect))
    with pytest.raises(ValueError,match='Untrusted'):photos.read(IMAGE)
    assert len(calls)==1 and not any('key' in k.lower() or 'authorization' in k.lower() for k in calls[0].headers)


def test_production_prepare_current_photo_standalone_caption_and_durable_provenance(tmp_path,monkeypatch):
    cfg=engine.config();s=story();state=ledger();at=NOW.replace(hour=19,minute=30)
    monkeypatch.setattr(photos,'read',lambda u:(image(),u))
    monkeypatch.setattr(engine,'render',lambda *a:pytest.fail('No branded/AI news substitute'))
    post,reason=engine.prepare([s],state,{'posts':[]},at,cfg,tmp_path,'1:1',live=True)
    assert reason=='reserved' and Path(post['image']).is_file()
    assert post['photo_evidence']==state['posts'][0]['photo_evidence']
    assert s['headline'] in post['caption'] and s['context'] in post['caption']
    assert not any(word in post['caption'] for word in ('https://','Full story:','According to','shared the update','Source:'))
    assert state['posts'][0]['status']=='reserved'


def test_missing_current_photo_never_becomes_link_post(tmp_path):
    s=story();s['image_candidates']=[]
    post,_=engine.prepare([s],ledger(),{'posts':[]},NOW,engine.config(),tmp_path,'preview')
    assert post is None and not (tmp_path/'plan.json').exists()


def test_send_rejects_old_link_plan_before_publisher_preflight(tmp_path):
    cfg=engine.config();legacy=dict(cfg,article_photos=False,link_posts_without_cleared_photo=True)
    s=story();at=NOW.replace(hour=19,minute=30);state=ledger()
    post,_=engine.prepare([s],state,{'posts':[]},at,legacy,tmp_path,'1:1',live=True)
    assert post['image'] is None
    with pytest.raises(ValueError,match='photo/standalone caption'):
        engine.send(tmp_path,state,'1:1',at,cfg,True,publisher=lambda:pytest.fail('No Page call for legacy link plan'))
    assert state['posts'][0]['status']=='reserved'


def test_rumour_remains_unconfirmed_without_public_source_boilerplate():
    s=dict(story(),topic='rumour',headline='Arsenal linked with a transfer for Example Player',
        paragraph='Arsenal are reportedly interested in signing Example Player, but there is no confirmed agreement between the clubs. The player remains under contract with his current team while the reported interest is unconfirmed.')
    text=engine.caption(s,editorial=True)
    assert text.startswith('TRANSFER RUMOUR — UNCONFIRMED') and 'no confirmed agreement' in text
    assert URL not in text and 'Arsenal shared' not in text


@pytest.mark.parametrize('readback_ok',[True,False])
def test_new_photo_send_preserves_unknown_hold_single_attempt_and_exact_readback(tmp_path,monkeypatch,readback_ok):
    from datetime import datetime
    from facebook_feed.publisher import PublishError
    at=NOW.replace(hour=19,minute=30);cfg=engine.config();state=ledger();calls=[]
    monkeypatch.setattr(photos,'read',lambda u:(image(),u))
    engine.prepare([story()],state,{'posts':[]},at,cfg,tmp_path,'1:1',live=True)
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return at
    monkeypatch.setattr(engine,'datetime',Clock)
    class Page:
        photo_id='789'
        def send(self,post):
            checkpoint=json.loads((tmp_path/'checkpoint/state.json').read_text())
            assert checkpoint['posts'][0]['status']=='unknown'
            assert post['photo_evidence']['sha256']==post['image_sha256']
            calls.append('create');return '123_456'
        def verify_news(self,identity,post,photo_id):
            calls.append('readback')
            assert identity=='123_456' and photo_id=='789' and 'https://' not in post['caption']
            if not readback_ok:raise PublishError('Readback unavailable; no resend')
    if readback_ok:
        assert engine.send(tmp_path,state,'1:1',at,cfg,True,publisher=Page)=='123_456'
        assert state['posts'][0]['status']=='published'
    else:
        with pytest.raises(PublishError):engine.send(tmp_path,state,'1:1',at,cfg,True,publisher=Page)
        saved=json.loads((tmp_path/'checkpoint/state.json').read_text())
        assert saved['posts'][0]['status']=='unknown' and saved['posts'][0]['photo_id']=='789'
    with pytest.raises(ValueError,match='ownership/status'):
        engine.send(tmp_path,state,'1:1',at,cfg,True,publisher=Page)
    assert calls==['create','readback']


def test_editorial_context_can_use_real_article_paragraphs_but_not_nav_or_descriptions():
    detail='Example United have confirmed the new manager appointment on a two-year contract.'
    html=article(articleBody='')+'<nav><p>Example United manager appointment navigation.</p></nav>'
    html+='<article><h1>Example United confirm new manager appointment</h1><p>'+detail+'</p>'
    html+='<p>The team will introduce the new manager to supporters later this week following the announcement at their training ground.</p></article>'
    s=sources.verify(html,URL,SOURCE,NOW)
    assert s and s['context']==detail
    assert detail in engine.caption(s) and 'https://' not in engine.caption(s)
