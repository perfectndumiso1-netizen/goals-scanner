"""60-day coverage window: Sportybet deep links, league fixture window, world-feed window math."""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import leagues
import sporty
import worldfeed


def test_sporty_event_url_format():
    ev = {"id": "sr:match:72221292", "country": "England", "tournament": "Premier League",
          "home": "Arsenal FC", "away": "Leeds United"}
    u = sporty.event_url(ev)
    assert u == "https://www.sportybet.com/za/sport/sr:sport:1/england/premier_league/arsenal_fc_v_leeds_united/sr:match:72221292/"
    # symbols become underscores, accents drop
    ev2 = {"id": "e1", "country": "Côte d'Ivoire", "tournament": "Ligue 1", "home": "Café FC", "away": "Naïve SC"}
    u2 = sporty.event_url(ev2)
    assert "/cote_d_ivoire/ligue_1/cafe_fc_v_naive_sc/" in u2
    assert sporty.event_url(None) is None
    assert sporty.event_url({}) is None


def test_sporty_share_url():
    assert sporty.share_url("82J2ZU") == "https://www.sportybet.com/za/?shareCode=82J2ZU"
    assert sporty.share_url("abc def") == "https://www.sportybet.com/za/?shareCode=abcdef"
    assert sporty.share_url("") is None


def test_window_events_grouping_and_filtering():
    now = datetime(2026, 9, 30, 12, 0)
    events = [
        {"eid": "1", "status": "NS", "kickoff": now + timedelta(hours=2), "ccd": "eng", "scd": "epl", "home": "A", "away": "B"},
        {"eid": "2", "status": "NS", "kickoff": now + timedelta(days=59), "ccd": "eng", "scd": "epl", "home": "C", "away": "D"},
        {"eid": "3", "status": "FT", "kickoff": now + timedelta(hours=2), "ccd": "eng", "scd": "epl", "home": "E", "away": "F"},
        {"eid": "4", "status": "NS", "kickoff": now + timedelta(days=90), "ccd": "eng", "scd": "epl", "home": "G", "away": "H"},
        {"eid": "5", "status": "NS", "kickoff": now + timedelta(minutes=10), "ccd": "fra", "scd": "l1", "home": "I", "away": "J"},
    ]
    out = leagues._window_events(events, now, days=60)
    assert [e["eid"] for e in out["eng/epl"]] == ["1", "2"]   # 59 days in, 90 days out and finished dropped
    assert [e["eid"] for e in out["fra/l1"]] == ["5"]
    assert leagues._window_events([], now) == {}
    assert leagues._window_events(None, now) == {}


def test_worldfeed_window_days_60():
    start = datetime(2026, 9, 30, 0, 0)
    end = start + timedelta(days=60)
    days = worldfeed.window_days(start, end)
    assert len(days) == 61
    assert (days[-1] - days[0]).days == 60


def test_config_defaults():
    import scanner
    assert scanner.CONFIG["COVER_DAYS"] == 60
    assert scanner.CONFIG["APP_WINDOW_HOURS"] == 24.0
    assert scanner.CONFIG["NEWS_HOURS"] == 72.0
    assert 0 < scanner.CONFIG["APP_WINDOW_HOURS"] < scanner.CONFIG["COVER_DAYS"] * 24


def test_scan_workflow_publishes_seven_day_train_window():
    workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "scan.yml").read_text(encoding="utf-8")
    assert 'APP_WINDOW_HOURS: "168"' in workflow



def test_sporty_price_fetch_window_tracks_app_not_model_coverage(monkeypatch):
    import scanner
    monkeypatch.setitem(scanner.CONFIG, "COVER_DAYS", 60)
    monkeypatch.setitem(scanner.CONFIG, "APP_WINDOW_HOURS", 168.0)
    assert scanner.sporty_price_window_hours() == 174.0
    # The model still retains its full 60-day coverage independently.
    assert scanner.CONFIG["COVER_DAYS"] == 60


def test_android_release_tag_is_unique_per_version_code():
    workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "build-app.yml").read_text(encoding="utf-8")
    assert 'TAG="app-v${APP_VERSION_NAME}-build${APP_VERSION_CODE}"' in workflow
    assert 'gh release upload "$TAG"' in workflow and "--clobber" in workflow
    assert 'gh release edit "$TAG"' in workflow


def test_match_research_is_chained_after_team_intelligence():
    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    research = (root / "match-research-worker.yml").read_text(encoding="utf-8")
    team = (root / "team-intelligence.yml").read_text(encoding="utf-8")
    assert 'workflows: ["Team Intelligence refresh"]' in research
    assert 'workflows: ["PlayReport scan (every 30 min)"]' in team
    assert "group: goals-scan" in research and "group: goals-scan" in team



def test_run_parlays_never_substitutes_average_market_prices(monkeypatch):
    from types import SimpleNamespace
    import scanner
    now = datetime(2026, 12, 14, 10, 0)
    row = SimpleNamespace(
        data_ok=True,
        fx={"kickoff": now + timedelta(hours=1), "odds_h": 1.8, "odds_d": 3.5, "odds_a": 4.5,
            "odds_over": 1.9, "odds_under": 1.9},
        sb=None,
        extra=SimpleNamespace(x12=(0.5, 0.25, 0.25)),
        p_model={"O25": 0.7},
    )
    seen = []
    monkeypatch.setattr(scanner.parlay_mod, "candidate_legs",
                        lambda *args: seen.append(args) or [])
    result = scanner.build_run_parlays([row], now, now + timedelta(hours=2), sb_ok=False)
    assert result["legs"] == []
    assert seen == []
    assert result["source"] != "avg market"


def test_run_parlays_can_use_only_real_sportybet_prices_when_feed_is_degraded(monkeypatch):
    from types import SimpleNamespace
    import scanner
    now = datetime(2026, 12, 14, 10, 0)
    verified_prices = {"1X2": (2.0, 3.2, 4.0)}
    row = SimpleNamespace(
        data_ok=True,
        fx={"kickoff": now + timedelta(hours=1)},
        sb=verified_prices,
        extra=SimpleNamespace(x12=(0.5, 0.25, 0.25)),
        p_model={"O25": 0.7},
    )
    seen = []
    monkeypatch.setattr(scanner.parlay_mod, "candidate_legs",
                        lambda fx, x12, p, prices, source: seen.append((prices, source)) or [])
    result = scanner.build_run_parlays([row], now, now + timedelta(hours=2), sb_ok=False)
    assert seen
    assert all(prices is verified_prices for prices, _ in seen)
    assert all(source == "Sportybet verified prices" for _, source in seen)
