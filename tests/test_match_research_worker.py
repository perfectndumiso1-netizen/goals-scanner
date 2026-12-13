from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import match_research_worker as worker


def test_selection_price_maps_only_supported_codes():
    markets = {
        "1X2": (2.1, 3.4, 3.5),
        "BTTS": (1.8, 2.0),
        "OU": {1.5: (1.3, 3.2), 2.5: (1.9, 1.9)},
        "CORN": {8.5: (1.41, 1.8)},
        "CORNH": {4.5: (1.6, 2.1)},
        "CORNA": {3.5: (1.7, 2.0)},
        "CARDS": {3.5: (1.5, 2.2)},
    }
    assert worker._selection_price("H", markets) == 2.1
    assert worker._selection_price("D", markets) == 3.4
    assert worker._selection_price("BTTS", markets) == 1.8
    assert worker._selection_price("O25", markets) == 1.9
    assert worker._selection_price("CO85", markets) == 1.41
    assert worker._selection_price("CHO45", markets) == 1.6
    assert worker._selection_price("CAO35", markets) == 1.7
    assert worker._selection_price("KO35", markets) == 1.5
    assert worker._selection_price("CORRECT_SCORE_1_0", markets) is None
    assert worker._selection_price("H", {"1X2": (2.1, None, 3.5)}) is None
    assert worker._selection_price("O25", {"OU": {2.5: (1.8, None)}}) is None


def test_scanner_context_facts_preserve_freshness_and_subject():
    current = worker._serial_fact({
        "category": "fatigue", "subject": "Home FC",
        "text": "Last match was seven days ago.", "source": "Results archive",
        "retrieved_at": "2026-12-13T19:00:00Z", "effective_at": "2026-12-13T19:00:00Z",
        "confidence": "provider", "verified": False, "stale": False,
    })
    stale = worker._serial_fact({
        "text": "Old injury note", "source": "Old report",
        "retrieved_at": "2026-12-01T00:00:00Z", "confidence": "press", "stale": True,
    })
    assert current["status"] == "current"
    assert current["category"] == "fatigue"
    assert current["subject"] == "Home FC"
    assert stale["status"] == "stale"


def test_selection_labels_are_readable():
    assert worker._selection_label("O25", "Home", "Away") == "Over 2.5 total goals"
    assert worker._selection_label("CO85", "Home", "Away") == "Over 8.5 total corners"
    assert worker._selection_label("CHO45", "Home", "Away") == "Home over 4.5 corners"
    assert worker._selection_label("KO35", "Home", "Away") == "Over 3.5 total bookings"


def test_modelled_options_requires_fresh_price_and_existing_probability():
    detail = {"sels": [
        ["O15", .75, .78, .74, 1.35, 0, 1, .02],
        ["BTTS", .61, .64, .60, 1.60, 0, 1, .02],
        ["O25", .62, .66, .61, 1.70, 0, 1, .02],
    ]}
    normalized = {"OU": {1.5: (1.42, 2.8), 2.5: (1.75, 2.0)}}
    options = worker._modelled_options(detail, normalized, {"min_odds": 1.16, "max_odds": 1.9,
                                                              "bars": {"goals": .7, "btts": .55}, "bars_by_selection": {"O25": .55}})
    assert [x["selection"] for x in options] == ["O25", "O15"]
    assert all(x["price_verified_now"] for x in options)
    assert all(x["sportybet_odds"] in (1.42, 1.75) for x in options)


def test_unavailable_sportybet_feed_forces_no_bet(monkeypatch):
    monkeypatch.setattr(worker, "_news_for", lambda team, country: [])
    monkeypatch.setattr(worker.sporty, "fetch_event_market_catalog",
                        lambda event_id: {"status": "unavailable", "markets": [], "normalized": {}})
    now = datetime.now(ZoneInfo("Africa/Johannesburg"))
    fixture = {"id": "fixture-1", "home": "Home FC", "away": "Away FC", "country": "Test",
               "kickoff": (now + timedelta(hours=3)).isoformat(), "sportybet_event": {"id": "event-1"}}
    result = worker._candidate_report({"fixture": "fixture-1", "sel": "O15", "label": "Over 1.5",
                                       "odds": 1.3, "p": .8, "p_model": .82, "status": "primary"},
                                      fixture, {}, now, {})
    assert result["decision"] == "No Bet"
    assert result["selected_market"] is None
    assert "neither a live SportyBet catalogue nor a recent non-carried scanner price snapshot" in result["decision_reason"]


