from __future__ import annotations

import verify
import policy


def test_published_probability_matches_market_anchor_and_ev_uses_published_value():
    # Values from the supplied Elche v Sevilla report: 82.1% raw model, 74.8% de-vigged market.
    published = round(policy.publish_p(0.821, 0.748), 3)
    assert published == 0.766

    row = ["O15", published, 0.821, 0.748, 1.31, 1, 7.3, round(published * 1.31 - 1, 3)]
    assert verify.selection_integrity_errors({"sels": [row]}) == []


def test_verifier_rejects_ev_calculated_from_raw_model_probability():
    published = round(policy.publish_p(0.821, 0.748), 3)
    wrong_ev = round(0.821 * 1.31 - 1, 3)
    row = ["O15", published, 0.821, 0.748, 1.31, 1, 7.3, wrong_ev]

    errors = verify.selection_integrity_errors({"sels": [row]})

    assert any("EV does not use its published probability" in e for e in errors)


def test_verifier_rejects_published_probability_that_does_not_match_policy():
    row = ["O15", 0.821, 0.821, 0.748, 1.31, 1, 7.3, round(0.821 * 1.31 - 1, 3)]

    errors = verify.selection_integrity_errors({"sels": [row]})

    assert any("published probability does not match" in e for e in errors)


def test_ev_check_allows_expected_export_rounding_on_long_prices():
    model_exact, market_exact, odds_exact = 0.2344, 0.2012, 13.374
    published_exact = policy.publish_p(model_exact, market_exact)
    row = ["O35", round(published_exact, 3), round(model_exact, 3), round(market_exact, 3),
           round(odds_exact, 2), 0, 3.3, round(published_exact * odds_exact - 1, 3)]

    assert verify.selection_integrity_errors({"sels": [row]}) == []
