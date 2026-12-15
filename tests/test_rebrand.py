"""Punter’s Paradise rebrand and seven-day accumulator feature."""
from datetime import datetime
from pathlib import Path
import ast
import hashlib
import json
import re
import xml.etree.ElementTree as ET

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT/'android/app/src/main'
WWW = MAIN/'assets/www'


def test_app_identity_and_saved_records_survive_rebrand():
    gradle = (ROOT/'android/app/build.gradle.kts').read_text()
    assert 'applicationId = "com.playreport.app"' in gradle
    assert 'namespace = "com.playreport.app"' in gradle
    version = re.search(r'val appVersionName = .*?\?: "(\d+\.\d+\.\d+)"', gradle).group(1)
    assert tuple(map(int, version.split('.'))) >= (1, 6, 85)
    core = (WWW/'core.js').read_text()
    for key in ('pr_settings','pr_favs_full','pr_nav','pr_latest','pr_d:'):
        assert key in core
    assert "fixture: f.fixture" in core  # native worker needs the selected fixture key for pick-alert filtering
    slip = (WWW/'slip.js').read_text()
    assert "'pr_tickets'" in slip and "'pr_slip'" in slip
    assert 'm.playreport' in (WWW/'export.js').read_text()


def test_public_app_brand_and_theme_references_are_consistent():
    names = ET.parse(MAIN/'res/values/strings.xml').getroot()
    assert names.find("string[@name='app_name']").text == 'Punter’s Paradise'
    index = (WWW/'index.html').read_text()
    assert 'views.js?v=1.7.6' in index and 'redesign-v5.css?v=1.7.6' in index
    assert '<title>Punter’s Paradise</title>' in index
    assert '<div class="title">Punter’s Paradise</div>' in index
    assert 'data-tab="home"' in index and '>Discover</button>' in index
    assert 'data-tab="bets"' in index and '>Analysis</button>' in index
    assert 'data-tab="matches"' in index and '>Fixtures</button>' in index
    assert 'data-tab="more"' in index and '>My Play</button>' in index
    assert 'redesign.css' in index and 'redesign.js' in index
    assert 'redesign-v2.css' in index and 'redesign-v2.js' in index
    v2 = (WWW/'redesign-v2.js').read_text()
    current_views = (WWW/'views.js').read_text()
    legacy_v1 = (WWW/'redesign.js').read_text()
    assert 'PR.useNativeHomeLive = true' in current_views
    for legacy in (legacy_v1, v2):
        assert 'if(!PR.useNativeHomeLive)PR.views.home=function()' in legacy
        assert 'if(!PR.useNativeHomeLive)PR.views.live=function()' in legacy
    for screen in ('home', 'bets', 'live', 'matches', 'more'):
        assert f'PR.views.{screen}=function' in v2
    v2css = (WWW/'redesign-v2.css').read_text()
    for component in ('.v2-cover', '.v2-analysis-lead', '.v2-live-grid', '.v2-fixture-tools', '.v2-library-grid'):
        assert component in v2css
    assert 'Punter’s Paradise' in index and 'logo.png' in index and 'trains.js' in index
    trains = (WWW/'trains.js').read_text()
    assert 'TARGET_ODDS = 10' in trains and 'MAX_PER_DAY = 3' in trains and 'MAX_LEGS = DAYS * MAX_PER_DAY' in trains
    assert 'PR.createTrainTicket' in trains and 'No weak selections' in trains
    assert 'Theme.Mr2Odds' in (MAIN/'AndroidManifest.xml').read_text()
    assert 'name="Theme.Mr2Odds"' in (MAIN/'res/values/themes.xml').read_text()
    for name in ('CheckWorker.kt','Notifier.kt'):
        assert 'Punter’s Paradise' in (MAIN/'java/com/playreport/app'/name).read_text()



