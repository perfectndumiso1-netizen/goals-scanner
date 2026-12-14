#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mr 2 Odds scanner (v4)
==================
Automated football scanner, three times a day (07:00 / 12:00 / 17:00 SAST):
  * goals shortlists  – Over 1.5, Over 2.5, Both Teams To Score (backtested, calibrated model v2)
  * extra markets     – 1X2, corners and cards (markets.py, backtested); double chance and team goals are still
                        computed internally but no longer offered anywhere (policy.py, 2026-10-17)
  * Sportybet prices  – real prices for the user's bookmaker (sporty.py), value check vs fair price
  * parlays           – 3 per run inside the 2.70-3.50 odds band, built from priced legs only (parlays.py),
                        recorded in data/parlays.csv and auto-graded
  * delivery          – Markdown + CSV in the repo, PDF report + PDF parlay dossier on Telegram

Data source: football-data.co.uk (free, no API key)
  * fixtures.csv / new_league_fixtures.csv -> upcoming matches (+ market odds where published)
  * season result files                    -> team form, goals, xG / shots where available

Outputs (relative to the repo root):
  reports/YYYY-MM-DD.md          full report (latest run of the day; earlier runs are overwritten)
  reports/YYYY-MM-DD-parlays.md  parlay dossier: full stats + headlines for every parlay match
  reports/YYYY-MM-DD.csv         every scanned match with every computed number
  reports/latest.md              copy of the newest report
  reports/pdf/                   PDF versions (not committed; sent to Telegram)
  data/tracker.csv               shortlist picks, auto-settled once results arrive
  data/parlays.csv               parlay ledger, auto-graded
  README.md                      the block between <!-- SCAN:START --> and <!-- SCAN:END --> is refreshed

Optional: a Telegram push if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set in the environment.

Everything tunable lives in CONFIG below (most values can also be overridden with env vars).
"""
from __future__ import annotations

import html
import hashlib
import io
import json
import logging
import math
import os
import re
import shutil
import tempfile
import traceback
import time
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

import markets
import policy
import quality
import research as research_mod
import calibration as calib
import news as news_mod
import parlays as parlay_mod
import sporty
import livescore
import trends as trends_mod
import squads as squads_mod
import worldfeed
import appdata
import verify
import feed_health
import monitoring
import publication
import safe as safe_mod
import accas as acca_mod
import shortlist as shortlist_mod
import facebook_post as facebook_mod
from facebook_captions import reel_caption as facebook_reel_caption
import history as history_mod
import teamstats

try:
    import pdfgen
except Exception:  # noqa: BLE001 - reportlab missing: Markdown/Telegram text still work
    pdfgen = None

try:
    import shortlist_reel as reel_mod
except Exception:  # noqa: BLE001 - pillow / ffmpeg missing: scan still publishes
    reel_mod = None

try:
    import match_breakdown as breakdown_mod
except Exception:  # noqa: BLE001 - pillow / ffmpeg missing: scan still publishes
    breakdown_mod = None

try:
    import youtube_post as yt_mod
except Exception:  # noqa: BLE001 - requests missing / import problem: the scan keeps publishing to Telegram
    yt_mod = None

try:
    import drive_handoff as drive_mod
except Exception:  # noqa: BLE001 - the Drive lane is optional: a broken import must not stop the scan
    drive_mod = None

# ----------------------------------------------------------------------------- paths
ROOT = Path(__file__).resolve().parent
# machine-written state (ledgers, archives, app data, reports) lives in STATE_DIR — on GitHub that is the `data`
# branch checkout, so the code branch's history never grows with the half-hourly runs
STATE = Path(os.getenv("STATE_DIR") or ROOT).resolve()
REPORTS_DIR = STATE / "reports"
DATA_DIR = STATE / "data"
FX_DIR = DATA_DIR / "app" / "fx"
LS_DIR = DATA_DIR / "ls"
CACHE_DIR = DATA_DIR / "cache"
TRACKER_FILE = DATA_DIR / "tracker.csv"
PARLAY_FILE = DATA_DIR / "parlays.csv"
APP_FILE = DATA_DIR / "app" / "latest.json"
DAYS_DIR = DATA_DIR / "app" / "days"
TEAMS_DIR = DATA_DIR / "app" / "teams"
SAFE_BETS_FILE = DATA_DIR / "safe_bets.csv"
SAFE_ACCAS_FILE = DATA_DIR / "safe_accas.csv"
SHORTLIST_FILE = DATA_DIR / "shortlist.csv"   # high-conviction shortlist decisions (primary / watchlist / rejected), settled
SB_CACHE = DATA_DIR / "sb_last.json"          # last verified Sportybet price sets — restored (stamped) when a fetch fails
ACCAS_FILE = DATA_DIR / "accas.csv"          # the daily 3.00 builds: gated legs, tracked and settled
ACCAS2_FILE = DATA_DIR / "accas_doubles.csv"  # the safer-doubles family (2 legs, ~2.00): own record, same gates
PDF_DIR = REPORTS_DIR / "pdf"
README_FILE = ROOT / "README.md"

BASE = "https://www.football-data.co.uk"
FIXTURES_URL = f"{BASE}/fixtures.csv"
FEED_TZ = ZoneInfo("Europe/London")  # football-data.co.uk publishes kick-off times in UK time
NEW_FIXTURES_URL = f"{BASE}/new_league_fixtures.csv"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


# ----------------------------------------------------------------------------- config
CONFIG = {
    # timezone used for the scan window, all displayed times and report dates
    "TIMEZONE": os.getenv("TIMEZONE", "Africa/Johannesburg"),
    "TZ_LABEL": os.getenv("TZ_LABEL", "SAST"),
    # matches kicking off between "now" and now + WINDOW_HOURS are scanned
    "WINDOW_HOURS": _env_float("WINDOW_HOURS", 24),
    # coverage window: fixtures up to COVER_DAYS out are discovered and analysed in every run, so the
    # model gathers history/stats early and matches are analysed long before kick-off. The app
    # publication still carries only the APP_WINDOW_HOURS window (the Matches tab stays "today").
    "COVER_DAYS": int(_env_float("COVER_DAYS", 60)),
    "APP_WINDOW_HOURS": _env_float("APP_WINDOW_HOURS", 24),
    # per-fixture news is only useful close to kick-off; far-future fixtures get no news fetch
    "NEWS_HOURS": _env_float("NEWS_HOURS", 72),
    # form weighting: a match HALF_LIFE_DAYS ago counts half as much as one played today
    "HALF_LIFE_DAYS": 150,   # boost-study 2026-10-01: 150 d beat 120/90/180 on train AND test (see backtest/BOOST_RESULTS.md)
    "MAX_HISTORY_DAYS": 400,
    "MAX_MATCHES_PER_TEAM": 60,   # boost-study 2026-10-01: 60 beats 40/30 — more evidence, same windows
    # minimum (time-weighted) matches per team before a match may be shortlisted
    "MIN_EFF_MATCHES": 4.0,
    # Bayesian shrinkage of team strengths towards league average (in matches).
    # Backtested 2023-26: K=40 is far better calibrated than small values (goal form is noisy).
    "SHRINK_K": 40.0,
    # how quickly venue-specific (home/away) form takes over from overall form
    # boost-study 2026-10-01: 40 chosen on train, confirmed on test (20/10/30 all worse)
    "VENUE_K": 40.0,
    # Dixon-Coles low-score correction (fitted on 2023-25 scores)
    "DC_RHO": -0.05,
    # weight of market-implied expected goals when odds exist. Backtest: the market beats the model
    # at every weight below ~0.9, so the model only fine-tunes the market where odds are published.
    "SHRINK_K_STRENGTH": 5.0,   # shrinkage of the attack/defence *ratio* (team strength) — validated 2026-09-28, see backtest/RESULTS.md
    # shortlist rules: final probability >= p; tiers give ⭐⭐ / ⭐⭐⭐ ratings (values from the backtest)
    "THRESHOLDS": {
        "O15": {"p": _env_float("MIN_P_O15", 0.84), "tiers": (0.87, 0.90)},
        "O25": {"p": _env_float("MIN_P_O25", 0.60), "tiers": (0.64, 0.68)},
        "BTTS": {"p": _env_float("MIN_P_BTTS", 0.60), "tiers": (0.63, 0.66)},
    },
    # backtest hit-rates (test seasons 2025/26-26/27) shown in the report so expectations stay honest
    "BACKTEST": {
        "O15": "87% of shortlisted matches (⭐⭐ 88%, ⭐⭐⭐ 95%) over 900 picks",
        "O25": "67% of shortlisted matches (⭐⭐ 71%, ⭐⭐⭐ 77%) over 1,675 picks",
        "BTTS": "64% of shortlisted matches (⭐⭐ 65%, ⭐⭐⭐ 71%) over 1,800 picks",
    },
    # static backtest snapshots for the app's Performance page (refresh when backtest/ is re-run)
    # model columns = adopted params (HL 150 / venue K 40 / 60 matches), test seasons 25/26-26/27
    "BENCH": {
        "as_of": "2026-10-01", "n": 14220, "window": "held-out 25/26-26/27",
        "rows": [["Over 1.5", 0.5389, None], ["Over 2.5 (priced)", 0.6858, 0.6787],
                 ["BTTS", 0.6841, None], ["Home win (priced)", 0.6476, 0.6231],
                 ["Away win (priced)", 0.5852, 0.5640]],
        "note": "Log-loss, lower is better; the bookmaker column only covers matches it priced (n=8,693). "
                "The model never sees these prices: the market leads on 1X2 (line-ups, injuries and money move its lines), "
                "while from football data alone the model sits within 0.007 of it on Over 2.5.",
    },
    # favorite-longshot / public-money bias, measured on our priced matches (display context only — odds never filter)
    "BIAS": {
        "as_of": "2026-10-01", "n": 24393,
        "fl": [["5-10%", 8.0, 4.1, -3.8], ["10-15%", 12.8, 10.7, -2.1], ["15-20%", 17.8, 16.6, -1.2]],
        "o25": [["35-40%", 37.9, 40.3, 2.3], ["60-65%", 62.1, 64.5, 2.4]],
        "note": "Backtest of 24,393 priced matches (2023-26), stable across three-plus seasons: public money inflates "
                "longshots — outcomes priced 5-20% win less than the price implies — while two Over-2.5 bands landed "
                "above their implied rate. Context for the comparison layer only; odds never filter selections.",
    },
    "MAX_PICKS": int(_env_float("MAX_PICKS", 15)),
    # scheduled run hours (local time). Each run builds parlays for kick-offs before the next run.
    "RUN_HOURS": sorted({int(h) for h in os.getenv("RUN_HOURS", "7,12,17").split(",") if h.strip().isdigit()}) or [7, 12, 17],
    "PARLAYS_PER_RUN": int(_env_float("PARLAYS_PER_RUN", 3)),
    "PARLAY_ODDS": (_env_float("PARLAY_MIN_ODDS", 2.70), _env_float("PARLAY_MAX_ODDS", 3.50)),
    "PARLAY_MIN_MATCHES": 4,          # fewer priced matches before the next run -> use the whole 24 h window
    "SPORTYBET": os.getenv("SPORTYBET", "1") != "0",
    "NEWS": os.getenv("NEWS", "1") != "0",
    "PDF": os.getenv("PDF", "1") != "0",
    "LIVESCORE": os.getenv("LIVESCORE", "1") != "0",   # Livescore.com ids for the app's live tab
    "WORLD": os.getenv("WORLD", "1") != "0",           # every competition on Livescore (priced by Sportybet) — v4
    "FULL_MARKETS_MAX": int(_env_float("FULL_MARKETS_MAX", 4)),   # strict per-run budget; list feed already supplies core markets
    "BOTD_N": int(_env_float("BOTD_N", 3)),            # bets of the day: picks per section
    "REPORT_MAX_ROWS": int(_env_float("REPORT_MAX_ROWS", 60)),
    "DETAIL_MAX": int(os.getenv("DETAIL_MAX", "12")),        # match dossiers in the report / PDF
    "BACKFILL_SEASONS": int(_env_float("BACKFILL_SEASONS", 2)),   # earlier Livescore seasons to archive per competition
    "BACKFILL_BUDGET_S": _env_float("BACKFILL_BUDGET_S", 45),
    # major competitions to keep in the stage archive (and the app's Leagues tab) at all times, even
    # between matchdays: every stage key was verified against the public Livescore feed in Sep 2026.
    # Discovered stages (anything in the last three day feeds) and already-archived stages are added
    # to this automatically on every run, so the list only needs a manual entry for a new code.
    # seed stages = the model diet's competitions (user rule 2026-10-11). They get archive-refresh
    # priority; everything else on the day feed is still discovered but (per the diet) not analysed.
    "SEED_STAGES": os.getenv("SEED_STAGES", "england/premier-league,england/championship,spain/laliga,spain/laliga-2,italy/serie-a,italy/serie-b,germany/bundesliga,germany/2-bundesliga,france/ligue-1,france/ligue-2,netherlands/eredivisie,belgium/belgian-pro-league-2025,portugal/primeira-liga,scotland/scotland-premiership,turkey/super-lig,denmark/superliga,switzerland/super-league,greece/super-league,poland/ekstraklasa,austria/bundesliga,sweden/allsvenskan,norway/eliteserien,croatia/1st-league,ukraine/premier-league,brazil/serie-a,argentina/liga-profesional-clausura,usa/major-league-soccer-2026,mexico/liga-mx-apertura,south-africa/premiership,nigeria/npfl,egypt/premier-league,morocco/botola-pro,japan/j-league,japan/j-league-2,japan/j-league-3,champions-league/league-stage,europa-league/league-stage,conference-league/league-stage"),
    "STATS_BUDGET_S": _env_float("STATS_BUDGET_S", 75),      # Livescore match statistics per run: time budget
    "STATS_MAX": int(_env_float("STATS_MAX", 400)),          # ... and request cap
    "WORLD_COUNT_MIN_N": int(_env_float("WORLD_COUNT_MIN_N", 5)),  # corners/cards outside the main leagues need this many matches with stats per team
    # ---- model diet (user rule 2026-10-11): prioritise data-rich leagues ----
    # Fixtures outside the diet (see DIET_ALLOW below) are never analysed; every app surface
    # (shortlist, sequences, Positive EV tab, accas, bets of the day) inherits the filter.
    "MODEL_DIET": os.getenv("MODEL_DIET", "1") != "0",
    "DIET_EXTRA_DAYS": int(_env_float("DIET_EXTRA_DAYS", 14)),   # leagues in through the archive rule only: analysed this many days ahead
    "MIN_TEAM_MATCHES": int(_env_float("MIN_TEAM_MATCHES", 8)),  # depth gate: skip a fixture when either team has fewer recent matches with data
    # per-fixture news for the app's Match Center (context only — never a model input):
    # distinct headline queries fetched per run (the rest is served from the 6 h TTL cache)
    "NEWS_BUDGET": int(_env_float("NEWS_BUDGET", 90)),
    "NEWS_TTL_H": _env_float("NEWS_TTL_H", 6),
    # ---- live research / context layer (see docs/RESEARCH.md).
    # RESEARCH=1 collects, stores and displays researched facts for the fixtures we publish or shortlist.
    # RESEARCH_ADJUST stays 0: with it at 0 the published probability is provably identical to the statistical
    # model, no matter what the facts say. Each category also starts with weight 0.0 (Phase-B gate), so
    # setting RESEARCH_ADJUST=1 alone still cannot move a probability — a weight has to be raised as well,
    # and only after the backtest in backtest/CONTEXT_RESULTS.md supports it.
    "RESEARCH": os.getenv("RESEARCH", "1") != "0",
    "RESEARCH_ADJUST": os.getenv("RESEARCH_ADJUST", "0") != "0",
    "RES_MAX_ADJ_PP": _env_float("RES_MAX_ADJ_PP", 2.0),        # hard ceiling per published market (pp)
    "RES_MAX_LAMBDA_PCT": _env_float("RES_MAX_LAMBDA_PCT", 6.0),  # hard ceiling on the combined lambda move (%)
    "RES_WEIGHTS": {"lineup": _env_float("RES_W_LINEUP", 0.0), "fatigue": _env_float("RES_W_FATIGUE", 0.0),
                    "motivation": _env_float("RES_W_MOTIVATION", 0.0), "weather": _env_float("RES_W_WEATHER", 0.0)},
    # research window: the published window plus a few hours of margin. Deliberately NOT the 60-day coverage
    # sweep — line-ups do not exist that far out, forecasts are noise, and the request volume would be 100x.
    "RES_HORIZON_H": _env_float("RES_HORIZON_H", 30),
    "RES_MAX_FIXTURES": int(_env_float("RES_MAX_FIXTURES", 400)),   # hard cap on fixtures researched per run
    "RES_LINEUP_LEAD_MIN": _env_float("RES_LINEUP_LEAD_MIN", 120),  # when the feed starts having XIs
    "RES_WEATHER_HORIZON_H": _env_float("RES_WEATHER_HORIZON_H", 48),
    "RES_TTL_H": _env_float("RES_TTL_H", 6),
    "RES_KEEP_DAYS": int(_env_float("RES_KEEP_DAYS", 7)),     # a week of research records is plenty (see store.py)
    "RES_MAX_RECORDS": int(_env_float("RES_MAX_RECORDS", 2000)),
    "RES_STORE_MB": _env_float("RES_STORE_MB", 8.0),   # hard ceiling on the research store's size
    "RES_BUDGET_LINEUPS": int(_env_float("RES_BUDGET_LINEUPS", 60)),   # XI requests per run
    "RES_BUDGET_GEOCODES": int(_env_float("RES_BUDGET_GEOCODES", 8)),  # new venues per run (1 req/s at most)
    "RES_BUDGET_WEATHER": int(_env_float("RES_BUDGET_WEATHER", 60)),   # forecast calls per run (cached 6 h)
    # share of the news request budget the research layer may spend (the app's News tab keeps the rest; both
    # share one cache, so a lookup either side already made is free for the other)
    "RES_NEWS_SHARE": _env_float("RES_NEWS_SHARE", 0.4),
    "H2H_SEASONS": int(_env_float("H2H_SEASONS", 5)),  # seasons of main-league history kept for head-to-head
    "REQUEST_TIMEOUT": 30,
    "USER_AGENT": "Mozilla/5.0 (compatible; GoalsScanner/1.0)",
    # optional: restrict to some competitions, e.g. LEAGUES="E0,SP1,I1,D1,F1,BRA"
    "LEAGUES": [s.strip() for s in os.getenv("LEAGUES", "").split(",") if s.strip()],
}

TZL = CONFIG["TZ_LABEL"]

MARKETS = {
    "O15": "Over 1.5 goals",
    "O25": "Over 2.5 goals",
    "BTTS": "Both teams to score",
}

# football-data.co.uk main divisions: code -> (country, competition)
MAIN_LEAGUES = {
    "E0": ("England", "Premier League"),
    "E1": ("England", "Championship"),
    "E2": ("England", "League One"),
    "E3": ("England", "League Two"),
    "EC": ("England", "National League"),
    "SC0": ("Scotland", "Premiership"),
    "SC1": ("Scotland", "Championship"),
    "SC2": ("Scotland", "League One"),
    "SC3": ("Scotland", "League Two"),
    "D1": ("Germany", "Bundesliga"),
    "D2": ("Germany", "2. Bundesliga"),
    "I1": ("Italy", "Serie A"),
    "I2": ("Italy", "Serie B"),
    "SP1": ("Spain", "La Liga"),
    "SP2": ("Spain", "Segunda División"),
    "F1": ("France", "Ligue 1"),
    "F2": ("France", "Ligue 2"),
    "N1": ("Netherlands", "Eredivisie"),
    "B1": ("Belgium", "Pro League"),
    "P1": ("Portugal", "Primeira Liga"),
    "T1": ("Turkey", "Süper Lig"),
    "G1": ("Greece", "Super League"),
}

# "extra" leagues: country name used in new_league_fixtures.csv -> file code
EXTRA_LEAGUES = {
    "Argentina": "ARG", "Austria": "AUT", "Brazil": "BRA", "China": "CHN",
    "Denmark": "DNK", "Finland": "FIN", "Ireland": "IRL", "Japan": "JPN",
    "Mexico": "MEX", "Norway": "NOR", "Poland": "POL", "Romania": "ROU",
    "Russia": "RUS", "Sweden": "SWE", "Switzerland": "SWZ", "USA": "USA",
}

# ----------------------------------------------------------------------------- model diet (user rules 2026-10-11, widened 2026-10-17)
# 2026-10-21: Japan is BACK (user reversal) — J1 and J2 are on the curated list, and any other Japanese
# division (J3 ...) comes in through the archive rule like every other league. Australia stays out.
# 2026-10-17: "add every league we have enough data on, including the Chinese Super League". The diet is now
# the curated list below PLUS every competition the Livescore stage archive can support (see
# data_rich_from_facts: league-shaped table, deep results history, a recent result, and match statistics —
# or, for national leagues that publish none, a table that is not a regional / amateur tier). The 22 football-data
# divisions are all in. The hard blocks are unchanged apart from Japan (user reversal 2026-10-21):
# Australia, cups, women's, youth, friendlies and qualifiers stay out.
# "Prioritise data-rich leagues." A fixture outside the diet is never analysed, so the shortlist,
# sequences, the Positive EV tab, accas and bets of the day all inherit the filter (they are all
# built from the analysed rows). History collection is deliberately untouched: cup / international
# / friendly results still feed team form for the allowed leagues (friendlies already drop out of
# the stats once a team has enough competitive matches).
# Order matters: hard blocks first (never analysed even if an allow pattern matches) - Australia
# (explicit user rule), women's, youth/reserve, friendlies, and every cup / knockout /
# international competition. National teams play in no league, so competitive internationals and
# everything unlisted (lower divisions, minor countries) drop out through the allowlist.
DIET_BLOCK_RE = re.compile(
    r"women|femini|femmin|damall|femeni|kvinner|kvinde|toppserien|frauen|\bliga f\b|nwsl"
    r"|\bu-?1[4-9]\b|\bu-?2[0-3]\b|youth|reserve|primavera|jukuren|devel|premier league 2\b|baller league"
    r"|friendl|australia|\ba-?league\b"
    r"|\bcups?\b|coppa|coupe|pokal|\bcopa\b|kupa|\bkup\b|ta[cčç]a|beker|pokalen|super ?cup|superkupa"
    r"|play-?offs?\b|qualif\w*"
    r"|libertadores|sudamericana|nations league|world cup|concacaf|conmebol|carabao"
    , re.I)

DIET_ALLOW: "list[tuple[re.Pattern, re.Pattern]]" = [
    (re.compile(c, re.I), re.compile(l, re.I)) for c, l in [
        ("^england$", r"^premier league$|^championship$"),      # anchored 2026-10-17: "Northern Premier League" (step 4) slipped through
        ("^spain$", r"la ?liga( |$)|laliga( |$)|^segunda divisi[oó]n$"),   # exact = kills RFEF 3rd-tier groups
        ("^italy$", r"serie a$|serie b$"),
        ("^germany$", r"^(2\.? )?bundesliga$"),
        ("^france$", r"ligue 1$|ligue 2$"),
        ("^netherlands$", r"eredivisie$"),
        ("^belgium$", r"^(jupiler )?pro league$"),
        ("^portugal$", r"primeira liga$"),
        ("^scotland$", r"premiership$"),
        ("^t[uü]rkiye$|^turkey$", r"s[uü]per lig$"),
        ("^denmark$", r"superliga"),
        ("^switzerland$", r"super league$"),
        ("^greece$", r"super league$"),                                    # exact = kills "Super League 2"
        ("^poland$", r"ekstraklasa$"),
        ("^austria$", r"bundesliga$"),
        ("^sweden$", r"allsvenskan$"),
        ("^norway$", r"eliteserien$"),
        ("^croatia$", r"^(1\. )?hnl$"),
        ("^uefa$|^europe$", r"champions league|europa league|conference league"),   # secondary shape; qualifiers & play-offs stay blocked above
        ("^champions league$|^europa league$|^conference league$", r".+"),          # real Livescore shape: the competition IS the country (Ccd "champions-league"), league "League Stage" etc.
        ("^serbia$", r"super liga$"),
        ("^ukraine$", r"premier league$"),
        ("^brazil$", r"serie a$"),
        ("^argentina$", r"liga profesional"),                              # substring = livescore appends phase names
        ("^usa$|^united states$", r"major league soccer$|^mls$"),
        ("^mexico$", r"liga mx"),
        ("^south africa$", r"premiership|premier (soccer )?league"),
        ("^nigeria$", r"\bnpfl\b|premier league$"),
        ("^egypt$", r"premier league$"),
        ("^morocco$", r"botola"),
        # Japan is back (user reversal 2026-10-21). Livescore names the divisions "J1 League" / "J2 League" (archive
        # keys japan/j-league and japan/j-league-2); the older "J. League" shapes stay covered. The Emperor's Cup and
        # the League Cup are caught by the cup block above.
        ("^japan$", r"^j[12]\.? ?league(?:\s*:.*)?$|^j\.? ?league( [12])?(?:\s*:.*)?$"),
    ]]


# ---- "enough data" (user rule 2026-10-17): the archive decides, not a hand-kept list -----------------------------------
# A competition is in when ALL of these hold (facts come from coverage.stage_facts, i.e. the Livescore stage archive):
#   * a league-shaped table: DIET_MIN_TEAMS..DIET_MAX_TEAMS clubs in the archive;
#   * the registry's own `eligible` flag (most teams have a moderate-or-better sample) and not UPCOMING / DATA_ERROR;
#   * depth: the median club has DIET_MIN_PER_TEAM archived finished matches, and the newest result is inside the
#     model's own history window;
#   * data support: >= DIET_STATS_PCT of the most recent matches carry match statistics (shots / corners / cards) —
#     OR the provider publishes none for a national league, in which case the table must not be a regional /
#     amateur tier (AMATEUR_TIER_RE). Goals markets run on results alone; bookings and corners stay N/A where there
#     are no statistics (the model never zero-fills).
# The curated list (DIET_ALLOW) and the 22 football-data divisions always stay in, whatever the archive says.
DIET_MIN_TEAMS, DIET_MAX_TEAMS = 8, 45
DIET_MIN_PER_TEAM = float(os.getenv("DIET_MIN_PER_TEAM", "15"))
DIET_MAX_AGE_DAYS = 400
DIET_STATS_PCT = float(os.getenv("DIET_STATS_PCT", "0.5"))
AMATEUR_TIER_RE = re.compile(
    r"\bgroups?\b"
    r"|\b(?:north|south|east|west|central|norra|soedra|vaestra|nord|sued|oriental|occidental|metropolitana|northern|southern)\b"
    r"|oberliga|regionalliga|landesliga|verbandsliga|serie d\b|rfef|liga 3\b|isthmian|promotion league|tweede divisie"
    r"|primera c\b|danmarksserien|\b3\.? ?(?:division|liga|lig)\b|\b3rd\b|\bdivision [23]\b|\b2nd lig\b"
    r"|liga premier|\bk3\b", re.I)
_COUNTRY_ALIAS = {"turkey": "turkiye", "united states": "usa", "south korea": "republic of korea",
                  "korea republic": "republic of korea", "czechia": "czech republic"}
DATA_RICH: "dict[tuple[str, str], str]" = {}     # (country, league) key -> why it is in; refreshed once per run


def _diet_key(country: str, league: str) -> "tuple[str, str]":
    import unicodedata

    def norm(x: str) -> str:
        x = unicodedata.normalize("NFKD", str(x or "")).encode("ascii", "ignore").decode("ascii")
        return re.sub(r"\s+", " ", x.casefold()).strip()
    c = norm(country)
    return _COUNTRY_ALIAS.get(c, c), norm(league)


def data_rich_from_facts(facts: list, now: datetime) -> "dict[tuple[str, str], str]":
    """Pure: coverage.stage_facts(...) -> {key: reason} of the competitions with enough data."""
    out: dict = {}
    for f in facts:
        c, l = f.get("country") or "", f.get("competition") or ""
        if not c or not l or DIET_BLOCK_RE.search(f"{c} {l}"):
            continue
        teams = f.get("teams") or 0
        last = f.get("last_result")
        if not (f.get("eligible") and f.get("status") in ("ACTIVE", "FINISHED")
                and DIET_MIN_TEAMS <= teams <= DIET_MAX_TEAMS
                and (f.get("median_per_team") or 0) >= DIET_MIN_PER_TEAM
                and last is not None and (now.replace(tzinfo=None) - last).days <= DIET_MAX_AGE_DAYS):
            continue
        sq = (f.get("stats_quality") or {}).get("pct") or 0
        if sq >= DIET_STATS_PCT:
            why = f"{int(f['median_per_team'])} matches/club, {teams} clubs, {int(100 * sq)}% with statistics"
        elif not AMATEUR_TIER_RE.search(l):
            why = f"{int(f['median_per_team'])} matches/club, {teams} clubs, results only (no statistics published)"
        else:
            continue
        out[_diet_key(c, l)] = why
    return out


def refresh_data_rich(stages_dir: Path, now: datetime) -> int:
    """Rebuild DATA_RICH from the stage archive on disk (about 1.5 s for ~600 stages). Never raises: with no
    archive the diet is simply the curated list, exactly as before."""
    global DATA_RICH
    try:
        import coverage
        DATA_RICH = data_rich_from_facts(coverage.stage_facts(stages_dir, now), now)
    except Exception as exc:  # noqa: BLE001
        log.warning("Data-rich league scan failed (diet falls back to the curated list): %s", exc)
        DATA_RICH = {}
    return len(DATA_RICH)


def _curated_allowed(c: str, l: str) -> bool:
    return any(cp.search(c) and lp.search(l) for cp, lp in DIET_ALLOW)


def league_allowed(country: str, league: str) -> bool:
    """Model diet: is this competition analysed? (pure function - see block comment above)."""
    c, l = str(country or ""), str(league or "")
    if DIET_BLOCK_RE.search(f"{c} {l}"):
        return False
    return _curated_allowed(c, l) or _diet_key(c, l) in DATA_RICH


def fixture_allowed(country: str, league: str, kickoff=None, now=None, div_code: str | None = None) -> bool:
    """league_allowed + the fixture-level rules: a football-data main division is always in; a competition
    that is in only through the archive rule (not the curated list) is analysed DIET_EXTRA_DAYS ahead — the app
    lists ten days of fixtures, so the far end of the 60-day window would only cost scan time."""
    c, l = str(country or ""), str(league or "")
    if DIET_BLOCK_RE.search(f"{c} {l}"):
        return False
    if div_code and div_code in MAIN_LEAGUES:
        return True
    if _curated_allowed(c, l):
        return True
    if _diet_key(c, l) not in DATA_RICH:
        return False
    if kickoff is None or now is None:
        return True
    try:
        return (kickoff - now).total_seconds() <= CONFIG["DIET_EXTRA_DAYS"] * 86400
    except TypeError:
        return True


log = logging.getLogger("scanner")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": CONFIG["USER_AGENT"]})
MODEL_VERSION = "goals-scanner-model-v1"


# ----------------------------------------------------------------------------- helpers
def fetch(url: str) -> bytes | None:
    """Download a file with a few retries. Returns None on 404 or persistent failure."""
    for attempt in range(3):
        try:
            r = SESSION.get(url, timeout=CONFIG["REQUEST_TIMEOUT"])
            if r.status_code == 404:
                feed_health.record("football_data", "empty", "http_404")
                return None
            if r.status_code == 200 and len(r.content) > 40:
                feed_health.record("football_data", "success")
                return r.content
            feed_health.record("football_data", "empty" if r.status_code == 200 else "error",
                               "empty_body" if r.status_code == 200 else f"http_{r.status_code}")
            log.warning("HTTP %s for %s", r.status_code, url)
        except requests.RequestException as exc:
            feed_health.record("football_data", "error", "request_error")
            log.warning("Request failed (%s): %s", url, exc)
        time.sleep(2 * (attempt + 1))
    return None


def read_csv(content: bytes | None, sep: str = ",") -> pd.DataFrame | None:
    if content is None:
        return None
    for enc in ("utf-8-sig", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(content), sep=sep, encoding=enc,
                             on_bad_lines="skip", skip_blank_lines=True)
            df.columns = [str(c).strip() for c in df.columns]
            return df
        except Exception:  # noqa: BLE001
            continue
    return None


def parse_dates(s: pd.Series) -> pd.Series:
    s = s.astype(str).str.strip()
    d = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
    miss = d.isna()
    if miss.any():
        d[miss] = pd.to_datetime(s[miss], format="%d/%m/%y", errors="coerce")
    return d


def num(df: pd.DataFrame, col: str) -> pd.Series:
    if col in df.columns:
        return pd.to_numeric(df[col], errors="coerce")
    return pd.Series(np.nan, index=df.index, dtype="float64")


def wmean(values, weights) -> float:
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    m = ~np.isnan(v)
    if m.sum() == 0 or w[m].sum() <= 0:
        return float("nan")
    return float((v[m] * w[m]).sum() / w[m].sum())


def poisson_cdf(k: int, lam: float) -> float:
    return sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(k + 1))


def season_codes(now: datetime) -> list[str]:
    """Current and previous season codes as used by football-data.co.uk, e.g. ['2627', '2526']."""
    y = now.year if now.month >= 7 else now.year - 1
    cur = f"{y % 100:02d}{(y + 1) % 100:02d}"
    prev = f"{(y - 1) % 100:02d}{y % 100:02d}"
    return [cur, prev]


def pct(x) -> str:
    return "–" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.0f}%"


def f2(x) -> str:
    return "–" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.2f}"


def stars(p: float, mkt: str) -> str:
    t2, t3 = CONFIG["THRESHOLDS"][mkt]["tiers"]
    if p >= t3:
        return "⭐⭐⭐"
    if p >= t2:
        return "⭐⭐"
    return "⭐"


MAXG = 10  # score matrix size (goals 0..10)


def score_matrix(lh: float, la: float, rho: float = 0.0) -> np.ndarray:
    """Score probabilities P(home=i, away=j); rho != 0 applies the Dixon-Coles low-score correction."""
    g = np.arange(MAXG + 1)
    ph = np.exp(-lh) * lh ** g / np.array([math.factorial(int(k)) for k in g])
    pa = np.exp(-la) * la ** g / np.array([math.factorial(int(k)) for k in g])
    M = np.outer(ph, pa)
    if rho:
        M[0, 0] *= 1 - lh * la * rho
        M[1, 0] *= 1 + la * rho
        M[0, 1] *= 1 + lh * rho
        M[1, 1] *= 1 - rho
        M = np.clip(M, 1e-12, None)
    return M / M.sum()


def probs_from_matrix(M: np.ndarray) -> dict:
    g = np.arange(MAXG + 1)
    tot = g[:, None] + g[None, :]
    return {"O15": float(M[tot >= 2].sum()), "O25": float(M[tot >= 3].sum()), "O35": float(M[tot >= 4].sum()),
            "O05": float(M[tot >= 1].sum()), "O45": float(M[tot >= 5].sum()), "O55": float(M[tot >= 6].sum()),
            "BTTS": float(M[1:, 1:].sum()),
            "HW": float(M[g[:, None] > g[None, :]].sum()), "AW": float(M[g[:, None] < g[None, :]].sum())}


def top_scorelines(M: np.ndarray, n: int = 3) -> list:
    """The n most probable scorelines of the score matrix as [[home, away, p], ...], descending."""
    flat = np.argsort(-M, axis=None)[:n]
    idx = np.dstack(np.unravel_index(flat, M.shape))[0]
    return [[int(i), int(j), round(float(M[i, j]), 4)] for i, j in idx]


def market_lambdas(odds_h, odds_d, odds_a, odds_over, odds_under):
    """Expected goals implied by the market: total from the Over/Under 2.5 price, split from 1X2.
    Returns (lam_h, lam_a) or None when any price is missing."""
    vals = [odds_h, odds_d, odds_a, odds_over, odds_under]
    if any(v is None or (isinstance(v, float) and math.isnan(v)) or v <= 1 for v in vals):
        return None
    p_over = (1 / odds_over) / (1 / odds_over + 1 / odds_under)
    inv = np.array([1 / odds_h, 1 / odds_d, 1 / odds_a])
    p_h, _, p_a = inv / inv.sum()
    lo, hi = 0.3, 7.0
    for _ in range(40):                                  # total goals matching P(over 2.5)
        mid = (lo + hi) / 2
        if 1 - poisson_cdf(2, mid) < p_over:
            lo = mid
        else:
            hi = mid
    lt = (lo + hi) / 2
    lo, hi = 0.05, 0.95
    for _ in range(30):                                  # home share matching P(home) - P(away)
        s = (lo + hi) / 2
        P = probs_from_matrix(score_matrix(lt * s, lt * (1 - s)))
        if P["HW"] - P["AW"] < p_h - p_a:
            lo = s
        else:
            hi = s
    s = (lo + hi) / 2
    return lt * s, lt * (1 - s)


# ----------------------------------------------------------------------------- data loading
NUM_RESULT_COLS = ("hg", "ag", "hxg", "axg", "hs", "as", "hst", "ast", "hc", "ac", "hy", "ay", "hr", "ar", "hth", "hta")
RESULT_COLS = ["country", "div", "league", "date", "home", "away", *NUM_RESULT_COLS, "referee", "home_id", "away_id"]


def empty_results() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="float64" if c in NUM_RESULT_COLS
                                      else ("datetime64[ns]" if c == "date" else "object"))
                         for c in RESULT_COLS})


def fetch_cached(url: str, name: str) -> bytes | None:
    """Immutable downloads (finished seasons) are kept under data/cache so the half-hourly runs stay light."""
    p = CACHE_DIR / name
    if p.exists():
        feed_health.record("football_data", "cache")
        return p.read_bytes()
    content = fetch(url)
    if content:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
        except OSError:
            pass
    return content


def load_main_results(divs: set[str], seasons: list[str], live_seasons: tuple[str, ...] = ()) -> pd.DataFrame:
    frames = []
    for div in sorted(divs):
        for season in seasons:
            url = f"{BASE}/mmz4281/{season}/{div}.csv"
            df = read_csv(fetch(url) if season in live_seasons else fetch_cached(url, f"fd_{season}_{div}.csv"))
            if df is None or not {"Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"} <= set(df.columns):
                log.info("No data for %s %s", div, season)
                continue
            df = df.dropna(subset=["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"])
            if df.empty:
                continue
            country, league = MAIN_LEAGUES[div]
            frames.append(pd.DataFrame({
                "country": country, "div": div, "league": league, "source": "football-data",
                "date": parse_dates(df["Date"]),
                "home": df["HomeTeam"].astype(str).str.strip(),
                "away": df["AwayTeam"].astype(str).str.strip(),
                "hg": num(df, "FTHG"), "ag": num(df, "FTAG"),
                "hxg": num(df, "HxG"), "axg": num(df, "AxG"),
                "hs": num(df, "HS"), "as": num(df, "AS"), "hst": num(df, "HST"), "ast": num(df, "AST"),
                "hc": num(df, "HC"), "ac": num(df, "AC"),
                "hy": num(df, "HY"), "ay": num(df, "AY"), "hr": num(df, "HR"), "ar": num(df, "AR"),
                "hth": num(df, "HTHG"), "hta": num(df, "HTAG"),
                "referee": df["Referee"].astype(str).str.strip() if "Referee" in df.columns else "",
                "home_id": None, "away_id": None,
            }))
            log.info("Loaded %s %s: %d matches", div, season, len(df))
    return pd.concat(frames, ignore_index=True) if frames else empty_results()


def load_extra_results(codes: set[str], since: datetime) -> pd.DataFrame:
    frames = []
    for code in sorted(codes):
        df = read_csv(fetch(f"{BASE}/new/{code}.csv"))
        if df is None or not {"Date", "Home", "Away", "HG", "AG"} <= set(df.columns):
            log.info("No data for extra league %s", code)
            continue
        df = df.dropna(subset=["Date", "Home", "Away", "HG", "AG"])
        league = df["League"].astype(str).str.strip()
        out = pd.DataFrame({
            "country": df["Country"].astype(str).str.strip(),
            "div": code + ":" + league, "league": league, "source": "football-data-extra",
            "date": parse_dates(df["Date"]),
            "home": df["Home"].astype(str).str.strip(),
            "away": df["Away"].astype(str).str.strip(),
            "hg": num(df, "HG"), "ag": num(df, "AG"),
            "hxg": np.nan, "axg": np.nan, "hs": np.nan, "as": np.nan, "hst": np.nan, "ast": np.nan,
            "hc": np.nan, "ac": np.nan, "hy": np.nan, "ay": np.nan, "hr": np.nan, "ar": np.nan, "hth": np.nan, "hta": np.nan,
            "referee": "", "home_id": None, "away_id": None,
        })
        out = out[out["date"] >= since]
        frames.append(out)
        log.info("Loaded %s: %d matches since %s", code, len(out), since.date())
    return pd.concat(frames, ignore_index=True) if frames else empty_results()


def load_fixtures(tz: ZoneInfo) -> pd.DataFrame:
    """All upcoming fixtures from both feeds, normalised to one schema."""
    rows = []

    df = read_csv(fetch(FIXTURES_URL))
    if df is not None and "Div" in df.columns:
        df = df.dropna(subset=["Div", "Date", "HomeTeam", "AwayTeam"])
        df = df[df["Div"].isin(MAIN_LEAGUES)]
        dates = parse_dates(df["Date"])
        for i, r in df.iterrows():
            if pd.isna(dates[i]):
                continue
            country, league = MAIN_LEAGUES[r["Div"]]
            rows.append({
                "source": "main", "code": r["Div"], "country": country, "div": r["Div"],
                "league": league, "date": dates[i], "time": str(r.get("Time", "")).strip(),
                "home": str(r["HomeTeam"]).strip(), "away": str(r["AwayTeam"]).strip(),
                "odds_over": pd.to_numeric(r.get("Avg>2.5"), errors="coerce"),
                "odds_under": pd.to_numeric(r.get("Avg<2.5"), errors="coerce"),
                "b365_over": pd.to_numeric(r.get("B365>2.5"), errors="coerce"),
                "b365_under": pd.to_numeric(r.get("B365<2.5"), errors="coerce"),
                "odds_h": pd.to_numeric(r.get("AvgH"), errors="coerce"),
                "odds_d": pd.to_numeric(r.get("AvgD"), errors="coerce"),
                "odds_a": pd.to_numeric(r.get("AvgA"), errors="coerce"),
                "bfe_h": pd.to_numeric(r.get("BFEH"), errors="coerce"),
                "bfe_d": pd.to_numeric(r.get("BFED"), errors="coerce"),
                "bfe_a": pd.to_numeric(r.get("BFEA"), errors="coerce"),
                "bfe_over": pd.to_numeric(r.get("BFE>2.5"), errors="coerce"),
                "bfe_under": pd.to_numeric(r.get("BFE<2.5"), errors="coerce"),
                "max_over": pd.to_numeric(r.get("Max>2.5"), errors="coerce"),
                "max_under": pd.to_numeric(r.get("Max<2.5"), errors="coerce"),
                "referee": str(r.get("Referee", "") or "").strip(),
            })
    else:
        log.warning("Main fixtures feed unavailable")

    df = read_csv(fetch(NEW_FIXTURES_URL), sep="\t")
    if df is not None and "Country" in df.columns:
        df = df.dropna(subset=["Country", "Date", "Home", "Away"])
        dates = parse_dates(df["Date"])
        for i, r in df.iterrows():
            country = str(r["Country"]).strip()
            code = EXTRA_LEAGUES.get(country)
            if code is None or pd.isna(dates[i]):
                continue
            league = str(r["League"]).strip()
            rows.append({
                "source": "extra", "code": code, "country": country, "div": f"{code}:{league}",
                "league": league, "date": dates[i], "time": str(r.get("Time", "")).strip(),
                "home": str(r["Home"]).strip(), "away": str(r["Away"]).strip(),
                "odds_over": np.nan, "odds_under": np.nan, "b365_over": np.nan, "b365_under": np.nan,
                "odds_h": pd.to_numeric(r.get("AvgH"), errors="coerce"),
                "odds_d": pd.to_numeric(r.get("AvgD"), errors="coerce"),
                "odds_a": pd.to_numeric(r.get("AvgA"), errors="coerce"),
                "bfe_h": pd.to_numeric(r.get("BFEH"), errors="coerce"),
                "bfe_d": pd.to_numeric(r.get("BFED"), errors="coerce"),
                "bfe_a": pd.to_numeric(r.get("BFEA"), errors="coerce"),
                "bfe_over": np.nan, "bfe_under": np.nan, "max_over": np.nan, "max_under": np.nan, "referee": "",
            })
    else:
        log.warning("Extra-league fixtures feed unavailable")

    fx = pd.DataFrame(rows)
    if fx.empty:
        return fx

    def kickoff(r):
        t = r["time"] if r["time"] and r["time"].lower() not in ("nan", "none", "") else "12:00"
        try:
            hh, mm = [int(x) for x in t.split(":")[:2]]
        except ValueError:
            hh, mm = 12, 0
        return datetime(r["date"].year, r["date"].month, r["date"].day, hh, mm, tzinfo=FEED_TZ).astimezone(tz)

    fx["kickoff"] = fx.apply(kickoff, axis=1)
    fx["time_known"] = fx["time"].apply(lambda t: bool(t) and t.lower() not in ("nan", "none"))
    fx["referee"] = fx["referee"].replace({"nan": "", "None": ""})
    if CONFIG["LEAGUES"]:
        fx = fx[fx["code"].isin(CONFIG["LEAGUES"])]
    if not fx.empty and CONFIG["MODEL_DIET"]:
        n0 = len(fx)
        _now = datetime.now(tz)
        fx = fx[fx.apply(lambda r: fixture_allowed(r["country"], r["league"], r["kickoff"], _now,
                                                   r["code"] if r["source"] == "main" else None), axis=1)]
        if len(fx) < n0:
            log.info("Model diet: %d of %d feed fixtures outside data-rich leagues — not analysed", n0 - len(fx), n0)
    return fx.sort_values(["kickoff", "country", "league"]).reset_index(drop=True)


def fixtures_from_archive(start: datetime, end: datetime, tz: ZoneInfo,
                          have: pd.DataFrame | None = None, *,
                          days_dir: Path | None = None, latest_path: Path | None = None) -> pd.DataFrame:
    """Upcoming fixtures already stored on disk (day files / last latest.json).

    Live feeds (Livescore, football-data.co.uk) can go empty mid-day. The morning scan still
    wrote tonight's matches into data/app/days/. Reuse those rows so a failed refresh cannot
    publish a 0-match board over a working morning. Never invents kick-offs or teams.
    """
    seen: set[tuple] = set()
    if have is not None and not have.empty:
        for _, r in have.iterrows():
            seen.add((str(r.get("home") or ""), str(r.get("away") or ""),
                      r["kickoff"].strftime("%Y-%m-%d %H:%M") if hasattr(r.get("kickoff"), "strftime") else str(r.get("kickoff") or "")[:16]))
    rows = []

    def add(f: dict) -> None:
        if not isinstance(f, dict):
            return
        ko_s = str(f.get("kickoff") or "")[:16]
        try:
            ko = datetime.strptime(ko_s, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
        except ValueError:
            return
        if ko < start or ko > end:
            return
        sc = f.get("score") if isinstance(f.get("score"), dict) else {}
        st = str(sc.get("status") or "")
        if st in ("FT", "AET", "AP") or (sc.get("hg") is not None and ko <= start):
            return
        home, away = str(f.get("home") or "").strip(), str(f.get("away") or "").strip()
        if not home or not away:
            return
        key = (home, away, ko.strftime("%Y-%m-%d %H:%M"))
        if key in seen:
            return
        seen.add(key)
        div = str(f.get("div") or "LS")
        rows.append({
            "source": "archive", "code": "LS" if div.startswith("LS") else div,
            "country": str(f.get("country") or ""), "div": div,
            "league": str(f.get("league") or f.get("competition") or ""),
            "date": pd.Timestamp(ko.date()), "time": ko.strftime("%H:%M"),
            "home": home, "away": away, "home_id": None, "away_id": None,
            "odds_over": np.nan, "odds_under": np.nan, "b365_over": np.nan, "b365_under": np.nan,
            "odds_h": np.nan, "odds_d": np.nan, "odds_a": np.nan, "bfe_h": np.nan, "bfe_d": np.nan, "bfe_a": np.nan,
            "bfe_over": np.nan, "bfe_under": np.nan, "max_over": np.nan, "max_under": np.nan, "referee": "",
            "kickoff": ko, "time_known": True, "eid": f.get("livescore_id") or None,
        })

    latest = Path(latest_path or APP_FILE)
    if latest.exists():
        try:
            for f in (json.loads(latest.read_text(encoding="utf-8")).get("fixtures") or []):
                add(f)
        except (OSError, ValueError):
            pass
    ddir = Path(days_dir or DAYS_DIR)
    d = start.date()
    last = end.date()
    while d <= last:
        p = ddir / f"{d:%Y-%m-%d}.json"
        if p.exists():
            try:
                for f in (json.loads(p.read_text(encoding="utf-8")).get("fixtures") or []):
                    add(f)
            except (OSError, ValueError):
                pass
        d += timedelta(days=1)
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values(["kickoff", "country", "league"]).reset_index(drop=True)


# ----------------------------------------------------------------------------- modelling
@dataclass
class DivAvg:
    mu_h: float
    mu_a: float
    n_eff: float
    o25_rate: float
    btts_rate: float


def decay_weights(dates: pd.Series, now: datetime) -> np.ndarray:
    days = (pd.Timestamp(now.date()) - dates).dt.days.clip(lower=0).to_numpy(dtype=float)
    return 0.5 ** (days / CONFIG["HALF_LIFE_DAYS"])


def compute_div_avgs(results: pd.DataFrame, now: datetime) -> dict[str, DivAvg]:
    out: dict[str, DivAvg] = {}
    if results.empty:
        return out
    w_all = decay_weights(results["date"], now)
    prior_h = wmean(results["hg"], w_all) if len(results) else 1.45
    prior_a = wmean(results["ag"], w_all) if len(results) else 1.20
    prior_h = 1.45 if math.isnan(prior_h) else prior_h
    prior_a = 1.20 if math.isnan(prior_a) else prior_a
    K = 30.0
    for div, g in results.groupby("div"):
        w = decay_weights(g["date"], now)
        n = float(w.sum())
        mu_h = wmean(g["hg"], w)
        mu_a = wmean(g["ag"], w)
        mu_h = (n * mu_h + K * prior_h) / (n + K) if not math.isnan(mu_h) else prior_h
        mu_a = (n * mu_a + K * prior_a) / (n + K) if not math.isnan(mu_a) else prior_a
        tot = g["hg"] + g["ag"]
        out[div] = DivAvg(mu_h, mu_a, n,
                          wmean((tot >= 3).astype(float), w),
                          wmean(((g["hg"] > 0) & (g["ag"] > 0)).astype(float), w))
    out["__global__"] = DivAvg(prior_h, prior_a, float(w_all.sum()), float("nan"), float("nan"))
    return out


def validate_result_pool(results: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Fail closed on malformed or future-dated historical results before they reach any model."""
    if results is None or results.empty:
        return results
    required = ("date", "home", "away", "hg", "ag")
    if not all(col in results.columns for col in required):
        log.warning("History integrity: result pool is missing required columns")
        return results.iloc[0:0].copy()
    out = results.copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out["hg"] = pd.to_numeric(out["hg"], errors="coerce")
    out["ag"] = pd.to_numeric(out["ag"], errors="coerce")
    names_ok = out["home"].fillna("").astype(str).str.strip().ne("") & out["away"].fillna("").astype(str).str.strip().ne("")
    scores_ok = (out["hg"].notna() & out["ag"].notna()
                 & np.isfinite(out["hg"]) & np.isfinite(out["ag"])
                 & (out["hg"] >= 0) & (out["ag"] >= 0)
                 & ((out["hg"] % 1).abs() < 1e-9) & ((out["ag"] % 1).abs() < 1e-9))
    dates_ok = out["date"].notna() & (out["date"].dt.normalize() <= pd.Timestamp(now.date()))
    valid = names_ok & scores_ok & dates_ok
    removed = int((~valid).sum())
    if removed:
        log.warning("History integrity: rejected %d malformed, incomplete or future-dated result row(s)", removed)
    return out.loc[valid].reset_index(drop=True)


