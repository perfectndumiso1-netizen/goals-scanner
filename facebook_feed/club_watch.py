"""Daily worldwide-coverage form watch, bounded to real available app histories."""
from datetime import timedelta
from pathlib import Path
import re
import subprocess
from . import content


def hydrate(root,now):
    """Materialise up to 200 published blobs in one Git operation; no football-data API."""
    root=Path(root);repo=root.parents[1]
    if not (repo/'.git').exists():return
    payload=content.load(root/'latest.json',{})
    try:
        generated=content.local(payload['meta']['generated'])
        if generated.date()!=now.date() or not timedelta(0)<=now-generated<=timedelta(hours=12):return
    except (KeyError,TypeError,ValueError):return
    choices=[]
    for f in payload.get('fixtures',[]):
        try:
            if f.get('data_ok') is True and re.fullmatch(r'[a-f0-9]{12}',str(f.get('d'))) and now<content.local(f['kickoff'])<now+timedelta(days=7):choices.append(f)
        except (TypeError,ValueError,KeyError):continue
    # Sparse checkout uses a partial clone. Batch the bounded paths so Git can
    # obtain missing blobs together, instead of a lazy network fetch per club.
    paths=[f"data/app/fx/{f['d']}.json" for f in sorted(choices,key=lambda f:(f['kickoff'],f['d']))[:200]]
    if not paths:return
    try:
        subprocess.run(['git','-C',str(repo),'sparse-checkout','add','--no-cone',*paths],
                       capture_output=True,timeout=90,check=True)
    except (OSError,subprocess.SubprocessError):return


def build(root,now,cfg,state):
    hydrate(root,now)
    items=content.verified_fixtures(root,now,cfg);teams={}
    for item in items:
        f=item['fixture']
        for side in ('home','away'):
            sample=item[side];matches=sample['matches'];unbeaten=scoring=goals=0
            if len(matches)!=5 or any(now-content.local(m['date'])>timedelta(days=60) for m in matches) or now-content.local(matches[0]['date'])>timedelta(days=14):continue
            for m in matches:
                if m['gf']<m['ga']:break
                unbeaten+=1
            for m in matches:
                if m['gf']<=0:break
                scoring+=1
            for m in matches:
                if m['gf']+m['ga']<3:break
                goals+=1
            if unbeaten<4 and scoring<5 and goals<4:continue
            key=(f['country'],content.norm(f[side]))
            row=dict(name=f[side],country=f['country'],competition=f['competition'],unbeaten=unbeaten,
                scoring=scoring,goals=goals,form=sample['form'],matches=matches,kickoff=f['kickoff'],home=f['home'],away=f['away'])
            old=teams.get(key)
            if not old or f['kickoff']<old['kickoff']:teams[key]=row
    ranked=sorted(teams.values(),key=lambda r:(-r['unbeaten'],-r['scoring'],-r['goals'],r['country'],r['name']))[:5]
    if not ranked:return None,'No verified club form available'
    lines=['Clubs to watch this week',f'{now:%d %B %Y}','Recent competitive matches, newest first.','']
    sections=[]
    for r in ranked:
        streaks=[]
        if r['unbeaten']>=4:streaks.append(f"unbeaten in the latest {r['unbeaten']}")
        if r['scoring']==5:streaks.append('scored in the latest 5')
        if r['goals']>=4:streaks.append(f"over 2.5 match goals in the latest {r['goals']}")
        angle='; '.join(streaks)
        ko=content.local(r['kickoff'])
        lines += [f"{r['name']} · {r['country']} · {r['competition']}",f"{r['form']} · {angle}.",f"Recent results: {r['matches'][-1]['date']} to {r['matches'][0]['date']}",
            f"Next: {ko:%d %b %H:%M} SAST · {r['home']} vs {r['away']}",'']
        sections.append(f"{r['name']} | {r['form']}\n{angle}")
    lines += ['Form watch across available leagues worldwide, not an exhaustive global ranking.',
              'Each run is bounded to the latest five recorded competitive results; the full unbeaten run may be longer.',
              'Past form does not guarantee the next result. Which club are you watching?','#ClubsToWatch #FootballForm']
    key=f'editorial:{now.date()}:clubwatch'
    post=content.candidate('editorial',key,'clubwatch:'+str(now.date()),'\n'.join(lines),slot_key=key,
        snapshot=ranked,fixture_ids=[],graphic={'kind':'club-watch','title':'CLUBS TO WATCH','subtitle':now.strftime('%d %B %Y'),
            'context':'Available leagues worldwide · recent competitive form','rows':sections,
            'notes':['Latest five results only. Not an exhaustive world ranking.']})
    post['expires_at']=(now+timedelta(minutes=5)).isoformat()
    return post,'Verified app history only; no provider requests'


def is_post(post):
    return post.get('kind')=='editorial' and post.get('topic','').startswith('clubwatch:') and post.get('graphic',{}).get('kind')=='club-watch' and bool(post.get('snapshot'))