def test_team_intelligence_has_a_working_home_entry_point():
    home = (WWW/'views.js').read_text()
    leagues = (WWW/'leagues.js').read_text()
    assert 'PR.teamIntelligenceCard()' in home
    assert "$('#home-team-intel-open')" in home
    assert 'PR.openTeamIntelligence' in home
    assert 'state.lgTab = \'intel\'' in leagues
    assert "PR.setTab('leagues')" in leagues
    assert 'data-home-team-intel-open' not in home  # CTA uses a directly wired button, not a dead data attribute
    assert 'home-intel-stats' in leagues and 'winning_streaks' in leagues and 'losing_streaks' in leagues
    assert '$Array' not in leagues
    assert 'Array.from(document.querySelectorAll(\'[data-lgtab]\'))' in leagues
    assert '!INTEL.data && !INTEL.loading && !INTEL.error' in leagues
    assert 'if (INTEL.data && !force) return INTEL.data;' in leagues


def test_selected_logo_exports_are_identical_and_square():
    from scripts.build_brand_assets import artwork, build
    build()
    selected = artwork().resize((512,512),Image.Resampling.LANCZOS)
    paths = [ROOT/'assets/reel/logo.png',WWW/'logo.png',MAIN/'res/drawable-nodpi/splash_logo.png']
    assert len({p.read_bytes() for p in paths})==1
    for path in paths:
        image = Image.open(path).convert('RGBA')
        assert image.size==(512,512) and ImageChops.difference(image,selected).getbbox() is None
        assert image.getpixel((0,0))[3]==0
    assert (WWW/'editor.jpg').is_file() and (WWW/'editor_sq.jpg').is_file()


