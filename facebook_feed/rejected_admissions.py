"""Narrow reconciliation of two proven pre-provider rejections, NOT a quota reset.

Only the named Nov 2 incident is eligible. Unknown/crashed preparation, changed
snapshots, other days/counters or missing GitHub evidence are never refundable.
"""
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
from urllib.request import Request, build_opener
import zipfile

from facebook_post import _NoRedirect
from scripts.inspect_facebook_recovery import github_download
from . import content, storage

REPO='perfectndumiso1-netizen/goals-scanner'
DAY='2026-11-02'
SLOT='editorial:2026-11-02:match01'
PROOFS=(
    {'run':41398765255,'job':125125767151,'artifact':13120447135,'amount':56,'counter':56,
     'sha':'6308f4bf6dac305a6e9b488439e6abe863008580'},
    {'run':41400316660,'job':125130535515,'artifact':13120039657,'amount':44,'counter':100,
     'sha':'ecbe6e0952e094476055d41289e7cc2120e6a166'},
)
ERROR='Invalid watchdog quota hold; no provider request allowed'
PREPARE='Restore independent ledger and prepare verified content'
ADMISSION='Save editorial admission BEFORE provider preparation'
MUTATIONS=('Save durable reservation BEFORE any Facebook mutation',
           'Stage unpublished package photos after reservation',
           'Save both media IDs BEFORE creating the single feed post',
           'Publish or edit only after reservation checkpoint succeeded')


