"""News-only planning and durable at-most-once photo publication."""
from datetime import datetime,timedelta
import hashlib
import json
import re
from pathlib import Path

from facebook_feed import storage
from facebook_feed.content import local, SAST
from facebook_feed.publisher import PageFeed,PublishError
from .sources import LEAGUES, HOSTS, url, collect
from .graphic import render

QUESTIONS={'transfer':'What do you make of this transfer update?', 'team':'How important could this be for the team?',
           'manager':'What do you make of this update?', 'reaction':'What is your take on the reaction?',
           'match':'What is your take on the match news?', 'interview':'What do you make of these comments?',
           'rumour':'Would this move make sense? This report is not a confirmed signing.'}


def config(path='config/football-news.json'):
    data=json.loads(Path(path).read_text())
    if (data.get('version')!=1 or type(data.get('daily_news',False)) is not bool or type(data.get('link_posts_without_cleared_photo',False)) is not bool or type(data.get('live_enabled')) is not bool or
        type(data.get('allow_initial_preview_ledger')) is not bool or
        (data['live_enabled'] and data['allow_initial_preview_ledger']) or
        (type(data.get('article_photos',False)) is not bool) or
        (data.get('article_photos') and data.get('link_posts_without_cleared_photo') is not False) or
        (data.get('daily_news') and not data.get('article_photos') and data.get('link_posts_without_cleared_photo') is not True) or
        data.get('max_age_hours')!=12 or data.get('max_posts_per_day')!=(3 if data.get('daily_news') else 2) or
        data.get('min_interval_minutes')!=120 or data.get('schedule_sast')!=([f'{h:02d}:{m:02d}' for h in range(12,24) for m in (0,30)] if data.get('daily_news') else ['18:30','20:30']) or
        type(data.get('max_article_reads')) is not int or not 1<=data['max_article_reads']<=12):
        raise ValueError('Unapproved news bounds')
    if data.get('source_link_topics',[]) not in ([],['rumour']):raise ValueError('Unapproved source-link policy')
    if data.get('daily_news') and data.get('allowed_topics')!=['interview','transfer','rumour','team','manager','reaction']:raise ValueError('Unapproved news topics')
    sources=data.get('sources')
    if not isinstance(sources,list) or not 6<=len(sources)<=20 or len({s['id'] for s in sources})!=len(sources):
        raise ValueError('Invalid official sources')
    if {s['league'] for s in sources}!=set(LEAGUES):raise ValueError('News scope must be big five plus PSL')
    for source in sources:
        if (not url(source['url'],source) or not re.fullmatch('[a-z0-9_-]+',source['id']) or
            not isinstance(source.get('name'),str) or not 1<=len(source['name'])<=60 or
            not isinstance(source.get('article_prefix'),str) or not source['article_prefix'].startswith('/')):
            raise ValueError('Invalid official source identity')
    return data


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def caption(story,licence=None,editorial=True,source_link=None):
    if editorial:
        paragraph=story.get('paragraph','')
        if (not isinstance(paragraph,str) or not 30<=len(paragraph.split())<=85 or
            '\n' in paragraph or not re.search(r'[.!?][”\"\']?$',paragraph)):
            raise ValueError('A full source-supported news paragraph is required; no headline-only fallback')
        text=('TRANSFER RUMOUR — UNCONFIRMED: ' if story['topic']=='rumour' else '')+paragraph
        if re.search(r'https?://|www\.|according to|full story:|source:',text,re.I):
            raise ValueError('Public news caption must be standalone without URLs/source boilerplate')
        if source_link:
            from .links import SHORT
            if source_link.get('article_url')!=story['url'] or not SHORT.fullmatch(source_link.get('short_url','')):
                raise ValueError('Source link is not bound to this article')
            text+=' Read more: '+source_link['short_url']
        return text
    # Bounded, attributed headline with original editorial framing. No copying
    # article paragraphs, invented direct quotes, rumours or LLM paraphrasing.
    headline=('TRANSFER RUMOUR — UNCONFIRMED\n' if story['topic']=='rumour' else '')+story['headline']
    text=(headline+'\n\n'+f"{story['source']} shared the update on {local(story['published_at']):%d %B}.\n\n"+
          QUESTIONS[story['topic']]+'\n\n'+f"Full story: {story['url']}\n\n"+
          '#'+re.sub('[^A-Za-z0-9]','',LEAGUES[story['league']])+' #FootballNews')
    if licence:
        text+=f"\n\nPhoto: {licence['credit']} · {licence['depicts']}. {licence['license_url']}"
        if licence['license']=='CC-BY-4.0':text+=' Cropped with headline overlay.'
    return text


