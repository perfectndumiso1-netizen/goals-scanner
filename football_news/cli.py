"""Isolated news runner. Preview default; no Page secrets needed for collection."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from facebook_feed import storage
from facebook_feed.content import SAST
from . import engine
from .sources import collect,fetch,verify,url


def output(key,value):
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a') as stream:stream.write(f'{key}={value}\n')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=['prepare','send','source-preview'])
    parser.add_argument('--work',default='tmp/football-news')
    parser.add_argument('--checkpoint',action='store_true')
    args=parser.parse_args(argv)
    work=Path(args.work);statepath=work/'checkpoint/state.json';cfg=engine.config()
    now=datetime.now(SAST);repo=os.getenv('GITHUB_REPOSITORY','');branch=os.getenv('GITHUB_REF_NAME','')
    run_key=os.getenv('GITHUB_RUN_ID','')+':'+os.getenv('GITHUB_RUN_ATTEMPT','1')
    if args.phase=='source-preview':
        # Public-source validation only. No restoration, live state artifacts,
        # Page secrets, reservations or publisher entry points in this path.
        work=work/'source-preview'
        stories,diagnostics=collect(cfg,now)
        preview={'schema':1,'namespace':'news-source-preview-only','posts':[]}
        post,reason=engine.prepare(stories,preview,None,now,cfg,work,'source-preview',False)
        report={'mode':'unpublished_source_preview','status':reason,'verified_stories':len(stories),
                'sources':diagnostics,'page_mutations':0,'stories':stories,
                'photo_ready':bool(post and post.get('image'))}
        storage.write(work/'report.json',report)
        # A compact independent notice remains readable when the diagnostic
        # article list exceeds GitHub's annotation truncation limit.
        print('::notice::Unpublished news photo/caption preview: '+json.dumps({
            'status':reason,'photo_ready':report['photo_ready'],'page_mutations':0,
            'story_checks':[{'source':s['source_id'],'paragraph_words':len(s.get('paragraph','').split()),'review':(s.get('editorial_review') or {}).get('support_verified'),'missing':(s.get('editorial_review') or {}).get('missing_support_indexes',[])} for s in stories],
            'headline':post['evidence']['headline'] if post else None,
            'caption':post['caption'] if post else None,
            'image_sha256':post['image_sha256'] if post else None},separators=(',',':')))
        print('::notice::Football news source preview: '+json.dumps(report,separators=(',',':')))
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as stream:
                stream.write('## Unpublished news source preview\n'+json.dumps(report,indent=2)+'\n')
                if post:stream.write('\n'+post['caption']+'\n')
        return 0
    live=(cfg['live_enabled'] and os.getenv('FOOTBALL_NEWS_PUBLISH')=='true' and
          os.getenv('NEWS_REQUEST_PUBLISH')=='true')
    if live and (branch!='main' or repo!='perfectndumiso1-netizen/goals-scanner' or not re.fullmatch(r'\d+:\d+',run_key)):
        raise ValueError('News live scope refused')
    manual_url=os.getenv('NEWS_MANUAL_STORY_URL','').strip()
    manual_source=None
    repost_ref=os.getenv('NEWS_REPOST_OF','').strip()
    include_link=os.getenv('NEWS_INCLUDE_SOURCE_LINK','false')=='true'
    trusted_manual=(os.getenv('GITHUB_EVENT_NAME')=='workflow_dispatch' or
                    (os.getenv('GITHUB_EVENT_NAME')=='repository_dispatch' and os.getenv('NEWS_DISPATCH_ACTION')=='football-news-manual'))
    if (repost_ref or include_link) and not manual_url:raise ValueError('Repost/link selection needs an exact manual story')
    if manual_url:
        if not live or not trusted_manual:
            raise ValueError('Manual story requires an explicit live workflow dispatch')
        manual_source=next((s for s in cfg['sources'] if url(manual_url,s)==manual_url and
                            urlsplit(manual_url).path.startswith(s['article_prefix']) and
                            manual_url.rstrip('/')!=s['url'].rstrip('/')),None)
        if manual_source is None:raise ValueError('Manual story must be an approved article URL')
    if args.phase=='send':
        if not live:raise ValueError('News publishing not enabled')
        state=json.loads(statepath.read_text())
        repost_of=engine.repost_target(state,manual_url,repost_ref)['post_id'] if repost_ref else None
        try:
            identity=engine.send(work,state,run_key,now,cfg,args.checkpoint,**({'manual_story_url':manual_url,**({'repost_of':repost_of} if repost_of else {}),**({'include_source_link':True} if include_link else {})} if manual_url else {}))
            print('::notice::News publication/readback confirmed: '+identity)
            print('::notice::Verified Facebook post: https://www.facebook.com/'+identity.split('_')[-1])
            return 0
        except Exception:
            print('::error::News publication unconfirmed. Reservation retained; no retry or raw error output.')
            return 1
        finally:
            storage.write(statepath,state)
            reportpath=work/'report.json'
            if reportpath.exists():
                report=json.loads(reportpath.read_text())
                owned=[p for p in state['posts'] if p.get('run_key')==run_key]
                status=owned[-1]['status'] if owned else 'blocked'
                report.update(status='published_readback_confirmed' if status=='published' else 'unconfirmed_no_retry',
                              page_mutations=1 if status=='published' else ('unknown' if status=='unknown' else 0))
                storage.write(reportpath,report)
    output('should_publish','false')
    prefix='mr2odds-news-state-v1-'
    shared=None
    if repo and os.getenv('GH_READ_TOKEN') and branch=='main':
        state=storage.restore(repo,branch,os.getenv('GITHUB_REPOSITORY_ID',''),prefix,os.environ['GH_READ_TOKEN'],work/'restore-news')
        shared=storage.restore(repo,branch,os.getenv('GITHUB_REPOSITORY_ID',''),storage.namespace(repo,branch,True),os.environ['GH_READ_TOKEN'],work/'restore-shared')
        if state is None and live:raise ValueError('No live news ledger; never bootstrap while publishing')
    else:
        if live:raise ValueError('Live state restoration unavailable')
        state=None
    if state is None:
        if cfg['live_enabled'] or not cfg['allow_initial_preview_ledger']:
            raise ValueError('News ledger absent; initial preview seeding disabled, never reset')
        state={'schema':1,'namespace':prefix,'posts':[]}
    if state.get('namespace')!=prefix:raise ValueError('News namespace mismatch; no reset')
    repost_of=engine.repost_target(state,manual_url,repost_ref)['post_id'] if repost_ref else None
    # Prepare previews even when the live gate is off, but preserve all live
    # reservations and ledger state; previews never count as published posts.
    if live and engine.admission(state,shared,now,cfg,manual_url or None,repost_of)!='eligible':
        stories=[];diagnostics=[];reason=engine.admission(state,shared,now,cfg,manual_url or None,repost_of);post=None
    else:
        if manual_source:
            story=verify(fetch(manual_url,manual_source),manual_url,manual_source,now,cfg['max_age_hours'])
            stories=[story] if story else []
            diagnostics=[{'source':manual_source['id'],'status':'verified' if story else 'no_verified_article'}]
        else:stories,diagnostics=collect(cfg,now)
        photos_path=Path('config/football-news-images.json')
        photos=json.loads(photos_path.read_text())['entries'] if photos_path.exists() else []
        post,reason=engine.prepare(stories,state,shared,now,cfg,work,run_key,live,photos,manual_story_url=manual_url or None,repost_of=repost_of,include_source_link=include_link)
    storage.write(statepath,state)
    report={'mode':'live_requested' if live else 'preview_only','status':reason,
            'verified_stories':len(stories),'sources':diagnostics,'page_mutations':0,
            'photo_policy':'article-primary real photo; licence not verified; no link or synthetic fallback' if cfg.get('article_photos') else 'legacy photo policy'}
    storage.write(work/'report.json',report)
    output('state_ready','true');output('prefix',prefix)
    output('should_publish','true' if live and post else 'false')
    print('::notice::Football news: '+json.dumps(report,separators=(',',':')))
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as stream:
            stream.write('## Football news\n'+json.dumps(report,indent=2)+'\n')
            if post:stream.write('\n'+post['caption']+'\n')
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception:
        print('::error::News preparation/state unavailable. No posting or state reset permitted.')
        raise SystemExit(1)
