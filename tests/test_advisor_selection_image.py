"""The owner-requested 4/3/2 single image. Offline; no publishing credentials."""
from copy import deepcopy
import hashlib
from pathlib import Path
from PIL import Image, ImageDraw
import pytest
from facebook_feed import advisor_predictions as bulletin, content, graphics, storage, watchdog
from test_advisor_bulletin_accumulators import cfg, source, NOW


def test_card_is_readable_four_by_five_and_displays_every_exact_price_and_selection(cfg,tmp_path,monkeypatch):
    root=source(tmp_path/'app');post,_=bulletin.build(root,NOW,cfg,{})
    texts=[];original=ImageDraw.ImageDraw.text
    def capture(self,xy,text,*args,**kwargs):
        texts.append((str(text),xy));return original(self,xy,text,*args,**kwargs)
    monkeypatch.setattr(ImageDraw.ImageDraw,'text',capture)
    before=deepcopy(post)
    image=graphics.render(post['graphic'],tmp_path/'selections.jpg')
    assert post==before and Image.open(image).size==(1080,1350)
    values=[t for t,_ in texts];display=' '.join(values)
    assert all(t in values for t in ('4 STRAIGHT WINS','3 OVER 2.5 GOALS','2 CORNERS'))
    assert all(f"{p['home']} vs {p['away']}" in values for p in post['snapshot'])
    assert len([t for t in values if t=='@ 1.20'])==9
    assert all(bulletin.selection_label(p) in display for p in post['snapshot'])
    assert "Don't put all 9 selections in one slip." in values
    assert not any(word in display.lower() for word in ('combined odds','accumulator','guaranteed win'))
    assert all(0<=xy[1]<1296 for _,xy in texts)


@pytest.mark.parametrize('missing_group',['wins','o25','corners'])
def test_no_partial_or_filler_when_exact_mix_is_missing(cfg,tmp_path,missing_group):
    root=source(tmp_path/'app');data=content.load(root/'latest.json')
    for group in data['safe']['today']['groups']:
        if group['key']==missing_group:group['bets'].pop()
    data['safe']['today']['bets']=[]
    data['shortlist']={'primary':[{'sel':'H','p':.99}]}
    storage.write(root/'latest.json',data)
    assert bulletin.build(root,NOW,cfg,{})==(None,bulletin.INSUFFICIENT)
    assert bulletin.INSUFFICIENT in watchdog.SAFE_SKIPS


def test_overlapping_highest_win_does_not_hide_a_valid_distinct_nine(cfg,tmp_path):
    root=source(tmp_path/'app');data=content.load(root/'latest.json')
    goals=data['safe']['today']['groups'][1]['bets'][0]
    data['safe']['today']['groups'][0]['bets'].insert(0,{**goals,'sel':'H','p':.99})
    storage.write(root/'latest.json',data)
    post,reason=bulletin.build(root,NOW,cfg,{})
    assert post,reason
    assert len({tuple(p[k] for k in ('country','home','away','kickoff')) for p in post['snapshot']})==9
    assert len([p for p in post['snapshot'] if p['sel']=='O25'])==3
    assert not any(p['home']==goals['home'] and p['sel']=='H' for p in post['snapshot'])


@pytest.mark.parametrize('sel',['D','O15','O35','BTTS','CU85','CAU35','KO35','1X','HO05','CO05'])
def test_unrequested_markets_never_fill_the_card(cfg,tmp_path,sel):
    root=source(tmp_path/'app');data=content.load(root/'latest.json')
    groups=data['safe']['today']['groups'];groups[0]['bets'][0]['sel']=sel
    data['safe']['today']['bets']=[]
    storage.write(root/'latest.json',data)
    assert bulletin.build(root,NOW,cfg,{})[0] is None


@pytest.mark.parametrize('change',['count','mix','same-fixture','bad-price','date'])
def test_renderer_refuses_invalid_card_instead_of_inventing_contents(cfg,tmp_path,change):
    post,_=bulletin.build(source(tmp_path/'app'),NOW,cfg,{})
    spec=deepcopy(post['graphic'])
    if change=='count':spec['rows'].pop()
    if change=='mix':spec['rows'][0]['sel']='D'
    if change=='same-fixture':spec['rows'][1]=dict(spec['rows'][0])
    if change=='bad-price':spec['rows'][0]['odds']=float('nan')
    if change=='date':spec['date']='01 January 2000'
    with pytest.raises(ValueError):graphics.render(spec,tmp_path/'bad.jpg')


def test_corner_labels_keep_total_home_and_away_markets_distinct():
    p={'home':'Arsenal','away':'Chelsea'}
    assert bulletin.selection_label(dict(p,sel='CO105'))=='Over 10.5 match corners'
    assert bulletin.selection_label(dict(p,sel='CHO35'))=='Arsenal: over 3.5 corners'
    assert bulletin.selection_label(dict(p,sel='CAO45'))=='Chelsea: over 4.5 corners'


def test_single_photo_checkpoint_blocks_missing_or_changed_image(cfg,tmp_path,monkeypatch):
    # Exercise the existing real prepare/send route, without any Graph requests.
    from datetime import datetime
    from facebook_feed import cli,editorial
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    monkeypatch.setattr(cli,'datetime',Clock)
    for key,value in {'GITHUB_REF_NAME':'main','GITHUB_REPOSITORY':'owner/repo','GITHUB_RUN_ID':'123',
                      'GITHUB_RUN_ATTEMPT':'1','FACEBOOK_FEED_PUBLISH':'true','GH_READ_TOKEN':'placeholder'}.items():
        monkeypatch.setenv(key,value)
    root=source(tmp_path/'app');work=tmp_path/'work';config=tmp_path/'cfg.json';storage.write(config,cfg)
    state={'schema':1,'namespace':storage.namespace('owner/repo','main',True),'posts':[]}
    monkeypatch.setattr(storage,'restore',lambda *args:deepcopy(state))
    monkeypatch.setattr(editorial,'Source',lambda *args:pytest.fail('No provider calls'))
    args=['--kind','editorial','--publish','--source',str(root),'--work',str(work),'--config',str(config)]
    assert cli.main(['prepare',*args])==0
    plans=content.load(work/'plans.json');image=Path(plans[0]['image'])
    assert plans[0]['image_sha256']==hashlib.sha256(image.read_bytes()).hexdigest()
    image.write_bytes(b'changed')
    monkeypatch.setattr(cli,'PageFeed',lambda:pytest.fail('Changed image must not reach Graph'))
    with pytest.raises(ValueError,match='missing or changed'):cli.main(['send',*args,'--checkpoint'])


@pytest.mark.parametrize('bad_odds',[None,1.10])
def test_an_unusable_extra_candidate_does_not_block_nine_valid_published_picks(cfg,tmp_path,bad_odds):
    root=source(tmp_path/'app');data=content.load(root/'latest.json')
    wins=data['safe']['today']['groups'][0]['bets']
    wins.insert(0,dict(wins[0],home='Unusable extra',odds=bad_odds,p=.99))
    storage.write(root/'latest.json',data)
    post,reason=bulletin.build(root,NOW,cfg,{})
    assert post,reason
    assert len(post['snapshot'])==9 and not any(p['home']=='Unusable extra' for p in post['snapshot'])