def test_unmodelled_catalogue_markets_are_listed_not_recommended(monkeypatch):
    monkeypatch.setattr(worker.sporty, "fetch_event_market_catalog", lambda event_id: {
        "status": "ok", "retrieved_at": "2026-12-13T12:00:00+00:00",
        "markets": [{"id": "999", "name": "Correct score", "specifier": "",
                     "outcomes": [{"name": "1-0", "odds": 6.0}]}],
        "normalized": {},
    })
    monkeypatch.setattr(worker, "_news_for", lambda team, country: [])
    now = datetime.now(ZoneInfo("Africa/Johannesburg"))
    fixture = {"id": "fixture-2", "home": "Home FC", "away": "Away FC", "country": "Test",
               "kickoff": (now + timedelta(hours=3)).isoformat(), "sportybet_event": {"id": "event-2"}}
    detail = {"sels": [["O15", .8, .82, .78, 1.3, 0, 1, .02]], "context": {"facts": []}}
    result = worker._candidate_report({"fixture": "fixture-2", "sel": "O15", "label": "Over 1.5",
                                       "odds": 1.3, "p": .8, "p_model": .82, "status": "primary"},
                                      fixture, detail, now, {})
    assert result["decision"] == "No Bet"
    assert result["available_markets"][0]["name"] == "Correct score"
    assert result["selected_market"] is None
    assert "validated probability" in result["decision_reason"]


def test_stale_scanner_publication_produces_no_research(tmp_path):
    app = tmp_path / "data" / "app"
    app.mkdir(parents=True)
    (app / "latest.json").write_text('{"meta":{"generated":"2020-01-01 00:00"},"fixtures":[],"shortlist":{}}')
    now = datetime(2026, 12, 13, 12, 0, tzinfo=ZoneInfo("Africa/Johannesburg"))
    result = worker.build_report(tmp_path, now)
    assert result["status"] == "stale_scan"
    assert result["matches"] == []

def test_stale_context_fact_cannot_promote_strong_candidate(monkeypatch):
    monkeypatch.setattr(worker.sporty, "fetch_event_market_catalog", lambda event_id: {
        "status": "ok", "retrieved_at": "2026-12-13T12:00:00+00:00", "markets": [],
        "normalized": {"OU": {1.5: (1.5, 2.4)}},
    })
    monkeypatch.setattr(worker, "_news_for", lambda team, country: [])
    now = datetime.now(ZoneInfo("Africa/Johannesburg"))
    fixture = {"id": "fixture-3", "home": "Home FC", "away": "Away FC", "country": "Test",
               "kickoff": (now + timedelta(hours=3)).isoformat(), "q": "High",
               "sportybet_event": {"id": "event-3"}}
    detail = {"sels": [["O15", .8, .82, .78, 1.3, 0, 1, .02]],
              "context": {"facts": [{"text": "Old injury report", "source": "Old source",
                                     "url": "https://example.com/old", "retrieved_at": "2026-01-01T00:00:00Z",
                                     "confidence": "press", "status": "stale"}]}}
    result = worker._candidate_report({"fixture": "fixture-3", "sel": "O15", "label": "Over 1.5",
                                       "odds": 1.3, "p": .8, "p_model": .82, "status": "primary",
                                       "support": ["Strong recent goals sample"]},
                                      fixture, detail, now, {})
    assert result["decision"] == "Watchlist"
    assert result["fresh_evidence_count"] == 0