def slot(now,cfg):
    now=local(now)
    for clock in cfg['schedule_sast']:
        start=now.replace(hour=int(clock[:2]),minute=int(clock[3:]),second=0,microsecond=0)
        if timedelta(0)<=now-start<timedelta(minutes=30 if cfg.get('daily_news') else 45):return f'news:{now.date()}:{clock}'
    return None


def similar(story,entry):
    old=entry.get('evidence',{})
    if old.get('url')==story['url']:return True
    def words(title):return set(re.findall(r'[a-z0-9]{3,}',title.lower()))
    a,b=words(story['headline']),words(old.get('headline',''))
    return bool(a and b and len(a & b)/len(a | b)>=.65)


def repost_target(state,manual_story_url,reference):
    if not manual_story_url or not re.fullmatch(r'[1-9]\d*(?:_[1-9]\d*)?',reference or ''):
        raise ValueError('Repost needs an exact manual story and prior published post ID')
    matches=[p for p in state['posts'] if p.get('post_id')==reference or str(p.get('post_id','')).split('_')[-1]==reference]
    if (len(matches)!=1 or matches[0].get('status')!='published' or not matches[0].get('verified_at') or
        matches[0].get('evidence',{}).get('url')!=manual_story_url or not matches[0].get('caption_hash')):
        raise ValueError('Repost target is not the verified published copy of this story')
    return matches[0]


def manual_slot(story_url,repost_of=None):
    return ('news:manual-repost:'+digest([story_url,repost_of])[:24] if repost_of else 'news:manual:'+digest(story_url)[:24])


def admission(state,shared,now,cfg,manual_story_url=None,repost_of=None):
    if state.get('schema')!=1 or not isinstance(state.get('posts'),list):raise ValueError('Corrupt news ledger; never reset')
    if any(not isinstance(p,dict) or p.get('status') not in ('reserved','unknown','published','cancelled','rejected') or not p.get('evidence') for p in state['posts']):
        raise ValueError('Invalid news evidence/status; never reset')
    if any(p.get('status') in ('reserved','unknown') for p in state['posts']):return 'unresolved_news_no_resend'
    if shared is None:return 'shared_feed_state_unavailable'
    if any(p.get('status') in ('reserved','unknown') for p in shared.get('posts',[])):return 'unresolved_shared_feed'
    active=[p for p in state['posts'] if p.get('status') not in ('cancelled','rejected')]
    if sum(local(p['at']).date()==now.date() for p in active)>=cfg['max_posts_per_day']:return 'news_daily_cap'
    if repost_of:
        repost_target(state,manual_story_url,repost_of)
        if any(p.get('repost_of')==repost_of for p in active):return 'repost_already_attempted'
    if not repost_of and active and now-max(local(p['at']) for p in active)<timedelta(minutes=cfg['min_interval_minutes']):return 'news_spacing'
    counted=[p for p in shared.get('posts',[]) if p.get('status') not in ('cancelled','rejected')]
    if counted and now-max(local(p['at']) for p in counted)<timedelta(minutes=45):return 'shared_feed_spacing'
    if manual_story_url:
        current=manual_slot(manual_story_url,repost_of)
        return 'slot_already_attempted' if any(p.get('slot')==current for p in active) else 'eligible'
    # Never overlap the existing morning/noon/evening Reel quiet windows.
    if any(a<=now.strftime('%H:%M')<=b for a,b in [('04:30','07:45'),('10:30','12:45'),('15:30','17:45')]):return 'reel_quiet_window'
    if cfg.get('daily_news'):
        for clock in ('07:30','12:30','18:30','20:30'):
            target=now.replace(hour=int(clock[:2]),minute=int(clock[3:]),second=0,microsecond=0)
            if abs((now-target).total_seconds())<45*60:return 'prediction_or_form_watch_spacing'
    current=slot(now,cfg)
    if not current:return 'outside_news_slot'
    if any(p.get('slot')==current for p in active):return 'slot_already_attempted'
    return 'eligible'