def dedupe_results(results: pd.DataFrame) -> pd.DataFrame:
    """Deduplicate copies and resolve score conflicts only when source precedence is explicit.

    Football-data domestic/extra feeds are preferred to the Livescore archive. If the highest-priority source itself
    contains conflicting scores, the fixture is excluded. Rows with no recognised source retain the legacy behaviour:
    distinct scorelines remain visible rather than being silently swallowed.
    """
    if results is None or results.empty:
        return results
    need = ("country", "date", "home", "away")
    if not all(col in results.columns for col in need):
        return results
    source_priority = {"football-data": 0, "football-data-extra": 0, "livescore-archive": 1}
    keys = []
    for row in results[list(need)].itertuples(index=False, name=None):
        country, date, home, away = row
        try:
            day = pd.Timestamp(date).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            day = str(date)[:10]
        country_key = "" if pd.isna(country) else str(country).strip().casefold()
        keys.append("|".join((country_key, day, sporty.norm(home), sporty.norm(away))))
    out = results.assign(__fixture_key=keys)
    if {"hg", "ag"}.issubset(out.columns):
        excluded = set()
        resolved = 0
        for key, group in out.groupby("__fixture_key", sort=False):
            scores = group[["hg", "ag"]].dropna().drop_duplicates()
            if len(scores) <= 1:
                continue
            if "source" not in group.columns:
                continue
            priorities = group["source"].map(source_priority)
            if priorities.isna().any():
                continue
            best = priorities.min()
            preferred = group.loc[priorities == best]
            preferred_scores = preferred[["hg", "ag"]].dropna().drop_duplicates()
            if len(preferred_scores) == 1:
                score = preferred_scores.iloc[0]
                out = out[~out["__fixture_key"].eq(key) |
                          ((out["hg"] == score["hg"]) & (out["ag"] == score["ag"]))]
                resolved += 1
            else:
                excluded.add(key)
        if excluded:
            log.error("History integrity: excluded %d fixture(s) where the preferred source has conflicting final scores",
                      len(excluded))
            out = out[~out["__fixture_key"].isin(excluded)]
        if resolved:
            log.warning("History integrity: resolved %d cross-source score conflict(s) using source priority", resolved)
    before = len(out)
    subset = ["__fixture_key"] + (["hg", "ag"] if {"hg", "ag"}.issubset(out.columns) else [])
    out = out.drop_duplicates(subset=subset, keep="first")
    if len(out) < before:
        log.info("History integrity: removed %d duplicate result row(s)", before - len(out))
    return out.drop(columns="__fixture_key").reset_index(drop=True)