def test_android_icons_use_new_art_with_adaptive_padding_and_themed_mask():
    for density,scale in (('mdpi',1),('hdpi',1.5),('xhdpi',2),('xxhdpi',3),('xxxhdpi',4)):
        folder = MAIN/'res'/f'mipmap-{density}'
        image = Image.open(folder/'ic_launcher_foreground.png').convert('RGBA')
        assert image.size==(round(108*scale),)*2
        assert image.getpixel((0,0))[3]==0
        assert image.getpixel((image.width//2,image.height//2))[3]==255
        assert Image.open(folder/'ic_launcher.png').size==(round(48*scale),)*2
    themed=Image.open(MAIN/'res/drawable-nodpi/ic_launcher_monochrome.png').convert('RGBA')
    assert themed.size==(432,432) and themed.getpixel((0,0))[3]==0
    assert themed.getchannel('A').getextrema()==(0,255)
    assert not (MAIN/'res/drawable/ic_launcher_monochrome.xml').exists()


def test_video_report_copy_is_new_brand_without_changing_legacy_data_keys():
    for name in ('shortlist_reel.py','match_breakdown.py','breakdown_script.py','scanner.py','pdfgen.py','youtube_post.py','facebook_post.py'):
        tree=ast.parse((ROOT/name).read_text())
        strings=[node.value for node in ast.walk(tree) if isinstance(node,ast.Constant) and isinstance(node.value,str)]
        assert any('Mr 2 Odds' in value for value in strings)
        assert not any('PlayReport' in value for value in strings)
    import sheet_model
    assert '"playreport": _pr_p' in (ROOT/'sheet_model.py').read_text()


def test_rebrand_does_not_insert_brand_into_exact_facebook_caption_or_cover():
    from facebook_captions import reel_caption
    from facebook_cover import match_rows
    assert reel_caption(now=datetime(2026,10,30)).startswith("Today's Football Predictions\n30 October 2026\n\n#FootballPredictions")
    assert 'Mr 2 Odds' not in reel_caption()
    assert match_rows([{'home':'Alpha','away':'Beta','brand':'Mr 2 Odds','odds':1.8,'sel':'O15'}])==[{'home':'Alpha','away':'Beta'}]
    cfg=json.loads((ROOT/'config/facebook-feed.json').read_text())
    assert set(cfg['authorized_kinds'])=={'editorial','results'}
    assert not cfg['app_scores']['rights_confirmed'] and not cfg['app_scores']['coverage_verified']


def test_release_filename_version_and_upgrade_safeguards():
    wf=(ROOT/'.github/workflows/build-app.yml').read_text()
    gradle = (ROOT/'android/app/build.gradle.kts').read_text()
    local_version = re.search(r'val appVersionName = .*?\?: "(\d+\.\d+\.\d+)"', gradle).group(1)
    release_version = re.search(r'APP_VERSION_NAME: "(\d+\.\d+\.\d+)"', wf).group(1)
    assert local_version == "1.7.7"  # local/offline Gradle fallback; CI supplies the release version
    assert release_version == "1.7.7"
    assert "grep \"versionName='${APP_VERSION_NAME}'\"" in wf
    assert f'Punter’s Paradise {release_version}' in (ROOT/'android/RELEASE_NOTES.md').read_text()
    assert '--title "Punter’s Paradise v${APP_VERSION_NAME} (build ${APP_VERSION_CODE})"' in wf
    assert 'PuntersParadise-${APP_VERSION_NAME}.apk' in wf
    for check in ('signing-key-continuity','increasing-version-code','adb install -r','apksigner','zipalign','com.playreport.app'):
        assert check in wf
    assert 'PlayReport.apk' not in wf and 'PuntersParadise.apk' in wf


def test_music_schedule_and_model_files_remain_identical_to_before_rebrand():
    pins=json.loads((ROOT/'tests/fixtures/facebook-feed-reel-invariants.json').read_text())
    for name in ('.github/workflows/scan.yml','music.py','reel_insights.py','reel_verify.py','assets/reel/under_the_stadium_lights.mp3'):
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==pins[name]


def test_legacy_render_and_briefing_environment_keys_are_preserved(monkeypatch,tmp_path):
    import shortlist_reel
    marker=tmp_path/'app'/'days';marker.mkdir(parents=True)
    monkeypatch.setenv('PLAYREPORT_DATA_DIR',str(tmp_path))
    assert shortlist_reel._data_dir('days')==marker
    assert 'os.getenv("PLAYREPORT_BRIEFING_VIDEO")' in (ROOT/'scanner.py').read_text()
    for name in ('scanner.py','shortlist_reel.py'):
        assert 'MR 2 ODDS_' not in (ROOT/name).read_text()


def test_new_brand_keeps_original_silent_slide_timing():
    import shortlist_reel as reel
    import match_breakdown as breakdown
    import music
    for index,text in ((0,reel.INTRO_SCRIPT),(1,reel.CLOSER_SCRIPT)):
        old=text.replace('Mr 2 Odds','PlayReport')
        before=reel.frame_hold(reel.hold_seconds(index,music.reading_seconds(old)))
        after=reel.frame_hold(reel.hold_seconds(index,reel.script_reading_seconds(text)))
        assert before==after
    assert breakdown._holds([{'text':'Welcome back to Mr 2 Odds.'}])==breakdown._holds([{'text':'Welcome back to PlayReport.'}])
    assert ".replace(/Mr 2 Odds/g, 'Mr2Odds').trim().split" in (WWW/'pages.js').read_text()



def test_seven_day_train_builder_diversifies_fixtures_across_all_three_tickets():
    trains = (WWW/'trains.js').read_text()
    assert 'function assemble(pool, trainIndex, reservedFixtures)' in trains
    assert 'reserved.has(String(r.f.id))' in trains
    assert 'const reservedFixtures = new Set()' in trains
    assert 'if (ticket) a.chosen.forEach((r) => reservedFixtures.add(String(r.f.id)))' in trains
    assert 'a.chosen.length >= 3' in trains
    assert 'no match is reused across the three tickets' in trains


def test_train_ticket_storage_rejects_repeated_fixture_legs():
    slip = (WWW/'slip.js').read_text()
    assert 'new Set(fixtureIds).size !== fixtureIds.length' in slip
    assert 'legs.length < 3 || legs.length > 21' in slip
