"""Offline regressions: cached final corners reach app/Advisor/video settlement."""
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

import advisor_tracking
import history
import safe
from settlement_results import count, merge
from facebook_feed import content, storage

NOW = datetime(2026, 11, 2, 8)
DAY = '2026-11-01'


def result(**changes):
    return {**dict(date=pd.Timestamp(DAY), country='Test', home='Home', away='Away',
                   hg=2, ag=1, hc=None, ac=None), **changes}


def bet(sel='CO75', **changes):
    return dict(country='Test', home='Home', away='Away', match_date=DAY,
                kickoff=DAY+' 18:00', sel=sel, label='Over 7.5 corners',
                status='pending', odds=1.2, p=.83, report_date=DAY, score='', settled_on='', run='', kind='advisor', botd='', **changes)


def days(tmp_path, score=None):
    book=history.Days(tmp_path,NOW)
    book.days[DAY]={'date':DAY,'fixtures':[dict(id=DAY+'|Test|Home|Away',country='Test',
        home='Home',away='Away',kickoff=DAY+' 18:00',div='Test',league='Test league',
        livescore_id='100',score=score or {'status':'FT','hg':2,'ag':1,'hc':5,'ac':3})]}
    return book


def test_cached_corners_reach_settlement_even_when_goals_were_scored_on_a_previous_run(tmp_path):
    book=days(tmp_path);base=pd.DataFrame([result()]);original=base.copy(deep=True)
    extra=book.fill_scores(base)
    merged=merge(base,extra)
    assert merged.iloc[0]['hc']==5 and merged.iloc[0]['ac']==3
    pd.testing.assert_frame_equal(base,original)  # Never modify model input.
    old=advisor_tracking.update([bet()],[],base,NOW)
    assert old[0]['status']=='pending'
    new=advisor_tracking.update([bet()],[],merged,NOW)
    assert new[0]['status']=='hit' and new[0]['hc']==5 and new[0]['ac']==3
    assert new[0]['odds']==1.2 and new[0]['p']==.83
    app= safe.settle_bets(pd.DataFrame([bet()]),merged,NOW)
    assert app.iloc[0]['status']=='hit'
    fixture=book.days[DAY]['fixtures'][0]
    book.annotate(pd.DataFrame(),pd.DataFrame(),pd.DataFrame(),app)
    assert fixture['bets'][0]['status']=='hit'


def test_newly_enriched_stats_are_returned_not_just_saved_on_the_fixture(tmp_path,monkeypatch):
    book=days(tmp_path,{'status':'FT','hg':2,'ag':1})
    def enrich(archive):book.days[DAY]['fixtures'][0]['score'].update(hc=2,ac=3)
    monkeypatch.setattr(book,'_enrich',enrich)
    result_frame=merge(pd.DataFrame([result()]),book.fill_scores(pd.DataFrame([result()]),object()))
    settled=advisor_tracking.update([bet()],[],result_frame,NOW)
    assert settled[0]['status']=='miss' and settled[0]['hc']==2 and settled[0]['ac']==3


@pytest.mark.parametrize('hc,ac,selection,status',[
    (None,None,'CO75','pending'), (5,None,'CO75','pending'), (5,None,'CHO35','hit'),
    (None,4,'CAO35','hit'), (0,0,'CO75','miss'), (3,4,'CO75','miss'), (5,3,'CO75','hit'),
])
def test_unknowns_remain_pending_but_zero_and_real_losing_counts_settle(hc,ac,selection,status):
    frame=merge(pd.DataFrame([result()]),pd.DataFrame([result(hc=hc,ac=ac)]))
    settled=advisor_tracking.update([bet(selection)],[],frame,NOW)
    assert settled[0]['status']==status


@pytest.mark.parametrize('change',[
    {'date':pd.Timestamp('2026-10-31')}, {'country':'Other'}, {'home':'Other'},
    {'away':'Other'}, {'hg':3}, {'ag':0},
])
def test_no_fuzzy_fixture_or_score_handoff(change):
    enriched=merge(pd.DataFrame([result()]),pd.DataFrame([result(hc=5,ac=3,**change)]))
    first=enriched.iloc[0]
    assert count(first['hc']) is None and count(first['ac']) is None
    # Exact-day Advisor settlement must not borrow the adjacent day's corners.
    assert advisor_tracking.update([bet()],[],enriched,NOW)[0]['status']=='pending'


