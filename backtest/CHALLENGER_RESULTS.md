# Shots-on-target challenger study

Generated from 55,090 archived matches. Two-sided SOT coverage: 57.7%.
Chronological training period ends 2025-06-30; held-out evaluation is strictly after that date.
The candidate uses only prior-day SOT history, league-normalised, time-decayed, shrunk and bounded to ±20%.
No bookmaker prices enter candidate probabilities. Production model and live publication are unchanged.

## Held-out results

|   weight | market   |   test_n |   base_brier |   candidate_brier |   delta_brier |   base_logloss |   candidate_logloss |   delta_logloss |   base_predicted |   candidate_predicted |   actual |   feature_coverage |
|---------:|:---------|---------:|-------------:|------------------:|--------------:|---------------:|--------------------:|----------------:|-----------------:|----------------------:|---------:|-------------------:|
|   0.1000 | O15      |    17380 |       0.1753 |            0.1753 |       -0.0000 |         0.5337 |              0.5336 |         -0.0001 |           0.7589 |                0.7590 |   0.7684 |             0.5777 |
|   0.1000 | O25      |    17380 |       0.2439 |            0.2438 |       -0.0000 |         0.6807 |              0.6807 |         -0.0001 |           0.5130 |                0.5131 |   0.5337 |             0.5777 |
|   0.1000 | BTTS     |    17380 |       0.2450 |            0.2450 |       -0.0000 |         0.6830 |              0.6830 |         -0.0000 |           0.5498 |                0.5499 |   0.5538 |             0.5777 |
|   0.2000 | O15      |    17380 |       0.1753 |            0.1753 |       -0.0000 |         0.5337 |              0.5336 |         -0.0001 |           0.7589 |                0.7591 |   0.7684 |             0.5777 |
|   0.2000 | O25      |    17380 |       0.2439 |            0.2438 |       -0.0001 |         0.6807 |              0.6806 |         -0.0002 |           0.5130 |                0.5132 |   0.5337 |             0.5777 |
|   0.2000 | BTTS     |    17380 |       0.2450 |            0.2449 |       -0.0000 |         0.6830 |              0.6829 |         -0.0001 |           0.5498 |                0.5500 |   0.5538 |             0.5777 |
|   0.3000 | O15      |    17380 |       0.1753 |            0.1752 |       -0.0001 |         0.5337 |              0.5335 |         -0.0002 |           0.7589 |                0.7591 |   0.7684 |             0.5777 |
|   0.3000 | O25      |    17380 |       0.2439 |            0.2438 |       -0.0001 |         0.6807 |              0.6805 |         -0.0003 |           0.5130 |                0.5133 |   0.5337 |             0.5777 |
|   0.3000 | BTTS     |    17380 |       0.2450 |            0.2449 |       -0.0001 |         0.6830 |              0.6829 |         -0.0001 |           0.5498 |                0.5501 |   0.5538 |             0.5777 |

## Interpretation gate

- Lower Brier and log-loss are better.
- A candidate is not eligible for production unless both metrics improve on the same held-out fixtures,
  the result is stable across seasons and competition tiers, and date-clustered confidence intervals support it.
- This study is exploratory: weights are compared on the held-out set, so selecting the best weight here
  would overfit. A winning weight must be selected on training data and then evaluated on a new untouched period.
- No ROI claim is made by this study; closing-line value and matched bookmaker prices require a separate
  price-history dataset.

## Data limitations

- SOT availability varies by league and season; coverage is reported rather than silently imputing missing values.
- The candidate is evaluated on the common set of fixtures where the base model and target results exist.
- This is a challenger experiment only. It does not alter scanner.py, policy.py, thresholds or publication.