def make_long(results: pd.DataFrame, div_avgs: dict[str, DivAvg]) -> pd.DataFrame:
    """One row per team per match (perspective table) with league-normalised goals."""
    if results.empty:
        return pd.DataFrame()
    results = dedupe_results(results)
    g = div_avgs.get("__global__", DivAvg(1.45, 1.2, 0, float("nan"), float("nan")))
    mu_h = results["div"].map(lambda d: div_avgs.get(d, g).mu_h).astype(float)
    mu_a = results["div"].map(lambda d: div_avgs.get(d, g).mu_a).astype(float)
    common = {"country": results["country"], "date": results["date"], "div": results["div"],
              "league": results["league"]}
    hid = results["home_id"] if "home_id" in results.columns else pd.Series(None, index=results.index, dtype="object")
    aid = results["away_id"] if "away_id" in results.columns else pd.Series(None, index=results.index, dtype="object")
    col = lambda c: results[c] if c in results.columns else pd.Series(np.nan, index=results.index)  # noqa: E731
    cards_h = col("hy").fillna(0) + col("hr").fillna(0)
    cards_a = col("ay").fillna(0) + col("ar").fillna(0)
    cards_h = cards_h.where(col("hy").notna() | col("hr").notna())      # N/A stays N/A (never zero-filled)
    cards_a = cards_a.where(col("ay").notna() | col("ar").notna())
    eid = col("eid").astype(object).where(col("eid").notna(), None)
    common["eid"] = eid
    common["friendly"] = results["league"].astype(str).str.lower().str.contains("friendl")
    home = pd.DataFrame({**common, "team_id": hid, "opp_id": aid, "team": results["home"], "opp": results["away"], "venue": "H",
                         "gf": results["hg"], "ga": results["ag"],
                         "gf_norm": results["hg"] / mu_h, "ga_norm": results["ag"] / mu_a,
                         "xg_for": results["hxg"], "xg_against": results["axg"],
                         "sot_for": results["hst"], "sot_against": results["ast"],
                         "s_for": col("hs"), "s_against": col("as"), "c_for": col("hc"), "c_against": col("ac"),
                         "k_for": cards_h, "k_against": cards_a})
    away = pd.DataFrame({**common, "team_id": aid, "opp_id": hid, "team": results["away"], "opp": results["home"], "venue": "A",
                         "gf": results["ag"], "ga": results["hg"],
                         "gf_norm": results["ag"] / mu_a, "ga_norm": results["hg"] / mu_h,
                         "xg_for": results["axg"], "xg_against": results["hxg"],
                         "sot_for": results["ast"], "sot_against": results["hst"],
                         "s_for": col("as"), "s_against": col("hs"), "c_for": col("ac"), "c_against": col("hc"),
                         "k_for": cards_a, "k_against": cards_h})
    long = pd.concat([home, away], ignore_index=True)
    long["total"] = long["gf"] + long["ga"]
    long["o15"] = (long["total"] >= 2).astype(float)
    long["o25"] = (long["total"] >= 3).astype(float)
    long["o35"] = (long["total"] >= 4).astype(float)
    long["btts"] = ((long["gf"] > 0) & (long["ga"] > 0)).astype(float)
    long["cs"] = (long["ga"] == 0).astype(float)
    long["fts"] = (long["gf"] == 0).astype(float)
    return long.sort_values("date", ascending=False).reset_index(drop=True)


@dataclass
class TeamProfile:
    name: str
    n: int = 0
    n_eff: float = 0.0
    venue_n: int = 0
    gf: float = float("nan")
    ga: float = float("nan")
    venue_gf: float = float("nan")
    venue_ga: float = float("nan")
    att: float = 1.0
    dfc: float = 1.0
    rate_o15: float = float("nan")
    rate_o25: float = float("nan")
    rate_o35: float = float("nan")
    rate_btts: float = float("nan")
    rate_cs: float = float("nan")
    rate_fts: float = float("nan")
    last_n: int = 0
    last_o15: int = 0
    last_o25: int = 0
    last_btts: int = 0
    form5_goals: float = float("nan")
    xg_for: float = float("nan")
    xg_against: float = float("nan")
    sot_for: float = float("nan")
    sot_against: float = float("nan")
    last5: list = field(default_factory=list)
    venue_rate_o25: float = float("nan")
    venue_rate_btts: float = float("nan")
    venue_rate_o15: float = float("nan")
    venue_last5: list = field(default_factory=list)
    # ---- evidence layer (data-first engine): raw ratings before/after each step, raw observations, opponent context
    att_raw: float = float("nan")        # all-venue time-weighted league-normalised goals for (no shrinkage)
    def_raw: float = float("nan")
    att_venue_raw: float = float("nan")  # same, this venue only
    def_venue_raw: float = float("nan")
    venue_share: float = 0.0             # weight of the venue rates in the blend
    att_blend: float = float("nan")      # after the venue blend, before shrinkage
    def_blend: float = float("nan")
    matches: list = field(default_factory=list)   # raw observations used (newest first)
    friendlies_excluded: int = 0
    opp_att: float = float("nan")        # average raw attack / defence rating of the opponents faced (information only)
    opp_def: float = float("nan")
    att_opp_adj: float = float("nan")    # raw attack / opponents' defence (information only, not a model input)
    def_opp_adj: float = float("nan")

    @property
    def ok(self) -> bool:
        return self.n_eff >= CONFIG["MIN_EFF_MATCHES"]


def _valid_id(x) -> bool:
    return isinstance(x, str) and x.strip() != ""


TEAM_HIST_CACHE: dict = {}   # (id(long), country, team, team_id) -> slice; pure lookups, cleared per run
H2H_CACHE: dict = {}         # (id(results), country, home, away, limit, home_id, away_id) -> list; cleared per run
PROFILE_CACHE: dict = {}     # (id(long), country, team, venue, id(now), team_id) -> TeamProfile; cleared per run


def team_history(long: pd.DataFrame, country: str, team: str, team_id=None) -> pd.DataFrame:
    """A team's perspective rows: by Livescore id when known (any competition), else by country + name."""
    key = (id(long), country, team, team_id)
    hit = TEAM_HIST_CACHE.get(key)
    if hit is not None:
        return hit
    if long.empty:
        return long
    if _valid_id(team_id) and "team_id" in long.columns:
        rows = long[long["team_id"] == team_id]
        if not rows.empty:
            TEAM_HIST_CACHE[key] = rows
            return rows
    out = long[(long["country"] == country) & (long["team"] == team)]
    TEAM_HIST_CACHE[key] = out
    return out


def shrink_ratings(att: float, dfc: float, n_eff: float) -> tuple[float, float]:
    """Shrink a team's attack / defence ratings towards the league average (1.00).

    Two strengths of shrinkage (validated in backtest/model_variants.py, 2026-09-28): the attack/defence *ratio*
    (how much better one team is than the other) is more persistent than the overall goal *tempo*, so the ratio is
    shrunk with SHRINK_K_STRENGTH weighted matches and the tempo with SHRINK_K. In log space:
        s = (log att - log def) * n / (n + K_s)      t = (log att + log def) * n / (n + K)
        att = exp((t + s) / 2)                       def = exp((t - s) / 2)
    """
    if math.isnan(att) or math.isnan(dfc) or n_eff <= 0:
        return 1.0, 1.0
    K, K_s = CONFIG["SHRINK_K"], CONFIG["SHRINK_K_STRENGTH"]
    la, ld = math.log(max(att, 0.05)), math.log(max(dfc, 0.05))
    s = (la - ld) * n_eff / (n_eff + K_s)
    t = (la + ld) * n_eff / (n_eff + K)
    return math.exp((t + s) / 2), math.exp((t - s) / 2)


def rating_key(country: str, team: str, team_id=None):
    return ("id", team_id) if _valid_id(team_id) else ("name", country, team)


SEASON_STARTS: dict = {}       # div -> inferred start of the current season (quality.season_starts), set once per run
RAW_RATINGS: dict = {}         # rating_key -> (raw attack, raw defence), all venues, shrunk with SHRINK_K; opponent context only


def opp_strength(country: str, opp: str, opp_id=None) -> str | None:
    """Display-only opponent-strength bucket for the form-strip chips: the opponent's raw attack/defence
    (league-normalised, shrunk) vs its own league average. Presentation only — never a model input."""
    if not RAW_RATINGS or not opp:
        return None
    r = RAW_RATINGS.get(rating_key(country, opp, opp_id))
    if not r or r[0] != r[0] or r[1] != r[1]:        # missing or NaN
        return None
    idx = (float(r[0]) - float(r[1])) / 2.0
    return "strong" if idx >= 0.20 else "weak" if idx <= -0.20 else "mid"


def compute_raw_ratings(long: pd.DataFrame, now: datetime) -> dict:
    """First-pass raw rating of every team in the pool (time-weighted league-normalised goals, shrunk with SHRINK_K).
    Used only to describe the strength of the opponents a team has faced — it is not an input of the match model."""
    if long.empty:
        return {}
    df = long.copy()
    df["w"] = decay_weights(df["date"], now)
    df["key"] = [rating_key(c, t, i) for c, t, i in zip(df["country"], df["team"], df["team_id"])]
    df = df.sort_values("date", ascending=False)
    df["rank"] = df.groupby("key").cumcount()
    df = df[df["rank"] < CONFIG["MAX_MATCHES_PER_TEAM"]]
    df["wa"] = df["w"] * df["gf_norm"]
    df["wd"] = df["w"] * df["ga_norm"]
    g = df.groupby("key")[["w", "wa", "wd"]].sum()
    K = CONFIG["SHRINK_K"]
    att = (g["wa"] + K) / (g["w"] + K)
    dfc = (g["wd"] + K) / (g["w"] + K)
    return {k: (float(a), float(d)) for k, a, d in zip(g.index, att, dfc)}


def build_profile(long: pd.DataFrame, country: str, team: str, venue: str, now: datetime, team_id=None) -> TeamProfile:
    key = (id(long), country, team, venue, id(now), team_id)
    hit = PROFILE_CACHE.get(key)
    if hit is not None:
        return hit
    p = TeamProfile(name=team)
    if long.empty:
        return p
    rows = team_history(long, country, team, team_id)
    if rows.empty:
        return p
    # a club cannot play two matches on the same date with the same score, so that pair is a duplicate however the
    # opponent's name was written ("Dundee United" / "Dundee Utd"); the newest row is kept
    if {"date", "gf", "ga"}.issubset(rows.columns):
        rows = rows.drop_duplicates(subset=["date", "gf", "ga"], keep="first")
    # friendlies are excluded from the core statistics once the team has enough competitive matches; otherwise they
    # stay in and are flagged in the sample composition (never silently)
    if "friendly" in rows.columns and rows["friendly"].any():
        competitive = rows[~rows["friendly"]]
        if len(competitive) >= quality.FRIENDLY_MIN_COMPETITIVE:
            p.friendlies_excluded = int(min(len(rows), CONFIG["MAX_MATCHES_PER_TEAM"]) - min(len(competitive), CONFIG["MAX_MATCHES_PER_TEAM"]))
            rows = competitive
    rows = rows.head(CONFIG["MAX_MATCHES_PER_TEAM"])
    w = decay_weights(rows["date"], now)
    p.n = len(rows)
    p.n_eff = float(w.sum())
    p.gf, p.ga = wmean(rows["gf"], w), wmean(rows["ga"], w)
    att_all, def_all = wmean(rows["gf_norm"], w), wmean(rows["ga_norm"], w)
    p.att_raw, p.def_raw = att_all, def_all
    season_start = SEASON_STARTS.get(str(rows["div"].iloc[0])) if len(rows) else None
    p.matches = [quality.match_record(r, season_start) for r in rows.itertuples()]
    # opponent context (information only): average raw rating of the opponents in the sample
    if RAW_RATINGS:
        keys = [rating_key(r.country, r.opp, r.opp_id) for r in rows.itertuples()]
        oa = np.array([RAW_RATINGS.get(k, (np.nan, np.nan))[0] for k in keys], dtype=float)
        od = np.array([RAW_RATINGS.get(k, (np.nan, np.nan))[1] for k in keys], dtype=float)
        p.opp_att, p.opp_def = wmean(oa, w), wmean(od, w)
        if not math.isnan(p.opp_def) and p.opp_def > 0:
            p.att_opp_adj = att_all / p.opp_def
        if not math.isnan(p.opp_att) and p.opp_att > 0:
            p.def_opp_adj = def_all / p.opp_att

    vmask = (rows["venue"] == venue).to_numpy()
    p.venue_n = int(vmask.sum())
    if p.venue_n:
        wv = w[vmask]
        p.venue_gf = wmean(rows["gf"][vmask], wv)
        p.venue_ga = wmean(rows["ga"][vmask], wv)
        share = wv.sum() / (wv.sum() + CONFIG["VENUE_K"])
        p.venue_share = float(share)
        p.att_venue_raw, p.def_venue_raw = wmean(rows["gf_norm"][vmask], wv), wmean(rows["ga_norm"][vmask], wv)
        att = share * p.att_venue_raw + (1 - share) * att_all
        dfc = share * p.def_venue_raw + (1 - share) * def_all
        vrows = rows[vmask]
        p.venue_rate_o15 = wmean(vrows["o15"], wv)
        p.venue_rate_o25 = wmean(vrows["o25"], wv)
        p.venue_rate_btts = wmean(vrows["btts"], wv)
        p.venue_last5 = [{"date": r.date, "venue": r.venue, "opp": r.opp, "gf": int(r.gf), "ga": int(r.ga),
                          "league": r.league, "opp_s": opp_strength(r.country, r.opp, r.opp_id)} for r in vrows.head(5).itertuples()]
    else:
        att, dfc = att_all, def_all

    p.att_blend, p.def_blend = att, dfc
    p.att, p.dfc = shrink_ratings(att, dfc, p.n_eff)

    p.rate_o15 = wmean(rows["o15"], w)
    p.rate_o25 = wmean(rows["o25"], w)
    p.rate_o35 = wmean(rows["o35"], w)
    p.rate_btts = wmean(rows["btts"], w)
    p.rate_cs = wmean(rows["cs"], w)
    p.rate_fts = wmean(rows["fts"], w)

    last10 = rows.head(10)
    p.last_n = len(last10)
    p.last_o15 = int(last10["o15"].sum())
    p.last_o25 = int(last10["o25"].sum())
    p.last_btts = int(last10["btts"].sum())
    p.form5_goals = float(rows.head(5)["total"].mean())
    p.xg_for = float(last10["xg_for"].mean()) if last10["xg_for"].notna().any() else float("nan")
    p.xg_against = float(last10["xg_against"].mean()) if last10["xg_against"].notna().any() else float("nan")
    p.sot_for = float(last10["sot_for"].mean()) if last10["sot_for"].notna().any() else float("nan")
    p.sot_against = float(last10["sot_against"].mean()) if last10["sot_against"].notna().any() else float("nan")
    p.last5 = [{"date": r.date, "venue": r.venue, "opp": r.opp, "gf": int(r.gf), "ga": int(r.ga),
                "league": r.league, "opp_s": opp_strength(r.country, r.opp, r.opp_id)} for r in rows.head(5).itertuples()]
    PROFILE_CACHE[key] = p
    return p


def head_to_head(results: pd.DataFrame, country: str, home: str, away: str, limit: int = 10,
                 home_id=None, away_id=None) -> list[dict]:
    key = (id(results), country, home, away, limit, home_id, away_id)
    hit = H2H_CACHE.get(key)
    if hit is not None:
        return hit
    if results.empty:
        return []
    if _valid_id(home_id) and _valid_id(away_id) and "home_id" in results.columns:
        m = results[((results["home_id"] == home_id) & (results["away_id"] == away_id)) |
                    ((results["home_id"] == away_id) & (results["away_id"] == home_id))]
    else:
        m = results[(results["country"] == country) &
                    (((results["home"] == home) & (results["away"] == away)) |
                     ((results["home"] == away) & (results["away"] == home)))]
    if {"date", "hg", "ag"}.issubset(m.columns):
        m = m.drop_duplicates(subset=["date", "hg", "ag"], keep="first")
    m = m.sort_values("date", ascending=False).head(limit)
    out = [{"date": r.date, "home": r.home, "away": r.away, "hg": int(r.hg), "ag": int(r.ag),
            "league": r.league} for r in m.itertuples()]
    H2H_CACHE[key] = out
    return out


@dataclass
class MatchRow:
    fx: pd.Series
    home: TeamProfile
    away: TeamProfile
    lam_h: float          # expected goals used for every probability = the football-data model (lam == mod, kept for callers)
    lam_a: float
    mod_h: float          # model expected goals (football data only)
    mod_a: float
    mkt_h: float          # market-implied expected goals — comparison layer only, never a model input (nan without odds)
    mkt_a: float
    p_model: dict         # market -> model probability
    p_market_o25: float   # bookmaker-implied P(over 2.5) (comparison only)
    p_final: dict         # == p_model (the name is kept for the many callers). The PUBLISHED probability is
                          # policy.publish_p(p_model, de-vigged market) — see policy.py, 2026-10-27
    hist: dict            # market -> average historical hit-rate of both teams (information only)
    h2h: list
    div_avg: DivAvg
    extra: markets.ExtraMarkets = field(default_factory=markets.ExtraMarkets)
    sb: dict | None = None        # Sportybet prices (main markets) or None when not matched
    sb_event: dict | None = None  # Sportybet event meta (id, names)
    sb_full: dict | None = None   # full Sportybet market list (corners / cards), dossier matches only
    sb_asof: str | None = None    # when prices were carried forward from a previous run (fetch failed)
    fair: dict = field(default_factory=dict)   # market-implied probabilities of the shortlist markets (comparison only)
    trends: dict = field(default_factory=dict) # plain-language team / match / h2h trends (v4)
    mkt_source: str = ""          # where the market xG comes from ("reference odds" / "Sportybet")
    x12_market: dict | None = None  # de-margined bookmaker 1X2 (comparison only)
    audit: dict = field(default_factory=dict)  # evidence / quality / explanation / warnings (quality.py), filled in main()
    scores: list = field(default_factory=list)  # top scorelines [[home, away, p], ...] from the Dixon-Coles matrix
    sheet: dict | None = None  # user's Google Sheet V1 bookmaker model (comparison only; never a Mr 2 Odds input)

    @property
    def basis(self) -> str:
        return "model"

    @property
    def data_ok(self) -> bool:
        return self.home.ok and self.away.ok

    @property
    def label(self) -> str:
        return f"{self.fx['home']} v {self.fx['away']}"


def analyse(fx: pd.Series, long: pd.DataFrame, results: pd.DataFrame,
            div_avgs: dict[str, DivAvg], now: datetime, h2h_pool: pd.DataFrame | None = None) -> MatchRow:
    g = div_avgs.get("__global__", DivAvg(1.45, 1.2, 0, float("nan"), float("nan")))
    da = div_avgs.get(fx["div"], g)
    hid, aid = fx.get("home_id"), fx.get("away_id")
    H = build_profile(long, fx["country"], fx["home"], "H", now, hid)
    A = build_profile(long, fx["country"], fx["away"], "A", now, aid)

    rho = CONFIG["DC_RHO"]
    # ---- the football-data model: league baseline x attack x opponent defence -> Dixon-Coles score matrix.
    # Bookmaker odds play no part here (data-first engine, 2026-09-28).
    mod_h = min(max(da.mu_h * H.att * A.dfc, 0.15), 4.5)
    mod_a = min(max(da.mu_a * A.att * H.dfc, 0.15), 4.5)
    M = score_matrix(mod_h, mod_a, rho)
    p_model = probs_from_matrix(M)
    lam_h, lam_a = mod_h, mod_a
    p_final = dict(p_model)

    # ---- market layer (comparison only): implied O2.5 and market-implied expected goals from the reference odds
    oo, ou = fx["odds_over"], fx["odds_under"]
    if pd.notna(oo) and pd.notna(ou) and oo > 1 and ou > 1:
        p_mkt = (1 / oo) / (1 / oo + 1 / ou)
    else:
        p_mkt = float("nan")
    mk = market_lambdas(fx["odds_h"], fx["odds_d"], fx["odds_a"], oo, ou)
    if mk is not None:
        mkt_h, mkt_a = mk
    else:
        mkt_h = mkt_a = float("nan")
    hist = {
        "O15": float(np.nanmean([H.rate_o15, A.rate_o15])) if H.n and A.n else float("nan"),
        "O25": float(np.nanmean([H.rate_o25, A.rate_o25])) if H.n and A.n else float("nan"),
        "BTTS": float(np.nanmean([H.rate_btts, A.rate_btts])) if H.n and A.n else float("nan"),
    }
    row = MatchRow(fx, H, A, lam_h, lam_a, mod_h, mod_a, mkt_h, mkt_a, p_model, p_mkt, p_final, hist,
                   head_to_head(h2h_pool if h2h_pool is not None else results, fx["country"], fx["home"], fx["away"],
                                home_id=hid, away_id=aid), da)
    row.scores = top_scorelines(M)
    if mk is not None:
        row.mkt_source = "reference odds (football-data.co.uk)"
    # ---- extra markets (v3): 1X2 / DC and team goals from the same model score matrix; corners, cards own models
    ex = row.extra
    ex.x12 = markets.one_x_two(M)
    oh, od, oa = sharp_1x2(fx)
    if all(_ok(v) for v in (oh, od, oa)):
        mH, mD, mA = markets.power_demargin([oh, od, oa])
        row.x12_market = {"H": mH, "D": mD, "A": mA, "source": "reference odds"}
    ex.tg = markets.team_goals(M)
    # corners / cards: main leagues from football-data; elsewhere from the archived Livescore match statistics once
    # both teams have enough matches with stats
    min_n = 0 if fx["source"] == "main" else CONFIG["WORLD_COUNT_MIN_N"]
    cm = MODELS.get("corners")
    if cm is not None:
        ex.corners = cm.expect(fx["country"], fx["home"], fx["away"], fx["div"])
        if ex.corners is not None and (ex.corners.h_n < min_n or ex.corners.a_n < min_n):
            ex.corners = None
        ex.corner_p = markets.count_lines(ex.corners, markets.CORNERS)
    km = MODELS.get("cards")
    if km is not None:
        ex.cards = km.expect(fx["country"], fx["home"], fx["away"], fx["div"], fx.get("referee", "") or "")
        if ex.cards is not None and (ex.cards.h_n < min_n or ex.cards.a_n < min_n):
            ex.cards = None
        ex.card_p = markets.count_lines(ex.cards, markets.CARDS)
    so, su = sharp_ou(fx)
    ex.p_o25_fair = markets.fair_two_way(so, su)      # market-implied O2.5 from the reference odds (comparison only)
    # User's Google Sheet V1 — filled from this match, evaluated with the sheet's own formulas.
    # Comparison only: p_model / p_final / extra markets are not read from it.
    import sheet_model as sheetmod
    row.sheet = sheetmod.build(fx, H, A, da, ex.x12, ex.tg, p_model)
    return row


MODELS: dict = {}   # corners / cards count models, built once per run in main()


def research_support(row: "MatchRow") -> str:
    """How much the feed actually publishes for this fixture — the honest ceiling on research quality.

    Derived from the evidence `build_audits()` has already assembled: how many archived matches of each team
    carry real match statistics (xG / corners). 'full' when both sides have enough, 'partial' when only one or
    few, 'none' when the feed publishes nothing for this competition (the ~214 registry competitions).

    It grades *information availability* and never a probability — a competition we cannot see into must report
    LOW/INSUFFICIENT research quality instead of pretending to have researched it."""
    try:
        ev = (row.audit or {}).get("evidence") or {}

        def n_stats(side: str) -> int:
            ms = ((ev.get(side) or {}).get("matches") or [])
            return sum(1 for m in ms if m.get("xg_for") is not None or m.get("corners_for") is not None)

        h, a = n_stats("home"), n_stats("away")
        if h >= 5 and a >= 5:
            return "full"
        return "partial" if (h + a) > 0 else "none"
    except Exception:  # noqa: BLE001 - a grading helper must never break the run
        return "partial"


def research_prob_fn(lam_h: float, lam_a: float) -> dict:
    """The *existing* model maths, exposed to the research layer so an adjustment re-runs exactly the code the
    base probability came from (Dixon-Coles matrix -> market probabilities). Nothing new is computed here."""
    return probs_from_matrix(score_matrix(lam_h, lam_a, CONFIG["DC_RHO"]))


def research_apply(row: "MatchRow", lam_h: float, lam_a: float, probs: dict) -> None:
    """Apply a bounded context adjustment to one fixture.

    `p_model` (the base statistical probability) and `mod_h/mod_a` (the model's own expected goals) are left
    exactly as the model produced them; only `p_final` and everything derived from the score matrix are updated,
    so every published market stays internally consistent (P(O1.5) >= P(O2.5), 1X2 summing to 1, BTTS agreeing
    with the goal markets)."""
    M = score_matrix(lam_h, lam_a, CONFIG["DC_RHO"])
    row.lam_h, row.lam_a = lam_h, lam_a
    row.p_final = dict(probs)
    row.scores = top_scorelines(M)
    row.extra.x12 = markets.one_x_two(M)
    row.extra.tg = markets.team_goals(M)


def build_audits(rows: list[MatchRow], now: datetime) -> None:
    """Fill MatchRow.audit: sample evidence of both teams, head-to-head strength, data quality, the lambda
    explanation, the market comparison layer and the automatic model-v-raw-data warnings."""
    n_fail = 0
    for r in rows:
        try:
            own_div = str(r.fx["div"])
            ev_h = quality.team_evidence(r.home, own_div, now)
            ev_a = quality.team_evidence(r.away, own_div, now)
            h2h = quality.h2h_evidence(r.h2h, now)
            q = quality.data_quality(r, ev_h, ev_a, h2h, now)
            mkt = quality.market_layer(r)
            n_min = min(r.home.n, r.away.n)
            conf = {k: quality.confidence(r.p_model.get(k), q, n_min) for k in ("O15", "O25", "O35", "BTTS")}
            conf["X12"] = quality.confidence(r.extra.x12.get("H") if r.extra.x12 else None, q, n_min)
            conf["TG"] = quality.confidence(r.extra.tg.get("H_o05") if r.extra.tg else None, q, n_min)
            r.audit = {"evidence": {"home": ev_h, "away": ev_a}, "h2h": h2h, "quality": q, "confidence": conf,
                       "explain": quality.explanation(r, ev_h, ev_a, CONFIG), "market": mkt,
                       "warnings": quality.warnings_for(r, ev_h, ev_a, h2h, q, mkt, CONFIG)}
        except Exception as exc:  # noqa: BLE001
            n_fail += 1
            if n_fail <= 3:
                log.warning("Audit failed for %s: %s", r.label, exc)
            r.audit = {}
    if n_fail:
        log.warning("Audit failed for %d of %d matches", n_fail, len(rows))


def _ok(v) -> bool:
    return v is not None and not (isinstance(v, float) and math.isnan(v)) and v > 1


def sharp_1x2(fx: pd.Series):
    """Best available reference prices for the 1X2 fair probability: Betfair Exchange, else market average."""
    if all(_ok(fx.get(c)) for c in ("bfe_h", "bfe_d", "bfe_a")):
        return fx["bfe_h"], fx["bfe_d"], fx["bfe_a"]
    return fx.get("odds_h"), fx.get("odds_d"), fx.get("odds_a")


def sharp_ou(fx: pd.Series):
    if all(_ok(fx.get(c)) for c in ("bfe_over", "bfe_under")):
        return fx["bfe_over"], fx["bfe_under"]
    return fx.get("odds_over"), fx.get("odds_under")


