"""Run dependency-free Home UI collection regressions in the existing Python CI."""
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_home_visual_collection_regressions():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js required for bundled Home collection tests')
    result = subprocess.run([node, '--test', 'android/home_visual_test.cjs'], cwd=ROOT,
                            text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_home_visual_assets_are_local_and_narrow_screen_rules_are_present():
    css = (ROOT / 'android/app/src/main/assets/www/app.css').read_text().split('/* Home 1.6.87', 1)[1]
    assert 'https://' not in css and '@import' not in css and 'url(' not in css
    assert 'prefers-reduced-motion' in (ROOT / 'android/app/src/main/assets/www/app.css').read_text()
    assert '@media (max-width:480px)' in css
    assert '.home-quick:focus-visible' in css
    source = (ROOT / 'android/app/src/main/assets/www/views.js').read_text()
    assert "if (state.homeTab !== 'eighty') { parts.push(matchInsightsCard(d)); parts.push(botdCard(true)); parts.push(strongMarketsCard(d)); }" in source
    assert "favs.length && state.homeTab !== 'eighty'" in source


def test_fixtures_view_renders_all_rows_without_a_250_item_cap():
    source = (ROOT / 'android/app/src/main/assets/www/views.js').read_text()
    assert "const max = lst.length; let lastDay = null, lastHour = null;" in source
    assert "state.expanded.matches ? lst.length : 250" not in source
    assert 'data-more="matches"' not in source


def test_scanner_publishes_a_seven_day_fixtures_window():
    workflow = (ROOT / '.github/workflows/scan.yml').read_text()
    assert 'APP_WINDOW_HOURS: "168"' in workflow


def test_home_board_groups_all_requested_market_families():
    source = (ROOT / 'android/app/src/main/assets/www/views.js').read_text()
    for market in ["'result'", "'btts'", "'goals'", "'team'", "'corners'", "'cards'"]:
        assert market in source
    for title in ["1X2 · Match Result", "Both Teams to Score", "Total Goals", "Team Goals",
                  "Corners · Match & Team", "Bookings · Total Cards"]:
        assert title in source
    assert "const all = eligible.slice();" in source
    assert "const all = bestPerMatch(eligible" not in source
    assert "Team bookings and Double Chance remain excluded" in source
