from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
WWW = ROOT / "android/app/src/main/assets/www"


def test_discover_uses_original_bundled_stadium_vector_art():
    source = (WWW / "redesign-v2.js").read_text()
    assert "function stadiumArtwork()" in source
    assert '<svg class="v3-stadium-art"' in source
    assert "v3-discover-hero" in source
    assert "https://" not in source[source.index("function stadiumArtwork()"):source.index("PR.views.home=function()")]


def test_match_focus_has_non_logo_fallback_and_editorial_visual():
    source = (WWW / "redesign-v2.js").read_text()
    assert "function clubStamp(name,side)" in source
    assert "v3-club-stamp" in source
    assert "v3-match-graphic" in source
    assert "Read match report" in source


def test_discover_visuals_are_responsive_and_respect_reduced_motion():
    css = (WWW / "redesign-v2.css").read_text()
    assert ".v3-discover-hero" in css
    assert ".v3-match-cover" in css
    assert "@media(max-width:390px)" in css
    assert "@media(prefers-reduced-motion:reduce)" in css
    assert ":focus-visible" in css


def test_release_version_is_177():
    gradle = (ROOT / "android/app/build.gradle.kts").read_text()
    notes = (ROOT / "android/RELEASE_NOTES.md").read_text()
    assert '?: "93").toInt()' in gradle
    assert '?: "1.7.7"' in gradle
    assert notes.startswith("## What’s new — Punter’s Paradise 1.7.7")


def test_fullscreen_mobile_layout_is_loaded_and_covers_all_five_destinations():
    html = (WWW / "index.html").read_text()
    css = (WWW / "mobile-quality-v3.css").read_text()
    native = (ROOT / "android/app/src/main/java/com/playreport/app/MainActivity.kt").read_text()
    assert "mobile-quality-v3.css?v=1.7.6" in html
    assert "100dvh" in css
    assert "#tabs" in css and ".tbl" in css
    assert "BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE" in native
    assert "WindowInsetsCompat.Type.displayCutout()" in native


def test_playreport_1694_five_destination_product_redesign_is_loaded():
    html = (WWW / "index.html").read_text()
    css = (WWW / "redesign-v3.css").read_text()
    js = (WWW / "redesign-v3.js").read_text()
    gradle = (ROOT / "android/app/build.gradle.kts").read_text()
    workflow = (ROOT / ".github/workflows/build-app.yml").read_text()
    notes = (ROOT / "android/RELEASE_NOTES.md").read_text()
    assert "redesign-v3.css?v=1.7.6" in html
    assert 'src="redesign-v3.js?v=1.7.6"' in html
    assert "PR.views[tab]" in js
    assert ".v2-pagehead" in css and ".v2-analysis-lead" in css
    assert ".v2-live-event" in css and ".v2-library-grid" in css
    assert "pr92-meter" in js and "PUBLISHED FIXTURE INDEX" in js
    assert '?: "93").toInt()' in gradle
    assert '?: "1.7.7"' in gradle
    assert 'APP_VERSION_NAME: "1.7.7"' in workflow
    assert notes.startswith("## What’s new — Punter’s Paradise 1.7.7")


def test_league_standings_fit_mobile_width_and_show_complete_table():
    leagues = (WWW / "leagues.js").read_text()
    css = (WWW / "mobile-quality-v3.css").read_text()
    assert 'class="tbl head table league-standings"' in leagues
    assert "min-width:560px" not in leagues
    assert ".league-standings" in css


def test_all_upcoming_league_fixtures_render_without_a_hidden_page_cap():
    leagues = (WWW / "leagues.js").read_text()
    assert "const CAP = state.lgFxShow || 120" not in leagues
    assert "lg-fx-more" not in leagues


def test_league_standings_use_readable_fixed_columns_and_phone_scrolling():
    css = (WWW / "mobile-quality-v3.css").read_text()
    leagues = (WWW / "leagues.js").read_text()
    assert 'class="league-standings-wrap"' in leagues
    assert 'aria-label="League standings table"' in leagues
    assert "min-width:630px" in css
    assert "table-layout:fixed" in css
    assert "standings-scroll-hint" in css
    assert "white-space:nowrap" in css
