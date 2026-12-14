import json

import sporty


def test_sportybet_19411_triggers_cooldown_and_stops_followup_requests(monkeypatch):
    calls = []
    monkeypatch.setattr(sporty, "_modes", lambda: ["curl"])
    monkeypatch.setattr(sporty, "_fetch", lambda url, mode: (calls.append(url) or (200, json.dumps({
        "bizCode": 19411, "message": "Rate limit exceeded", "data": {}
    }))))
    monkeypatch.setattr(sporty.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(sporty, "_RATE_LIMIT_UNTIL", 0.0)
    monkeypatch.setattr(sporty, "_LAST_REQUEST_AT", 0.0)
    monkeypatch.setattr(sporty, "_LAST_EVENT_REQUEST_AT", 0.0)
    monkeypatch.setattr(sporty, "_LAST_ERROR", "")

    assert sporty._get("https://example.test/event?eventId=one") is None
    assert sporty.is_rate_limited()
    assert sporty.last_error() == "rate_limited"

    # A second request is suppressed locally; it is not sent through another transport.
    assert sporty._get("https://example.test/event?eventId=two") is None
    assert len(calls) == 1
    assert sporty.fetch_event_market_catalog("event-three")["status"] == "rate_limited"
    assert len(calls) == 1


def test_sportybet_event_catalog_reports_provider_cooldown(monkeypatch):
    monkeypatch.setattr(sporty, "_RATE_LIMIT_UNTIL", 10**12)
    monkeypatch.setattr(sporty, "_LAST_ERROR", "rate_limited")
    result = sporty.fetch_event_market_catalog("event-cooldown")
    assert result["status"] == "rate_limited"
    assert result["retry_after_seconds"] > 0



def test_upcoming_feed_stops_paging_after_requested_horizon(monkeypatch):
    now = 1_800_000_000.0
    monkeypatch.setattr(sporty.time, "time", lambda: now)
    calls = []

    def page(url):
        calls.append(url)
        if "pageNum=1" in url:
            kickoff = now + 3600
            event_id = "inside-window"
        elif "pageNum=2" in url:
            kickoff = now + 72 * 3600
            event_id = "outside-window"
        else:
            raise AssertionError("SportyBet should not request pages after the horizon is passed")
        return {"tournaments": [{
            "categoryName": "Test Country",
            "name": "Test League",
            "events": [{
                "eventId": event_id,
                "estimateStartTime": int(kickoff * 1000),
                "homeTeamName": "Home",
                "awayTeamName": "Away",
                "markets": [],
            }],
        }]}

    monkeypatch.setattr(sporty, "_get", page)
    monkeypatch.setattr(sporty, "_parse_markets", lambda markets: {})
    events = sporty.fetch_upcoming(24)
    assert [event["id"] for event in events] == ["inside-window"]
    assert len(calls) == 2
    assert "pageNum=2" in calls[-1]
