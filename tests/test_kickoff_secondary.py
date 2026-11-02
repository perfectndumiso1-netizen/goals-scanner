"""Offline tests only: synthetic credentials, no provider or Page requests."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import io
import json
from pathlib import Path
from urllib.error import HTTPError
import pytest
import yaml
import kickoff_api as ko

NOW = datetime(2026, 11, 2, 10, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


class Response(io.BytesIO):
    def __init__(self, data=None, remaining=99, now=NOW, headers=None):
        data = data if data is not None else {'data': {'account': {'id': 'must-not-be-retained'},
                'usage': {'daily': {'used': 100-remaining, 'limit': 100},
                          'monthly': {'used': 10, 'limit': 3000}}}, 'meta': {}}
        super().__init__(json.dumps(data).encode())
        self.headers = {'Date': format_datetime(now), 'X-RateLimit-Daily-Limit': '100',
                        'X-RateLimit-Daily-Remaining': str(remaining),
                        'X-RateLimit-Daily-Reset': str(int((now.replace(hour=0,minute=0,second=0,microsecond=0) + timedelta(days=1)).timestamp())),
                        'X-RateLimit-Limit': '30', 'X-RateLimit-Remaining': '29',
                        'X-RateLimit-Reset': str(int(now.timestamp()+60))}
        self.headers.update(headers or {})


class Opener:
    def __init__(self, *responses): self.responses=list(responses); self.calls=[]
    def open(self, request, timeout):
        self.calls.append(request)
        value=self.responses.pop(0)
        if isinstance(value, Exception): raise value
        return value


def setup(monkeypatch, *responses, state=None, checkpoint=None, now=NOW):
    monkeypatch.setenv('KICKOFF_API_KEY', 'synthetic-kickoff-private')
    cfg=ko.settings(); cfg['verification_enabled']=True
    state=ko.initial_state(now) if state is None else state
    saved=[]
    def save(value): saved.append(deepcopy(value)); return True
    opener=Opener(*(responses or (Response(now=now),)))
    client=ko.Client(cfg,state,checkpoint=checkpoint or save,clock=lambda:now,opener=opener)
    return client,opener,state,saved


def test_shipped_standby_cannot_use_a_secret_or_touch_primary_state(monkeypatch):
    client,opener,state,_=setup(monkeypatch)
    client.cfg['verification_enabled']=False
    state['highlightly_api']={'requests':100,'remaining':0};before=deepcopy(state)
    with pytest.raises(ko.KickoffError,match='standby'):client.request('account/status')
    assert opener.calls==[] and state==before


def test_header_only_auth_and_durable_charge_precedes_request(monkeypatch):
    order=[];state=ko.initial_state(NOW)
    def save(value):order.append(('save',value['kickoff_api']['requests']));return True
    client,opener,state,_=setup(monkeypatch,checkpoint=save,state=state)
    original=opener.open
    def open(request,timeout):
        assert order==[('save',1)]
        return original(request,timeout)
    opener.open=open
    result=client.request('account/status')
    request=opener.calls[0]
    assert request.full_url==ko.BASE+'account/status'
    assert request.get_header('X-api-key')=='synthetic-kickoff-private'
    assert 'synthetic' not in request.full_url and len(opener.calls)==1
    assert 'must-not-be-retained' not in json.dumps(result)
    assert result['public_use_enabled'] is False and result['required_attribution']==ko.ATTRIBUTION
    assert 'synthetic-kickoff-private' not in json.dumps(state)


@pytest.mark.parametrize('ack',[False,None,'yes'])
def test_missing_checkpoint_acknowledgement_blocks_physical_call(monkeypatch,ack):
    client,opener,state,_=setup(monkeypatch,checkpoint=lambda state:ack)
    with pytest.raises(ko.KickoffError,match='checkpoint'):client.request('account/status')
    assert opener.calls==[] and state['kickoff_api']['requests']==1


def test_checkpoint_exception_is_redacted(monkeypatch):
    def fail(state):raise RuntimeError('synthetic-kickoff-private')
    client,opener,_,_=setup(monkeypatch,checkpoint=fail)
    with pytest.raises(ko.KickoffError) as error:client.request('account/status')
    assert 'synthetic-kickoff-private' not in str(error.value) and opener.calls==[]


def test_100th_is_valid_and_no_101st_even_after_key_rotation(monkeypatch):
    state=ko.initial_state(NOW);state['kickoff_api'].update(requests=99,remaining=1)
    client,opener,_,_=setup(monkeypatch,Response(remaining=0),state=state)
    client.request('account/status')
    monkeypatch.setenv('KICKOFF_API_KEY','synthetic-other-key')
    with pytest.raises(ko.KickoffError,match='daily'):client.request('account/status')
    assert len(opener.calls)==1 and state['kickoff_api']['requests']==100


def test_server_daily_usage_is_reconciled_not_minute_remaining(monkeypatch):
    client,_,state,_=setup(monkeypatch,Response(remaining=8,headers={'X-RateLimit-Remaining':'29'}))
    client.request('account/status')
    assert state['kickoff_api']['requests']==92 and state['kickoff_api']['remaining']==8


def test_config_is_snapshotted_and_cannot_be_mutated_to_bypass_caps(monkeypatch):
    client,_,_,_=setup(monkeypatch)
    cfg=ko.settings();cfg['verification_enabled']=True
    other=ko.Client(cfg,ko.initial_state(NOW),checkpoint=lambda s:True)
    cfg['daily_request_budget']=10000
    assert other.cfg['daily_request_budget']==100


@pytest.mark.parametrize('state',[{}, {'kickoff_api':{}}, {'kickoff_api':{'version':1,'requests':-1}}])
def test_missing_or_corrupt_state_never_bootstraps(monkeypatch,state):
    client,opener,_,_=setup(monkeypatch,state=state)
    with pytest.raises(ko.KickoffError,match='state'):client.request('account/status')
    assert opener.calls==[]


def test_utc_rollover_not_sast_midnight_and_cooldown_survives(monkeypatch):
    at=NOW.replace(hour=22);state=ko.initial_state(at);state['kickoff_api'].update(requests=100,remaining=0)
    client,opener,_,_=setup(monkeypatch,state=state,now=at)
    with pytest.raises(ko.KickoffError,match='daily'):client.request('account/status')
    assert not opener.calls
    tomorrow=at.replace(hour=0)+timedelta(days=1)
    state['kickoff_api']['after']=(tomorrow+timedelta(hours=1)).timestamp()
    client,opener,_,_=setup(monkeypatch,state=state,now=tomorrow)
    with pytest.raises(ko.KickoffError,match='cooldown'):client.request('account/status')
    assert state['kickoff_api']['requests']==0 and not opener.calls


def test_clock_rollback_blocks_instead_of_resetting(monkeypatch):
    state=ko.initial_state(NOW+timedelta(days=1))
    client,opener,_,_=setup(monkeypatch,state=state)
    with pytest.raises(ko.KickoffError,match='state'):client.request('account/status')
    assert not opener.calls


def test_per_minute_and_monthly_limits_block_before_network(monkeypatch):
    state=ko.initial_state(NOW);state['kickoff_api']['minute']=[NOW.timestamp()]*30
    client,opener,_,_=setup(monkeypatch,state=state)
    with pytest.raises(ko.KickoffError,match='per-minute'):client.request('account/status')
    state['kickoff_api'].update(minute=[],monthly_remaining=0,month='2026-11')
    with pytest.raises(ko.KickoffError,match='daily'):client.request('account/status')
    assert not opener.calls


@pytest.mark.parametrize('code',[302,307,401,403,429,500])
def test_http_failures_remain_charged_redacted_and_never_retry(monkeypatch,code):
    error=HTTPError(ko.BASE+'account/status',code,'synthetic-kickoff-private',
                    {'Retry-After':'90'},io.BytesIO(b'synthetic-kickoff-private'))
    client,opener,state,_=setup(monkeypatch,error)
    with pytest.raises(ko.KickoffError) as exc:client.request('account/status')
    assert 'synthetic-kickoff-private' not in str(exc.value)
    with pytest.raises(ko.KickoffError,match='cooldown'):client.request('account/status')
    assert len(opener.calls)==1 and state['kickoff_api']['requests']==1


@pytest.mark.parametrize('bad',[{'X-RateLimit-Daily-Limit':'7500'}, {'X-RateLimit-Daily-Remaining':'101'},
                               {'X-RateLimit-Daily-Reset':'0'}, {'X-RateLimit-Limit':'0'}, {'Date':'invalid'}])
def test_unverified_headers_never_unlock_facts(monkeypatch,bad):
    client,opener,state,_=setup(monkeypatch,Response(headers=bad))
    with pytest.raises(ko.KickoffError):client.request('account/status')
    assert state['kickoff_api']['requests']==1 and not state['kickoff_api'].get('verified_date')


@pytest.mark.parametrize('payload',[{'error':'synthetic-kickoff-private'}, {'data':[], 'meta':{}},
                                    {'data':{'usage':{'daily':{'used':0,'limit':7500}}},'meta':{}}])
def test_malformed_account_is_not_verified_or_logged(monkeypatch,payload):
    client,_,state,_=setup(monkeypatch,Response(payload))
    with pytest.raises(ko.KickoffError) as error:client.request('account/status')
    assert 'synthetic-kickoff-private' not in str(error.value) and not state['kickoff_api'].get('verified_date')


@pytest.mark.parametrize('path,params',[('https://evil.test',{}), ('../fixtures',{}), ('odds',{}),
    ('fixtures/fx_a/projection',{}), ('account/delete-request',{}), ('standings',{'league':39,'season':2026}),
    ('standings',{'league':'lg_test'}), ('teams',{'key':'forbidden'}), ('fixtures',{'limit':2001})])
def test_only_explicit_factual_routes_and_native_ids_are_accepted(monkeypatch,path,params):
    client,opener,state,_=setup(monkeypatch)
    with pytest.raises(ko.KickoffError):client.request(path,params)
    assert not opener.calls and state['kickoff_api']['requests']==0


def test_facts_require_free_verification_and_cache_saves_requests(monkeypatch):
    fact={'data':[{'rank':1,'team':{'id':'tm_a','name':'Synthetic FC'},'points':10}], 'meta':{}}
    client,opener,state,_=setup(monkeypatch,Response(),Response(fact,remaining=98))
    args=('standings',{'league':'lg_test','season':2026})
    with pytest.raises(ko.KickoffError,match='Verify'):client.request(*args)
    client.request('account/status');result=client.request(*args)
    assert client.request(*args)==result and len(opener.calls)==2
    assert state['kickoff_api']['requests']==2


def test_missing_secret_never_charges_or_calls(monkeypatch):
    client,opener,state,_=setup(monkeypatch);monkeypatch.delenv('KICKOFF_API_KEY')
    with pytest.raises(ko.KickoffError,match='not configured'):client.request('account/status')
    assert not opener.calls and state['kickoff_api']['requests']==0


def test_readiness_never_discloses_credentials_or_calls_provider(tmp_path,monkeypatch,capsys):
    from scripts import kickoff_readiness
    monkeypatch.setenv('KICKOFF_API_KEY','synthetic-private-readiness')
    monkeypatch.setenv('GITHUB_STEP_SUMMARY',str(tmp_path/'summary'))
    monkeypatch.setattr(ko.Client,'request',lambda *a,**k:pytest.fail('No provider call'))
    assert kickoff_readiness.main([])==0
    report=capsys.readouterr().out
    assert 'synthetic-private-readiness' not in report+(tmp_path/'summary').read_text()
    data=json.loads(report)
    assert data['credential_present'] and not data['authenticated_verification_performed']
    assert data['provider_requests_this_check']==0 and not data['public_use_enabled']


def test_standby_workflow_is_manual_only_main_only_and_has_no_publish_or_primary_keys():
    text=(ROOT/'.github/workflows/kickoff-secondary-readiness.yml').read_text()
    doc=yaml.safe_load(text);trigger=doc.get('on',doc.get(True))
    assert set(trigger)=={'workflow_dispatch'} and doc['permissions']=={'contents':'read'}
    assert doc['jobs']['readiness']['if']=="github.ref == 'refs/heads/main'"
    assert 'secrets.KICKOFF_API_KEY' in text
    assert not any(v in text for v in ('HIGHLIGHTLY_API_KEY','API_FOOTBALL_KEY','FACEBOOK_PAGE','cron:'))


def test_pending_attempt_blocks_restarted_clients_and_survives_utc_rollover(monkeypatch):
    state=ko.initial_state(NOW);state['kickoff_api']['pending']=True
    client,opener,_,_=setup(monkeypatch,state=state,now=NOW+timedelta(days=1))
    with pytest.raises(ko.KickoffError,match='Unresolved'):client.request('account/status')
    assert not opener.calls and state['kickoff_api']['pending'] is True


def test_post_call_checkpoint_failure_cannot_be_retried_in_memory_or_after_restore(monkeypatch):
    saved=[]
    def save(value):
        if saved:return False
        saved.append(deepcopy(value));return True
    client,opener,_,_=setup(monkeypatch,checkpoint=save)
    with pytest.raises(ko.KickoffError,match='checkpoint'):client.request('account/status')
    assert len(opener.calls)==1 and saved[0]['kickoff_api']['pending'] is True
    with pytest.raises(ko.KickoffError,match='Unresolved'):client.request('account/status')
    restored,new_opener,_,_=setup(monkeypatch,state=deepcopy(saved[0]))
    with pytest.raises(ko.KickoffError,match='Unresolved'):restored.request('account/status')
    assert len(opener.calls)==1 and not new_opener.calls


def test_monthly_usage_cannot_be_refunded_by_a_stale_account_snapshot(monkeypatch):
    client,opener,state,_=setup(monkeypatch,Response(),Response(remaining=98))
    client.request('account/status');before=state['kickoff_api']['monthly_remaining']
    client.request('account/status')
    assert state['kickoff_api']['monthly_remaining']==before-1 and len(opener.calls)==2


@pytest.mark.parametrize('changes',[{'month':'garbage','monthly_remaining':0},
    {'monthly_remaining':0}, {'month':'2026-12','monthly_remaining':0},
    {'version':True}, {'cache':{'bad':{'at':NOW.timestamp()}}}, {'pending':'false'}])
def test_corrupt_optional_state_cannot_launder_limits_or_cache(monkeypatch,changes):
    state=ko.initial_state(NOW);state['kickoff_api'].update(changes)
    client,opener,_,_=setup(monkeypatch,state=state)
    with pytest.raises(ko.KickoffError,match='state'):client.request('account/status')
    assert not opener.calls


def test_daily_header_reset_is_exact_midnight_not_current_minutes(monkeypatch):
    at=NOW.replace(minute=37,second=12)
    client,opener,state,_=setup(monkeypatch,now=at)
    client.request('account/status')
    assert len(opener.calls)==1 and state['kickoff_api']['verified_date']=='2026-11-02'


def test_redirect_handler_will_not_forward_header_credentials():
    assert ko._NoRedirect().redirect_request(None,None,302,'',{},'https://other.invalid') is None


def test_mutated_client_config_cannot_raise_hard_budget(monkeypatch):
    client,opener,_,_=setup(monkeypatch);client.cfg['daily_request_budget']=101
    with pytest.raises(ko.KickoffError,match='settings'):client.request('account/status')
    assert not opener.calls


def test_empty_facts_remain_empty_not_fabricated_standings(monkeypatch):
    client,opener,_,_=setup(monkeypatch,Response(),Response({'data':[],'meta':{}},remaining=98))
    client.request('account/status')
    assert client.request('standings',{'league':'lg_test','season':2026})['payload']['data']==[]
    assert len(opener.calls)==2


def test_inclusive_unspent_headers_and_second_precision_reset_do_not_refund_attempts(monkeypatch):
    client,opener,state,_=setup(monkeypatch,Response(remaining=100,headers={
        'X-RateLimit-Remaining':'30','X-RateLimit-Reset':str(int(NOW.timestamp()+61))}))
    client.request('account/status')
    assert len(opener.calls)==1 and state['kickoff_api']['requests']==1
    assert state['kickoff_api']['remaining']==99


def test_rate_observation_never_retains_arbitrary_header_text_or_credentials(monkeypatch):
    client,_,_,_=setup(monkeypatch,Response(headers={'X-RateLimit-Daily-Limit':'synthetic-private-value',
                                                  'Authorization':'synthetic-private-value'}))
    with pytest.raises(ko.KickoffError):client.request('account/status')
    assert client.last_rate_observation['daily_limit'] is None
    assert 'synthetic-private-value' not in json.dumps(client.last_rate_observation)
    assert 'Authorization' not in client.last_rate_observation


def test_live_free_server_sixty_minute_window_never_raises_local_thirty_cap(monkeypatch):
    client,opener,state,_=setup(monkeypatch,Response(headers={'X-RateLimit-Limit':'60','X-RateLimit-Remaining':'59'}))
    client.request('account/status')
    assert client.cfg['requests_per_minute']==30 and state['kickoff_api']['requests']==1
    state['kickoff_api']['minute']=[NOW.timestamp()]*30
    with pytest.raises(ko.KickoffError,match='per-minute'):client.request('account/status')
    assert len(opener.calls)==1
