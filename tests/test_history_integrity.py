from __future__ import annotations

from datetime import datetime

import pandas as pd

import scanner


def test_result_pool_rejects_bad_scores_missing_teams_and_future_rows():
    rows = pd.DataFrame([
        {"country": "Scotland", "date": "2026-12-10", "home": "Dundee", "away": "Aberdeen", "hg": 2, "ag": 1},
        {"country": "Scotland", "date": "2026-12-10", "home": "Hearts", "away": "Hibs", "hg": 1.5, "ag": 0},
        {"country": "Scotland", "date": "2026-12-10", "home": "Celtic", "away": "Rangers", "hg": -1, "ag": 0},
        {"country": "Scotland", "date": "2026-12-12", "home": "Motherwell", "away": "Kilmarnock", "hg": 1, "ag": 0},
        {"country": "Scotland", "date": "2026-12-10", "home": "", "away": "St Mirren", "hg": 1, "ag": 1},
        {"country": "Scotland", "date": "not-a-date", "home": "Ross County", "away": "Dundee Utd", "hg": 0, "ag": 0},
    ])

    clean = scanner.validate_result_pool(rows, datetime(2026, 12, 11, 5, 0))

    assert len(clean) == 1
    assert clean.iloc[0]["home"] == "Dundee"
    assert clean.iloc[0]["hg"] == 2


def test_duplicate_aliases_with_same_score_keep_one_row():
    rows = pd.DataFrame([
        {"country": "Scotland", "date": pd.Timestamp("2026-12-10"), "home": "Dundee Utd", "away": "Aberdeen", "hg": 2, "ag": 1, "source": "domestic"},
        {"country": "Scotland", "date": pd.Timestamp("2026-12-10"), "home": "Dundee United", "away": "Aberdeen", "hg": 2, "ag": 1, "source": "archive"},
    ])

    clean = scanner.dedupe_results(rows)

    assert len(clean) == 1
    assert clean.iloc[0]["source"] == "domestic"


def test_conflicting_final_scores_are_excluded_not_double_counted(caplog):
    rows = pd.DataFrame([
        {"country": "Spain", "date": pd.Timestamp("2026-12-07"), "home": "Sevilla", "away": "Malaga", "hg": 6, "ag": 1, "source": "football-data"},
        {"country": "Spain", "date": pd.Timestamp("2026-12-07"), "home": "Sevilla FC", "away": "Málaga", "hg": 5, "ag": 1, "source": "football-data"},
    ])

    clean = scanner.dedupe_results(rows)

    assert clean.empty
    assert "conflicting final scores" in caplog.text


def test_cross_source_conflict_uses_preferred_domestic_feed():
    rows = pd.DataFrame([
        {"country": "Spain", "date": pd.Timestamp("2026-12-07"), "home": "Sevilla", "away": "Malaga", "hg": 6, "ag": 1, "source": "football-data"},
        {"country": "Spain", "date": pd.Timestamp("2026-12-07"), "home": "Sevilla FC", "away": "Málaga", "hg": 5, "ag": 1, "source": "livescore-archive"},
    ])

    clean = scanner.dedupe_results(rows)

    assert len(clean) == 1
    assert clean.iloc[0]["hg"] == 6
    assert clean.iloc[0]["source"] == "football-data"