def test_degraded_sportybet_uses_recent_scanner_snapshot_as_watchlist(monkeypatch):
    monkeypatch.setattr(worker.sporty, "fetch_event_market_catalog",
                        lambda event_id: (_ for _ in ()).throw(AssertionError("degraded feed must not be hammered")))
    now = datetime.now(ZoneInfo("Africa/Johannesburg"))
    checked = now.astimezone(__import__("datetime").timezone.utc).isoformat()
    monkeypatch.setattr(worker, "_news_for", lambda team, country: [{
        "text": f"{team} team update", "source": "Local sports desk", "url": f"https://example.com/{team.replace(' ', '-')}-news",
        "published_at": checked, "checked_at": checked, "confidence": "press",
        "verified": False, "status": "reported",
    }])
    snapshot_at = now - timedelta(minutes=8)
    fixture = {"id": "fixture-snapshot", "home": "Home FC", "away": "Away FC", "country": "Test",
               "kickoff": (now + timedelta(hours=2)).isoformat(), "priced": True, "odds_asof": None,
               "q": "High", "sportybet_event": {"id": "event-snapshot"}}
    detail = {
        "analysis_asof": snapshot_at.isoformat(),
        "sportybet": {"OU": {"1.5": [1.5, 2.4]}, "1X2": [2.1, 3.2, 3.7]},
        "sels": [["O15", .8, .82, .78, 1.3, 0, 1, .02]],
        "context": {"facts": []}, "quality": {"overall": "High"},
    }
    result = worker._candidate_report({"fixture": fixture["id"], "sel": "O15", "label": "Over 1.5 goals",
                                       "odds": 1.3, "p": .8, "p_model": .82, "status": "primary",
                                       "support": ["Recent goal sample supports the line"]},
                                      fixture, detail, now, {"min_odds": 1.16, "max_odds": 1.9,
                                      "bars": {"goals": .7}}, allow_refresh=False)
    assert result["decision"] == "Watchlist"
    assert result["selected_market"]["selection"] == "O15"
    assert result["selected_market"]["price_verified_now"] is False
    assert result["selected_market"]["price_source"] == "scanner_snapshot"
    assert result["market_feed_status"] == "snapshot_fallback"
    assert result["market_catalogue_complete"] is False
    assert result["price_age_minutes"] == 8.0
    assert result["available_market_count"] == 2
    assert len(result["findings"]) == 2
    assert "not rechecked by this worker" in result["catalogue_note"]


def test_stale_scanner_snapshot_is_rejected_but_news_is_still_researched(monkeypatch):
    monkeypatch.setattr(worker.sporty, "fetch_event_market_catalog",
                        lambda event_id: (_ for _ in ()).throw(AssertionError("degraded feed must not be queried")))
    now = datetime.now(ZoneInfo("Africa/Johannesburg"))
    checked = now.astimezone(__import__("datetime").timezone.utc).isoformat()
    monkeypatch.setattr(worker, "_news_for", lambda team, country: [{
        "text": "Team news update", "source": "Sports desk", "url": "https://example.com/report",
        "published_at": checked, "checked_at": checked, "confidence": "press",
        "verified": False, "status": "reported",
    }])
    fixture = {"id": "fixture-stale", "home": "Home FC", "away": "Away FC", "country": "Test",
               "kickoff": (now + timedelta(hours=2)).isoformat(), "priced": True, "odds_asof": None,
               "sportybet_event": {"id": "event-stale"}}
    detail = {"analysis_asof": (now - timedelta(minutes=45)).isoformat(),
              "sportybet": {"OU": {"1.5": [1.5, 2.4]}},
              "sels": [["O15", .8, .82, .78, 1.3, 0, 1, .02]], "context": {"facts": []}}
    result = worker._candidate_report({"fixture": fixture["id"], "sel": "O15", "p": .8, "p_model": .82},
                                      fixture, detail, now, {"min_odds": 1.16, "max_odds": 1.9,
                                      "bars": {"goals": .7}}, allow_refresh=False)
    assert result["decision"] == "No Bet"
    assert result["selected_market"] is None
    assert result["market_feed_status"] == "skipped_degraded"
    assert result["findings"]
    assert result["price_source"] == "unavailable"