def prepare(stories,state,shared,now,cfg,work,run_key,live=False,photos=(),manual_story_url=None,repost_of=None,include_source_link=False):
    work=Path(work);work.mkdir(parents=True,exist_ok=True)
    reason=admission(state,shared,now,cfg,manual_story_url,repost_of)
    if live and reason!='eligible':return None,reason
    counted=[p for p in state['posts'] if p.get('status') not in ('cancelled','rejected')]
    photo_budget={'remaining':4};missing_photo=False
    for story in stories:
        if manual_story_url and story['url']!=manual_story_url:continue
        if cfg.get('daily_news') and story.get('topic') not in cfg['allowed_topics']:continue
        if any(similar(story,p) for p in counted if not (repost_of and p.get('post_id')==repost_of)):continue
        # Freshness is checked again after acquisition and before publication.
        if not -timedelta(minutes=2)<=now-local(story['published_at'])<=timedelta(hours=cfg['max_age_hours']):continue
        try:public_caption=caption(story,editorial=cfg.get('article_photos',False)) if cfg.get('article_photos') else None
        except ValueError:continue
        image=work/'news.jpg';licence=None;photo_evidence=None
        if cfg.get('article_photos'):
            from .photos import acquire
            photo_evidence=acquire(story,image,budget=photo_budget)
            if not photo_evidence:
                missing_photo=True;continue  # Never downgrade to a link, stock photo or synthetic card.
        else:
            from .graphic import approved_photo
            _,cleared=approved_photo(story,photos)
            if cfg.get('link_posts_without_cleared_photo') and not cleared:image=None
            else:licence=render(story,image,photos)
        source_link=None
        if include_source_link or story['topic'] in cfg.get('source_link_topics',[]):
            from .links import obtain
            source_link=obtain(story['url'],state,now,preferred=(story.get('editorial_review') or {}).get('short_url'))
            public_caption=caption(story,editorial=True,source_link=source_link)
        try:public_caption=public_caption or caption(story,licence,editorial=False)
        except ValueError:continue
        if repost_of and hashlib.sha256(public_caption.encode()).hexdigest()==repost_target(state,manual_story_url,repost_of)['caption_hash']:
            raise ValueError('Requested repost must have the revised caption')
        post={'kind':'news','image':str(image) if image else None,'caption':public_caption,'evidence':story,
              'photo_evidence':photo_evidence,'source_link':source_link,
              'image_sha256':hashlib.sha256(image.read_bytes()).hexdigest() if image else None,
              'expires_at':(now+timedelta(minutes=5)).isoformat()}
        if manual_story_url:post['manual_story_url']=manual_story_url
        if repost_of:post['repost_of']=repost_of
        post['caption_hash']=hashlib.sha256(post['caption'].encode()).hexdigest()
        post['plan_hash']=digest(post)
        storage.write(work/'plan.json',post)
        (work/'caption.txt').write_text(post['caption'],encoding='utf-8')
        if live:
            state['posts'].append({'status':'reserved','run_key':run_key,'at':now.isoformat(),
                'slot':manual_slot(manual_story_url,repost_of) if manual_story_url else slot(now,cfg),'plan_hash':post['plan_hash'],'caption_hash':post['caption_hash'],
                'image_sha256':post['image_sha256'],'evidence':story,'photo_evidence':photo_evidence,
                'source_link':source_link,**({'repost_of':repost_of} if repost_of else {})})
        return post,'reserved' if live else 'unpublished_preview'
    return None,'no_current_article_photo' if missing_photo else 'no_fresh_verified_unique_story'


