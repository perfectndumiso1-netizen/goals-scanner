"""The app's actionable selection board must contain only real Sportybet prices."""
import appdata


def test_bookmaker_priced_removes_missing_invalid_and_reference_only_prices():
    rows = [
        {"sel": "H", "odds": 1.95},
        {"sel": "D", "odds": None},
        {"sel": "A", "odds": 1.0},
        {"sel": "O15", "odds": "2.10"},
        {"sel": "BTTS", "odds": float("nan")},
        {"sel": "CO85"},
        {"sel": "KO35", "odds": "not-a-price"},
    ]
    assert [row["sel"] for row in appdata._bookmaker_priced(rows)] == ["H", "O15"]


def test_recommended_selections_applies_team_goal_gate_after_price_gate():
    rows = [
        {"sel": "H", "odds": 2.0},
        {"sel": "HO05", "odds": 1.5},
        {"sel": "O15", "odds": None},
    ]
    result = appdata._recommended_selections(None, rows, lambda _row, sel: sel != "HO05")
    assert [row["sel"] for row in result] == ["H"]


def test_app_publishes_only_actionable_selections_and_board_prices():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "appdata.py").read_text(encoding="utf-8")
    assert '"sels": [[d["sel"]' in source
    assert 'for d in recommended_sels]' in source
    assert '"bo": _board(recommended_sels)' in source
    assert '"audit_sels": [[d["sel"]' in source


def test_train_cards_do_not_show_combined_odds_without_a_ticket():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "android/app/src/main/assets/www/trains.js").read_text(encoding="utf-8")
    assert "Partial odds are hidden" in source
    assert "Number(t.final_odds || t.odds).toFixed(2)" in source
    assert "Number(tr.odds || 1).toFixed(2)" not in source