def test_conflicting_partial_stats_are_not_combined():
    enriched=merge(pd.DataFrame([result(hc=4)]),pd.DataFrame([result(hc=5,ac=3)]))
    assert enriched.iloc[0]['hc']==4 and count(enriched.iloc[0]['ac']) is None


@pytest.mark.parametrize('duplicate',['primary','archive'])
def test_duplicate_fixture_evidence_is_not_a_vote(duplicate):
    primary=[result()];archived=[result(hc=5,ac=3)]
    if duplicate=='primary':primary*=2
    else:archived*=2
    out=merge(pd.DataFrame(primary),pd.DataFrame(archived))
    assert count(out.iloc[0]['hc']) is None


def test_late_final_without_primary_row_is_available_and_dates_are_preserved(tmp_path):
    frame=merge(pd.DataFrame(),days(tmp_path).settlement_rows())
    assert frame.iloc[0]['date']==pd.Timestamp(DAY)
    assert advisor_tracking.update([bet()],[],frame,NOW)[0]['status']=='hit'


@pytest.mark.parametrize('bad',[None,True,np.bool_(True),-1,1.5,float('nan'),float('inf'),'missing'])
def test_bad_counts_are_not_zero_or_rounded(bad):assert count(bad) is None


@pytest.mark.parametrize('change',[{'status':'2H'},{'status':'AET'},{'hg':None}])
def test_only_known_final_goal_scores_provide_settlement_rows(tmp_path,change):
    sc={'status':'FT','hg':2,'ag':1,'hc':5,'ac':3};sc.update(change)
    assert days(tmp_path,sc).settlement_rows().empty


def test_future_and_wrong_date_fixtures_cannot_supply_corners(tmp_path):
    book=days(tmp_path)
    book.days[DAY]['fixtures'][0]['kickoff']='2026-11-02 18:00'
    assert book.settlement_rows().empty


def test_settled_corner_counts_survive_next_run_without_result_feed():
    settled=advisor_tracking.update([bet()],[],pd.DataFrame([result(hc=5,ac=3)]),NOW)
    carried=advisor_tracking.update(settled,[],pd.DataFrame(),NOW+timedelta(hours=1))
    assert carried[0]['status']=='hit' and carried[0]['hc']==5 and carried[0]['ac']==3
    recap=advisor_tracking.video_results(carried,[bet()])
    assert recap[0]['hc']==5 and recap[0]['ac']==3


def test_corner_recap_shows_real_counts_and_status_not_goal_score_or_generation_notes(tmp_path):
    root=tmp_path/'data/app';root.mkdir(parents=True)
    p=bet();p['kickoff']=DAY+' 18:00'
    storage.write(root/'latest.json',{'meta':{'generated':NOW.replace(tzinfo=content.SAST).isoformat()}})
    storage.write(root/'telegram_state.json',{'briefing_history':{DAY:[p]}})
    settled=advisor_tracking.update([p],[],pd.DataFrame([result(hc=5,ac=3)]),NOW)
    storage.write(root.parent/'advisor_ledger.json',settled)
    post=content.morning_results(root,NOW.replace(tzinfo=content.SAST),{'max_source_age_hours':12})
    caption=post['caption']
    assert 'Over 7.5 corners · WON · Corners 5–3 (8 total)' in caption
    for forbidden in ('FT 2-1','Original','calculated','grouping','no invented','mega-accumulator','unit',' @ '):
        assert forbidden not in caption
    assert len(post['snapshot'])==1 and post['snapshot'][0]['picks'][0]['odds']==1.2
    import subprocess,sys
    subprocess.run([sys.executable,'-S','-c',
        "from facebook_feed.content import morning_results,SAST; from datetime import datetime; from pathlib import Path; import sys; "
        "p=morning_results(Path(sys.argv[1]),datetime(2026,11,2,8,tzinfo=SAST),{'max_source_age_hours':12}); "
        "assert 'Corners 5–3 (8 total)' in p['caption']; assert 'pandas' not in sys.modules",str(root)],
        check=True,capture_output=True,text=True)


def test_public_caption_count_helper_needs_no_pandas_or_scanner_dependencies():
    import subprocess,sys
    # The Facebook publisher installs Pillow only. -S excludes all site packages.
    subprocess.run([sys.executable,'-S','-c',
                    "import sys; from settlement_results import count; assert count(0)==0; assert count(None) is None; assert 'pandas' not in sys.modules"],
                   check=True,capture_output=True,text=True)
