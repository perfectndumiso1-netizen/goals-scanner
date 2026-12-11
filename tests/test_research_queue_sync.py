from datetime import datetime, timedelta, timezone

import pytest

from scripts.sync_fixture_queue import prepare_fixtures


def _manifest(now=None):
    now = now or datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    kickoff = datetime(2026, 12, 12, 18, 30, tzinfo=timezone(timedelta(hours=2)))
    fixture_date = kickoff.date().isoformat()
    country, home, away = "South Africa", "Orlando Pirates", "Mamelodi Sundowns"
    fixture_id = f"{fixture_date}|{country}|{home}|{away}"
    return {
        "generated_at": now.isoformat(),
        "coverage_days": 60,
        "count": 1,
        "fixtures": [{
            "fixture_id": fixture_id,
            "fixture_date": fixture_date,
            "kickoff_at": kickoff.isoformat(),
            "country": country,
            "competition": "Premier Soccer League",
            "home_team": home,
            "away_team": away,
            "provider_fixture_id": "12345",
            "fixture_status": "scheduled",
        }],
    }


def test_prepare_fixture_preserves_existing_fixture_id_and_hashes():
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    doc = _manifest(now)
    first = prepare_fixtures(doc, now)
    second = prepare_fixtures(doc, now)
    assert first == second
    assert first[0]["fixture_id"] == "2026-12-12|South Africa|Orlando Pirates|Mamelodi Sundowns"
    assert len(first[0]["input_hash"]) == 64
    assert first[0]["priority"] == 8


def test_prepare_fixture_rejects_identity_mismatch():
    doc = _manifest()
    doc["fixtures"][0]["fixture_id"] = "wrong-id"
    with pytest.raises(ValueError, match="fixture_id"):
        prepare_fixtures(doc, datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc))


def test_prepare_fixture_rejects_stale_manifest():
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    doc = _manifest(now - timedelta(hours=3))
    with pytest.raises(ValueError, match="stale"):
        prepare_fixtures(doc, now)


def test_prepare_fixture_rejects_timezone_missing():
    doc = _manifest()
    doc["fixtures"][0]["kickoff_at"] = "2026-12-12T18:30:00"
    with pytest.raises(ValueError, match="timezone"):
        prepare_fixtures(doc, datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc))


def test_prepare_fixture_rejects_count_mismatch():
    doc = _manifest()
    doc["count"] = 0
    with pytest.raises(ValueError, match="count"):
        prepare_fixtures(doc, datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc))
