"""All HTTP and artifact effects mocked; no real provider requests."""
from copy import deepcopy
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import subprocess
import zipfile
import pytest
import yaml
import kickoff_api as ko
from scripts import kickoff_probe as p

NOW = datetime(2026, 11, 2, tzinfo=timezone.utc)


def env(**changes):
    result = dict(GITHUB_REPOSITORY='owner/repo', GITHUB_REPOSITORY_ID='123',
                  GITHUB_REF='refs/heads/main', GITHUB_RUN_ID='200', GITHUB_RUN_NUMBER='2',
                  GITHUB_RUN_ATTEMPT='1', GH_READ_TOKEN='synthetic-read-token',
                  KICKOFF_API_KEY='synthetic-private-provider')
    result.update(changes); return result


def saved_state():
    state=ko.initial_state(NOW)
    state.update(schema=1,namespace='kickoff-free-v1-123-',last_run_id='100',last_run_attempt='1')
    return state


def prior_api(repo, endpoint, token):
    if '/runs?' in endpoint:
        return {'workflow_runs':[{'id':100,'run_number':1,'head_branch':'main',
            'run_attempt':1,'status':'completed','head_repository':{'id':123}}]}
    assert endpoint=='actions/runs/100/artifacts?per_page=100'
    return {'total_count':1,'artifacts':[{'id':1,'name':'kickoff-free-v1-123-100-1-final','expired':False}]}


def download(repo, endpoint, destination, token):
    assert endpoint=='actions/artifacts/1/zip'
    with zipfile.ZipFile(destination,'w') as z:z.writestr('state.json',json.dumps(saved_state()))


def test_first_run_initialization_is_explicit_not_recovery():
    state=p.restore(env(GITHUB_RUN_NUMBER='1'),api=lambda *a:pytest.fail('No prior namespace'))
    assert state['kickoff_api']['requests']==0 and state['namespace']=='kickoff-free-v1-123-'
    with pytest.raises(p.ProbeBlocked,match='prior_run_missing'):
        p.restore(env(),api=lambda *a:{'workflow_runs':[]})


