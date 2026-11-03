from legacy_feed_config import legacy
"""Production-config regression for the Nov 2 four-picture admission failure.

Unlike legacy bulletin tests, these never switch package_mode off. All I/O is
synthetic: no provider, Page, Telegram, live artifact or quota mutation.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from facebook_feed import cli, content, storage, watchdog as w
from facebook_feed.editorial import schedule
from facebook_feed.publisher import PublishError

ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,11,2,8,15,tzinfo=content.SAST)


def state():return {'schema':1,'namespace':storage.namespace('owner/repo','main',True),'posts':[]}


def row(s,at=NOW):return s['editorial_delivery']['slots'][w.current_slot(s,at)[0]]


def production_book(s,at=NOW):
    cfg=legacy(cli.config(ROOT/'config/facebook-feed.json'))
    assert cfg['editorial']['package_mode'] is True
    w.book(s,at,schedule(cfg))
    return cfg


@pytest.mark.parametrize('pages',range(1,11))
@pytest.mark.parametrize('prior',[0,44,66,99])
def test_package_allowance_can_always_release_its_own_valid_debit(pages,prior):
    s=state();production_book(s)
    s['highlightly_api']={'utc_date':'2026-11-02','requests':prior,'remaining':100-prior}
    assert w.assess(s,NOW,'123-1',max_pages=pages)==(True,'admitted')
    held=min(5*pages+6,100-prior)
    assert row(s)['quota_hold']['amount']==held
    assert s['highlightly_api']['requests']==prior+held
    saved=json.loads(json.dumps(s))  # Exact serialized admission artifact boundary.
    w.release_quota_hold(saved,row(saved))
    assert saved['highlightly_api']['requests']==prior
    assert saved['highlightly_api']['remaining']==100-prior  # Never invent provider quota.
    with pytest.raises(storage.StateError):w.release_quota_hold(saved,row(saved))


@pytest.mark.parametrize('bad',[True,0,-1,11,10.0,'10'])
def test_invalid_page_bound_cannot_change_any_accounting(bad):
    s=state();before=deepcopy(s)
    with pytest.raises(storage.StateError):w.assess(s,NOW,'123-1',max_pages=bad)
    assert s==before


@pytest.mark.parametrize('tamper',['amount','released','day','underflow','bool_counter'])
def test_corrupt_or_already_released_holds_fail_closed(tamper):
    s=state();production_book(s);assert w.assess(s,NOW,'123-1')[0]
    hold=row(s)['quota_hold'];budget=s['highlightly_api']
    if tamper=='amount':hold['amount']=57
    if tamper=='released':hold['released']=True
    if tamper=='day':hold['utc_date']='2026-11-01'
    if tamper=='underflow':budget['requests']=55
    if tamper=='bool_counter':budget['requests']=True
    before=deepcopy(s)
    with pytest.raises(storage.StateError):w.release_quota_hold(s,row(s))
    assert s==before


def test_failed_prior_attempt_hold_is_not_refunded_by_later_attempt():
    s=state();production_book(s)
    assert w.assess(s,NOW,'failed-1')[0]
    assert s['highlightly_api']['requests']==56
    later=NOW+timedelta(minutes=15)
    assert w.assess(s,later,'new-1')[0]
    assert row(s,later)['quota_hold']['amount']==44
    w.release_quota_hold(s,row(s,later))
    assert s['highlightly_api']['requests']==56
    assert s['highlightly_api']['remaining'] is None


def env(monkeypatch):
    original=cli.config
    monkeypatch.setattr(cli,'config',lambda path:legacy(original(path)))
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    monkeypatch.setattr(w,'datetime',Clock);monkeypatch.setattr(cli,'datetime',Clock)
    for k,v in {'GITHUB_REF_NAME':'main','GITHUB_REPOSITORY':'owner/repo','GITHUB_RUN_ID':'123',
                'GITHUB_RUN_ATTEMPT':'1','WATCHDOG_REQUEST_PUBLISH':'true',
                'FACEBOOK_FEED_PUBLISH':'true','GH_READ_TOKEN':'synthetic'}.items():monkeypatch.setenv(k,v)


def test_real_config_assess_artifact_to_cli_prepare_then_audit(tmp_path,monkeypatch):
    env(monkeypatch);s=state()
    monkeypatch.setattr(storage,'restore',lambda *a:deepcopy(s))
    monkeypatch.setattr(w,'PageFeed',lambda:SimpleNamespace())
    assert w.main(['assess','--work',str(tmp_path)])==0
    saved=json.loads((tmp_path/'checkpoint/state.json').read_text())
    assert row(saved)['quota_hold']['amount']==56 and saved['highlightly_api']['requests']==56
    calls=[]
    def build(kind,source,now,cfg,state,**kwargs):
        assert cfg['editorial']['package_mode'] is True
        assert cfg['highlightly']['max_pages_per_poll']==10
        assert state['highlightly_api']['requests']==0  # Release BEFORE source access.
        assert row(state)['quota_hold']['released'] is True
        calls.append('prepare');state['highlightly_api'].update(requests=1,remaining=99)
        return None,'no distinct verified upcoming fixture for this slot'
    monkeypatch.setattr(cli,'build',build)
    monkeypatch.setattr(storage,'restore',lambda *a:pytest.fail('Never restore over this admitted checkpoint'))
    assert cli.main(['prepare','--kind','editorial','--publish','--watchdog-checkpoint','--work',str(tmp_path)])==0
    saved=json.loads((tmp_path/'checkpoint/state.json').read_text())
    assert calls==['prepare'] and saved['highlightly_api']['requests']==1
    assert row(saved)['status']=='skipped' and saved['posts']==[]
    assert not w.audit(saved,NOW)['incidents']


@pytest.mark.parametrize('temporary',[True,False])
def test_package_page_preflight_failure_releases_56_without_any_provider_access(tmp_path,monkeypatch,temporary):
    env(monkeypatch);monkeypatch.setattr(storage,'restore',lambda *a:state())
    def failed():raise PublishError('synthetic failure',retryable=temporary)
    monkeypatch.setattr(w,'PageFeed',failed)
    assert w.main(['assess','--work',str(tmp_path)])==0
    saved=json.loads((tmp_path/'checkpoint/state.json').read_text())
    assert saved['highlightly_api']['requests']==0
    assert row(saved)['quota_hold']['released'] is True
    assert row(saved)['status']==('waiting' if temporary else 'needs_attention')
    assert json.loads((tmp_path/'watchdog-admission.json').read_text())['allowed'] is False


def missed_yesterday():
    s=state();at=NOW-timedelta(days=1)
    production_book(s,at);w.sync(s,at+timedelta(hours=1))
    return s


def test_yesterdays_miss_is_visible_history_not_new_pipeline_failure():
    s=missed_yesterday();before=deepcopy(s['editorial_delivery']['slots'])
    report=w.audit(s,NOW)
    assert not report['incidents'] and report['historical_incidents']
    assert s['editorial_delivery']['slots']['editorial:2026-11-01:match01']==before['editorial:2026-11-01:match01']
    assert report['counts']['delivered']==0
    assert report['quota_accounting']['requests_include_conservative_holds'] is True


def test_old_unknown_publication_is_never_reclassified_as_historical_only():
    s=missed_yesterday();start=(NOW-timedelta(days=1)).replace(minute=0)
    s['posts']=[{'kind':'editorial','status':'unknown','slot_key':'editorial:2026-11-01:match01','at':start.isoformat()}]
    report=w.audit(s,NOW)
    assert any(i['diagnosis']=='ambiguous_publication_no_resend' for i in report['incidents'])
    assert not w.assess(s,NOW,'123-1')[0]
    assert s['posts'][0]['status']=='unknown'


def test_pipeline_failure_reports_actual_admission_count_separately_from_history():
    s=missed_yesterday();assert w.assess(s,NOW,'123-1')[0]
    report=w.audit(s,NOW,False)
    assert report['historical_incidents']
    assert report['incidents']==[{'slot':'pipeline:2026-11-02','diagnosis':'workflow_step_failed','attempts':1}]
    assert report['quota_accounting']['requests']==56  # Not claimed as 56 actual HTTP calls.


def test_previously_notified_historical_cause_does_not_alert_again_next_day(monkeypatch):
    env(monkeypatch);s=missed_yesterday();report=w.audit(s,NOW)
    marker=hashlib.sha256(json.dumps({'day':'2026-11-01','diagnoses':['slot_expired_without_delivery']},sort_keys=True).encode()).hexdigest()
    s['editorial_delivery']['alerts']={marker:'telegram'}
    assert w.notify(report,s,SimpleNamespace(open=lambda *a,**k:pytest.fail('No repeated alert')))=='already_alerted'
    assert report['historical_incidents']


def test_previously_unreported_historical_miss_notifies_once_with_clear_label(monkeypatch):
    env(monkeypatch);monkeypatch.setenv('TELEGRAM_BOT_TOKEN','123:synthetic');monkeypatch.setenv('TELEGRAM_CHAT_ID','synthetic')
    s=missed_yesterday();report=w.audit(s,NOW);calls=[]
    def open(req,timeout):
        calls.append(json.loads(req.data)['text'])
        return io.BytesIO(b'{"ok":true}')
    assert w.notify(report,s,SimpleNamespace(open=open))=='telegram'
    report['checked_at']=(NOW+timedelta(days=1)).isoformat()
    assert w.notify(report,s,SimpleNamespace(open=open))=='already_alerted'
    assert len(calls)==1 and 'not a current pipeline failure' in calls[0]
    assert 'Historical expired slots' in calls[0] and 'No blind resend' in calls[0]


@pytest.mark.parametrize('historical',[True,False])
def test_github_fallback_accepts_numbered_match_slots_and_preserves_history_category(tmp_path,monkeypatch,historical):
    env(monkeypatch)
    incident={'slot':'editorial:2026-11-01:match02','diagnosis':'slot_expired_without_delivery','attempts':0}
    report={'incidents':[] if historical else [incident],'historical_incidents':[incident] if historical else []}
    monkeypatch.setenv('WATCHDOG_HEALTH',json.dumps(report));captured=[]
    monkeypatch.setattr(w,'notify',lambda value:(captured.append(value) or 'github_issue'))
    assert w.main(['alert','--work',str(tmp_path)])==0
    assert captured[0]['incidents']==report['incidents']
    assert captured[0]['historical_incidents']==report['historical_incidents']


def test_interrupted_holds_at_cap_are_reported_as_current_block_never_refunded():
    s=state();production_book(s)
    assert w.assess(s,NOW,'old-1')[0]
    assert w.assess(s,NOW+timedelta(minutes=15),'old-2')[0]
    assert s['highlightly_api']['requests']==100
    report=w.audit(s,NOW+timedelta(minutes=16))
    assert report['quota_accounting']['unreleased_hold_present'] is True
    assert any(i['diagnosis']=='provider_budget_held_after_interrupted_preparation' for i in report['incidents'])
    assert s['highlightly_api']['requests']==100 and row(s)['quota_hold']['released'] is False
    # SAST midnight alone cannot make the same UTC budget available again.
    late=NOW.replace(hour=0,minute=10)+timedelta(days=1)
    assert any(i['diagnosis']=='provider_budget_held_after_interrupted_preparation' for i in w.audit(s,late)['incidents'])
    # Audit never resets old counters, but stops calling yesterday's UTC cap current.
    reset=late.replace(hour=2,minute=10)
    assert not any(i['diagnosis']=='provider_budget_held_after_interrupted_preparation' for i in w.audit(s,reset)['incidents'])
    assert s['highlightly_api']['requests']==100


def test_inspection_uses_main_snapshot_without_writes_page_or_provider(tmp_path,monkeypatch,capsys):
    env(monkeypatch);monkeypatch.setenv('GITHUB_REF_NAME','arena/inspection')
    monkeypatch.setenv('GITHUB_REPOSITORY','perfectndumiso1-netizen/goals-scanner')
    monkeypatch.setenv('GITHUB_REPOSITORY_ID','1')
    s=missed_yesterday();s['highlightly_api']={'utc_date':'2026-11-02','requests':100,'remaining':None}
    restored=[]
    def restore(repo,branch,*a):
        restored.append((repo,branch));return deepcopy(s)
    monkeypatch.setattr(storage,'restore',restore)
    monkeypatch.setattr(storage,'write',lambda *a:pytest.fail('No state writes'))
    monkeypatch.setattr(w,'PageFeed',lambda *a:pytest.fail('No Page access'))
    assert w.main(['inspect','--work',str(tmp_path)])==0
    assert restored==[('perfectndumiso1-netizen/goals-scanner','main')]
    assert 'read_only_snapshot_no_mutations' in capsys.readouterr().out
    assert s['highlightly_api']['requests']==100
    assert not list(tmp_path.rglob('state.json'))