class NewsPage(PageFeed):
    def __init__(self,*a,**kw):
        self.photo_id=None
        super().__init__(*a,**kw)
    def call(self,method,path,*a,**kw):
        value=super().call(method,path,*a,**kw)
        if method=='POST' and path.endswith('/photos'):
            identity=str(value.get('id',''))
            if not re.fullmatch(r'[1-9]\d*',identity):raise PublishError('Photo acknowledgement missing; no resend')
            self.photo_id=identity
        return value
    def verify_news(self,identity,post,photo_id):
        if photo_id is None:
            return self.verify_hash(identity,post['caption_hash'])
        if not re.fullmatch(re.escape(self.page)+r'_\d+',identity):raise PublishError('Wrong Page identity')
        data=self.call('GET',identity,{'fields':'id,message,is_published,attachments{target,subattachments{target}}'})
        if (str(data.get('id'))!=identity or data.get('is_published') is not True or
            str(data.get('message',''))!=post['caption']):raise PublishError('News caption/publication not verified')
        found=[]
        try:
            attachments=data['attachments']
            if attachments.get('paging',{}).get('next'):raise ValueError()
            for row in attachments['data']:
                if row.get('subattachments',{}).get('paging',{}).get('next'):raise ValueError()
                found.extend(str(x['target']['id']) for x in row.get('subattachments',{}).get('data',[row]))
        except (KeyError,TypeError,ValueError):raise PublishError('Photo readback incomplete; no resend') from None
        if found!=[photo_id]:raise PublishError('Photo identity not verified; no resend')


def send(work,state,run_key,now,cfg,checkpointed=False,publisher=NewsPage,manual_story_url=None,repost_of=None,include_source_link=False):
    if not cfg['live_enabled'] or cfg.get('allow_initial_preview_ledger') is not False or not checkpointed:raise ValueError('Live gate/checkpoint absent')
    work=Path(work);post=json.loads((work/'plan.json').read_text())
    claimed=post.pop('plan_hash',None)
    if claimed!=digest(post):raise ValueError('News plan changed')
    post['plan_hash']=claimed
    entries=[p for p in state['posts'] if p.get('run_key')==run_key and p.get('plan_hash')==claimed]
    if len(entries)!=1 or entries[0]['status']!='reserved':raise ValueError('Reservation ownership/status mismatch; no resend')
    entry=entries[0]
    if post.get('repost_of')!=repost_of or bool(post.get('source_link'))!=(include_source_link or post['evidence']['topic'] in cfg.get('source_link_topics',[])):
        raise ValueError('Repost/link scope changed; nothing sent')
    prior=repost_target(state,manual_story_url,repost_of) if repost_of else None
    if prior and entry.get('repost_of')!=repost_of:raise ValueError('Repost reservation mismatch')
    manual=bool(manual_story_url and post.get('manual_story_url')==manual_story_url==post['evidence']['url'] and
                entry.get('slot')==manual_slot(manual_story_url,repost_of))
    if bool(manual_story_url or post.get('manual_story_url')) and not manual:
        raise ValueError('Manual story scope changed; nothing sent')
    if (entry['caption_hash']!=hashlib.sha256(post['caption'].encode()).hexdigest() or
        entry['image_sha256']!=(hashlib.sha256(Path(post['image']).read_bytes()).hexdigest() if post.get('image') else None)):raise ValueError('News caption/image changed')
    if now>=local(post['expires_at']) or not (manual or slot(now,cfg)):raise ValueError('News expired; no publication')
    if now-local(post['evidence']['published_at'])>timedelta(hours=cfg['max_age_hours']):raise ValueError('Story expired')
    if cfg.get('article_photos'):
        photo=post.get('photo_evidence') or {}
        if (not post.get('image') or photo.get('article_url')!=post['evidence']['url'] or
            photo.get('sha256')!=post['image_sha256'] or
            post['caption']!=caption(post['evidence'],editorial=True,source_link=post.get('source_link'))):
            raise ValueError('Current article photo/standalone caption gate changed; nothing sent')
    if post.get('source_link'):
        from .links import verify
        verify(post['source_link']['short_url'],post['evidence']['url'])
    page=publisher()  # Read-only credential identity preflight.
    if prior:page.verify_hash(prior['post_id'],prior['caption_hash'])
    now=datetime.now(SAST)
    if now>=local(post['expires_at']) or not (manual or slot(now,cfg)):raise ValueError('News expired after preflight')
    entry['status']='unknown';storage.write(work/'checkpoint/state.json',state)
    identity=page.send(post)  # Exactly ONE creation attempt; no automatic retry.
    entry.update(post_id=identity,photo_id=page.photo_id);storage.write(work/'checkpoint/state.json',state)
    page.verify_news(identity,post,page.photo_id)
    entry.update(status='published',verified_at=datetime.now(SAST).isoformat())
    storage.write(work/'checkpoint/state.json',state)
    return identity