def test_restore_requires_the_previous_runs_final_receipt(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert p.restore(env(),api=prior_api,download=download)==saved_state()


@pytest.mark.parametrize('artifacts',[
    [],[{'id':1,'name':'kickoff-free-v1-123-100-1-final','expired':True}],
    [{'id':1,'name':'kickoff-free-v1-123-100-1-02','expired':False}],
    [{'id':1,'name':'kickoff-free-v1-123-99-1-final','expired':False}]])
def test_no_older_or_missing_expired_checkpoint_fallback(artifacts):
    def api(repo,endpoint,token):
        if '/runs?' in endpoint:return prior_api(repo,endpoint,token)
        return {'total_count':len(artifacts),'artifacts':artifacts}
    with pytest.raises(p.ProbeBlocked,match='final_checkpoint'):
        p.restore(env(),api=api,download=lambda *a:pytest.fail('No download'))


def test_rerun_requires_previous_attempt_not_fresh_initialization():
    seen=[]
    def api(repo,endpoint,token):
        seen.append(endpoint);return {'total_count':0,'artifacts':[]}
    with pytest.raises(p.ProbeBlocked):p.restore(env(GITHUB_RUN_NUMBER='1',GITHUB_RUN_ATTEMPT='2'),api=api)
    assert seen==['actions/runs/200/artifacts?per_page=100']


@pytest.mark.parametrize('changes',[{'GITHUB_REF':'refs/heads/other'}, {'GITHUB_RUN_NUMBER':'0'},
                                    {'GITHUB_REPOSITORY':'../repo'}, {'GITHUB_REPOSITORY_ID':'bad'}])
def test_no_foreign_branch_or_invalid_identity_bootstrap(changes):
    with pytest.raises(p.ProbeBlocked):p.restore(env(**changes))


def test_checkpoint_strips_reference_payloads_and_waits_for_remote_ack():
    output=io.StringIO();bridge=p.Bridge(env(),output,io.StringIO('ACK:1\nNO\n'))
    state=saved_state();state['kickoff_api']['cache']={'sensitive':'must-not-appear'}
    assert bridge.checkpoint(state) is True
    assert bridge.checkpoint(state) is False
    text=output.getvalue()
    assert 'must-not-appear' not in text and 'synthetic-private-provider' not in text
    assert json.loads(text.splitlines()[0])['state']['last_run_id']=='200'
    assert state['kickoff_api']['cache']=={'sensitive':'must-not-appear'}


def test_probe_uses_exactly_account_then_one_league_and_never_prints_payloads(monkeypatch):
    calls=[]
    class FakeClient:
        def __init__(self,cfg,state,checkpoint):self.state=state;self.checkpoint=checkpoint
        def _budget(self,now):pass
        def request(self,path,params=None,cached=True):
            assert not cached;calls.append((path,params))
            self.opener.report['provider_requests']+=1
            return {'payload':{'data':[{'id':'lg_opaque-id_123','private':'do-not-print'}]}}
    output=io.StringIO();bridge=p.Bridge(env(),output,io.StringIO('ACK:1\n'))
    assert p.run(env(),loader=lambda e:saved_state(),bridge=bridge,client_class=FakeClient)==0
    report=json.loads(output.getvalue().splitlines()[-1])['report']
    assert calls==[('account/status',None),('leagues',{'limit':1})]
    assert report['authenticated'] and report['factual_data_verified'] and report['provider_requests']==2
    assert not report['public_fallback_enabled'] and 'do-not-print' not in output.getvalue()


def test_invalid_allowance_stops_before_facts(monkeypatch):
    calls=[]
    class FakeClient:
        def __init__(self,*args,**kwargs):pass
        def _budget(self,now):pass
        def request(self,path,**kwargs):calls.append(path);raise ko.KickoffError('Fixed safe diagnostic')
    output=io.StringIO();bridge=p.Bridge(env(),output,io.StringIO('ACK:1\n'))
    assert p.run(env(),loader=lambda e:saved_state(),bridge=bridge,client_class=FakeClient)==1
    assert calls==['account/status']


def test_workflow_is_bounded_main_only_no_posting_or_primary_secrets():
    text=Path('.github/workflows/kickoff-secondary-test.yml').read_text()
    doc=yaml.safe_load(text);events=doc.get('on',doc.get(True))
    assert set(events)=={'pull_request','workflow_dispatch'} and 'schedule' not in events
    assert "github.head_ref == 'arena/94e9594d-goals-scanner'" in doc['jobs']['verify']['if']
    assert 'github.event.pull_request.head.repo.full_name == github.repository' in doc['jobs']['verify']['if']
    assert doc['permissions']=={'contents':'read','actions':'read'}
    assert doc['concurrency']['cancel-in-progress'] is False
    assert 'github.repository_id' in doc['concurrency']['group']
    assert not any(x in text for x in ('FACEBOOK_PAGE','HIGHLIGHTLY_API_KEY','API_FOOTBALL_KEY','secrets: inherit'))
    assert ko.settings()['verification_enabled'] and not ko.settings()['public_use_enabled']


def test_artifact_handshake_host_offline():
    result=subprocess.run(['node','--test','.github/actions/kickoff-probe/host.test.mjs'],
                          capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr


@pytest.mark.parametrize('head,repo_id,base,allowed',[
    (p.BOOTSTRAP_BRANCH,123,'main',True),
    (p.BOOTSTRAP_BRANCH,999,'main',False),
    ('untrusted',123,'main',False),
    (p.BOOTSTRAP_BRANCH,123,'other',False)])
def test_initial_pr_gate_checks_payload_repository_and_branch(tmp_path,head,repo_id,base,allowed):
    event=tmp_path/'event.json'
    event.write_text(json.dumps({'number':78,'pull_request':{'head':{'ref':head,'repo':{'id':repo_id}},
                                                           'base':{'ref':base}}}))
    values=env(GITHUB_EVENT_NAME='pull_request',GITHUB_EVENT_PATH=str(event),GITHUB_REF='refs/pull/78/merge')
    if allowed:assert p.identity(values)=='kickoff-free-v1-123-'
    else:
        with pytest.raises(p.ProbeBlocked):p.identity(values)
