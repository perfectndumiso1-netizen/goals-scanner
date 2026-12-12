#!/usr/bin/env python3
"""Offline, chronological challenger study: test shots-on-target features without changing production.

Run: python backtest/challenger_study.py
Outputs: backtest/CHALLENGER_RESULTS.md and backtest/challenger_predictions.csv

All features for a fixture are computed strictly from earlier calendar dates. The candidate only
uses historical shots-on-target rates as a bounded multiplier on the existing goal-model lambdas.
No bookmaker prices enter candidate probabilities. This is a research gate, not a production model.
"""
from __future__ import annotations

import sys
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Load the sibling script by file path. Running this file directly puts its
# directory first on sys.path, where backtest.py shadows the "backtest" package name.
import importlib.util  # noqa: E402
_BACKTEST_PATH = ROOT / "backtest" / "backtest.py"
_SPEC = importlib.util.spec_from_file_location("goals_scanner_backtest", _BACKTEST_PATH)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError(f"Cannot load backtest engine from {_BACKTEST_PATH}")
_BACKTEST = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _BACKTEST
_SPEC.loader.exec_module(_BACKTEST)
EVAL_START = _BACKTEST.EVAL_START
TRAIN_END = _BACKTEST.TRAIN_END
load_all = _BACKTEST.load_all
run_model = _BACKTEST.run_model
score_matrix = _BACKTEST.score_matrix
probs_from_matrix = _BACKTEST.probs_from_matrix
logloss = _BACKTEST.logloss
brier = _BACKTEST.brier
calibration_table = _BACKTEST.calibration_table

HL = 150.0
STRENGTH_K = 40.0
VENUE_K = 40.0
MAX_N = 60
MAX_DAYS = 400
SHRINK_K = 40.0
RHO = -0.05
MIN_SOT_COVERAGE = 0.60
WEIGHTS = (0.10, 0.20, 0.30)
OUT_MD = ROOT / "backtest" / "CHALLENGER_RESULTS.md"
OUT_CSV = ROOT / "backtest" / "challenger_predictions.csv"


def _weighted_ratio(records, day, venue, league_mean, half_life=HL):
    """Return shrunk attack and concession ratios, with venue-specific shrinkage."""
    if not records:
        return None
    selected = [r for r in records[-MAX_N:] if r[0] >= day - MAX_DAYS]
    if not selected:
        return None
    vals = []
    venue_vals = []
    for d, v, made, allowed in selected:
        w = 0.5 ** ((day - d) / half_life)
        row = (w, made / max(league_mean[0], 0.1), allowed / max(league_mean[1], 0.1))
        vals.append(row)
        if v == venue:
            venue_vals.append(row)

    def avg(rows):
        sw = sum(x[0] for x in rows)
        if sw <= 0:
            return 1.0, 1.0, 0.0
        return (sum(w*a for w, a, _ in rows)/sw,
                sum(w*d for w, _, d in rows)/sw, sw)

    aa, dd, sw = avg(vals)
    if venue_vals:
        va, vd, vsw = avg(venue_vals)
        share = vsw / (vsw + VENUE_K)
        aa, dd = share*va + (1-share)*aa, share*vd + (1-share)*dd
    shrink = sw / (sw + SHRINK_K)
    return 1 + shrink*(aa-1), 1 + shrink*(dd-1)


def add_shot_features(df):
    """Create pre-match SOT multipliers; same-day matches never enter one another's features."""
    n = len(df)
    out_h = np.full(n, np.nan)
    out_a = np.full(n, np.nan)
    ords = df["ord"].to_numpy()
    divs = df["div"].to_numpy()
    countries = df["country"].to_numpy()
    homes = df["home"].to_numpy()
    aways = df["away"].to_numpy()
    hst = pd.to_numeric(df["hst"], errors="coerce").to_numpy()
    ast = pd.to_numeric(df["ast"], errors="coerce").to_numpy()
    histories = defaultdict(list)  # (country, team) -> (ordinal, venue, SOT for, SOT against)
    league_hist = defaultdict(list)  # div -> (ordinal, home SOT, away SOT)

    i = 0
    while i < n:
        day = ords[i]
        j = i
        while j < n and ords[j] == day:
            j += 1
        for k in range(i, j):
            if not (np.isfinite(hst[k]) and np.isfinite(ast[k])):
                continue
            lh = [(x,y) for d,x,y in league_hist[divs[k]] if d >= day-MAX_DAYS]
            if len(lh) < 30:
                continue
            mean_h = float(np.mean([x for x,_ in lh]))
            mean_a = float(np.mean([y for _,y in lh]))
            # Venue-aware league means; away attack and home concession use away SOT baseline.
            H = _weighted_ratio(histories[(countries[k], homes[k])], day, 1, (mean_h, mean_a))
            A = _weighted_ratio(histories[(countries[k], aways[k])], day, 0, (mean_a, mean_h))
            if H and A:
                out_h[k] = math.sqrt(max(0.25, H[0] * A[1]))
                out_a[k] = math.sqrt(max(0.25, A[0] * H[1]))
        # Append only after all same-day predictions have been calculated.
        for k in range(i, j):
            if not (np.isfinite(hst[k]) and np.isfinite(ast[k])):
                continue
            histories[(countries[k], homes[k])].append((day, 1, hst[k], ast[k]))
            histories[(countries[k], aways[k])].append((day, 0, ast[k], hst[k]))
            league_hist[divs[k]].append((day, hst[k], ast[k]))
        i = j
    return out_h, out_a


