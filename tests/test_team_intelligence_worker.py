import json

import pytest

from team_intelligence_worker import load_allowed_leagues, validate_insights


def _write_payload(tmp_path, *, points=48, leaders=True):
    table = [
        {"team": "Barcelona", "pos": 1, "p": 17, "w": 15, "d": 3, "l": 0,
         "gd": 35, "pts": 48, "form": "WWWWW"},
        {"team": "Real Madrid", "pos": 2, "p": 17, "w": 13, "d": 3, "l": 1,
         "gd": 24, "pts": 42, "form": "WWDWW"},
        {"team": "Villarreal", "pos": 3, "p": 17, "w": 12, "d": 2, "l": 3,
         "gd": 18, "pts": 38, "form": "WDWWW"},
    ]
    (tmp_path / "spain__laliga.json").write_text(
        json.dumps({"table": table}), encoding="utf-8"
    )
    leader_rows = [
        {key: value for key, value in row.items()}
        for row in table
    ] if leaders else []
    if leader_rows:
        leader_rows[0]["pts"] = points
    (tmp_path / "insights.json").write_text(
        json.dumps({
            "generated": "2026-12-13 10:00",
            "league_count": 1 if leaders else 0,
            "leader_count": len(leader_rows),
            "leaders": ([{
                "slug": "spain__laliga.json",
                "country": "Spain",
                "league": "LaLiga",
                "teams": leader_rows,
            }] if leaders else []),
        }),
        encoding="utf-8",
    )


def test_validates_leaders_against_same_league_table(tmp_path):
    _write_payload(tmp_path, points=48)
    result = validate_insights(tmp_path, expected_files=1, allowed_competitions=1)
    assert result["status"] == "validated"
    assert result["league_count"] == 1
    assert result["leader_rows_checked"] == 3


def test_rejects_leader_statistics_that_disagree_with_table(tmp_path):
    _write_payload(tmp_path, points=15)
    with pytest.raises(RuntimeError, match="mismatched pts"):
        validate_insights(tmp_path, expected_files=1, allowed_competitions=1)


def test_rejects_empty_team_intelligence_payload(tmp_path):
    _write_payload(tmp_path, leaders=False)
    with pytest.raises(RuntimeError, match="no verified league leaders"):
        validate_insights(tmp_path, expected_files=1, allowed_competitions=1)


def test_rejects_leader_positions_that_disagree_with_table(tmp_path):
    _write_payload(tmp_path)
    payload = json.loads((tmp_path / "insights.json").read_text(encoding="utf-8"))
    payload["leaders"][0]["teams"][1]["pos"] = 4
    (tmp_path / "insights.json").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(RuntimeError, match="mismatched pos"):
        validate_insights(tmp_path, expected_files=1, allowed_competitions=1)

def test_loads_only_named_competitions_from_existing_app_index(tmp_path):
    index = tmp_path / "index.json"
    index.write_text(json.dumps({
        "leagues": [
            {"country": "Spain", "league": "LaLiga"},
            {"country": "England", "league": "Premier League"},
            {"country": "", "league": "Invalid"},
        ]
    }), encoding="utf-8")
    assert load_allowed_leagues(index) == {
        ("Spain", "LaLiga"),
        ("England", "Premier League"),
    }


def test_rejects_missing_or_empty_published_league_index(tmp_path):
    with pytest.raises(RuntimeError, match="missing"):
        load_allowed_leagues(tmp_path / "missing.json")
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"leagues": []}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="empty or malformed"):
        load_allowed_leagues(empty)

def test_loads_only_published_fixtures_with_known_stage_identity(tmp_path):
    from team_intelligence_worker import load_upcoming_fixtures
    stages = tmp_path / "stages"
    stages.mkdir()
    (stages / "england__premier-league.json").write_text(
        json.dumps({"key": "england/premier-league"}), encoding="utf-8"
    )
    fixtures = tmp_path / "fixtures.json"
    fixtures.write_text(json.dumps({"fixtures": [
        {"ko": "2026-12-15 18:00", "home": "A", "away": "B",
         "league": "Premier League", "country": "England",
         "slug": "england__premier-league.json", "eid": "123"},
        {"ko": "not-a-date", "home": "C", "away": "D",
         "league": "Unknown", "country": "Nowhere", "slug": "missing.json"},
    ]}), encoding="utf-8")
    rows = load_upcoming_fixtures(fixtures, stages)
    assert len(rows) == 1
    assert rows[0]["status"] == "NS"
    assert rows[0]["ccd"] == "england"
    assert rows[0]["scd"] == "premier-league"
    assert rows[0]["home"] == "A" and rows[0]["away"] == "B"