def attach_prices(rows: list[MatchRow], sbmap: dict, todays: pd.DataFrame) -> None:
    """Attach Sportybet prices to rows and complete the MARKET layer (comparison only).

    Nothing here touches a model probability. The market layer consists of: the de-margined Sportybet 1X2
    (x12_market), the market-implied probabilities of the shortlist markets (r.fair) and the market-implied
    expected goals (mkt_h / mkt_a) — taken from the feed's reference odds when present, else derived from the
    Sportybet 1X2 + Over/Under 2.5 prices.

    sbmap is keyed by *todays* index. `rows` is a subset (the depth gate drops thin fixtures), so we
    look up by fixture identity — never zip(todays.index, rows). That zip painted Kaizer Chiefs onto
    Bristol City (and shifted Sportybet names across the app) whenever an earlier fixture was skipped.
    """
    ev_by_key = {}
    if todays is not None and not getattr(todays, "empty", True):
        for i, f in todays.iterrows():
            ev = (sbmap or {}).get(i)
            if ev and sporty.event_fits(f, ev):
                ev_by_key[sporty.fx_key(f)] = ev
    for r in rows:
        ev = ev_by_key.get(sporty.fx_key(r.fx))
        if ev and sporty.event_fits(r.fx, ev):
            r.sb_event = {k: ev[k] for k in ("id", "home", "away", "country", "tournament", "ko") if k in ev}
            r.sb = ev["markets"]
        elif getattr(r, "sb_event", None) and not sporty.event_fits(r.fx, r.sb_event):
            # a carried event from a previous run that belongs to another match — drop it
            r.sb_event = None
            r.sb = None
            r.sb_full = None
        ex = r.extra
        sb = r.sb or {}
        sb1x2 = sb.get("1X2")
        ou = sb.get("OU", {}).get(2.5) if sb else None
        if sb1x2 and all(sb1x2):
            mH, mD, mA = markets.power_demargin(list(sb1x2))
            r.x12_market = {"H": mH, "D": mD, "A": mA, "source": "Sportybet"}
        # market-implied expected goals from Sportybet when the feed has no reference odds
        if math.isnan(r.mkt_h) and sb1x2 and all(sb1x2) and ou and ou[0] and ou[1]:
            mk = market_lambdas(sb1x2[0], sb1x2[1], sb1x2[2], ou[0], ou[1])
            if mk is not None:
                r.mkt_h, r.mkt_a = mk
                r.mkt_source = "Sportybet 1X2 + O/U 2.5"
        # market-implied probabilities of the shortlist markets (Sportybet first, else reference odds)
        fair_sb = markets.fair_two_way(ou[0], ou[1]) if ou and ou[0] and ou[1] else float("nan")
        r.fair = {"O25": fair_sb if not math.isnan(fair_sb) else ex.p_o25_fair}
        ou15 = sb.get("OU", {}).get(1.5) if sb else None
        r.fair["O15"] = markets.fair_two_way(ou15[0], ou15[1]) if ou15 and ou15[0] and ou15[1] else float("nan")
        btts = sb.get("BTTS") if sb else None
        r.fair["BTTS"] = markets.fair_two_way(btts[0], btts[1]) if btts and btts[0] and btts[1] else float("nan")


def avg_prices(fx: pd.Series) -> dict | None:
    """Reference-market diagnostic only; never use these prices to generate bet selections."""
    h, d, a = fx.get("odds_h"), fx.get("odds_d"), fx.get("odds_a")
    if not all(_ok(v) for v in (h, d, a)):
        return None
    dc = lambda o1, o2: 1 / (1 / o1 + 1 / o2)
    out = {"1X2": (h, d, a), "DC": {"1X": dc(h, d), "12": dc(h, a), "X2": dc(d, a)}}
    if _ok(fx.get("odds_over")) and _ok(fx.get("odds_under")):
        out["OU"] = {2.5: (fx["odds_over"], fx["odds_under"])}
    return out


def sb_price(r: MatchRow, mkt: str):
    """Sportybet price for a shortlist market (O15 / O25 / BTTS) or None."""
    if not r.sb:
        return None
    if mkt == "BTTS":
        return (r.sb.get("BTTS") or (None, None))[0]
    line = 1.5 if mkt == "O15" else 2.5
    return (r.sb.get("OU", {}).get(line) or (None, None))[0]


# ----------------------------------------------------------------------------- run schedule / parlays
def run_desc(label: str, tz: bool = False) -> str:
    """'run 07:00' / 'manual run 15:05' (+ timezone label)."""
    txt = f"manual run {label[7:]}" if str(label).startswith("manual") else f"run {label}"
    return f"{txt} {TZL}" if tz else txt


def run_schedule(now: datetime) -> tuple[str, datetime]:
    """(run label, window end). Runs close to a report hour (07/12/17) are the full-report runs and keep the
    plain 'HH:MM' label; the half-hourly refreshes in between are 'auto HH:MM'; dispatches are 'manual HH:MM'."""
    hours = CONFIG["RUN_HOURS"]
    todays = [now.replace(hour=h, minute=0, second=0, microsecond=0) for h in hours]
    event = os.getenv("GITHUB_EVENT_NAME", "")
    label = f"manual {now:%H:%M}" if event == "workflow_dispatch" or not event else f"auto {now:%H:%M}"
    # the first run within 90 min after a report hour that has not yet produced that report is the report run
    # (GitHub's cron is often 5-30 min late; a crashed run is retried by the next half-hourly one)
    done = _report_marks().get(now.strftime("%Y-%m-%d"), [])
    for t in todays:
        if -5 * 60 <= (now - t).total_seconds() <= 90 * 60 and f"{t:%H:%M}" not in done:
            label = f"{t:%H:%M}"
            break
    nxt = [t for t in todays if t > now + timedelta(minutes=20)]
    window_end = nxt[0] if nxt else (todays[0] + timedelta(days=1))
    return label, window_end


def is_report_run(label: str) -> bool:
    return not label.startswith(("auto", "manual"))


REPORT_MARKS_FILE = DATA_DIR / "report_marks.json"


def _report_marks() -> dict:
    try:
        return json.loads(REPORT_MARKS_FILE.read_text(encoding="utf-8")) if REPORT_MARKS_FILE.exists() else {}
    except Exception:
        return {}


def mark_report_run(now: datetime, label: str) -> None:
    """Remember that today's report for this hour went out (keeps the last 3 days)."""
    marks = _report_marks()
    day = now.strftime("%Y-%m-%d")
    marks.setdefault(day, [])
    if label not in marks[day]:
        marks[day].append(label)
    for k in sorted(marks)[:-3]:
        marks.pop(k, None)
    REPORT_MARKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MARKS_FILE.write_text(json.dumps(marks, indent=1), encoding="utf-8")


def build_run_parlays(rows: list[MatchRow], now: datetime, window_end: datetime, sb_ok: bool) -> dict:
    """Legs from priced matches kicking off before the next run; whole window if too thin."""
    start = now + timedelta(minutes=10)
    # Never turn reference/average bookmaker prices into bet selections.
    # A partial live feed or recent verified cache may still price individual rows;
    # rows without an actual Sportybet price set are excluded.
    source = "Sportybet" if sb_ok else "Sportybet verified prices"

    def legs_for(rs):
        legs = []
        for r in rs:
            if not r.data_ok or not isinstance(r.sb, dict) or not r.sb:
                continue
            legs += parlay_mod.candidate_legs(r.fx, r.extra.x12, r.p_model["O25"], r.sb, source)
        return legs

    short = [r for r in rows if start <= r.fx["kickoff"] <= window_end]
    legs = legs_for(short)
    extended = False
    if len({l.key for l in legs}) < CONFIG["PARLAY_MIN_MATCHES"]:
        legs = legs_for([r for r in rows if r.fx["kickoff"] >= start])
        extended = True
    lo, hi = CONFIG["PARLAY_ODDS"]
    built = parlay_mod.build_parlays(legs, lo, hi, CONFIG["PARLAYS_PER_RUN"])
    return {"parlays": built, "legs": legs, "extended": extended, "source": source,
            "n_matches": len({l.key for l in legs})}


def select_picks(rows: list[MatchRow]) -> dict[str, list[MatchRow]]:
    picks: dict[str, list[MatchRow]] = {}
    for mkt, thr in CONFIG["THRESHOLDS"].items():
        if not policy.allowed(mkt):
            # 2026-10-27: BTTS is still modelled and still tracked (the forward test is how it gets recalibrated) but
            # it is no longer published as a pick — 15 pp optimistic without a price to anchor it.
            picks[mkt] = []
            continue
        # backtest: team hit-rate floors and model-vs-market filters added nothing once the
        # probabilities were calibrated, so the rule is simply "final probability >= threshold"
        cand = [r for r in rows if r.data_ok and r.p_final[mkt] >= thr["p"]]
        cand.sort(key=lambda r: r.p_final[mkt], reverse=True)
        picks[mkt] = cand[: CONFIG["MAX_PICKS"]]
    return picks


# ----------------------------------------------------------------------------- tracker
TRACKER_COLS = ["match_date", "kickoff", "country", "div", "league", "home", "away", "market",
                "p_model", "p_market", "p_final", "odds", "status", "score", "total_goals",
                "settled_on", "report_date"]


def load_tracker() -> pd.DataFrame:
    if TRACKER_FILE.exists():
        t = pd.read_csv(TRACKER_FILE, dtype=str, keep_default_na=False)
        for c in TRACKER_COLS:
            if c not in t.columns:
                t[c] = ""
        return t[TRACKER_COLS]
    return pd.DataFrame(columns=TRACKER_COLS)


def settle_tracker(t: pd.DataFrame, results: pd.DataFrame, today: datetime) -> pd.DataFrame:
    if t.empty:
        return t
    t = t.copy()
    for i, r in t[t["status"] == "pending"].iterrows():
        mdate = pd.Timestamp(r["match_date"])
        if not results.empty:
            m = results[(results["home"] == r["home"]) & (results["away"] == r["away"]) &
                        (results["country"] == r["country"]) &
                        ((results["date"] - mdate).abs() <= pd.Timedelta(days=3))]
            if not m.empty:
                row = m.iloc[0]
                hg, ag = int(row["hg"]), int(row["ag"])
                total = hg + ag
                hit = {"O15": total >= 2, "O25": total >= 3, "BTTS": hg > 0 and ag > 0}[r["market"]]
                t.loc[i, ["status", "score", "total_goals", "settled_on"]] = [
                    "hit" if hit else "miss", f"{hg}-{ag}", str(total), today.strftime("%Y-%m-%d")]
                continue
        if (pd.Timestamp(today.date()) - mdate).days > 21:
            t.loc[i, ["status", "settled_on"]] = ["void", today.strftime("%Y-%m-%d")]
    return t


def add_picks(t: pd.DataFrame, picks: dict[str, list[MatchRow]], today: datetime) -> pd.DataFrame:
    existing = set(zip(t["match_date"], t["home"], t["away"], t["market"]))
    new = []
    for mkt, rows in picks.items():
        for r in rows:
            key = (r.fx["date"].strftime("%Y-%m-%d"), r.fx["home"], r.fx["away"], mkt)
            if key in existing:
                continue
            existing.add(key)
            odds = r.fx["odds_over"] if mkt == "O25" else float("nan")
            new.append({
                "match_date": key[0], "kickoff": r.fx["kickoff"].strftime("%Y-%m-%d %H:%M"),
                "country": r.fx["country"], "div": r.fx["div"], "league": r.fx["league"],
                "home": r.fx["home"], "away": r.fx["away"], "market": mkt,
                "p_model": f"{r.p_model[mkt]:.3f}",
                "p_market": "" if math.isnan(r.p_market_o25) or mkt != "O25" else f"{r.p_market_o25:.3f}",
                "p_final": f"{r.p_final[mkt]:.3f}",
                "odds": "" if pd.isna(odds) else f"{odds:.2f}",
                "status": "pending", "score": "", "total_goals": "", "settled_on": "",
                "report_date": today.strftime("%Y-%m-%d"),
            })
    if new:
        t = pd.concat([t, pd.DataFrame(new, columns=TRACKER_COLS)], ignore_index=True)
    return t


def tracker_summary(t: pd.DataFrame, today: datetime) -> dict:
    out = {}
    if t.empty:
        return out
    recent_cut = (today - timedelta(days=30)).strftime("%Y-%m-%d")
    for mkt in MARKETS:
        s = t[t["market"] == mkt]
        settled = s[s["status"].isin(["hit", "miss"])]
        hits = int((settled["status"] == "hit").sum())
        rec = settled[settled["match_date"] >= recent_cut]
        rec_hits = int((rec["status"] == "hit").sum())
        info = {"settled": len(settled), "hits": hits,
                "rate": hits / len(settled) if len(settled) else float("nan"),
                "recent_settled": len(rec), "recent_hits": rec_hits,
                "recent_rate": rec_hits / len(rec) if len(rec) else float("nan"),
                "pending": int((s["status"] == "pending").sum()),
                "avg_odds": float("nan"), "roi": float("nan")}
        if mkt == "O25":
            with_odds = settled[settled["odds"] != ""]
            if len(with_odds):
                odds = pd.to_numeric(with_odds["odds"], errors="coerce")
                won = (with_odds["status"] == "hit").astype(float)
                info["avg_odds"] = float(odds.mean())
                info["roi"] = float(((odds * won).sum() - len(with_odds)) / len(with_odds))
        out[mkt] = info
    return out


# ----------------------------------------------------------------------------- rendering
def ko(r: MatchRow) -> str:
    k = r.fx["kickoff"]
    return k.strftime("%a %d %b %H:%M") if r.fx["time_known"] else k.strftime("%a %d %b (time TBC)")


def comp(r: MatchRow) -> str:
    return f"{r.fx['country']} · {r.fx['league']}"


def form_str(r: MatchRow, mkt: str) -> str:
    H, A = r.home, r.away
    attr = {"O15": "last_o15", "O25": "last_o25", "BTTS": "last_btts"}[mkt]
    return f"H {getattr(H, attr)}/{H.last_n} · A {getattr(A, attr)}/{A.last_n}"


def market_str(r: MatchRow) -> str:
    if math.isnan(r.p_market_o25):
        return "–"
    return f"{r.fx['odds_over']:.2f} ({pct(r.p_market_o25)})"


def basis_str(r: MatchRow) -> str:
    """Data-quality label of the match (the probability itself is always the football-data model)."""
    q = (r.audit or {}).get("quality") or {}
    return {"High": "🟢 High", "Medium": "🟡 Medium", "Low": "🔴 Low"}.get(q.get("overall"), "–")


def market_pct(r: MatchRow, mkt: str) -> str:
    """Market-implied probability of a shortlist market (comparison only)."""
    p = (r.fair or {}).get(mkt)
    if p is None or math.isnan(p):
        return "–"
    return pct(p)