def read_json(path,token):
    req=Request('https://api.github.com/repos/'+REPO+'/'+path,
                headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
    with build_opener(_NoRedirect()).open(req,timeout=25) as response:
        raw=response.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:raise storage.StateError('Proof response too large')
    return json.loads(raw)


def snapshot(proof,token,directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    path=directory/f"{proof['artifact']}.zip"
    try:
        github_download(REPO,f"actions/artifacts/{proof['artifact']}/zip",path,token)
        with zipfile.ZipFile(path) as archive:
            files=archive.infolist()
            if len(files)!=1 or files[0].filename!='state.json' or files[0].file_size>storage.MAX_STATE_BYTES:
                raise storage.StateError('Proof archive invalid')
            raw=archive.read(files[0])
        return json.loads(raw),hashlib.sha256(raw).hexdigest()
    finally:path.unlink(missing_ok=True)


def eligible(state,now):
    from datetime import timezone
    row=state.get('editorial_delivery',{}).get('slots',{}).get(SLOT,{})
    budget=state.get('highlightly_api',{})
    return (now.astimezone(timezone.utc).date().isoformat()==DAY and
            state.get('schema')==1 and state.get('namespace')==storage.namespace(REPO,'main',True) and
            not state.get('editorial_delivery',{}).get('rejected_admission_reconciliation') and
            budget.get('utc_date')==DAY and type(budget.get('requests')) is int and budget['requests']==100 and
            budget.get('remaining') is None and row.get('run_key')=='41400316660-1' and row.get('attempts')==2 and
            row.get('quota_hold')=={'utc_date':DAY,'amount':44,'released':False} and
            not any(p.get('run_key') in ('41398765255-1','41400316660-1') for p in state.get('posts',[])))


def verify(state,now,token,repository_id,directory,reader=read_json,loader=snapshot):
    """All-or-nothing positive proof; no live state mutation in this function."""
    if not eligible(state,now):return None
    if not str(repository_id).isdigit():raise storage.StateError('Proof repository identity unavailable')
    prefix=storage.namespace(REPO,'main',True);receipts=[]
    for proof in PROOFS:
        run=reader(f"actions/runs/{proof['run']}",token)
        if not (run.get('head_branch')=='main' and run.get('head_sha')==proof['sha'] and
                run.get('run_attempt')==1 and run.get('status')=='completed' and run.get('conclusion')=='failure' and
                str((run.get('head_repository') or {}).get('id'))==str(repository_id)):
            raise storage.StateError('Rejected admission run proof mismatch')
        job=reader(f"actions/jobs/{proof['job']}",token)
        steps={s['name']:s['conclusion'] for s in job.get('steps',[])}
        if (job.get('run_id')!=proof['run'] or job.get('conclusion')!='failure' or
            steps.get(ADMISSION)!='success' or steps.get(PREPARE)!='failure' or
            any(steps.get(name)!='skipped' for name in MUTATIONS)):
            raise storage.StateError('Rejected admission step proof mismatch')
        notes=reader(f"check-runs/{proof['job']}/annotations?per_page=100",token)
        if not isinstance(notes,list) or len(notes)>=100 or not any(n.get('annotation_level')=='failure' and n.get('message')==ERROR for n in notes):
            raise storage.StateError('Rejected admission guard proof missing')
        artifact=reader(f"actions/artifacts/{proof['artifact']}",token)
        expected=prefix+str(proof['run'])+'-1-watchdog-admitted'
        meta=artifact.get('workflow_run') or {}
        if (artifact.get('id')!=proof['artifact'] or artifact.get('name')!=expected or artifact.get('expired') is not False or
            meta.get('id')!=proof['run'] or meta.get('head_branch')!='main' or
            str(meta.get('head_repository_id'))!=str(repository_id)):
            raise storage.StateError('Rejected admission artifact proof mismatch')
        saved,sha=loader(proof,token,directory)
        row=saved.get('editorial_delivery',{}).get('slots',{}).get(SLOT,{})
        budget=saved.get('highlightly_api',{})
        if (saved.get('schema')!=1 or saved.get('namespace')!=prefix or row.get('run_key')!=str(proof['run'])+'-1' or
            row.get('status')!='preparing' or row.get('quota_hold')!={'utc_date':DAY,'amount':proof['amount'],'released':False} or
            budget.get('utc_date')!=DAY or budget.get('requests')!=proof['counter'] or budget.get('remaining') is not None or
            any(p.get('run_key')==str(proof['run'])+'-1' for p in saved.get('posts',[]))):
            raise storage.StateError('Rejected admission snapshot mismatch')
        receipts.append(dict(proof,admission_sha256=sha))
    # These pinned source revisions throw this exact guard BEFORE builder access.
    # 0 -> 56 -> 100 is the complete chain of UNUSED debits, not remote usage.
    return {'kind':'verified_pre_provider_rejections','utc_date':DAY,'amount':100,'receipts':receipts,
            'verified_at':now.isoformat()}


def reconcile(state,now,token,repository_id,directory,*,apply=False,reader=read_json,loader=snapshot):
    proof=verify(state,now,token,repository_id,directory,reader,loader)
    if proof is None:return 'not_applicable'
    # An old engine may have skipped the CURRENT slot at zero attempts solely
    # because these proven-unused debits filled the ledger. Reassess only that
    # still-open, never-attempted slot; never reopen an expired/attempted post.
    reopen = None
    for clock, name in state['editorial_delivery'].get('schedule', []):
        start = now.replace(hour=int(clock[:2]), minute=int(clock[3:]), second=0, microsecond=0)
        key = f'editorial:{start.date()}:{name}'
        row = state['editorial_delivery']['slots'].get(key, {})
        if (name.startswith('match') and timedelta(0) <= now-start < timedelta(hours=1) and
            row.get('status') == 'skipped' and row.get('diagnosis') == 'shared_quota_exhausted' and
            type(row.get('attempts')) is int and row['attempts'] == 0 and
            row.get('start') and content.local(row['start']) == start and
            not any(p.get('slot_key') == key for p in state.get('posts', []))):
            reopen = key
    if reopen:
        proof['unattempted_current_slot_reassess'] = reopen
    if apply:
        # Preserve remaining headers, cooldown, posts, attempts, expiry, and ALL
        # unrelated holds. Persist through the existing admission-before-provider
        # checkpoint. Re-applying this exact credit is forbidden by the receipt.
        state['highlightly_api']['requests']-=proof['amount']
        journal=state['editorial_delivery']
        journal['slots'][SLOT]['quota_hold']['released']=True
        journal['rejected_admission_reconciliation']=proof
        if reopen:
            journal['slots'][reopen].update(status='pending', diagnosis='verified_unused_admission_corrected')
    return 'verified_unused_100_reconciled' if apply else 'verified_unused_100_preview_only'
