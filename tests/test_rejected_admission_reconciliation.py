"""Only immutable, positively proven pre-provider failures can unbook these debits."""
from copy import deepcopy
from datetime import datetime, timedelta
import pytest
from facebook_feed import content, storage
from facebook_feed import rejected_admissions as r

NOW=datetime(2026,11,2,9,0,tzinfo=content.SAST)
PREFIX=storage.namespace(r.REPO,'main',True)


def saved(proof):
    return {'schema':1,'namespace':PREFIX,'posts':[],
            'highlightly_api':{'utc_date':r.DAY,'requests':proof['counter'],'remaining':None,'after':NOW.isoformat()},
            'editorial_delivery':{'slots':{r.SLOT:{'run_key':str(proof['run'])+'-1','attempts':1 if proof['amount']==56 else 2,
              'status':'preparing','quota_hold':{'utc_date':r.DAY,'amount':proof['amount'],'released':False}}}}}


def fixture():
    states={p['artifact']:saved(p) for p in r.PROOFS};data={}
    for p in r.PROOFS:
        data[f"actions/runs/{p['run']}"]={'head_branch':'main','head_sha':p['sha'],'run_attempt':1,'status':'completed',
                                        'conclusion':'failure','head_repository':{'id':1}}
        data[f"actions/jobs/{p['job']}"]={'run_id':p['run'],'conclusion':'failure','steps':[
            {'name':r.ADMISSION,'conclusion':'success'},{'name':r.PREPARE,'conclusion':'failure'},
            *({'name':n,'conclusion':'skipped'} for n in r.MUTATIONS)]}
        data[f"check-runs/{p['job']}/annotations?per_page=100"]=[{'annotation_level':'failure','message':r.ERROR}]
        data[f"actions/artifacts/{p['artifact']}"]={'id':p['artifact'],'name':PREFIX+str(p['run'])+'-1-watchdog-admitted',
            'expired':False,'workflow_run':{'id':p['run'],'head_branch':'main','head_repository_id':1}}
    return states,data


def reconcile(state,states,data,apply=True):
    return r.reconcile(state,NOW,'synthetic','1','unused',apply=apply,
                       reader=lambda path,token:deepcopy(data[path]),
                       loader=lambda proof,*a:(deepcopy(states[proof['artifact']]),'synthetic-state-hash'))


def test_exact_two_unused_admissions_are_credited_once_without_resetting_other_state():
    states,data=fixture();state=deepcopy(states[r.PROOFS[-1]['artifact']])
    state['posts']=[{'status':'unknown','run_key':'unrelated-1','caption_hash':'synthetic'}]
    before=deepcopy(state)
    assert reconcile(state,states,data,False)=='verified_unused_100_preview_only'
    assert state==before
    assert reconcile(state,states,data)=='verified_unused_100_reconciled'
    assert state['highlightly_api']==dict(before['highlightly_api'],requests=0)
    assert state['posts']==before['posts']  # Unknowns, captions and receipts never reset.
    assert state['editorial_delivery']['slots'][r.SLOT]['attempts']==2
    assert state['editorial_delivery']['slots'][r.SLOT]['status']=='preparing'
    assert len(state['editorial_delivery']['rejected_admission_reconciliation']['receipts'])==2
    state['highlightly_api']['requests']=100
    assert reconcile(state,states,data)=='not_applicable'
    assert state['highlightly_api']['requests']==100


@pytest.mark.parametrize('bad',['source_sha','branch','repo','run_attempt','prepare_success','mutated','no_guard',
                               'expired_artifact','artifact_name','artifact_repo','snapshot_owner','snapshot_counter',
                               'snapshot_remaining','snapshot_post','second_snapshot'])
def test_any_missing_or_inconsistent_proof_never_changes_a_single_counter(bad):
    states,data=fixture();p=r.PROOFS[0];state=deepcopy(states[r.PROOFS[-1]['artifact']])
    run=data[f"actions/runs/{p['run']}"];job=data[f"actions/jobs/{p['job']}"];artifact=data[f"actions/artifacts/{p['artifact']}"]
    if bad=='source_sha':run['head_sha']='different-source'
    if bad=='branch':run['head_branch']='untrusted'
    if bad=='repo':run['head_repository']['id']=2
    if bad=='run_attempt':run['run_attempt']=2
    if bad=='prepare_success':job['steps'][1]['conclusion']='success'
    if bad=='mutated':job['steps'][-1]['conclusion']='success'
    if bad=='no_guard':data[f"check-runs/{p['job']}/annotations?per_page=100"]=[]
    if bad=='expired_artifact':artifact['expired']=True
    if bad=='artifact_name':artifact['name']+='-wrong'
    if bad=='artifact_repo':artifact['workflow_run']['head_repository_id']=2
    if bad=='snapshot_owner':states[p['artifact']]['editorial_delivery']['slots'][r.SLOT]['run_key']='wrong'
    if bad=='snapshot_counter':states[p['artifact']]['highlightly_api']['requests']=57
    if bad=='snapshot_remaining':states[p['artifact']]['highlightly_api']['remaining']=44
    if bad=='snapshot_post':states[p['artifact']]['posts']=[{'run_key':str(p['run'])+'-1','status':'unknown'}]
    if bad=='second_snapshot':states[r.PROOFS[-1]['artifact']]['highlightly_api']['requests']=99
    before=deepcopy(state)
    with pytest.raises(storage.StateError):reconcile(state,states,data)
    assert state==before


@pytest.mark.parametrize('bad',['different_counter','remote_header','different_owner','already_released','other_day','prior_receipt','post'])
def test_generic_crash_holds_other_days_and_changed_live_state_are_never_refunded(bad):
    states,data=fixture();state=deepcopy(states[r.PROOFS[-1]['artifact']])
    if bad=='different_counter':state['highlightly_api']['requests']=99
    if bad=='remote_header':state['highlightly_api']['remaining']=0
    if bad=='different_owner':state['editorial_delivery']['slots'][r.SLOT]['run_key']='unknown-crashed-run'
    if bad=='already_released':state['editorial_delivery']['slots'][r.SLOT]['quota_hold']['released']=True
    if bad=='other_day':state['highlightly_api']['utc_date']='2026-11-03'
    if bad=='prior_receipt':state['editorial_delivery']['rejected_admission_reconciliation']={'already':'applied'}
    if bad=='post':state['posts']=[{'run_key':'41398765255-1','status':'unknown'}]
    before=deepcopy(state)
    assert r.reconcile(state,NOW,'synthetic','1','unused',apply=True,
                       reader=lambda *a:pytest.fail('No proof request'),loader=lambda *a:pytest.fail('No archive'))=='not_applicable'
    assert state==before


def test_utc_expiry_and_missing_proof_never_credit():
    states,data=fixture();state=deepcopy(states[r.PROOFS[-1]['artifact']]);before=deepcopy(state)
    assert r.reconcile(state,NOW+timedelta(days=1),'synthetic','1','unused',apply=True)=='not_applicable'
    def fail(*a):raise storage.StateError('unavailable')
    with pytest.raises(storage.StateError):r.reconcile(state,NOW,'synthetic','1','unused',apply=True,reader=fail)
    assert state==before