def render_pick_table(rows: list[MatchRow], mkt: str) -> list[str]:
    L = []
    if not rows:
        L.append("_No match met the criteria today._")
        return L
    if mkt == "O25":
        L.append(f"| # | Kick-off ({TZL}) | Competition | Match | Model | Rating | Market (odds) | Market implied | Data quality | Last-10 form | Model xG |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for i, r in enumerate(rows, 1):
            L.append(f"| {i} | {ko(r)} | {comp(r)} | **{r.label}** | **{pct(r.p_model['O25'])}** | {stars(r.p_model['O25'], mkt)} | "
                     f"{market_str(r)} | {market_pct(r, 'O25')} | {basis_str(r)} | {form_str(r, mkt)} | "
                     f"{r.mod_h:.1f} – {r.mod_a:.1f} |")
    else:
        L.append(f"| # | Kick-off ({TZL}) | Competition | Match | Model | Rating | Market implied | Data quality | Last-10 form | Model xG |")
        L.append("|---|---|---|---|---|---|---|---|---|---|")
        for i, r in enumerate(rows, 1):
            L.append(f"| {i} | {ko(r)} | {comp(r)} | **{r.label}** | **{pct(r.p_model[mkt])}** | "
                     f"{stars(r.p_model[mkt], mkt)} | {market_pct(r, mkt)} | {basis_str(r)} | {form_str(r, mkt)} | "
                     f"{r.mod_h:.1f} – {r.mod_a:.1f} |")
    return L


def render_tracker(summary: dict) -> list[str]:
    L = ["| Market | Settled | Hits | Hit rate | Last 30 days | Pending | Avg odds | Flat-stake return |",
         "|---|---|---|---|---|---|---|---|"]
    if not summary:
        L.append("| – | 0 | 0 | – | – | 0 | – | – |")
        return L
    for mkt, name in MARKETS.items():
        s = summary.get(mkt)
        if not s:
            continue
        recent = f"{s['recent_hits']}/{s['recent_settled']} ({pct(s['recent_rate'])})" if s["recent_settled"] else "–"
        roi = "–" if math.isnan(s["roi"]) else f"{100 * s['roi']:+.1f}%"
        L.append(f"| {name} | {s['settled']} | {s['hits']} | {pct(s['rate'])} | {recent} | {s['pending']} | "
                 f"{f2(s['avg_odds'])} | {roi} |")
    return L


def render_team_block(p: TeamProfile, venue_label: str) -> list[str]:
    L = [f"**{p.name}** ({venue_label}) — {p.n} matches used (weighted {p.n_eff:.1f}), {p.venue_n} {venue_label.lower()}",
         "", "| Stat | Value |", "|---|---|",
         f"| Goals for / against per game | {f2(p.gf)} / {f2(p.ga)} |",
         f"| {venue_label} goals for / against | {f2(p.venue_gf)} / {f2(p.venue_ga)} |",
         f"| Attack / defence strength (1.00 = league avg) | {f2(p.att)} / {f2(p.dfc)} |",
         f"| Over 1.5 / 2.5 / 3.5 rate | {pct(p.rate_o15)} / {pct(p.rate_o25)} / {pct(p.rate_o35)} |",
         f"| BTTS rate | {pct(p.rate_btts)} |",
         f"| Clean sheets / failed to score | {pct(p.rate_cs)} / {pct(p.rate_fts)} |",
         f"| Avg total goals, last 5 | {f2(p.form5_goals)} |"]
    if not math.isnan(p.xg_for):
        L.append(f"| xG for / against (last 10) | {f2(p.xg_for)} / {f2(p.xg_against)} |")
    if not math.isnan(p.sot_for):
        L.append(f"| Shots on target for / against (last 10) | {p.sot_for:.1f} / {p.sot_against:.1f} |")
    if p.last5:
        parts = []
        for m in p.last5:
            res = "W" if m["gf"] > m["ga"] else ("L" if m["gf"] < m["ga"] else "D")
            parts.append(f"{res} {m['gf']}-{m['ga']} {'v' if m['venue'] == 'H' else '@'} {m['opp']}")
        L.append(f"| Last 5 | {' · '.join(parts)} |")
    L.append("")
    return L


def render_context(cx: dict) -> list[str]:
    """One or two lines showing BASE probability, the context adjustment, the FINAL probability, the research
    quality, the reasons and any conflict — the same separation the specification asks for, without bloat."""
    base = cx.get("base") or {}
    final = cx.get("final") or {}
    if not base:
        return []
    adj = [a for a in (cx.get("adjustments") or []) if float(a.get("lam_pct") or 0.0) != 0.0]
    reasons = [(a, (a.get("pp") or {})) for a in adj]
    # When nothing adjusted, say *why* using the most informative rule that actually evaluated something —
    # "rest is adequate" or "normal weather" beats the placeholder of a category that is not scored yet.
    order = {"fatigue": 0, "weather": 1, "lineup": 2, "motivation": 3}
    evaluated = [a for a in (cx.get("adjustments") or [])
                 if not float(a.get("lam_pct") or 0.0)
                 and "not enabled" not in str(a.get("reason")) and "not scored" not in str(a.get("reason"))
                 and not str(a.get("reason")).startswith("no ")]
    strongest = (min(evaluated, key=lambda a: order.get(str(a.get("cat")), 9)) if evaluated else
                 max((a for a in (cx.get("adjustments") or []) if not float(a.get("lam_pct") or 0.0)),
                     key=lambda a: len(a.get("reason") or ""), default=None))
    d25 = 100.0 * (float(final.get("O25") or 0.0) - float(base.get("O25") or 0.0))
    bits = [f"**BASE (statistical model)** O2.5 {pct(base.get('O25'))} · BTTS {pct(base.get('BTTS'))}"]
    if adj and abs(d25) > 0.05:
        bits.append(f"**LIVE CONTEXT** {d25:+.1f} pp on O2.5")
        bits.append(f"**FINAL** O2.5 {pct(final.get('O25'))} · BTTS {pct(final.get('BTTS'))}")
    else:
        bits.append("**LIVE CONTEXT** no adjustment (no qualifying evidence)")
        bits.append(f"**FINAL** = BASE (O2.5 {pct(final.get('O25', base.get('O25')))})")
    bits.append(f"**RESEARCH QUALITY {cx.get('quality', 'N/A')}**")
    L = ["* " + " · ".join(bits)]
    for a, pp in reasons[:3]:
        dpp = float(pp.get("O25") or 0.0) if pp else 0.0                # signed, on the headline market
        L.append(f"  * context **{a.get('cat')}** · {dpp:+.1f} pp on O2.5 — {html.escape(str(a.get('reason') or ''))}"
                 + (f" _({', '.join(a.get('sources') or [])[:90]})_" if a.get("sources") else ""))
    if strongest is not None and not reasons:
        L.append(f"  * context: no adjustment — {html.escape(str(strongest.get('reason') or ''))}")
    for c in (cx.get("conflicts") or [])[:2]:
        L.append(f"  * ⚠️ conflicting sources ({html.escape(str(c.get('source_a')))} vs {html.escape(str(c.get('source_b')))}"
                 f") — resolution: {html.escape(str(c.get('resolution')))} · impact: {html.escape(str(c.get('impact')))}")
    # prefer a genuine availability report over whatever headline happened to come first
    press = [f for f in (cx.get("facts") or []) if f.get("confidence") == "press" and not f.get("stale")]
    flagged = [f for f in press if str(f.get("kind") or "").endswith(("_out", "_in"))]
    for f in (flagged or press)[:1]:
        L.append(f"  * reported ({html.escape(str(f.get('source')))}): {html.escape(str(f.get('text'))[:150])}")
    L.append(f"  * research quality: {'; '.join(cx.get('quality_reasons') or [])} · facts {cx.get('n_facts', 0)} · "
             f"updated {cx.get('updated', '')}")
    return L


def render_details(r: MatchRow) -> list[str]:
    L = [f"<details><summary><b>{html.escape(r.label)}</b> — {html.escape(comp(r))}, {ko(r)} · "
         f"O2.5 {pct(r.p_final['O25'])} · BTTS {pct(r.p_final['BTTS'])}"
         f"{'' if r.data_ok else ' · ⚠️ low data'}</summary>", ""]
    q = (r.audit or {}).get("quality") or {}
    conf = (r.audit or {}).get("confidence") or {}
    L.append(f"* **Model xG {r.mod_h:.2f} – {r.mod_a:.2f}** (total {r.mod_h + r.mod_a:.2f}, football data only) · "
             f"P(O1.5) **{pct(r.p_model['O15'])}** · P(O2.5) **{pct(r.p_model['O25'])}** · P(O3.5) {pct(r.p_model['O35'])} · "
             f"P(BTTS) **{pct(r.p_model['BTTS'])}** · confidence {conf.get('O25', 'N/A')}")
    L.append(f"* Market xG: " + (f"{r.mkt_h:.2f} – {r.mkt_a:.2f} (total {r.mkt_h + r.mkt_a:.2f}, {r.mkt_source}; comparison only, not a model input)"
                                 if not math.isnan(r.mkt_h) else "N/A (no market prices)")
             + f" · Data quality **{q.get('overall', 'N/A')}** ({q.get('score', 'N/A')}) · samples {r.home.n} / {r.away.n} matches "
               f"({quality.evidence_label(r.home.n)} / {quality.evidence_label(r.away.n)})")
    for w in ((r.audit or {}).get("warnings") or [])[:6]:
        L.append(f"* {'⚠️' if w['level'] == 'warn' else 'ℹ️'} {html.escape(w['text'])}")
    sqd = getattr(r, "squad", None) or {}
    if sqd.get("home") or sqd.get("away"):
        h_, a_ = sqd.get("home") or {}, sqd.get("away") or {}
        L.append(f"* Squad value (Transfermarkt): {html.escape(r.fx['home'])} **{squads_mod.fmt_value(h_.get('value'))}**"
                 f"{' (avg age ' + str(h_.get('avg_age')) + ')' if h_.get('avg_age') else ''} · {html.escape(r.fx['away'])} "
                 f"**{squads_mod.fmt_value(a_.get('value'))}**{' (avg age ' + str(a_.get('avg_age')) + ')' if a_.get('avg_age') else ''}")
    if not math.isnan(r.p_market_o25):
        L.append(f"* Market: Over 2.5 @ {r.fx['odds_over']:.2f} / Under 2.5 @ {r.fx['odds_under']:.2f} "
                 f"(implied O2.5 {pct(r.p_market_o25)}) · 1X2 {f2(r.fx['odds_h'])} / {f2(r.fx['odds_d'])} / {f2(r.fx['odds_a'])}")
    elif pd.notna(r.fx["odds_h"]):
        L.append(f"* Market 1X2: {f2(r.fx['odds_h'])} / {f2(r.fx['odds_d'])} / {f2(r.fx['odds_a'])} (no O/U odds published in feed)")
    L.append(f"* League context: avg {r.div_avg.mu_h:.2f} home + {r.div_avg.mu_a:.2f} away goals · "
             f"O2.5 in {pct(r.div_avg.o25_rate)} · BTTS in {pct(r.div_avg.btts_rate)} of matches")
    cx = (r.audit or {}).get("context")
    if cx:
        L += render_context(cx)
    L += render_extra_lines(r)
    L.append("")
    L += render_team_block(r.home, "Home")
    L += render_team_block(r.away, "Away")
    if r.h2h:
        parts = [f"{m['date']:%d %b %y}: {m['home']} {m['hg']}-{m['ag']} {m['away']}" for m in r.h2h]
        tot = [m["hg"] + m["ag"] for m in r.h2h]
        L.append(f"**Head-to-head** (last {len(r.h2h)}): avg {np.mean(tot):.1f} goals, "
                 f"O2.5 in {sum(t >= 3 for t in tot)}/{len(tot)}, "
                 f"BTTS in {sum(m['hg'] > 0 and m['ag'] > 0 for m in r.h2h)}/{len(tot)}  ")
        L.append("; ".join(parts))
    else:
        L.append("_No head-to-head data in the last two seasons._")
    L += ["", "</details>", ""]
    return L


def fmt_odds(o) -> str:
    return "–" if o is None or (isinstance(o, float) and math.isnan(o)) else f"{o:.2f}"


def sb_line_str(d: dict | None, lines=None) -> str:
    """'O8.5 1.45/2.60 · O9.5 1.85/1.90' from a Sportybet {line: (over, under)} dict."""
    if not d:
        return "–"
    parts = []
    for line in sorted(d):
        if lines and line not in lines:
            continue
        o, u = d[line]
        parts.append(f"O{line:g} {fmt_odds(o)} / U {fmt_odds(u)}")
    return " · ".join(parts) if parts else "–"


def render_extra_lines(r: MatchRow) -> list[str]:
    ex = r.extra
    L = []
    if ex.x12:
        x = ex.x12
        # 2026-10-17: double chance and team goals are dropped altogether (policy.py) — the model still computes
        # them internally for 1X2, but they are no longer shown or recommended anywhere
        L.append(f"* **1X2** (fair, {x.get('source', 'model')}): home {pct(x['H'])} · draw {pct(x['D'])} · away {pct(x['A'])} → "
                 f"fair odds {1 / x['H']:.2f} / {1 / x['D']:.2f} / {1 / x['A']:.2f}")
    if ex.corners is not None:
        c, cp = ex.corners, ex.corner_p
        tot = " · ".join(f"O{l:g} **{pct(p)}**" for l, p in cp["total"].items())
        L.append(f"* **Corners:** expected {c.eh:.1f} (home) + {c.ea:.1f} (away) = **{c.total:.1f}** · total {tot} · "
                 f"home " + " · ".join(f"O{l:g} {pct(p)}" for l, p in cp["home"].items()) + " · away " +
                 " · ".join(f"O{l:g} {pct(p)}" for l, p in cp["away"].items()) +
                 f" _(team averages: {r.fx['home']} {c.h_for:.1f} for / {c.h_against:.1f} against over {c.h_n} games, "
                 f"{r.fx['away']} {c.a_for:.1f} / {c.a_against:.1f} over {c.a_n})_")
    if ex.cards is not None:
        k, kp = ex.cards, ex.card_p
        tot = " · ".join(f"O{l:g} **{pct(p)}**" for l, p in kp["total"].items())
        ref = ""
        if k.ref_n > 0:
            ref = f" · referee {r.fx.get('referee', '')} factor {k.ref_factor:.2f} ({k.ref_n:.0f} weighted games)"
        L.append(f"* **Cards** (yellow + red): expected {k.eh:.1f} + {k.ea:.1f} = **{k.total:.1f}** · total {tot}{ref} "
                 f"_(team averages: {r.fx['home']} {k.h_for:.1f} received / {k.h_against:.1f} opponents booked, "
                 f"{r.fx['away']} {k.a_for:.1f} / {k.a_against:.1f})_")
    if r.sb:
        sb = r.sb
        parts = []
        if sb.get("1X2") and any(sb["1X2"]):
            parts.append("1X2 " + " / ".join(fmt_odds(o) for o in sb["1X2"]))
        if sb.get("OU"):
            parts.append("goals " + sb_line_str(sb["OU"], (1.5, 2.5, 3.5)))
        if sb.get("BTTS"):
            parts.append(f"BTTS {fmt_odds(sb['BTTS'][0])} / {fmt_odds(sb['BTTS'][1])}")
        if sb.get("TGH"):
            parts.append(f"{r.fx['home']} goals " + sb_line_str(sb["TGH"], (0.5, 1.5)))
        if sb.get("TGA"):
            parts.append(f"{r.fx['away']} goals " + sb_line_str(sb["TGA"], (0.5, 1.5)))
        L.append("* **Sportybet:** " + " · ".join(parts))
        full = r.sb_full or {}
        parts = []
        if full.get("CORN"):
            parts.append("total corners " + sb_line_str(full["CORN"], (8.5, 9.5, 10.5, 11.5)))
        if full.get("CORNH"):
            parts.append("home corners " + sb_line_str(full["CORNH"], (3.5, 4.5, 5.5)))
        if full.get("CORNA"):
            parts.append("away corners " + sb_line_str(full["CORNA"], (3.5, 4.5, 5.5)))
        if full.get("CORN1H"):
            parts.append("1st-half corners " + sb_line_str(full["CORN1H"]) + " _(no model — market only)_")
        if full.get("CARDS"):
            parts.append("total cards " + sb_line_str(full["CARDS"], (3.5, 4.5, 5.5)))
        if parts:
            L.append("* **Sportybet corners / cards:** " + " · ".join(parts))
    return L


def leg_row(l: parlay_mod.Leg) -> str:
    flag = " ⚠️ price moved vs reference — check team news" if l.ev > 0.08 else ""
    return (f"| {l.kickoff[5:]} | **{l.match}** | {l.league} | **{l.label}** | **{l.odds:.2f}** | {l.fair_odds:.2f} | "
            f"{pct(l.p)} | {100 * l.ev:+.1f}%{flag} |")


def render_parlays(ctx: dict, pr: dict, ids: list[str], psum: dict) -> list[str]:
    lo, hi = CONFIG["PARLAY_ODDS"]
    L = [f"## 🎟️ Parlays — {run_desc(ctx['run'])} · combined odds {lo:.2f}–{hi:.2f}", ""]
    src = pr["source"]
    win = f"kick-offs before the next run ({ctx['window_end']:%a %H:%M} {TZL})"
    if pr["extended"]:
        win = f"whole 24 h window (fewer than {CONFIG['PARLAY_MIN_MATCHES']} priced matches before the next run)"
    L.append(f"_Prices: **{src}**. "
             f"Window: {win}. {pr['n_matches']} priced matches, {len(pr['legs'])} candidate legs. "
             f"Legs are limited to 1X2, double chance and Over/Under 2.5 — markets with real prices. "
             f"Each parlay maximises expected return (calibrated probability × price) inside the odds band._")
    L.append("")
    if not pr["parlays"]:
        L.append("_No parlay could be built inside the odds band for this window._")
        L.append("")
        return L
    for i, pl in enumerate(pr["parlays"], 1):
        odds, p = parlay_mod.parlay_odds(pl), parlay_mod.parlay_p(pl)
        pid = ids[i - 1] if i - 1 < len(ids) else ""
        L.append(f"### Parlay {i} — {len(pl)} legs @ **{odds:.2f}** · win probability **{pct(p)}** · "
                 f"expected return {100 * (p * odds - 1):+.1f}% · id `{pid}`")
        L.append("")
        L.append("| Kick-off | Match | Competition | Selection | Price | Fair odds | Probability | Leg edge |")
        L.append("|---|---|---|---|---|---|---|---|")
        for l in pl:
            L.append(leg_row(l))
        L.append("")
    a, d30 = psum.get("all", {}), psum.get("30d", {})
    if a.get("n"):
        L.append(f"**Parlay record:** {a['won']}/{a['n']} won ({pct(a['rate'])}, expected {pct(a['exp_rate'])}) · "
                 f"flat-stake return {100 * a['roi']:+.1f}% · last 30 days {d30.get('won', 0)}/{d30.get('n', 0)} "
                 f"({pct(d30.get('rate', float('nan')))}, {100 * d30['roi']:+.1f}%)" if d30.get("n") else
                 f"**Parlay record:** {a['won']}/{a['n']} won ({pct(a['rate'])}, expected {pct(a['exp_rate'])}) · "
                 f"flat-stake return {100 * a['roi']:+.1f}%")
    else:
        L.append(f"**Parlay record:** no settled parlays yet ({psum.get('pending', 0)} pending).")
    L.append("")
    L.append(f"> ⚠️ Honest expectation: a parlay at ~{(lo + hi) / 2:.1f} needs to win about 1 in 3 to break even. "
             "In the 2023-26 backtest this exact construction won 30-33% of the time and returned −4% to −13% "
             "per unit at average prices — the bookmaker margin compounds across legs. Treat parlays as "
             "entertainment with a known cost, not as income. Full test: `backtest/PARLAY_EXPERIMENT.md`.")
    L.append("")
    return L


def render_safest(ctx: dict) -> list[str]:
    sf = ctx.get("safe") or {}
    if not sf:
        return []
    L = [f"## 📈 High-probability selections — {run_desc(ctx['run'])}", ""]
    L.append("_Eligible total-goal, corner and 1X2 selections are filtered using their market-specific published-probability floors. "
             "The published value follows the market-anchor policy; the pre-publication model probability and "
             "de-vigged market probability remain separately recorded. Graded automatically (`data/safe_bets.csv`)._")
    L.append("")
    groups = ctx.get("botd_groups") or []
    if groups:
        L.append(f"### ⭐ Bets of the day — {ctx['now']:%A %d %B}")
        L.append("")
        L.append("_The active default policy admits total-goal overs from 1.5, corner overs and 1X2. BTTS, cards, team goals, "
                 "double chance and unders remain excluded. Eligibility floors apply to the published probability; "
                 "pre-publication model probabilities remain separately available._")
        L.append("")
        icon = {"hit": "✅ hit", "miss": "❌ miss", "pending": "⏳", "void": "void"}
        for g in groups:
            L.append(f"**{g['title']}** — {len(g['bets'])} pick(s)")
            L.append("")
            L.append("| Kick-off | Match | Competition | Selection | Price | Published % | Data quality | Status |")
            L.append("|---|---|---|---|---|---|---|---|")
            qmap = sf.get("quality") or {}
            for b in g["bets"]:
                q = qmap.get((b["kickoff"][:10], b.get("country"), b["home"], b["away"])) or "–"
                L.append(f"| {b['kickoff'][11:]} | **{b['home']} v {b['away']}** | {b['league']} | **{b['label']}** | "
                         f"**{b['odds']:.2f}** | {pct(b['p'])} | {q} | {icon.get(b['status'], b['status'])} |")
            L.append("")
    if ctx.get("shortlist"):
        try:
            L += shortlist_mod.markdown(ctx["shortlist"])
        except Exception:  # noqa: BLE001 - report section is optional
            pass
    bets = sf.get("bets") or []
    L.append(f"### High-probability singles (market-specific published-probability floors) — top {min(len(bets), 25)} of {len(bets)}")
    L.append("")
    if bets:
        L.append("| Kick-off | Match | Competition | Selection | Price | Model before publication % | Published % | Market implied % | Model − market (pp) | Data quality |")
        L.append("|---|---|---|---|---|---|---|---|---|---|")
        qmap = sf.get("quality") or {}
        for b in bets[:25]:
            diff = None if b.p_sb is None else 100 * (b.p_model - b.p_sb)
            L.append(f"| {b.kickoff[5:]} | {b.home} v {b.away} | {b.league} | **{b.label}** | **{b.odds:.2f}** | **{pct(b.p_model)}** | **{pct(b.p)}** | "
                     f"{pct(b.p_sb) if b.p_sb is not None else '–'} | {f'{diff:+.1f}' if diff is not None else '–'} | "
                     f"{qmap.get(b.key) or '–'} |")
    else:
        L.append("_Nothing priced met the rules in this window._")
    L.append("")
    ss = ctx.get("safe_summary") or {}
    ba = (ss.get("bets") or {}).get("all") or {}
    bd = (ss.get("botd") or {}).get("all") or {}
    if ba.get("n"):
        L.append(f"_Track record — high-probability selections: {ba.get('won', 0)}/{ba.get('n', 0)} hit ({pct(ba['rate'])}, expected {pct(ba['exp_rate'])})"
                 f"{'; bets of the day: ' + str(bd.get('won', 0)) + '/' + str(bd.get('n', 0)) + ' hit' if bd.get('n') else ''}._")
        L.append("")
    return L


def render_value_check(picks: dict, sb_ok: bool) -> list[str]:
    L = ["## 💰 Sportybet price check — shortlisted picks", ""]
    if not sb_ok:
        L.append("_Sportybet prices were not available for this run._")
        L.append("")
        return L
    L.append("_Model % = pre-publication football-data probability. Implied % = Sportybet price with the margin removed. "
             "Difference = model − market in percentage points. Raw model EV = model probability × price − 1. "
             "Published selection EV is calculated separately from the market-anchored published probability._")
    L.append("")
    L.append("| Market | Match | Kick-off | Model % | Sportybet | Implied % | Model − market | Raw model EV |")
    L.append("|---|---|---|---|---|---|---|---|")
    n = 0
    for mkt, name in MARKETS.items():
        for r in picks.get(mkt, []):
            price = sb_price(r, mkt)
            p = r.p_model[mkt]
            if price is None or p is None or math.isnan(p) or p <= 0:
                continue
            n += 1
            pm = (r.fair or {}).get(mkt)
            ev = p * price - 1
            flag = "model > market" if ev > 0.02 else ("≈ agree" if ev > -0.03 else "market > model")
            L.append(f"| {name} | **{r.label}** | {r.fx['kickoff']:%a %H:%M} | {pct(p)} | **{price:.2f}** | "
                     f"{'–' if pm is None or math.isnan(pm) else pct(pm)} | "
                     f"{'–' if pm is None or math.isnan(pm) else f'{100 * (p - pm):+.0f} pp'} | {100 * ev:+.1f}% {flag} |")
    if n == 0:
        L.append("| – | _no shortlisted pick is priced at Sportybet yet_ | | | | | |")
    L.append("")
    return L


def render_other_markets(rows: list[MatchRow]) -> list[str]:
    L = ["## 🧾 Other markets — 1X2, corners, cards", ""]
    if not rows:
        return L + ["_No fixtures._", ""]
    L.append("_Probabilities are model + sharp-market blends (1X2) or the backtested count models "
             "(corners / cards, main leagues only). Sportybet column = 1X2 prices where the match was found._")
    L.append("")
    L.append(f"| Kick-off ({TZL}) | Match | Competition | Home / Draw / Away | "
             f"Corners exp. (O9.5 · O10.5) | Cards exp. (O3.5 · O4.5) | Sportybet 1X2 |")
    L.append("|---|---|---|---|---|---|---|")
    for r in sorted(rows, key=lambda r: (r.fx["kickoff"], comp(r))):
        x, c, k = r.extra.x12, r.extra.corners, r.extra.cards
        cp, kp = r.extra.corner_p, r.extra.card_p
        corners = f"{c.total:.1f} ({pct(cp['total'][9.5])} · {pct(cp['total'][10.5])})" if c is not None else "–"
        cards = f"{k.total:.1f} ({pct(kp['total'][3.5])} · {pct(kp['total'][4.5])})" if k is not None else "–"
        sb = " / ".join(fmt_odds(o) for o in r.sb["1X2"]) if r.sb and r.sb.get("1X2") and any(r.sb["1X2"]) else "–"
        L.append(f"| {ko(r)} | **{r.label}** | {comp(r)} | {pct(x['H'])} / {pct(x['D'])} / {pct(x['A'])} | "
                 f"{corners} | {cards} | {sb} |")
    L.append("")
    return L


def render_parlay_history(psum: dict, rec: list[dict]) -> list[str]:
    L = ["### Parlay ledger", ""]
    a = psum.get("all", {})
    if not a.get("n") and not rec:
        pend = psum.get("pending", 0)
        L.append(f"_No settled parlays yet — {pend} pending (graded automatically once the results are in)._"
                 if pend else "_No parlays recorded yet._")
        L.append("")
        return L
    L.append("| Scope | Settled | Won | Hit rate | Expected | Avg odds | Flat-stake return |")
    L.append("|---|---|---|---|---|---|---|")
    for name, st in (("All time", psum.get("all", {})), ("Last 30 days", psum.get("30d", {}))):
        if st.get("n"):
            L.append(f"| {name} | {st['n']} | {st['won']} | {pct(st['rate'])} | {pct(st['exp_rate'])} | {f2(st['avg_odds'])} | {100 * st['roi']:+.1f}% |")
        else:
            L.append(f"| {name} | 0 | 0 | – | – | – | – |")
    for run, st in sorted(psum.get("by_run", {}).items()):
        if st.get("n"):
            L.append(f"| Run {run} | {st['n']} | {st['won']} | {pct(st['rate'])} | {pct(st['exp_rate'])} | {f2(st['avg_odds'])} | {100 * st['roi']:+.1f}% |")
    L.append("")
    if rec:
        L.append("| Id | Created | Run | Legs | Odds | Prob. | Status |")
        L.append("|---|---|---|---|---|---|---|")
        icon = {"won": "✅ won", "lost": "❌ lost", "pending": "⏳ pending", "void": "void"}
        for x in rec:
            legs = "; ".join(f"{l.match} — {l.label} @ {l.odds:.2f}" for l in x["legs"])
            L.append(f"| `{x['id']}` | {x['created']} | {x['run']} | {legs} | {x['odds']} | {pct(float(x['p']))} | {icon.get(x['status'], x['status'])} |")
        L.append("")
    return L


def render_report(ctx: dict, rows: list[MatchRow], picks: dict, summary: dict, notes: list[str]) -> str:
    now = ctx["now"]
    L = [f"# ⚽ Mr 2 Odds — {now:%A %d %B %Y}", ""]
    comps = {comp(r) for r in rows}
    L.append(f"**{run_desc(ctx.get('run', ''), True).capitalize()}** · scan window {ctx['start']:%a %d %b %H:%M} → {ctx['end']:%a %d %b %H:%M} · "
             f"**{len(rows)} fixtures** across **{len(comps)} competitions** · generated {now:%H:%M} {TZL} · "
             f"next run {ctx['window_end']:%a %H:%M}")
    L.append("")
    if notes:
        L.append("> " + "  \n> ".join(notes))
        L.append("")
    if ctx.get("digest"):
        L += ctx["digest"]
    L += render_safest(ctx)

    L.append("## 🎯 Shortlist")
    L.append("")
    for mkt, name in MARKETS.items():
        if not policy.allowed(mkt):
            continue                       # dropped families (2026-10-27) are not published as picks
        thr = CONFIG["THRESHOLDS"][mkt]
        L.append(f"### {name} — {len(picks.get(mkt, []))} pick(s)")
        L.append(f"_Rule: final probability ≥ {pct(thr['p'])} (⭐⭐ ≥ {pct(thr['tiers'][0])}, ⭐⭐⭐ ≥ {pct(thr['tiers'][1])}). "
                 f"Backtest 2025/26–26/27: {CONFIG['BACKTEST'][mkt]}._")
        L.append("")
        L += render_pick_table(picks.get(mkt, []), mkt)
        L.append("")

    cap = CONFIG["REPORT_MAX_ROWS"]
    ranked = sorted([r for r in rows if r.data_ok], key=lambda r: r.p_final["O25"], reverse=True)
    L.append(f"## 📊 Full scan — top {min(cap, len(ranked))} of {len(rows)} fixtures by Over 2.5 probability")
    L.append("")
    if ranked:
        L.append(f"| Kick-off ({TZL}) | Competition | Match | Model xG | Market xG | O1.5 | O2.5 | BTTS | Market O2.5 (odds) | Data quality | O2.5 last-10 form |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for r in ranked[:cap]:
            L.append(f"| {ko(r)} | {comp(r)} | {r.label} | {r.mod_h:.1f} – {r.mod_a:.1f} | "
                     f"{'–' if math.isnan(r.mkt_h) else f'{r.mkt_h:.1f} – {r.mkt_a:.1f}'} | {pct(r.p_model['O15'])} | "
                     f"**{pct(r.p_model['O25'])}** | {pct(r.p_model['BTTS'])} | {market_str(r)} | "
                     f"{basis_str(r)} | {form_str(r, 'O25')} |")
        if len(rows) > cap:
            L.append("")
            L.append(f"_{len(rows) - cap} more fixtures (including {sum(1 for r in rows if not r.data_ok)} with too little history) are in the Mr 2 Odds app._")
    else:
        L.append("_No fixtures found in the scan window._")
    L.append("")

    L += render_value_check(picks, bool(ctx.get("sb_ok")))
    # match dossiers: bets of the day first, then the safest bets, then the ⭐⭐⭐ / ⭐⭐ shortlist picks — capped so
    # the PDF stays readable (everything else is one tap away in the app)
    key_of = lambda r: (r.fx["date"].strftime("%Y-%m-%d"), r.fx["country"], r.fx["home"], r.fx["away"])  # noqa: E731
    priority: dict[tuple, int] = {}
    for b in ctx.get("botd") or []:
        priority.setdefault((str(b.get("kickoff", ""))[:10], b.get("country"), b.get("home"), b.get("away")), 0)
    for i, b in enumerate((ctx.get("safe") or {}).get("bets") or []):
        priority.setdefault(b.key, 100 + i)
    for mkt, m in picks.items():
        for i, r in enumerate(m):
            n_stars = len(stars(r.p_final[mkt], mkt))
            priority.setdefault(key_of(r), 1000 + i - 100 * n_stars)
    focus_all = [r for r in rows if key_of(r) in priority]
    focus = sorted(focus_all, key=lambda r: priority[key_of(r)])[:CONFIG.get("DETAIL_MAX", 20)]
    L += render_other_markets([r for r in focus if r.fx["source"] == "main"] or focus[:cap])

    if focus:
        L.append(f"## 🔍 Match details — {len(focus)} key matches (bets of the day, high-probability selections, top shortlist picks)")
        L.append("")
        if len(focus_all) > len(focus):
            L.append(f"_{len(focus_all) - len(focus)} more shortlisted matches have their full analysis in the Mr 2 Odds app._")
            L.append("")
        for r in sorted(focus, key=lambda r: (r.fx["kickoff"], comp(r))):
            L += render_details(r)

    L.append("## 📈 Trackers (auto-settled from results)")
    L.append("")
    L.append("### Shortlist tracker")
    L.append("")
    L += render_tracker(summary)
    L.append("")
    L.append("_Flat-stake return is for model evaluation only: 1 unit on every Over 2.5 pick at the average market odds._")
    L.append("")

    L.append("## ℹ️ Method")
    L.append("")
    L += [
        "* **Football-data model (data-first):** every probability comes from football statistics only — goals scored and "
        f"conceded over the last {CONFIG['MAX_MATCHES_PER_TEAM']} matches (max {CONFIG['MAX_HISTORY_DAYS']} days, friendlies excluded when enough competitive matches exist), "
        f"normalised by competition averages, time-weighted (half-life {CONFIG['HALF_LIFE_DAYS']} days), venue-blended and "
        f"shrunk towards the league average (team strength K={CONFIG['SHRINK_K_STRENGTH']:g}, goal tempo K={CONFIG['SHRINK_K']:g} "
        "weighted matches). Expected goals = league venue average × attack × opponent defence; probabilities for every market "
        f"come from a Dixon-Coles adjusted Poisson score matrix (ρ={CONFIG['DC_RHO']:g}).",
        "* **Market layer:** bookmaker prices are de-margined and shown next to the model as implied probability, difference "
        "in percentage points and EV, and as market-implied expected goals. Since the 2026-10-27 review the de-vigged price "
        "also ANCHORS the published probability — 25 % model / 75 % de-vigged market, capped at market + 3 pp and at 90 % "
        "(80 % when nothing is priced) — because it forecast better than the model over 3,910 settled priced selections. "
        "The raw model number is still published beside it as `model_*`.",
        "* **Evidence & data quality:** every statistic carries its sample size (Very small 1–4, Small 5–9, Moderate 10–19, "
        "Strong 20–39, Very strong 40+); each match has a transparent data-quality assessment (completeness, sample, recency, "
        "consistency, competition, home/away relevance, source) that drives the confidence wording, never the probability. "
        "Missing data is shown as N/A, never as zero. Historical frequency (what happened) is always labelled apart from "
        "model probability and market implied.",
        "* **Backtest (52,000 matches, 2023-26, no look-ahead):** model probabilities are calibrated to within ±2 points on the "
        "goals markets and the match result; the model beats league averages but not the market, and model-v-market "
        "disagreement is not a reliable value signal. Full results: `backtest/RESULTS.md`.",
        "* **Extra markets:** 1X2 = the same model score matrix (double chance and team goals are no longer offered, 2026-10-17). "
        "Corners and cards = team for/against rates, league-normalised and shrunk (K=40 / K=20), negative binomial "
        "totals; cards include a referee factor where the referee is published (UK leagues). Both are calibrated "
        "within ~2 points on the standard lines (`backtest/MARKETS_RESULTS.md`). Half-time corners have no free data "
        "source and are shown as Sportybet prices only, without a model.",
        "* **World coverage (v4):** every competition on Livescore.com that Sportybet prices is analysed with the same "
        "team-form model from Livescore's season results (goals markets only; corners and cards need the richer "
        "football-data feed of the 22 main European leagues). Sportybet's de-margined prices are the market view there.",
        "* **High-probability selections** = eligible total-goal overs from 1.5, corner overs and 1X2. Eligibility floors "
        "apply to the **published probability** (the policy's model/market anchor); the pre-publication model probability "
        "and de-vigged market probability remain separately available. The default policy excludes BTTS, cards, team goals, "
        "double chance, Over 0.5 and all unders. Parlays and accumulators are not produced. **Bets of the day** use only "
        "families admitted by the same policy and their market-specific published-probability floors; one market per match.",
        "* **Sportybet prices** never enter the base football-data model. They are used for the separately declared publication "
        "anchor and market-comparison fields; raw model probabilities remain separately recorded.",
        f"* Data: football-data.co.uk, Livescore.com. All times are {TZL} ({CONFIG['TIMEZONE']}). ⚠️ marks teams with too little history "
        "— they are never shortlisted.",
        "* This is statistical information, not advice. Past hit-rates do not guarantee future results.",
    ]
    L.append("")
    return "\n".join(L)


def render_readme_block(ctx: dict, rows: list[MatchRow], picks: dict, summary: dict, report_rel: str) -> str:
    now = ctx["now"]
    L = [f"### Latest scan — {now:%A %d %B %Y} ({now:%H:%M} {TZL})", "",
         f"{len(rows)} fixtures scanned · window {ctx['start']:%a %H:%M} → {ctx['end']:%a %H:%M} {TZL} · "
         f"[open full report]({report_rel})", ""]
    for mkt, name in MARKETS.items():
        sel = picks.get(mkt, [])
        L.append(f"**{name}** — {len(sel)} pick(s)")
        L.append("")
        if sel:
            L.append("| Kick-off | Match | Competition | Final prob. | Rating |")
            L.append("|---|---|---|---|---|")
            for r in sel[:8]:
                L.append(f"| {ko(r)} | **{r.label}** | {comp(r)} | {pct(r.p_final[mkt])} | "
                         f"{stars(r.p_final[mkt], mkt)} |")
            if len(sel) > 8:
                L.append(f"| … | _{len(sel) - 8} more in the full report_ | | | |")
        else:
            L.append("_None met the criteria._")
        L.append("")
    pr = ctx.get("parlays") or {}
    if pr:
        L.append(f"**Parlays ({run_desc(ctx.get('run', ''))}, {pr['source']})** — see [dossier]({report_rel.replace('.md', '-parlays.md')})")
        L.append("")
        for i, pl in enumerate(pr["parlays"], 1):
            legs = "; ".join(f"{l.match} — {l.label} @ {l.odds:.2f}" for l in pl)
            L.append(f"{i}. @ **{parlay_mod.parlay_odds(pl):.2f}** (P {pct(parlay_mod.parlay_p(pl))}): {legs}")
        if not pr["parlays"]:
            L.append("_none possible in this window_")
        L.append("")
    L.append("**Tracker**")
    L.append("")
    L += render_tracker(summary)
    L.append("")
    L += render_parlay_history(ctx.get("parlay_summary", {}), [])
    return "\n".join(L)


def update_readme(block: str) -> None:
    start, end = "<!-- SCAN:START -->", "<!-- SCAN:END -->"
    text = README_FILE.read_text(encoding="utf-8") if README_FILE.exists() else f"# Goals Scanner\n\n{start}\n{end}\n"
    if start in text and end in text:
        pre, rest = text.split(start, 1)
        _, post = rest.split(end, 1)
        text = f"{pre}{start}\n{block}\n{end}{post}"
    else:
        text = f"{text.rstrip()}\n\n{start}\n{block}\n{end}\n"
    README_FILE.write_text(text, encoding="utf-8")


def rows_to_csv(rows: list[MatchRow], path: Path) -> None:
    recs = []
    for r in rows:
        fx = r.fx
        recs.append({
            "kickoff": fx["kickoff"].strftime("%Y-%m-%d %H:%M"), "country": fx["country"],
            "competition": fx["league"], "div": fx["div"], "home": fx["home"], "away": fx["away"],
            "xg_home_model": round(r.mod_h, 3), "xg_away_model": round(r.mod_a, 3),
            "xg_home_market": None if math.isnan(r.mkt_h) else round(r.mkt_h, 3),
            "xg_away_market": None if math.isnan(r.mkt_a) else round(r.mkt_a, 3),
            "xg_market_source": r.mkt_source or None,
            "data_quality": ((r.audit or {}).get("quality") or {}).get("overall"),
            "data_quality_score": ((r.audit or {}).get("quality") or {}).get("score"),
            "sample_home": r.home.n, "sample_away": r.away.n,
            "p_over15": round(r.p_final["O15"], 3), "p_over25": round(r.p_final["O25"], 3),
            "p_over35": round(r.p_final["O35"], 3), "p_btts": round(r.p_final["BTTS"], 3),
            "p_model_over15": round(r.p_model["O15"], 3), "p_model_over25": round(r.p_model["O25"], 3),
            "p_model_btts": round(r.p_model["BTTS"], 3),
            "odds_over25_avg": fx["odds_over"], "odds_under25_avg": fx["odds_under"],
            "odds_over25_b365": fx["b365_over"], "odds_under25_b365": fx["b365_under"],
            "p_market_over25": None if math.isnan(r.p_market_o25) else round(r.p_market_o25, 3),
            "odds_home": fx["odds_h"], "odds_draw": fx["odds_d"], "odds_away": fx["odds_a"],
            "home_matches": r.home.n, "home_gf": r.home.gf, "home_ga": r.home.ga,
            "home_att": r.home.att, "home_def": r.home.dfc, "home_o15_rate": r.home.rate_o15,
            "home_o25_rate": r.home.rate_o25, "home_btts_rate": r.home.rate_btts,
            "home_cs_rate": r.home.rate_cs, "home_fts_rate": r.home.rate_fts,
            "home_last10_o25": f"{r.home.last_o25}/{r.home.last_n}",
            "home_xg_for": r.home.xg_for, "home_xg_against": r.home.xg_against,
            "away_matches": r.away.n, "away_gf": r.away.gf, "away_ga": r.away.ga,
            "away_att": r.away.att, "away_def": r.away.dfc, "away_o15_rate": r.away.rate_o15,
            "away_o25_rate": r.away.rate_o25, "away_btts_rate": r.away.rate_btts,
            "away_cs_rate": r.away.rate_cs, "away_fts_rate": r.away.rate_fts,
            "away_last10_o25": f"{r.away.last_o25}/{r.away.last_n}",
            "away_xg_for": r.away.xg_for, "away_xg_against": r.away.xg_against,
            "league_avg_home_goals": r.div_avg.mu_h, "league_avg_away_goals": r.div_avg.mu_a,
            "league_o25_rate": r.div_avg.o25_rate, "h2h_matches": len(r.h2h),
            "h2h_avg_goals": np.mean([m["hg"] + m["ag"] for m in r.h2h]) if r.h2h else None,
            "data_ok": r.data_ok,
            "p_home": r.extra.x12.get("H"), "p_draw": r.extra.x12.get("D"), "p_away": r.extra.x12.get("A"),
            "p_home_scores": r.extra.tg.get("H_o05"), "p_away_scores": r.extra.tg.get("A_o05"),
            "exp_corners_home": r.extra.corners.eh if r.extra.corners else None,
            "exp_corners_away": r.extra.corners.ea if r.extra.corners else None,
            "p_corners_over95": r.extra.corner_p["total"][9.5] if r.extra.corner_p else None,
            "exp_cards_home": r.extra.cards.eh if r.extra.cards else None,
            "exp_cards_away": r.extra.cards.ea if r.extra.cards else None,
            "p_cards_over45": r.extra.card_p["total"][4.5] if r.extra.card_p else None,
            "sportybet_home": r.sb["1X2"][0] if r.sb and r.sb.get("1X2") else None,
            "sportybet_draw": r.sb["1X2"][1] if r.sb and r.sb.get("1X2") else None,
            "sportybet_away": r.sb["1X2"][2] if r.sb and r.sb.get("1X2") else None,
            "sportybet_over25": sb_price(r, "O25"), "sportybet_btts": sb_price(r, "BTTS"),
        })
    pd.DataFrame(recs).round(3).to_csv(path, index=False)


def render_dossier(ctx: dict, pr: dict, ids: list[str], rows_by_key: dict, headlines: dict) -> str:
    """Parlay dossier: every parlay, then the full data sheet of every match involved (+ headlines)."""
    now = ctx["now"]
    L = [f"# 🎟️ Parlay dossier — {now:%A %d %B %Y}, {run_desc(ctx['run'], True)}", ""]
    lo, hi = CONFIG["PARLAY_ODDS"]
    L.append(f"_{len(pr['parlays'])} parlay(s) · combined odds {lo:.2f}–{hi:.2f} · prices: {pr['source']} · "
             f"generated {now:%H:%M} {TZL}. Full method and the honest backtest warning are in the main report._")
    L.append("")
    if not pr["parlays"]:
        L.append("_No parlay could be built for this window._")
        return "\n".join(L)
    L.append("## Summary")
    L.append("")
    for i, pl in enumerate(pr["parlays"], 1):
        odds, p = parlay_mod.parlay_odds(pl), parlay_mod.parlay_p(pl)
        pid = ids[i - 1] if i - 1 < len(ids) else ""
        L.append(f"### Parlay {i} — {len(pl)} legs @ **{odds:.2f}** · win probability **{pct(p)}** · "
                 f"expected return {100 * (p * odds - 1):+.1f}% · id `{pid}`")
        L.append("")
        L.append("| Kick-off | Match | Competition | Selection | Price | Fair odds | Probability | Leg edge |")
        L.append("|---|---|---|---|---|---|---|---|")
        for l in pl:
            L.append(leg_row(l))
        L.append("")
    L.append("## Match data sheets")
    L.append("")
    seen = set()
    for i, pl in enumerate(pr["parlays"], 1):
        for l in pl:
            if l.key in seen:
                continue
            seen.add(l.key)
            r = rows_by_key.get(l.key)
            if r is None:
                continue
            L.append(f"### {r.label} — {comp(r)}, {ko(r)} (parlay {i}: {l.label} @ {l.odds:.2f})")
            L.append("")
            L.append(f"* Model xG **{r.mod_h:.2f} – {r.mod_a:.2f}** (football data only) · P(O1.5) {pct(r.p_final['O15'])} · "
                     f"P(O2.5) **{pct(r.p_final['O25'])}** · P(O3.5) {pct(r.p_final['O35'])} · P(BTTS) **{pct(r.p_final['BTTS'])}**"
                     + (f" · Sportybet O2.5 {fmt_odds(sb_price(r, 'O25'))} / BTTS {fmt_odds(sb_price(r, 'BTTS'))}" if r.sb else ""))
            L.append((f"* Market xG {r.mkt_h:.2f} – {r.mkt_a:.2f} (comparison only)" if not math.isnan(r.mkt_h) else "* Market xG N/A")
                     + f" · league avg {r.div_avg.mu_h:.2f} + {r.div_avg.mu_a:.2f} goals, O2.5 in {pct(r.div_avg.o25_rate)}")
            if pd.notna(r.fx.get("odds_h")):
                L.append(f"* Market average 1X2 {f2(r.fx['odds_h'])} / {f2(r.fx['odds_d'])} / {f2(r.fx['odds_a'])}"
                         + (f" · O/U 2.5 {f2(r.fx['odds_over'])} / {f2(r.fx['odds_under'])}" if pd.notna(r.fx.get("odds_over")) else "")
                         + (f" · Betfair Exchange 1X2 {f2(r.fx['bfe_h'])} / {f2(r.fx['bfe_d'])} / {f2(r.fx['bfe_a'])}" if pd.notna(r.fx.get("bfe_h")) else ""))
            L += render_extra_lines(r)
            L.append("")
            L += render_team_block(r.home, "Home")
            L += render_team_block(r.away, "Away")
            if r.h2h:
                parts = [f"{m['date']:%d %b %y}: {m['home']} {m['hg']}-{m['ag']} {m['away']}" for m in r.h2h]
                tot = [m["hg"] + m["ag"] for m in r.h2h]
                L.append(f"**Head-to-head** (last {len(r.h2h)}): avg {np.mean(tot):.1f} goals, O2.5 in {sum(t >= 3 for t in tot)}/{len(tot)}, "
                         f"BTTS in {sum(m['hg'] > 0 and m['ag'] > 0 for m in r.h2h)}/{len(tot)}  ")
                L.append("; ".join(parts))
                L.append("")
            for team in (r.fx["home"], r.fx["away"]):
                hs = headlines.get(team) or []
                L.append(f"**{team} — recent headlines** _(Google News, context only, not used by the model)_")
                L.append("")
                if hs:
                    for h in hs:
                        when = h["when"].astimezone(now.tzinfo).strftime("%d %b") if h.get("when") else ""
                        L.append(f"* {when} · {h['source']}: {h['title']}")
                else:
                    L.append("* _no recent headlines found_")
                L.append("")
    return "\n".join(L)


def weekly_digest(tracker: pd.DataFrame, ledger: pd.DataFrame, now: datetime) -> list[str]:
    """Monday digest: last 7 days + all time for the shortlists and parlays."""
    L = ["## 📅 Weekly digest", ""]
    cut = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    L.append("| Market | Last 7 days | Hit rate | All time | Hit rate | Backtest expectation |")
    L.append("|---|---|---|---|---|---|")
    for mkt, name in MARKETS.items():
        s = tracker[(tracker["market"] == mkt) & tracker["status"].isin(["hit", "miss"])] if not tracker.empty else tracker
        wk = s[s["match_date"] >= cut] if not s.empty else s
        h_all, h_wk = int((s["status"] == "hit").sum()) if not s.empty else 0, int((wk["status"] == "hit").sum()) if not wk.empty else 0
        L.append(f"| {name} | {h_wk}/{len(wk)} | {pct(h_wk / len(wk)) if len(wk) else '–'} | {h_all}/{len(s)} | "
                 f"{pct(h_all / len(s)) if len(s) else '–'} | {CONFIG['BACKTEST'][mkt].split(' of')[0]} |")
    ps = parlay_mod.summary(ledger, now)
    wk = ledger[(ledger["created"] >= cut)] if not ledger.empty else ledger
    wks = parlay_mod._stats(wk)
    a = ps["all"]
    L.append(f"| Parlays | {wks['won']}/{wks['n']} | {pct(wks['rate'])} | {a['won']}/{a['n']} | {pct(a['rate'])} | "
             f"30-33% wins, −4% to −13% return |")
    L.append("")
    if a["n"]:
        L.append(f"Parlay flat-stake return: last 7 days {100 * wks['roi']:+.1f}% · all time {100 * a['roi']:+.1f}% "
                 f"(avg odds {f2(a['avg_odds'])}, model expected {pct(a['exp_rate'])} wins vs actual {pct(a['rate'])}).")
        L.append("")
    return L


def digest_text(lines: list[str]) -> str:
    """Plain-text version of the digest for Telegram."""
    out = ["📅 <b>Weekly digest</b>"]
    for ln in lines:
        if ln.startswith("|") and not ln.startswith("|---"):
            cells = [c.strip().replace("**", "") for c in ln.strip("|").split("|")]
            if cells[0] == "Market":
                continue
            out.append(f"• {html.escape(cells[0])}: week {cells[1]} ({cells[2]}), all {cells[3]} ({cells[4]})")
        elif ln and not ln.startswith("#") and not ln.startswith("|"):
            out.append(html.escape(ln))
    return "\n".join(out)


def send_telegram_document(path: Path, caption: str) -> bool:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat or not path.exists():
        return False
    try:
        with open(path, "rb") as fh:
            r = SESSION.post(f"https://api.telegram.org/bot{token}/sendDocument", data={"chat_id": chat, "caption": caption[:1000]},
                             files={"document": (f"mr2odds-{path.name}" if not path.name.startswith("mr2odds") else path.name, fh, "application/pdf" if path.suffix == ".pdf" else "text/csv" if path.suffix == ".csv" else "text/plain")}, timeout=60)
        if r.status_code != 200:
            log.warning("Telegram document error %s: %s", r.status_code, r.text[:200])
            return False
        log.info("Telegram: document sent (%s, %d KB)", path.name, path.stat().st_size // 1024)
        return True
    except (requests.RequestException, OSError) as exc:
        log.warning("Telegram document failed: %s", exc)
        return False


def send_telegram_video(
    path: Path,
    caption: str,
    *,
    delete_after: bool = True,
    width: int | None = None,
    height: int | None = None,
    facebook_path: Path | None = None,
) -> bool:
    """Publish only a separate 9:16 Facebook Reel, then send Telegram unchanged.

    Only delete after Telegram succeeds AND Facebook succeeded or is not configured.
    Facebook failure never blocks Telegram and retains the source plus a recovery copy.
    """
    path = Path(path) if path else None
    if path is None or not path.exists():
        return False
    import video_delivery_health as video_health
    facebook = facebook_mod.UploadResult("disabled")
    # A landscape Telegram send must never be routed to Facebook as an ordinary video.
    reel_path = Path(facebook_path) if facebook_path is not None else (
        path if width and height and abs(width / height - 9 / 16) <= 0.001 else None)
    if facebook_mod.requested() and reel_path is not None:
        video_health.observe('facebook', 'attempting')
        if not reel_path.is_file():
            facebook = facebook_mod.retain_failure(path, "9:16 Reel render is missing; no 16:9 Facebook fallback")
        else:
            reel_caption = facebook_reel_caption(caption)
            facebook = facebook_mod.publish(reel_path, reel_caption)
        video_health.observe('facebook', 'confirmed' if facebook.status == 'uploaded' else 'unconfirmed',
                             facebook.video_id if facebook.status == 'uploaded' else None)
    else:
        video_health.observe('facebook', 'not_configured' if not facebook_mod.requested() else 'unconfirmed')
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        video_health.observe('telegram', 'not_configured')
        return False
    ok = False
    telegram_ack = False
    telegram_id = None
    video_health.observe('telegram', 'attempting')
    payload = {"chat_id": chat, "caption": (caption or "")[:1024], "supports_streaming": "true"}
    if width and height:
        payload["width"] = str(int(width))
        payload["height"] = str(int(height))
    try:
        with path.open("rb") as fh:
            r = SESSION.post(
                f"https://api.telegram.org/bot{token}/sendVideo",
                data=payload,
                files={"video": (path.name, fh, "video/mp4")},
                timeout=120,
            )
        if r.status_code != 200:
            log.warning("Telegram video error %s; response details omitted", r.status_code)
        else:
            log.info("Telegram: video sent (%s, %d KB)", path.name, path.stat().st_size // 1024)
            ok = True
            try:
                acknowledgement = r.json()
                identity = (acknowledgement.get('result') or {}).get('message_id')
                telegram_ack = acknowledgement.get('ok') is True and type(identity) is int and identity > 0
                telegram_id = str(identity) if telegram_ack else None
            except (ValueError, AttributeError, TypeError):
                pass  # An HTTP status alone is not explicit sendVideo acknowledgement.
    except (requests.RequestException, OSError) as exc:
        log.warning("Telegram video failed; credential-bearing exception details omitted")
    video_health.observe('telegram', 'confirmed' if telegram_ack else 'unconfirmed', telegram_id)
    if delete_after and ok and facebook.status != "failed":
        try:
            path.unlink()
            if reel_path is not None and reel_path != path and facebook.status == "uploaded":
                reel_path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Could not delete briefing after send: %s", exc)
    return ok


def _seed_briefing_history(hist: dict | None, now: datetime) -> dict:
    out = dict(hist) if isinstance(hist, dict) else {}
    for bday, bpicks in getattr(shortlist_mod, "VIDEO_HISTORY_BACKFILL", {}).items():
        if bday not in out:
            out[bday] = [dict(x) for x in bpicks]
    cut = (now.date() - timedelta(days=7)).strftime("%Y-%m-%d")
    return {k: v for k, v in out.items() if str(k) >= cut and isinstance(v, list)}


def record_briefing_picks(hist: dict | None, day: str, picks: list, *, replace: bool = False) -> dict:
    """Persist the exact selections shown in a day's video(s), preserving order and merging multiple videos."""
    out = dict(hist) if isinstance(hist, dict) else {}
    existing = [] if replace else list(out.get(day) or [])
    merged = []
    seen = set()
    for item in existing + list(picks or []):
        if not isinstance(item, dict):
            continue
        h = str(item.get("home") or "").strip()
        a = str(item.get("away") or "").strip()
        s = str(item.get("sel") or "").strip()
        if not h or not a:
            continue
        key = (h, a, s) if s else (h, a, "")
        if key in seen or (h, a) in {(x["home"], x["away"]) for x in merged}:
            continue
        seen.add(key)
        merged.append({k: item[k] for k in ("home", "away", "sel", "kickoff", "country", "label", "odds", "p", "p_sb") if k in item})
    out[day] = merged
    return out


def _filter_yres_to_video_picks(yres: dict | None, video_picks: list | None) -> dict | None:
    if not isinstance(yres, dict) or not isinstance(yres.get("items"), list) or not video_picks:
        return yres
    items = yres["items"]
    by_exact = {(str(x.get("home") or ""), str(x.get("away") or ""), str(x.get("sel") or "")): x for x in items}
    by_pair = {(str(x.get("home") or ""), str(x.get("away") or "")): x for x in items}
    ordered = []
    seen = set()
    for vp in video_picks:
        if not isinstance(vp, dict):
            continue
        h = str(vp.get("home") or "")
        a = str(vp.get("away") or "")
        s = str(vp.get("sel") or "")
        if not h or not a or (h, a) in seen:
            continue
        m = (by_exact.get((h, a, s)) if s else None) or by_pair.get((h, a))
        if m is not None:
            ordered.append(m)
            seen.add((h, a))
    hits = sum(1 for x in ordered if x.get("result") == "hit")
    misses = sum(1 for x in ordered if x.get("result") == "miss")
    voids = sum(1 for x in ordered if x.get("result") == "void")
    pending = sum(1 for x in ordered if x.get("result") == "pending")
    settled = hits + misses
    return {
        **yres,
        "total": len(ordered),
        "settled": settled,
        "hits": hits,
        "misses": misses,
        "voids": voids,
        "pending": pending,
        "hit_rate": round(hits / settled, 3) if settled else None,
        "items": ordered,
    }


def _telegram_state(now: datetime) -> tuple[Path, dict]:
    today = now.strftime("%Y-%m-%d")
    path = DATA_DIR / "app" / "telegram_state.json"
    try:
        st = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    hist = _seed_briefing_history(st.get("briefing_history"), now)
    cut=(now.date()-timedelta(days=7)).isoformat()
    editions={k:v for k,v in (st.get('briefing_editions') or {}).items() if k>=cut}

    if st.get("day") != today:
        st = {"day": today, "sent": [], "briefing_history": hist,"briefing_editions":editions}
    else:
        st["briefing_history"] = hist
        st["briefing_editions"] = editions
    return path, st


def _reel_slot(now: datetime) -> str | None:
    """Original three SAST windows; persistent slot receipts still prevent repeats."""
    from video_schedule import slot
    return slot(now)


def maybe_send_daily_reel(sl_pub: dict, now: datetime) -> None:
    """Three verified Bet Advisor editions daily, 05:00 / 11:00 / 16:00 SAST.

    Five to eight distinct matches, Over 1.5 and corners first, Advisor Over 2.5 as fallback.
    Combined decimal odds 2.00–3.30, targeting 2.50. Yesterday’s results are a separate Facebook post.
    """
    if reel_mod is None:
        return
    if not ((os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))
            or (drive_mod is not None and drive_mod.enabled()) or os.getenv("YT_UPLOAD") == "1"
            or facebook_mod.requested()):
        return
    if now.tzinfo is not None:
        now = now.astimezone(ZoneInfo("Africa/Johannesburg"))
    force = os.getenv("FORCE_DAILY_REEL", "").strip().lower() in ("1", "true", "yes")
    slot = _reel_slot(now)
    if force:
        edition = os.getenv("DAILY_REEL_EDITION", "auto").strip().lower()
        if edition not in ("auto", "morning", "noon", "evening"):
            log.error("Daily reel skipped: invalid DAILY_REEL_EDITION")
            return
        local_now = now.astimezone(ZoneInfo("Africa/Johannesburg")) if now.tzinfo else now
        slot = edition if edition != "auto" else slot or ("morning" if local_now.hour < 11 else "noon" if local_now.hour < 16 else "evening")
    if not slot:
        return
    path, st = _telegram_state(now)
    today = now.strftime("%Y-%m-%d")
    slots = st.get("briefing_slots") if isinstance(st.get("briefing_slots"), dict) else {}
    already = list(slots.get(today) or [])
    if slot in already:
        log.info("Daily reel: %s edition already delivered today; no duplicate", slot)
        return
    log.info("Daily reel: %s edition due at %s SAST (catch-up enabled)", slot, now.strftime("%H:%M"))
    hist = st.get("briefing_history") if isinstance(st.get("briefing_history"), dict) else {}
    used = {(str(x.get("home") or ""), str(x.get("away") or ""))
            for x in (hist.get(today) or []) if isinstance(x, dict)}
    # The video is sourced ONLY from the successfully published Bet Advisor, not the shortlist.
    import advisor_tracking
    published = json.loads(APP_FILE.read_text(encoding="utf-8"))
    if str((published.get("meta") or {}).get("generated") or "")[:10] != today:
        log.warning("Video skipped: today's Advisor publication is unavailable")
        return
    pool = advisor_tracking.selections(published)
    fx_dir = APP_FILE.parent / "fx"
    prim, dropped = reel_mod.video_picks(pool, used=used, fx_dir=fx_dir, now=now)
    if len(prim) < 5:
        log.warning("Daily reel skipped: no match passed the stats / head-to-head / internet check "
                    "(%d candidates, %d dropped)", len(pool), len(dropped))
        return
    if dropped:
        log.info("Daily reel: %d match(es) left out of this video", len(dropped))
    assets = ROOT / "assets" / "reel"
    if not (assets / "logo.png").exists():
        log.warning("Daily reel skipped: assets/reel missing")
        return
    fixtures = []
    try:
        fixtures = json.loads(APP_FILE.read_text(encoding="utf-8")).get("fixtures") or []
    except (OSError, ValueError):
        pass

    # Enrich picks with recent 5-match W/D/L form from shortlist articles when available
    art_by_id = {
        str(a.get("id") or ""): a
        for a in (((sl_pub or {}).get("article") or {}).get("items") or [])
        if isinstance(a, dict)
    }
    prim_enriched = []
    for p in prim:
        pc = dict(p)
        aid = f"{pc.get('home')}|{pc.get('away')}|{pc.get('kickoff')}"
        form = (art_by_id.get(aid) or {}).get("form") or {}
        if form.get("h") and not pc.get("form_h"):
            pc["form_h"] = form["h"]
        if form.get("a") and not pc.get("form_a"):
            pc["form_a"] = form["a"]
        prim_enriched.append(pc)

    # Results are published separately each morning, never embedded in a video or caption.
    work = Path(os.getenv("TMPDIR") or "/tmp") / "playreport-reel"
    out_16x9 = work / "briefing-16x9.mp4"
    out_9x16 = work / "briefing-9x16-reel.mp4"
    log.info("Building %s edition: %d verified picks; no recap or narration", slot, len(prim_enriched))
    try:
        # One landscape video per edition, not duplicate landscape + vertical Telegram posts.
        reel_mod.build(prim_enriched, out_16x9, assets=assets, work=work, fixtures=fixtures,
                       yesterday_results=None, recap=False,
                       fx_dir=APP_FILE.parent / "fx", leagues_dir=APP_FILE.parent / "leagues")
    except Exception as exc:  # noqa: BLE001 - a build failure must never take the scan down
        log.warning("Daily reel skipped: %s", exc)
        return
    try:
        # The renderer may drop a candidate. Persist what it actually filmed,
        # never the pre-render pool and never infer edition boundaries tomorrow.
        filmed=json.loads((work/'build_meta.json').read_text(encoding='utf-8'))['picks']
        def line(p):return tuple(p.get(k) for k in ('home','away','sel','kickoff','country','odds'))
        if not isinstance(filmed,list) or not 5<=len(filmed)<=8 or len({line(p) for p in filmed})!=len(filmed) or any(line(p) not in {line(x) for x in prim_enriched} for p in filmed):
            raise ValueError('Filmed manifest mismatch')
    except (OSError,KeyError,ValueError,TypeError):
        log.error('Video delivery skipped: exact filmed manifest missing or changed; keep render for inspection.')
        return
    if facebook_mod.requested():
        # Render from the same card, with a portrait layout — never crop or upload the landscape cut.
        out_9x16.unlink(missing_ok=True)
        try:
            reel_mod.build(filmed, out_9x16, assets=assets, work=work / "facebook-9x16",
                           fixtures=fixtures, yesterday_results=None, recap=False, aspect="9:16",
                           fx_dir=APP_FILE.parent / "fx", leagues_dir=APP_FILE.parent / "leagues")
            portrait_filmed=json.loads((work/'facebook-9x16/build_meta.json').read_text(encoding='utf-8'))['picks']
            if [line(p) for p in portrait_filmed]!=[line(p) for p in filmed]:
                raise ValueError('Portrait differs from recorded video accumulator')
        except Exception:
            # The Telegram sender below retains the source if the portrait render is missing.
            out_9x16.unlink(missing_ok=True)
            log.error("Facebook 9:16 Reel render failed; Telegram will continue, no landscape upload.")
    # Second delivery lane: YouTube. Off unless YT_UPLOAD=1 plus the three channel secrets, so a repository without
    # them behaves exactly as before. Uploaded before Telegram, which deletes the local file on success.
    posted, handed_off = None, None
    if yt_mod is not None:
        try:
            posted = yt_mod.publish_shortlist(out_16x9, day=today, picks=filmed, slot=slot,
                                              recap="")
            if posted:
                log.info("YouTube: shortlist live as %s (%s)", posted.get("id"), posted.get("privacy"))
        except Exception as exc:  # noqa: BLE001 - YouTube must never take the scan or the Telegram send down
            log.warning("YouTube upload skipped: %s", exc)
    # Third delivery lane: the Drive handoff. The finished 16:9 video is copied into the "Mr 2 Odds → YouTube"
    # folder, where a free Zapier Zap ("New File in Folder" -> "Upload Video") picks it up and publishes it. Off
    # unless DRIVE_HANDOFF=1 plus credentials, so a repository without them behaves exactly as before — but a lane
    # that is switched ON and cannot run is never silent again: the reason goes to the log every run and to
    # Telegram once a day. Runs before Telegram, which deletes the local file on success.
    if drive_mod is not None:
        try:
            if drive_mod.enabled():
                handed_off = drive_mod.handoff(out_16x9, notify=send_telegram)
            else:
                why = drive_mod.describe()
                log.warning("Drive handoff did not run: %s", why)
                if drive_mod.status().get("switch_on") and st.get("drive_handoff_warned") != today:
                    send_telegram(f"⚠️ {why}\nAdd the missing GitHub Actions secrets and the next video will "
                                  f"land in Drive for Zapier.")
                    st["drive_handoff_warned"] = today          # once a day, not once per video slot
                    try:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
                    except OSError:
                        pass
        except Exception as exc:  # noqa: BLE001 - Drive must never take the scan or the Telegram send down
            log.warning("Drive handoff skipped: %s", exc)
    import video_delivery_health as video_health
    with video_health.edition_context(APP_FILE.parent / 'video_delivery.json', today, slot):
        ok_16x9 = send_telegram_video(
            out_16x9,
            f"🎬 Mr 2 Odds 16:9 widescreen shortlist — {now:%a %d %b}. Today: {len(prim_enriched)} selection(s).",
            facebook_path=out_9x16 if facebook_mod.requested() else None,
            width=1920,
            height=1080,
        )
    if ok_16x9 or posted or handed_off or facebook_mod.published_id(out_9x16):
        st["briefing"] = today
        st["briefing_slots"] = {**slots, today: already + [slot]}
        st["briefing_history"] = record_briefing_picks(hist, today, filmed)
        try:
            import video_accumulators
            st['briefing_editions']=video_accumulators.record(st.get('briefing_editions'),today,slot,filmed,now.isoformat())
        except ValueError:
            log.error('Delivered video edition manifest incomplete; never guess its accumulator.')
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def maybe_send_daily_breakdown(sl_pub: dict, now: datetime) -> None:
    """Daily match breakdown (5-7 matches, 16:9 YouTube + 9:16 TikTok) to Telegram, once a day.

    Same morning window as the shortlist video (05:00-07:19 SAST) or a manual FORCE_DAILY_BREAKDOWN. It has its own
    once-a-day marker, so a failed build is retried on the next scan instead of being skipped. One music bed
    feeds both aspect ratios. Files are deleted after a successful send, never git, never Drive, never the
    data branch.
    """
    if breakdown_mod is None or reel_mod is None:
        return
    if not (os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID")):
        return
    force = os.getenv("FORCE_DAILY_BREAKDOWN", "").strip().lower() in ("1", "true", "yes")
    morning = now.hour in (5, 6) or (now.hour == 7 and now.minute < 20)
    if not morning and not force:
        return
    path, st = _telegram_state(now)
    today = now.strftime("%Y-%m-%d")
    if (st.get("breakdown") == today or st.get("tv_analysis") == today) and not force:
        return
    assets = ROOT / "assets" / "reel"
    if not (assets / "logo.png").exists():
        log.warning("Match breakdown skipped: assets/reel missing")
        return
    dossiers = []
    fx_dir = APP_FILE.parent / "fx"
    if fx_dir.exists():
        for fp in sorted(fx_dir.glob("*.json")):
            try:
                dossiers.append(json.loads(fp.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
    prim = reel_mod.overs_only((sl_pub or {}).get("primary") or [])
    featured = breakdown_mod.select_featured_matches(dossiers, prim, limit=breakdown_mod.DEFAULT_MATCHES, day=today)
    if len(featured) < 3:
        log.info("Match breakdown skipped: only %d qualifying match(es) today", len(featured))
        return
    work = Path(os.getenv("TMPDIR") or "/tmp") / "playreport-breakdown"
    try:
        out16, out9, prep = breakdown_mod.build_show_both(
            featured, work / "match-breakdown-16x9.mp4", work / "match-breakdown-9x16.mp4",
            assets=assets, work=work, day=today,
        )
    except Exception as exc:  # noqa: BLE001 - a build failure must never take the scan down
        log.warning("Match breakdown video skipped: %s", exc)
        return
    if yt_mod is not None:
        try:
            posted = yt_mod.publish_breakdown(out16, day=today, matches=prep.matches,
                                              credits=breakdown_mod.credits_text(prep) or "")
            if posted:
                log.info("YouTube: breakdown live as %s (%s)", posted.get("id"), posted.get("privacy"))
        except Exception as exc:  # noqa: BLE001 - YouTube must never take the scan or the Telegram send down
            log.warning("YouTube breakdown upload skipped: %s", exc)
    tail = (f"{now:%a %d %b} · {len(prep.matches)} matches. Recent form, home and away splits, head to head, "
            f"team news and my pick for each. 18+.")
    ok16 = send_telegram_video(out16, f"🎬 Mr 2 Odds match breakdowns (16:9) — {tail}", width=1920, height=1080)
    ok9 = send_telegram_video(out9, f"📱 Mr 2 Odds match breakdowns (9:16) — {tail}", width=1080, height=1920)
    if ok16 or ok9:
        credits = breakdown_mod.credits_text(prep)
        if credits:
            send_telegram(credits)
        st["breakdown"] = today
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def telegram_shortlist(sl_pub: dict, now: datetime) -> None:
    """Push the day's shortlist picks to Telegram — the strongest market per match only (user rule).
    Each pick is sent once per day (deduped via a state file in the published state)."""
    prim = (sl_pub or {}).get("primary") or []
    if not prim:
        return
    if not (os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID")):
        return                      # unconfigured: no push, no state churn
    state_path, st = _telegram_state(now)
    sent = {tuple(k) for k in (st.get("sent") or [])}
    fresh = [x for x in prim if x.get("key") and tuple(x["key"]) not in sent]
    if not fresh:
        return
    L = [f"🏆 <b>Shortlist — {len(fresh)} pick(s) with a strongest market</b> "
         f"(the full written analysis is in the app)"]
    for x in fresh:
        odds = "N/A" if x.get("odds") is None else f"{x['odds']:.2f}"
        pr = "N/A" if x.get("p") is None else f"{100 * x['p']:.0f}%"
        L.append(f"🎯 <b>{x['home']} v {x['away']}</b> — {x['label']} @ {odds} · published {pr}\n"
                 f"🕘 {x['kickoff']} · {x.get('country', '')} — {x.get('league', '')}")
    send_telegram("\n".join(L))
    st["sent"] = [list(k) for k in sent | {tuple(x["key"]) for x in fresh}]
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def telegram_text(ctx: dict, rows: list[MatchRow], picks: dict, report_url: str | None) -> str:
    now = ctx["now"]
    cov = ctx.get("coverage") or {}
    L = [f"⚽ <b>Mr 2 Odds — {now:%a %d %b}, {run_desc(ctx.get('run', ''))}</b>",
         f"{len(rows)} fixtures · {cov.get('competitions', 0)} competitions · {cov.get('priced', 0)} priced by Sportybet · times in {TZL}"]
    groups = ctx.get("botd_groups") or []
    if groups:
        L.append("")
        L.append(f"⭐ <b>Bets of the day</b>")
        icon = {"hit": "✅", "miss": "❌", "pending": "", "void": "⚪"}
        for g in groups:
            L.append(f"<u>{html.escape(g['title'])}</u>")
            for b in g["bets"]:
                L.append(f"• {b['kickoff'][11:]} {html.escape(b['home'])} v {html.escape(b['away'])} — <b>{html.escape(b['label'])}</b> "
                         f"@ {b['odds']:.2f} · {pct(b['p'])} {icon.get(b['status'], '')}")
    sf = ctx.get("safe") or {}
    bets = sf.get("bets") or []
    L.append("")
    _fl = sf.get("floors") or {}
    _lo = min(_fl.values()) if _fl else None
    L.append(f"📈 <b>High-probability selections</b> (published ≥{pct(sf.get('min_p', 0.7))}"
             + (f"; Over 2.5 & BTTS ≥{pct(_lo)}" if _lo is not None and _lo < sf.get("min_p", 0.7) else "") + f") — {len(bets)}")
    if not bets:
        L.append("nothing priced met the rules in this window")
    for b in bets[:12]:
        L.append(f"• {b.kickoff[5:]} {html.escape(b.home)} v {html.escape(b.away)} — <b>{html.escape(b.label)}</b> @ {b.odds:.2f} · {pct(b.p)}")
    if len(bets) > 12:
        L.append(f"… +{len(bets) - 12} more in the app")
    for mkt, name in MARKETS.items():
        sel = picks.get(mkt, [])
        L.append("")
        L.append(f"<b>{name}</b> ({len(sel)})")
        if not sel:
            L.append("none today")
        for r in sel[:6]:
            L.append(f"• {r.fx['kickoff']:%H:%M} {html.escape(r.label)} — {html.escape(r.fx['league'])} — "
                     f"<b>{pct(r.p_final[mkt])}</b> {stars(r.p_final[mkt], mkt)}")
        if len(sel) > 6:
            L.append(f"… +{len(sel) - 6} more")
    if report_url:
        L += ["", f'<a href="{report_url}">Full report</a>']
    return "\n".join(L)


def alert_text(new_bets: list, now: datetime) -> str:
    L = [f"🎯 <b>New high-probability selection{'s' if len(new_bets) > 1 else ''}</b> · {now:%a %H:%M} {TZL}"]
    for b in new_bets[:10]:
        L.append(f"• {b.kickoff[5:]} {html.escape(b.home)} v {html.escape(b.away)} ({html.escape(b.league)}) — "
                 f"<b>{html.escape(b.label)}</b> @ {b.odds:.2f} · {pct(b.p)}")
    if len(new_bets) > 10:
        L.append(f"… +{len(new_bets) - 10} more in the app")
    return "\n".join(L)


def send_telegram(text: str) -> None:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.info("Telegram not configured – skipping push")
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > 3800:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    chunks.append(cur)
    for c in chunks:
        try:
            r = SESSION.post(url, json={"chat_id": chat, "text": c, "parse_mode": "HTML",
                                        "disable_web_page_preview": True}, timeout=20)
            if r.status_code != 200:
                log.warning("Telegram error %s: %s", r.status_code, r.text[:200])
            else:
                log.info("Telegram: message sent (%d chars)", len(c))
        except requests.RequestException as exc:
            log.warning("Telegram failed: %s", exc)


def strong_signal(r: MatchRow, sel: str) -> bool:
    """Additional form support for selected markets; probabilities remain the model's unchanged outputs."""
    H, A = r.home, r.away

    if sel in safe_mod.TEAM_GOAL_MARKETS:
        return safe_mod.team_goal_form_ok(r, sel)

    def wins(p):
        return sum(1 for m in (p.last5 or []) if m["gf"] > m["ga"]), sum(1 for m in (p.last5 or []) if m["gf"] < m["ga"]), len(p.last5 or [])

    if sel in ("H", "A"):
        me, opp = (H, A) if sel == "H" else (A, H)
        w, l, n = wins(me)
        ow, ol, on = wins(opp)
        return n >= 4 and w >= 3 and l <= 1 and on >= 4 and ow <= 1
    if sel == "BTTS":
        return H.last_n >= 6 and A.last_n >= 6 and H.last_btts / H.last_n >= 0.6 and A.last_btts / A.last_n >= 0.6 \
            and (H.venue_rate_btts >= 0.5 if H.venue_rate_btts == H.venue_rate_btts else True)
    if sel in ("O25", "O35"):
        return H.last_n >= 6 and A.last_n >= 6 and H.last_o25 / H.last_n >= 0.6 and A.last_o25 / A.last_n >= 0.6 \
            and (r.lam_h + r.lam_a) >= 2.9
    return True


def promote_publication(staging: Path, live: Path, now: datetime) -> None:
    """Promote a checked staging export, restoring the prior files if any replacement fails."""
    live.mkdir(parents=True, exist_ok=True)
    (live / "fx").mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix=".publication-backup-", dir=live.parent))
    changed: list[tuple[Path, bool]] = []
    removed = 0
    preserve_backup = False

    def replace(src: Path, target: Path) -> None:
        rel = target.relative_to(live)
        previous = target.exists()
        if previous:
            saved = backup / rel
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, saved)
        os.replace(src, target)
        changed.append((rel, previous))

    def quarantine(target: Path) -> None:
        rel = target.relative_to(live)
        saved = backup / rel
        saved.parent.mkdir(parents=True, exist_ok=True)
        os.replace(target, saved)
        changed.append((rel, True))

    try:
        for name in ("latest.json", "meta.json", "alerts.json", "badges.json", "run_manifest.json"):
            src = staging / name
            if src.exists():
                replace(src, live / name)
        fx_src = staging / "fx"
        staged_details = sorted(fx_src.glob("*.json")) if fx_src.exists() else []
        for detail in staged_details:
            replace(detail, live / "fx" / detail.name)
        # Detail files are hashed; their embedded date, not filesystem timestamps, determines expiry.
        keep = {f.name for f in staged_details}
        cutoff = (now - timedelta(days=appdata.KEEP_DETAIL_DAYS)).strftime("%Y-%m-%d")
        for f in sorted((live / "fx").glob("*.json")):
            if f.name in keep:
                continue
            try:
                with f.open("rb") as fh:
                    head = fh.read(4096).decode("utf-8", "ignore")
                m = re.search(r'"date":\s*"(\d{4}-\d{2}-\d{2})"', head)
                if m is None or m.group(1) < cutoff:
                    quarantine(f)
                    removed += 1
            except OSError:
                continue
    except Exception as promotion_error:
        # Roll back both overwritten and pruned files, in reverse application order.
        rollback_errors = []
        for rel, previous in reversed(changed):
            target, saved = live / rel, backup / rel
            try:
                if previous and saved.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(saved, target)
                elif not previous:
                    target.unlink(missing_ok=True)
            except OSError as rollback_error:
                rollback_errors.append(f"{rel}: {rollback_error}")
        if rollback_errors:
            preserve_backup = True
            log.exception("Publication failed and rollback was incomplete; recovery files retained in %s: %s",
                          backup, "; ".join(rollback_errors))
            raise RuntimeError(f"publication rollback incomplete; recovery files retained in {backup}") from promotion_error
        raise
    finally:
        if not preserve_backup:
            shutil.rmtree(backup, ignore_errors=True)
    if removed:
        log.info("Detail files pruned: %d older than %s", removed, cutoff)


# ----------------------------------------------------------------------------- main
def all_sels(r: MatchRow) -> list[dict]:
    """Every modelled selection of a match as plain dicts (probability views + Sportybet price), best first."""
    sels = sorted(safe_mod.selections(r), key=lambda s: (-s.p, -(s.odds or 0)))
    return [safe_mod.sel_dict(s, r.fx["home"], r.fx["away"]) for s in sels]


def top_sels(r: MatchRow) -> list[dict]:
    """The three best priced selections (for the day history)."""
    out = [d for d in all_sels(r) if d["odds"]]
    return [{"sel": d["sel"], "label": d["label"], "p": d["p"], "odds": d["odds"]} for d in out[:3]]


def sporty_price_window_hours() -> float:
    """Fetch live bookmaker prices only as far ahead as the app publishes fixtures.

    Historical/model coverage remains COVER_DAYS; this independent window avoids
    paging Sportybet's public event feed for fixtures users cannot yet see in-app.
    A small buffer protects fixtures near the app-window boundary.
    """
    return min(CONFIG["COVER_DAYS"] * 24 + 6, CONFIG["APP_WINDOW_HOURS"] + 6)


def main() -> None:
    tz = ZoneInfo(CONFIG["TIMEZONE"])
    override = os.getenv("SCAN_NOW")  # e.g. "2026-09-26 07:00" for testing
    now = datetime.strptime(override, "%Y-%m-%d %H:%M").replace(tzinfo=tz) if override else datetime.now(tz)
    tz_off = int(now.utcoffset().total_seconds() // 3600)
    start = now - timedelta(minutes=5)
    end = now + timedelta(days=CONFIG["COVER_DAYS"])
    app_end = now + timedelta(hours=CONFIG["APP_WINDOW_HOURS"])
    run_label, window_end = run_schedule(now)
    report_run = is_report_run(run_label)
    run_id = os.getenv("GITHUB_RUN_ID") or f"local-{now:%Y%m%dT%H%M%S%z}"
    feed_health.begin_run(run_id)
    config_hash = hashlib.sha256(json.dumps(CONFIG, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    ctx = {"now": now, "start": start, "end": end, "app_start": start, "app_end": app_end, "run": run_label, "window_end": window_end}
    ctx.update({"run_id": run_id, "revision": os.getenv("GITHUB_SHA") or os.getenv("GIT_COMMIT"),
                "model_version": MODEL_VERSION, "config_sha256": config_hash})
    log.info("Run %s (%s): coverage window %s -> %s (app window -> %s), state %s",
             run_label, "report" if report_run else "refresh", start, end, app_end, STATE)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    if CONFIG["MODEL_DIET"]:
        # user rule 2026-10-17: every league the archive has enough data on is analysed — learn which ones
        # (from the stage archive already on disk) before any fixture is filtered
        n_rich = refresh_data_rich(LS_DIR / "stages", now)
        log.info("Model diet: %d competitions have enough data on top of the curated list (archive rule)", n_rich)

    fixtures = load_fixtures(tz)
    todays = fixtures[(fixtures["kickoff"] >= start) & (fixtures["kickoff"] <= end)] if not fixtures.empty else fixtures
    log.info("football-data: %d upcoming fixtures in feed, %d inside the window", len(fixtures), len(todays))

    # ---- world spine (Livescore): every match in the window that the feeds above do not cover
    ls_events, ls_map, archive = [], {}, None
    if CONFIG["LIVESCORE"]:
        try:
            ls_events = worldfeed.fetch_window(start, end, tz_off)
            log.info("Livescore: %d events on the window days", len(ls_events))
        except Exception as exc:  # noqa: BLE001
            log.warning("Livescore window failed: %s", exc)
    if ls_events and not todays.empty:
        try:
            ls_map = livescore.match_fixtures(todays, now, tz_off, events=ls_events)
        except Exception as exc:  # noqa: BLE001
            log.warning("Livescore matching failed: %s", exc)
    if CONFIG["WORLD"] and ls_events:
        used = {v["eid"] for v in ls_map.values()}
        world_events = [e for e in worldfeed.upcoming(ls_events, start, end) if e["eid"] not in used]
        world_fx = worldfeed.fixtures_frame(world_events, tz)
        if CONFIG["MODEL_DIET"] and not world_fx.empty:
            n0 = len(world_fx)
            keep = world_fx.apply(lambda r: fixture_allowed(r["country"], r["league"], r["kickoff"], now), axis=1)
            world_fx = world_fx[keep]
            if len(world_fx) < n0:
                log.info("Model diet: %d of %d world fixtures outside data-rich leagues — not analysed",
                         n0 - len(world_fx), n0)
        if not world_fx.empty:
            base = todays.copy()
            base["home_id"] = None
            base["away_id"] = None
            base["eid"] = None
            todays = pd.concat([base, world_fx], ignore_index=True).sort_values(["kickoff", "country", "league"]).reset_index(drop=True)
            # rebuild the fixture-index -> livescore map on the new index
            by_eid = {e["eid"]: e for e in ls_events}
            old_eids = {}
            for i, row in base.iterrows():
                if i in ls_map:
                    old_eids[(row["kickoff"], row["country"], row["home"], row["away"])] = ls_map[i]
            ls_map = {}
            for i, row in todays.iterrows():
                if row.get("eid") and row["eid"] in by_eid:
                    ls_map[i] = worldfeed.ls_entry(by_eid[row["eid"]])
                else:
                    ev = old_eids.get((row["kickoff"], row["country"], row["home"], row["away"]))
                    if ev:
                        ls_map[i] = ev
        log.info("World spine: %d Livescore fixtures added (%d matched to feed fixtures)", len(world_fx), len(used))
        try:
            archive = worldfeed.Archive(LS_DIR)
            archive.absorb_days(ls_events, now)
            prios = worldfeed.stage_priorities(todays)
            # stage discovery, so the archive covers every in-season competition worldwide — not only
            # the ones playing inside the 24 h window: stages from the window days (yesterday included)
            # and from the day before that, plus every already-archived stage (kept fresh between
            # matchdays). Newly found stages sit at priority 0, so in-window stages always refresh first.
            for ev in ls_events:
                if ev["ccd"] and ev["scd"]:
                    k = worldfeed.stage_key(ev["ccd"], ev["scd"])
                    if k not in prios:
                        prios[k] = 0
            try:
                for ev in worldfeed.fetch_day(now - timedelta(days=2), tz_off):
                    if ev["ccd"] and ev["scd"]:
                        k = worldfeed.stage_key(ev["ccd"], ev["scd"])
                        if k not in prios:
                            prios[k] = 0
            except Exception as exc:  # noqa: BLE001
                log.warning("Stage discovery day failed: %s", exc)
            for k in worldfeed.known_stages(LS_DIR / "stages"):
                if k not in prios:
                    prios[k] = 0
            for k in (s.strip() for s in str(CONFIG["SEED_STAGES"]).split(",")):
                if k and k not in prios:
                    prios[k] = 0
            archive.refresh(prios, now, tz_off)
            archive.backfill(prios, now, tz_off, seasons=CONFIG["BACKFILL_SEASONS"], budget_s=CONFIG["BACKFILL_BUDGET_S"])
            archive.refresh_stats(prios, now, budget_s=CONFIG["STATS_BUDGET_S"], max_n=CONFIG["STATS_MAX"])
            archive.save()
        except Exception as exc:  # noqa: BLE001
            log.warning("Livescore archive failed: %s", exc)
    elif todays.empty:
        pass

    # ---- coverage registry: per-competition status dashboard (read-only report on what the
    # scanner has; written before the league build so the browser index can carry the status)
    try:
        import coverage
        window_counts: dict[str, int] = {}
        nexts: dict[str, str] = {}
        if not todays.empty:
            for r in todays[todays["source"] == "world"].itertuples():
                k = str(r.div)[3:] if str(r.div).startswith("LS:") else None
                if not k:
                    continue
                window_counts[k] = window_counts.get(k, 0) + 1
                ko = r.kickoff.strftime("%Y-%m-%d %H:%M")
                if k not in nexts or ko < nexts[k]:
                    nexts[k] = ko
        coverage.build(LS_DIR / "stages", DATA_DIR / "app" / "leagues", now, window_counts, nexts)
    except Exception as exc:  # noqa: BLE001
        log.warning("Coverage registry failed (non-fatal): %s", exc)

    # ---- league browser: tables / results / fixtures for the app's Leagues tab (standalone;
    # reads the world archive + the coverage window already fetched above; never feeds the model)
    try:
        import leagues
        league_out = DATA_DIR / "app" / "leagues"
        leagues.build(LS_DIR / "stages", now, league_out, tz_hours=2, events=ls_events or None,
                      allow=league_allowed if CONFIG["MODEL_DIET"] else None)
        manifest_path = league_out / "research-queue.json"
        if not manifest_path.is_file():
            raise RuntimeError("leagues.build completed without writing research-queue.json")
        with manifest_path.open("r", encoding="utf-8") as fh:
            manifest = json.load(fh)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("fixtures"), list):
            raise RuntimeError("research-queue.json has an invalid document shape")
        if manifest.get("count") != len(manifest["fixtures"]):
            raise RuntimeError("research-queue.json count does not match its fixture array")
        log.info("Research queue manifest validated: %d fixtures", manifest["count"])
    except Exception as exc:  # noqa: BLE001
        log.exception("Research queue manifest build/validation failed: %s", exc)
    ls_events = None   # last use — free the ~17k window events before the analysis runs

    tracker = load_tracker()
    pending = tracker[tracker["status"] == "pending"] if not tracker.empty else tracker

    if todays.empty:
        arch = fixtures_from_archive(start, end, tz, todays)
        if not arch.empty:
            log.warning("Live fixture feeds empty — restored %d upcoming match(es) from the day archive (last good scan)",
                        len(arch))
            todays = arch

    # which history files do we need? whole country systems, so promoted/relegated teams keep their history
    countries = set(todays["country"]) if not todays.empty else set()
    countries |= set(pending["country"]) if not pending.empty else set()
    main_divs = {d for d, (c, _) in MAIN_LEAGUES.items() if c in countries}
    extra_codes = {code for c, code in EXTRA_LEAGUES.items() if c in countries}

    seasons = season_codes(now)
    older = []
    y = now.year if now.month >= 7 else now.year - 1
    for k in range(2, CONFIG["H2H_SEASONS"]):
        older.append(f"{(y - k) % 100:02d}{(y - k + 1) % 100:02d}")
    since = datetime(now.year, now.month, now.day) - timedelta(days=CONFIG["MAX_HISTORY_DAYS"])
    main_all = load_main_results(main_divs, seasons + older, live_seasons=(seasons[0],))
    extra_all = load_extra_results(extra_codes, since - timedelta(days=365 * 3))
    world_all = archive.results_frame(since - timedelta(days=365 * 3)) if archive is not None else pd.DataFrame()
    pool = pd.concat([f for f in (main_all, extra_all, world_all) if f is not None and not f.empty] or [empty_results()],
                     ignore_index=True)
    pool = validate_result_pool(pool, now)
    pool = pool.sort_values("date", ascending=False, kind="stable").reset_index(drop=True)
    pool = dedupe_results(pool)
    results = pool[pool["date"] >= since].reset_index(drop=True)
    log.info("History pool: %d matches for the model (%d incl. older seasons for head-to-head; %d from Livescore)",
             len(results), len(pool), 0 if world_all is None or world_all.empty else len(world_all))

    div_avgs = compute_div_avgs(results, now)
    long = make_long(results, div_avgs)
    TEAM_HIST_CACHE.clear()
    H2H_CACHE.clear()
    PROFILE_CACHE.clear()
    SEASON_STARTS.clear()
    SEASON_STARTS.update(quality.season_starts(results, now))
    RAW_RATINGS.clear()
    RAW_RATINGS.update(compute_raw_ratings(long, now))
    MODELS["corners"] = markets.CountModel(results, "hc", "ac", now, markets.CORNERS)
    cards_df = results.assign(hcards=results["hy"].fillna(0) + results["hr"].fillna(0),
                              acards=results["ay"].fillna(0) + results["ar"].fillna(0))
    cards_df.loc[results["hy"].isna(), ["hcards", "acards"]] = np.nan
    MODELS["cards"] = markets.CountModel(cards_df, "hcards", "acards", now, markets.CARDS, use_ref=True)

    # depth gate (user rule 2026-10-11): a fixture where either team has fewer than
    # MIN_TEAM_MATCHES recent matches with data is skipped entirely - never analysed, never published.
    rows, thin = [], 0
    for _, fx in todays.iterrows():
        H0 = build_profile(long, fx["country"], fx["home"], "H", now, fx.get("home_id"))
        A0 = build_profile(long, fx["country"], fx["away"], "A", now, fx.get("away_id"))
        if H0.n < CONFIG["MIN_TEAM_MATCHES"] or A0.n < CONFIG["MIN_TEAM_MATCHES"]:
            thin += 1
            continue
        rows.append(analyse(fx, long, results, div_avgs, now, pool))
    if thin:
        log.info("Depth gate: %d fixture(s) skipped — a team has fewer than %d recent matches with data",
                 thin, CONFIG["MIN_TEAM_MATCHES"])
    app_rows = [r for r in rows if r.fx["kickoff"] <= app_end]   # what the app publication carries

    # ---- Sportybet prices: fetch only as far as the app publishes fixtures; the 60-day model
    # coverage remains independent and does not require bookmaker pagination beyond the app window.
    sbmap, sb_ok = {}, False
    if CONFIG["SPORTYBET"] and rows:
        price_window_hours = sporty_price_window_hours()
        log.info("Sportybet price window: %.0fh (app window %.0fh; model coverage %d days)",
                 price_window_hours, CONFIG["APP_WINDOW_HOURS"], CONFIG["COVER_DAYS"])
        events = sporty.fetch_upcoming(price_window_hours)
        # A partially paginated response after 19411 is not a healthy complete feed.
        sb_ok = bool(events) and not sporty.is_rate_limited()
        sbmap = sporty.match_fixtures(todays, events) if events else {}
    if not sb_ok:
        # the book blocked the fetch (HTTP 403 happens): restore the last verified price sets, stamped
        try:
            sporty.cache_seed_from_publication(DATA_DIR / "app" / "latest.json", SB_CACHE)
        except Exception as exc:  # noqa: BLE001
            log.warning("Sportybet cache seed failed (non-fatal): %s", exc)
        try:
            n_carried, sb_asof = sporty.cache_apply(rows, SB_CACHE, now)
            if n_carried:
                feed_health.record("sportybet", "stale", "verified_price_cache")
                ctx["sb_asof"] = sb_asof
                log.info("Sportybet fetch failed — carried %d verified price set(s) from %s", n_carried, sb_asof)
        except Exception as exc:  # noqa: BLE001
            log.warning("Sportybet carry-forward failed (non-fatal): %s", exc)
    attach_prices(rows, sbmap, todays)
    ctx["sb_ok"] = sb_ok
    # Full event-market lookups are expensive and Sportybet rate-limits bursts. The list
    # endpoint already supplies the core goals / 1X2 / BTTS / total corners / bookings prices.
    # Fetch extra team-corner/card lines only for a tiny number of near-term app fixtures.
    n_full = 0
    if sb_ok and not sporty.is_rate_limited():
        near_term_rows = sorted(
            (r for r in app_rows if r.fx["kickoff"] > now
             and r.sb_event and r.sb_event.get("id")
             and (r.extra.corners or r.extra.cards)),
            key=lambda r: r.fx["kickoff"],
        )
        for r in near_term_rows:
            if n_full >= CONFIG["FULL_MARKETS_MAX"] or sporty.is_rate_limited():
                break
            r.sb_full = sporty.fetch_event_markets(r.sb_event["id"])
            n_full += 1
    log.info("Sportybet: %d fixtures priced, %d full market lists", len(sbmap), n_full)
    # Save every newly matched live price set, even when pagination was cut short by
    # SportyBet's rate limit. cache_save merges these with still-valid older entries and
    # preserves each older price's original as-of stamp.
    live_event_ids = {str(ev.get("id")) for ev in sbmap.values() if ev and ev.get("id")}
    live_price_rows = [r for r in rows if r.sb and r.sb_event
                       and str(r.sb_event.get("id") or "") in live_event_ids]
    if live_price_rows:
        try:
            n_cached = sporty.cache_save(SB_CACHE, live_price_rows, now)
            log.info("Sportybet verified price cache: %d live set(s) updated; partial feed entries preserved", n_cached)
        except Exception as exc:  # noqa: BLE001
            log.warning("Sportybet price cache write failed (non-fatal): %s", exc)
    picks = select_picks(rows)
    # analysis lookups are done — drop the per-team caches and the long frame before the trends pass
    # (trends works from its own frame); keeps the 60-day run inside a small runner's memory budget
    TEAM_HIST_CACHE.clear()
    PROFILE_CACHE.clear()
    H2H_CACHE.clear()
    del long

    # ---- squad market values (Transfermarkt, weekly) — context only
    try:
        sq = squads_mod.Squads(DATA_DIR / "squads.json")
        sq.refresh(set(str(d) for d in todays["div"]) if not todays.empty else set(), now)
        n_sq = 0
        for r in rows:
            r.squad = {"home": sq.lookup(r.fx["div"], r.fx["home"]), "away": sq.lookup(r.fx["div"], r.fx["away"])}
            n_sq += bool(r.squad["home"]) + bool(r.squad["away"])
        sq.save()
        log.info("Squad values: %d of %d teams matched", n_sq, 2 * len(rows))
    except Exception as exc:  # noqa: BLE001
        log.warning("Squad values failed: %s", exc)
    # ---- trends (team / match / head-to-head) — computed only for the matches the app publishes
    # (the 24 h window's detail files); nothing else ships trend text, so the far part of the
    # coverage window is pure model analysis
    trends_mod.clear_caches()
    lg_tr = None
    try:
        lg_tr = trends_mod._long(pool)
        for r in rows:
            if r.fx["kickoff"] <= app_end:
                r.trends = trends_mod.for_fixture(lg_tr, r.fx, r.h2h)
    except Exception as exc:  # noqa: BLE001
        log.warning("Trends failed: %s", exc)
    del lg_tr, pool            # the big history frames are done; keep RAM free for the day files and app export
    trends_mod.clear_caches()  # the per-team slices pin the trends frame; drop them too

    # ---- evidence / data quality / explanation / warnings (quality.py) — descriptive, never changes a probability
    build_audits(rows, now)

    # ---- live research / context layer (docs/RESEARCH.md).
    # Staged by design: only fixtures inside RES_HORIZON_H are researched (the published window and the
    # shortlist side of it) — never the whole ~60-day coverage sweep. Every source is cached and budgeted, and
    # with RESEARCH_ADJUST=0 (the default) the published probability stays exactly the statistical model's.
    res_stats = {"enabled": False}
    # The news cache is created here and shared by the research layer and the app's News tab below, so a team's
    # headlines are fetched once per run at most (same cache file, same TTL, one request budget).
    ncache, news_budget, news_end = None, None, None
    try:
        ncache = news_mod.Cache(DATA_DIR / "news_cache.json", ttl_hours=CONFIG["NEWS_TTL_H"])
        news_budget = [CONFIG["NEWS_BUDGET"]]
        news_end = now + timedelta(hours=CONFIG["NEWS_HOURS"])
    except Exception as exc:  # noqa: BLE001 - news is context only
        log.warning("News cache unavailable (non-fatal): %s", exc)
    if CONFIG["RESEARCH"]:
        try:
            res_engine = research_mod.Engine(
                research_mod.Config(enabled=True, adjust=CONFIG["RESEARCH_ADJUST"],
                                    max_adj_pp=CONFIG["RES_MAX_ADJ_PP"],
                                    max_lambda_pct=CONFIG["RES_MAX_LAMBDA_PCT"], weights=CONFIG["RES_WEIGHTS"],
                                    horizon_h=CONFIG["RES_HORIZON_H"],
                                    lineup_lead_min=CONFIG["RES_LINEUP_LEAD_MIN"],
                                    weather_horizon_h=CONFIG["RES_WEATHER_HORIZON_H"], ttl_h=CONFIG["RES_TTL_H"],
                                    keep_days=CONFIG["RES_KEEP_DAYS"],
                                    max_records=CONFIG["RES_MAX_RECORDS"], max_mb=CONFIG["RES_STORE_MB"],
                                    budget_lineups=CONFIG["RES_BUDGET_LINEUPS"],
                                    budget_geocodes=CONFIG["RES_BUDGET_GEOCODES"],
                                    budget_weather=CONFIG["RES_BUDGET_WEATHER"]),
                now, DATA_DIR / "research", research_prob_fn, research_apply,
                news_fn=(lambda team, country: ncache.items(
                    f"team:{team}", lambda t=team, c=country: news_mod.team_headlines(t, c, limit=4),
                    res_news_budget)) if ncache is not None else None,
                news_horizon_h=CONFIG["NEWS_HOURS"])
            # research spends at most RES_NEWS_SHARE of the news budget; the published matches keep the rest
            res_news_budget = [max(0, int(CONFIG["NEWS_BUDGET"] * CONFIG["RES_NEWS_SHARE"]))]
            res_engine.with_history(results)
            n_res = 0
            for r in sorted(rows, key=lambda x: x.fx["kickoff"]):
                if n_res >= CONFIG["RES_MAX_FIXTURES"]:
                    log.warning("Research: %d-fixture cap reached (%d more in the window were skipped)",
                                CONFIG["RES_MAX_FIXTURES"], sum(1 for x in rows if res_engine.should_research(x)) - n_res)
                    break
                if not r.data_ok or not res_engine.should_research(r):
                    continue
                fid = appdata.fixture_id(r.fx["date"].strftime("%Y-%m-%d"), r.fx["country"], r.fx["home"], r.fx["away"])
                stage = "prematch" if r.fx["kickoff"] <= now + timedelta(hours=2) else "collect"
                res_engine.run(r, fid=fid, support=research_support(r), stage=stage)
                n_res += 1
            res_stats = res_engine.finish()
            res_stats["enabled"] = True
            if ncache is not None:
                ncache.save()      # headlines fetched for the research facts are kept for the app's News tab
            ctx["research"] = {k: res_stats.get(k) for k in
                               ("researched", "facts", "adjusted", "quality", "store_records", "errors")}
        except Exception as exc:  # noqa: BLE001 - the research layer must never break a scan
            log.warning("Research layer failed (non-fatal): %s", exc)

    # ---- day history with late scores
    days = None
    results_s = results
    try:
        days = history_mod.Days(DAYS_DIR, now)
        days.upsert(rows, comp, ls_map, top_sels)
        extra = days.fill_scores(results, archive)
        if not extra.empty:
            from settlement_results import merge as merge_settlement_results
            results_s = merge_settlement_results(results, extra)
            log.info("History: %d final fixture record(s) checked for settlement enrichment", len(extra))
    except Exception as exc:  # noqa: BLE001
        log.warning("Day history failed: %s", exc)

    # ---- legacy ledgers (parlays / trebles are no longer produced; pending ones are still graded)
    ledger = parlay_mod.load_ledger(PARLAY_FILE)
    if not ledger.empty and (ledger["status"] == "pending").any():
        ledger = parlay_mod.settle(ledger, results_s, now)
        ledger.to_csv(PARLAY_FILE, index=False)
    pr = {"parlays": [], "legs": [], "source": "none", "extended": False}
    ctx.update({"parlays": pr, "parlay_ids": [], "parlay_summary": parlay_mod.summary(ledger, now), "parlay_recent": []})

    # ---- high-probability selections (goals / corners / cards, model >= 70%; odds never filter) + bets of the day
    safe_res = safe_mod.safest(rows, now, window_end, groups=safe_mod.SAFE_GROUPS, trebles=False)
    safe_res["quality"] = {(r.fx["date"].strftime("%Y-%m-%d"), r.fx["country"], r.fx["home"], r.fx["away"]):
                           ((r.audit or {}).get("quality") or {}).get("overall") for r in rows if r.data_ok}
    bets_df = safe_mod.load_csv(SAFE_BETS_FILE, safe_mod.SAFE_BET_COLS)
    accas_df = safe_mod.load_csv(SAFE_ACCAS_FILE, safe_mod.ACCA_COLS)
    bets_df = safe_mod.settle_bets(bets_df, results_s, now)
    if not accas_df.empty and (accas_df["status"] == "pending").any():
        accas_df = safe_mod.settle_accas(accas_df, results_s, now)
        accas_df.to_csv(SAFE_ACCAS_FILE, index=False)
    bets_df, new_bets = safe_mod.add_bets(bets_df, safe_res["bets"], now, run_label)
    bets_df = safe_mod.pick_bets_of_the_day(bets_df, now, CONFIG["BOTD_N"],
                                            candidates=safe_mod.botd_candidates(rows, now, signal=strong_signal), run=run_label)
    bets_df.to_csv(SAFE_BETS_FILE, index=False)
    safe_res["ids"] = []
    ctx["safe"] = safe_res
    ctx["safe_summary"] = safe_mod.summary(bets_df, now)
    botd_card = safe_mod.bets_of_the_day(bets_df, now)
    ctx["botd"], ctx["botd_groups"] = botd_card["bets"], botd_card["groups"]
    log.info("Safest: %d bets (%d new), bets of the day: %d", len(safe_res["bets"]), len(new_bets), len(ctx["botd"]))

    # ---- accumulators retired (user rule 2026-10-21): no acca is built, published or spoken anywhere.
    #      The historical ledgers are still settled so old records keep honest results, and nothing else reads them.
    for _file, _book in ((ACCAS_FILE, None), (ACCAS2_FILE, None)):
        try:
            _df = acca_mod.load(_file)
            if not _df.empty and (_df["status"] == "pending").any():
                acca_mod.settle(_df, results_s, now).to_csv(_file, index=False)
        except Exception as exc:  # noqa: BLE001 - a retired ledger must never break a run
            log.warning("Acca ledger %s not settled: %s", _file.name, exc)

    # ---- predicted line-ups (user rule 2026-10-12): when the official XI is not out yet, the app shows a
    #      projection built from the club's own archived confirmed XIs (never invented, never "official")
    try:
        _xi = research_mod.lineups.XiArchive(DATA_DIR / "research" / "xi_archive.json")   # same file the engine harvests
        _nproj = 0
        for r in app_rows:
            try:
                pj = _xi.projection(str(r.fx["country"]), str(r.fx["home"]), str(r.fx["away"]))
                if pj:
                    r.lineup_proj = pj
                    _nproj += 1
            except Exception:  # noqa: BLE001
                continue
        if _nproj:
            log.info("Line-up projections: %d fixture(s) carry a predicted XI", _nproj)
    except Exception as exc:  # noqa: BLE001 - projections are display-only, never fatal
        log.warning("Line-up projections skipped: %s", exc)

    # ---- high-conviction shortlist: a filter over everything above (reads only, changes nothing); a failure
    #      here is logged and the run carries on exactly as before
    try:
        sl_book = shortlist_mod.load(SHORTLIST_FILE)
        if not sl_book.empty and (sl_book["result"] == "pending").any():
            sl_book = shortlist_mod.settle(sl_book, results_s, now)
        # calibration (2026-10-11): learned + out-of-time validated from the settled ledger only;
        # live ONLY where it beats the raw model on the holdout — otherwise the raw p is shown
        cal_map = calib.build_map(sl_book, now)
        log.info("Calibration: %s", cal_map.get("status"))
        # user rule (2026-10-10): the shortlist is for THAT day only — nothing from tomorrow on.
        # keep app_end's tzinfo: CI runs tz-aware (SAST); a naive end-of-day would break the comparison
        _app_end = ctx["app_end"]
        sl_end = min(_app_end, datetime.combine(now.date(), dtime(23, 59), tzinfo=getattr(_app_end, "tzinfo", None)))
        sl_board = shortlist_mod.build(rows, now, sl_end, cal_map=cal_map)
        sl_book, sl_new = shortlist_mod.record(sl_book, sl_board, now)
        SHORTLIST_FILE.parent.mkdir(parents=True, exist_ok=True)
        sl_book.to_csv(SHORTLIST_FILE, index=False)
        sl_pub = shortlist_mod.public(sl_board)
        sl_pub["track"] = shortlist_mod.track_record(sl_book)
        _, _tg_st = _telegram_state(now)
        sl_pub["yesterday_results"] = shortlist_mod.yesterday_results(
            sl_book, now, video_picks=_tg_st.get("briefing_history")
        )
        ctx["shortlist"] = sl_pub
        c = sl_board["counts"]
        log.info("Shortlist: analysed %d, screened %d, primary %d, watchlist %d, rejected %d (%d decision(s) logged)",
                 c["analysed"], c["screened"], c["primary"], c["watchlist"], c["rejected"], sl_new)
    except Exception as exc:  # noqa: BLE001 - the shortlist is an add-on; it must never break the pipeline
        log.warning("Shortlist skipped: %s", exc)
        ctx["shortlist"] = {}

    # ---- alerts for the app (new safest bets), kept in state
    alerts_file = DATA_DIR / "app" / "alerts.json"
    try:
        alerts = json.loads(alerts_file.read_text(encoding="utf-8")) if alerts_file.exists() else []
    except (OSError, ValueError):
        alerts = []
    for b in new_bets:
        alerts.append({"id": safe_mod.bet_id(b.key[0], b.home, b.away, b.sel), "ts": now.strftime("%Y-%m-%d %H:%M"),
                       "title": f"New high-probability selection · {b.label}", "kickoff": b.kickoff,
                       "text": f"{b.home} v {b.away} · {b.kickoff[5:]} · {b.odds:.2f} · {pct(b.p)}",
                       "fixture": appdata.fixture_id(b.key[0], b.key[1], b.home, b.away)})
    alerts = alerts[-50:]

    notes = []
    lowdata = sum(1 for r in rows if not r.data_ok)
    if lowdata:
        notes.append(f"{lowdata} fixture(s) flagged ⚠️ low data and excluded from shortlists.")
    if CONFIG["SPORTYBET"]:
        if sb_ok:
            notes.append(f"Sportybet ({sporty.CC.upper()}): {len(sbmap)} of {len(rows)} fixtures priced.")
        elif ctx.get("sb_asof"):
            notes.append(f"Sportybet blocked the fetch this run — verified prices carried forward from {ctx['sb_asof']} and stamped as such.")
        else:
            notes.append("Sportybet feed incomplete; only directly matched Sportybet prices are eligible, and no average-market fallback selections are generated.")
    coverage = {"fixtures": len(rows), "app_window": len(app_rows), "cover_days": CONFIG["COVER_DAYS"],
                "competitions": len({comp(r) for r in rows}), "priced": len(sbmap),
                "main": sum(1 for r in rows if r.fx["source"] == "main"), "extra": sum(1 for r in rows if r.fx["source"] == "extra"),
                "world": sum(1 for r in rows if r.fx["source"] == "world"), "data_ok": sum(1 for r in rows if r.data_ok)}
    ctx["coverage"] = coverage
    previous_meta = monitoring.load_meta(APP_FILE.parent / "meta.json")
    coverage_warnings = monitoring.coverage_alerts(previous_meta, coverage, ctx.get("shortlist"))
    ctx["health_alerts"] = coverage_warnings
    for alert in coverage_warnings:
        log.warning("Operations alert: %s", alert["message"])
        notes.append(alert["message"])
    log.info("Coverage: %d fixtures over %d days (%d inside the app window), %d priced by Sportybet",
             len(rows), CONFIG["COVER_DAYS"], len(app_rows), len(sbmap))

    today_str = now.strftime("%Y-%m-%d")
    tracker = settle_tracker(tracker, results_s, now)
    tracker = add_picks(tracker, picks, now)
    tracker.to_csv(TRACKER_FILE, index=False)
    summary = tracker_summary(tracker, now)

    # ---- day history files + team pages for the app
    days_index = []
    if days is not None:
        try:
            days.annotate(tracker, ledger, accas_df.iloc[0:0], bets_df)
            days_index = days.summarise()
            log.info("History: %d day file(s) written", days.write())
            days.days.clear()   # on disk now — free the 60-day in-memory archive before the team-page export
        except Exception as exc:  # noqa: BLE001
            log.warning("Day history write failed: %s", exc)
    try:
        log.info("Team pages: %d division file(s)", len(teamstats.export(results, now, TEAMS_DIR, squad_lookup=sq.lookup if sq else None)))
    except Exception as exc:  # noqa: BLE001
        log.warning("Team pages failed: %s", exc)

    digest_lines = []
    if now.weekday() == 0 and run_label == f"{CONFIG['RUN_HOURS'][0]:02d}:00":
        digest_lines = weekly_digest(tracker, ledger, now)
        ctx["digest"] = digest_lines

    report_md = render_report(ctx, rows, picks, summary, notes)
    (REPORTS_DIR / f"{today_str}.md").write_text(report_md, encoding="utf-8")
    (REPORTS_DIR / "latest.md").write_text(report_md, encoding="utf-8")
    rows_to_csv(rows, REPORTS_DIR / f"{today_str}.csv")
    # ---- per-fixture news for the app's Match Center (context only — shown for the user's
    # reference, never used by the model). Budgeted + TTL-cached across the half-hourly runs.
    try:
        if ncache is None or news_budget is None or news_end is None:
            raise RuntimeError("news cache unavailable this run")
        for r in rows:
            if r.fx["kickoff"] > news_end:
                continue     # headlines for far-future fixtures are noise; keep the budget for near matches
            home, away = str(r.fx["home"]), str(r.fx["away"])
            country = str(r.fx.get("country") or "")
            r.news = {
                "home": ncache.items(f"team:{home}",
                                     lambda h=home: news_mod.team_headlines(h, country, limit=4), news_budget)[0],
                "away": ncache.items(f"team:{away}",
                                     lambda a=away: news_mod.team_headlines(a, country, limit=4), news_budget)[0],
                "match": ncache.items(f"match:{home}|{away}",
                                      lambda hh=home, aa=away: news_mod.fixture_headlines(hh, aa, country, limit=4),
                                      news_budget)[0],
            }
        # league-level news for the League Center's News tab (top-two teams + the competition name)
        try:
            import leagues as _lg
            _lg.add_news(DATA_DIR / "app" / "leagues",
                         league_fn=lambda league, country="": ncache.items(
                             f"q:{league}", lambda lg=league, cc=country: news_mod.team_headlines(lg, cc, limit=4), news_budget)[0],
                         team_fn=lambda name: ncache.items(
                             f"team:{name}", lambda t=name: news_mod.team_headlines(t, "", limit=3), news_budget)[0])
        except Exception as exc:  # noqa: BLE001
            log.warning("League news failed (non-fatal): %s", exc)
        ncache.save()
    except Exception as exc:  # noqa: BLE001
        log.warning("Per-fixture news failed (non-fatal): %s", exc)
    ctx["feed_health"] = feed_health.snapshot()
    feed_warnings = monitoring.feed_alerts(ctx["feed_health"])
    ctx["health_alerts"] = [*(ctx.get("health_alerts") or []), *feed_warnings][-30:]
    for alert in feed_warnings:
        log.warning("Operations alert: %s", alert["message"])
    # ---- structured export for the Android app: written to a staging directory, checked, then promoted.
    # The publication carries only the APP_WINDOW_HOURS window (the Matches tab is "today"); the rest of
    # the coverage window lives in the day files (browseable per day) and feeds the model / tracker.
    staging = APP_FILE.parent / "_staging"
    pub_status = {"at": now.strftime("%Y-%m-%d %H:%M"), "run_id": ctx.get("run_id"), "published": None,
                  "note": "the app export did not finish this run"}
    try:
        import advisor_tracking
        advisor_file = DATA_DIR / "advisor_ledger.json"
        advisor_book = advisor_tracking.load(advisor_file)
        candidate_book = advisor_book
        def build_staged_app() -> None:
            nonlocal candidate_book
            appdata.export(staging / APP_FILE.name, ctx=ctx, rows=app_rows, all_rows=rows, picks=picks, tracker_summary=summary, notes=notes, ls_map=ls_map,
                           helpers={"render_details": render_details, "stars": stars, "comp": comp, "sb_price": sb_price,
                                    "selections": all_sels, "team_goal_form_ok": safe_mod.team_goal_form_ok},
                           reports_dir=REPORTS_DIR, tz_label=TZL, thresholds=CONFIG["THRESHOLDS"],
                           backtest=CONFIG["BACKTEST"], bench=CONFIG["BENCH"], bias=CONFIG["BIAS"],
                           repo=os.getenv("GITHUB_REPOSITORY", "perfectndumiso1-netizen/goals-scanner"),
                           days_index=days_index, safe_summary=ctx["safe_summary"], botd=ctx["botd"], botd_groups=ctx["botd_groups"], alerts=alerts,
                           coverage=coverage, safe_groups=safe_mod.SAFE_GROUPS,
                           extra_badges=archive.badge_map() if archive is not None else None, report_run=report_run,
                           live_dir=APP_FILE.parent)
            staged_file = staging / APP_FILE.name
            staged_payload = json.loads(staged_file.read_text(encoding="utf-8"))
            candidate_book = advisor_tracking.update(advisor_book, advisor_tracking.selections(staged_payload), results_s, now)
            staged_payload["advisor"] = advisor_tracking.summary(candidate_book)
            # Publish a single canonical Advisor pool for the app and video pipeline.
            staged_payload["advisor"]["picks"] = advisor_tracking.selections(staged_payload)
            _, video_state = _telegram_state(now)
            video_history = video_state.get("briefing_history") or {}
            yesterday = (now.date() - timedelta(days=1)).isoformat()
            staged_payload["advisor"]["video_recap"] = {"day": yesterday,
                "items": advisor_tracking.video_results(candidate_book, video_history.get(yesterday) or [])}
            staged_payload["advisor"]["shown_today"] = video_history.get(now.date().isoformat()) or []
            staged_file.write_text(json.dumps(staged_payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")

        result = publication.publish(
            staging, build_staged_app,
            lambda: verify.check_publication(staging, APP_FILE.parent, SAFE_BETS_FILE, now, expect_fixtures=len(app_rows)),
            lambda: promote_publication(staging, APP_FILE.parent, now),
        )
        if result.published:
            temp_book = advisor_file.with_suffix(".tmp")
            temp_book.write_text(json.dumps(candidate_book, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            temp_book.replace(advisor_file)
        # The publication outcome is written to the state branch, not just the log: a rejected publication means the
        # app keeps serving the previous payload, and on 2026-10-27 that froze the app for hours because the reason
        # lived only in a log nobody could read from a phone. `data/publication_status.json` now says why.
        pub_status = {"at": now.strftime("%Y-%m-%d %H:%M"), "run_id": ctx.get("run_id"),
                      "published": bool(result.published), "fixtures": len(app_rows),
                      "errors": list(result.errors[:30]), "warnings": list(result.warnings[:40])}
        for w in result.warnings[:20]:
            log.warning("Data check: %s", w)
        if result.errors:
            for e in result.errors[:30]:
                log.error("Data check FAILED: %s", e)
            ctx["data_check"] = {"ok": False, "errors": list(result.errors[:30]), "warnings": list(result.warnings[:30])}
            log.error("Publication kept from the previous run (%d problem(s))", len(result.errors))
            send_telegram("⚠️ Mr 2 Odds data check failed — the app keeps the previous publication.\n" +
                          "\n".join(f"• {e}" for e in result.errors[:8]))
        else:
            ctx["data_check"] = {"ok": True, "warnings": list(result.warnings[:30])}
            log.info("App data: %s (validated, %d warning(s))", APP_FILE, len(result.warnings))
    except Exception as exc:  # noqa: BLE001 - never lose the run because of the app export
        log.exception("App data export failed: %s", exc)
        pub_status = {"at": now.strftime("%Y-%m-%d %H:%M"), "run_id": ctx.get("run_id"), "published": False,
                      "exception": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-4000:]}
    try:
        (DATA_DIR / "publication_status.json").write_text(
            json.dumps(pub_status, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    except (OSError, ValueError):
        pass
    if os.getenv("README_AUTO") == "1":
        update_readme(render_readme_block(ctx, rows, picks, summary, f"reports/{today_str}.md"))

    pdf_report = None
    if report_run and CONFIG["PDF"] and pdfgen is not None:
        stamp = f"{today_str}-{now:%H%M}"
        try:
            pdf_report = pdfgen.markdown_to_pdf(report_md, PDF_DIR / f"mr2odds-{stamp}.pdf", "Mr 2 Odds",
                                                f"{run_desc(run_label, True).capitalize()} · full report")
        except Exception as exc:  # noqa: BLE001 - never lose the run because of the PDF
            log.warning("PDF generation failed: %s", exc)
    # keep only the newest PDFs in state
    for old_pdf in sorted(PDF_DIR.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)[12:]:
        old_pdf.unlink(missing_ok=True)

    repo = os.getenv("GITHUB_REPOSITORY")
    server = os.getenv("GITHUB_SERVER_URL", "https://github.com")
    report_url = f"{server}/{repo}/blob/data/reports/{today_str}.md" if repo else None
    if report_run:
        send_telegram(telegram_text(ctx, rows, picks, report_url))
        briefing = os.getenv("PLAYREPORT_BRIEFING_VIDEO")
        if briefing:
            send_telegram_video(
                Path(briefing),
                f"🎬 Mr 2 Odds shortlist briefing — {now:%a %d %b}. A shortlist for your review, not an instruction to bet. 18+.",
            )
        if pdf_report:
            send_telegram_document(pdf_report, f"📄 Mr 2 Odds — {now:%a %d %b}, {run_desc(run_label, True)} ({len(rows)} fixtures)")
        csv_path = REPORTS_DIR / f"{today_str}.csv"
        if csv_path.exists():
            send_telegram_document(csv_path, f"📊 Mr 2 Odds data — {now:%a %d %b}, {run_desc(run_label, True)}: every fixture with "
                                             f"probabilities, expected goals, corners, cards and Sportybet prices (CSV)")
        mark_report_run(now, run_label)
    elif new_bets:
        send_telegram(alert_text(new_bets, now))
    try:
        telegram_shortlist(ctx.get("shortlist") or {}, now)
    except Exception as exc:  # noqa: BLE001 - pushes must never break the scan
        log.warning("Telegram shortlist push failed: %s", exc)
    try:
        maybe_send_daily_reel(ctx.get("shortlist") or {}, now if override else datetime.now(tz))
    except Exception as exc:  # noqa: BLE001 - the reel must never break the scan
        log.warning("Daily reel failed: %s", exc)
    try:
        pass  # retired: only the three scheduled Bet Advisor editions are published
    except Exception as exc:  # noqa: BLE001 - the breakdown must never break the scan
        log.warning("Match breakdown failed: %s", exc)
    if digest_lines:
        send_telegram(digest_text(digest_lines))

    for mkt, name in MARKETS.items():
        log.info("%s: %d pick(s)", name, len(picks[mkt]))
    log.info("Done. Report: %s", REPORTS_DIR / f"{today_str}.md")


if __name__ == "__main__":
    main()