def metrics(p, y):
    valid = np.isfinite(p) & np.isfinite(y)
    if valid.sum() == 0:
        return {"n": 0, "brier": np.nan, "logloss": np.nan, "pred": np.nan, "actual": np.nan}
    return {"n": int(valid.sum()), "brier": brier(p[valid], y[valid]),
            "logloss": logloss(p[valid], y[valid]), "pred": float(np.mean(p[valid])),
            "actual": float(np.mean(y[valid]))}


def main():
    print("Loading chronological match archive...", flush=True)
    df = load_all()
    required = {"hst", "ast"}
    if not required.issubset(df.columns):
        raise SystemExit("SOT columns missing from backtest loader")
    coverage = float(df[["hst", "ast"]].notna().all(axis=1).mean())
    print(f"Loaded {len(df):,} matches; two-sided SOT coverage {coverage:.1%}", flush=True)

    # Existing goals-only engine: production parameter family, unchanged.
    base = run_model(df, HL=HL, K=STRENGTH_K, KV=VENUE_K, max_n=MAX_N, max_days=MAX_DAYS)
    sot_h, sot_a = add_shot_features(df)
    base["sot_h_mult"], base["sot_a_mult"] = sot_h, sot_a
    base["sot_ready"] = np.isfinite(sot_h) & np.isfinite(sot_a)
    valid = base["lh"].notna()
    rows = []
    for weight in WEIGHTS:
        candidate = base.copy()
        ready = valid & candidate["sot_ready"]
        # Bounded multiplicative adjustment; no feature can move either lambda by more than 20%.
        mh = np.clip(candidate["sot_h_mult"].fillna(1).to_numpy(), 0.80, 1.20)
        ma = np.clip(candidate["sot_a_mult"].fillna(1).to_numpy(), 0.80, 1.20)
        lh = candidate["lh"].to_numpy() * np.where(ready, (1-weight) + weight*mh, 1.0)
        la = candidate["la"].to_numpy() * np.where(ready, (1-weight) + weight*ma, 1.0)
        probs = probs_from_matrix(score_matrix(lh[valid], la[valid], RHO))
        for market, ycol in (("O15","y15"),("O25","y25"),("BTTS","ybtts")):
            p = np.full(len(base), np.nan)
            p[valid] = probs[market]
            candidate[f"base_{market}"] = np.nan
            # score baseline and challenger on exactly the same rows
            bprobs = probs_from_matrix(score_matrix(base.loc[valid,"lh"].to_numpy(),
                                                      base.loc[valid,"la"].to_numpy(), RHO))[market]
            b = np.full(len(base), np.nan); b[valid] = bprobs
            test = (base["date"] > TRAIN_END) & base["date"].ge(EVAL_START)
            same = test.to_numpy() & np.isfinite(p) & np.isfinite(b)
            y = base[ycol].to_numpy(dtype=float)
            bm, cm = metrics(b[same], y[same]), metrics(p[same], y[same])
            rows.append({"weight":weight,"market":market,"test_n":cm["n"],
                         "base_brier":bm["brier"],"candidate_brier":cm["brier"],
                         "delta_brier":cm["brier"]-bm["brier"],
                         "base_logloss":bm["logloss"],"candidate_logloss":cm["logloss"],
                         "delta_logloss":cm["logloss"]-bm["logloss"],
                         "base_predicted":bm["pred"],"candidate_predicted":cm["pred"],
                         "actual":cm["actual"],"feature_coverage":float(ready[test].mean()) if test.any() else 0})
            base[f"candidate_{weight}_{market}"] = p

    result = pd.DataFrame(rows)
    lines = [
        "# Shots-on-target challenger study",
        "",
        f"Generated from {len(df):,} archived matches. Two-sided SOT coverage: {coverage:.1%}.",
        f"Chronological training period ends {TRAIN_END.date()}; held-out evaluation is strictly after that date.",
        "The candidate uses only prior-day SOT history, league-normalised, time-decayed, shrunk and bounded to ±20%.",
        "No bookmaker prices enter candidate probabilities. Production model and live publication are unchanged.",
        "",
        "## Held-out results",
        "",
        result.to_markdown(index=False, floatfmt=".4f"),
        "",
        "## Interpretation gate",
        "",
        "- Lower Brier and log-loss are better.",
        "- A candidate is not eligible for production unless both metrics improve on the same held-out fixtures,",
        "  the result is stable across seasons and competition tiers, and date-clustered confidence intervals support it.",
        "- This study is exploratory: weights are compared on the held-out set, so selecting the best weight here",
        "  would overfit. A winning weight must be selected on training data and then evaluated on a new untouched period.",
        "- No ROI claim is made by this study; closing-line value and matched bookmaker prices require a separate",
        "  price-history dataset.",
        "",
        "## Data limitations",
        "",
        "- SOT availability varies by league and season; coverage is reported rather than silently imputing missing values.",
        "- The candidate is evaluated on the common set of fixtures where the base model and target results exist.",
        "- This is a challenger experiment only. It does not alter scanner.py, policy.py, thresholds or publication.",
    ]
    OUT_MD.write_text("\n".join(lines)+"\n", encoding="utf-8")
    keep = ["date","country","div","home","away","hg","ag","lh","la","hst","ast","sot_h_mult","sot_a_mult","sot_ready"]
    base[keep + [c for c in base if c.startswith("candidate_")]].to_csv(OUT_CSV,index=False)
    print(OUT_MD)
    print(result.to_string(index=False))
    print(f"Feature coverage on held-out set: {base.loc[base.date > TRAIN_END,'sot_ready'].mean():.1%}")


if __name__ == "__main__":
    main()
