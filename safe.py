"""High-probability selections (internal name kept: "safe" bets) and the day card.

Every fixture gets a list of *selections* across the modelled markets with two views: the football-data MODEL
probability and the probability IMPLIED by the Sportybet price (de-margined).

2026-10-27 (docs/MODEL_REVIEW_2026-10-27.md): the model stopped out-forecasting the market, so the two views are no
longer kept apart at the top of the stack:

    * Sel.p (what every surface ranks on, shows and publishes) is `policy.publish_p` — a 25/75 model/market blend
      capped at market + 3 pp and 90 %, or the model capped at 80 % when the book has no price for the selection.
    * Sel.p_model keeps the raw model number for the ledger and the calibration work. Sel.p_sb keeps the market.
    * A priced selection below `policy.PRICE_FLOOR` (1.16) is not offered at all: at 1.12-1.15 the margin needs
      ~89 % to break even, and that band lost even when the probability was right.

Which families exist at all still lives in policy.py. BTTS is restored for priced selections only; total bookings overs
are restored only when both teams have at least POLICY_CARD_MIN_MATCHES card-stat matches. Team bookings remain off.

"High-probability selections" = priced selections with published probability >= MIN_P (Over 2.5 and BTTS start from
55%), ranked by published probability
(ledger data/safe_bets.csv, auto-settled from results). There is no minimum-odds floor and no market-contradiction
hold-back: the price is displayed, never used to filter (user decision 2026-10-01). Trebles are legacy code, no
longer produced.
No selection is ever labelled safe, guaranteed or a banker in user-facing text.
"""
from __future__ import annotations

import json
import logging
import os
import re
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

import markets

log = logging.getLogger("scanner")
import policy

MIN_P = 0.70         # probability at least 70% — the only bar (odds never filter, user decision 2026-10-01);
                     # Over 2.5 and BTTS START from 55% (user rule 2026-10-17, see policy.SEL_MIN_P)
TREBLES = 3
LEGS = 3
MAX_BETS = 50
# Lanes (2026-10-17). The board keeps ONE market per match (user rule), but "the most probable market wins the match"
# meant Over 1.5 — always the likeliest of Over 1.5 / Over 2.5 / BTTS — took every match and the cap, so Over 2.5 and BTTS
# (now from 55%) and bookings never appeared. As on the bets-of-the-day card, each market now CLAIMS its own matches,
# rarest first, and Over 1.5 (with the other goals lines) takes what is left, up to MAX_BETS in total.
SAFE_LANES = os.getenv("SAFE_LANES", "1") != "0"
# 2026-10-21: totals and team lines are separate lanes. One "corners" lane at 4 slots meant the three team-corner
# lines (which sit at higher probabilities on strong sides) took every slot, and the match-total corners — the
# market the user actually wants — never reached the board. Each family now claims its own matches: the total
# Priority: Over 2.5, BTTS, total bookings, then corners; total markets claim before any team-level line.
SAFE_LANE_ORDER = ("o25", "btts", "cards", "corners", "cards_team", "corners_team", "goals")
SAFE_LANE_CAP = {"cards": 4, "cards_team": 2, "corners": 4, "corners_team": 2, "o25": 10, "btts": 10, "goals": MAX_BETS}


def safe_lane(sel: str) -> str:
    if sel == "O25":
        return "o25"
    if sel == "BTTS":
        return "btts"
    if sel[:1] == "K":
        return "cards_team" if sel[1:2] in ("H", "A") else "cards"
    if sel[:1] == "C":
        return "corners_team" if sel[1:2] in ("H", "A") else "corners"
    return "goals"
DIFF_FLAG = 0.12     # model and Sportybet views differ by more than this -> flag

GROUPS = {"result": "Match result", "dc": "Double chance", "goals": "Total goals", "btts": "Both teams to score",
          "team": "Team goals", "corners": "Corners", "cards": "Cards"}

SAFE_BET_COLS = ["match_date", "kickoff", "country", "div", "league", "home", "away", "sel", "label", "p", "p_model",
                 "p_sb", "odds", "status", "score", "settled_on", "run", "report_date", "botd", "kind"]
# v4: safest bets specialise in goals, corners and cards (match-result / double-chance stay on the match page only)
# 2026-10-17: team goals are dropped altogether (policy.py); the group stays in GROUPS so old rows still label
SAFE_GROUPS = ("goals", "btts", "corners", "cards")
# v5: overs only — no "under x goals / corners / cards", no "team under", no "no BTTS" (user decision)
OVERS_ONLY = True

# A team-goal recommendation must have recent scoring support, including at its actual venue.
# This is an eligibility filter only; it never changes the probability produced by the model.
TEAM_GOAL_MARKETS = frozenset(("HO05", "AO05", "HO15", "AO15"))
TEAM_GOAL_LAST_N = 5
TEAM_GOAL_MIN_SCORED = 4
TEAM_GOAL_VENUE_N = 3
TEAM_GOAL_MIN_VENUE_SCORED = 2
TEAM_GOAL_MIN_OPP_CONCEDED = 2


def is_under(sel: str) -> bool:
    """Any under-style selection in any market (policy.py): total, team, corner and card unders and 'no BTTS'."""
    return policy.is_under(sel)


def _recent(profile, field: str) -> list:
    try:
        return list(getattr(profile, field, None) or [])
    except TypeError:
        return []


def _positive_goal_count(matches: list, field: str, required: int) -> int | None:
    sample = matches[:required]
    if len(sample) < required:
        return None
    count = 0
    for match in sample:
        try:
            count += float(match.get(field) or 0) > 0
        except (AttributeError, TypeError, ValueError):
            continue
    return count


def _multi_goal_count(matches: list, field: str, required: int) -> int | None:
    """Count matches with at least two goals for / against, failing closed on a short sample."""
    sample = matches[:required]
    if len(sample) < required:
        return None
    count = 0
    for match in sample:
        try:
            count += float(match.get(field) or 0) >= 2
        except (AttributeError, TypeError, ValueError):
            continue
    return count


def team_goal_form_evidence(r, sel: str) -> dict | None:
    """Return pre-match form counts for a team-to-score market, or None for other markets."""
    if sel not in TEAM_GOAL_MARKETS:
        return None
    home_pick = sel.startswith("H")
    scorer = getattr(r, "home" if home_pick else "away", None)
    opponent = getattr(r, "away" if home_pick else "home", None)
    attack = _recent(scorer, "last5")
    venue = _recent(scorer, "venue_last5")
    defense = _recent(opponent, "last5")
    return {
        "attack_scored": _positive_goal_count(attack, "gf", TEAM_GOAL_LAST_N),
        "attack_n": min(len(attack), TEAM_GOAL_LAST_N),
        "venue_scored": _positive_goal_count(venue, "gf", TEAM_GOAL_VENUE_N),
        "venue_n": min(len(venue), TEAM_GOAL_VENUE_N),
        "opponent_conceded": _positive_goal_count(defense, "ga", TEAM_GOAL_LAST_N),
        "opponent_n": min(len(defense), TEAM_GOAL_LAST_N),
        "attack_multi_scored": _multi_goal_count(attack, "gf", TEAM_GOAL_LAST_N),
        "venue_multi_scored": _multi_goal_count(venue, "gf", TEAM_GOAL_VENUE_N),
        "opponent_multi_conceded": _multi_goal_count(defense, "ga", TEAM_GOAL_LAST_N),
        "venue": "home" if home_pick else "away",
    }


def team_goal_form_status(r, sel: str) -> tuple[bool, str]:
    """Fail closed on weak or insufficient recent scoring evidence for HO05/AO05 picks."""
    evidence = team_goal_form_evidence(r, sel)
    if evidence is None:
        return True, ""
    if evidence["attack_scored"] is None:
        return False, f"recent-form gate: only {evidence['attack_n']}/5 team matches available; need 5/5"
    if evidence["attack_scored"] < TEAM_GOAL_MIN_SCORED:
        return False, (f"recent-form gate: team scored in {evidence['attack_scored']}/5 recent matches; "
                       f"need at least {TEAM_GOAL_MIN_SCORED}/5")
    if evidence["venue_scored"] is None:
        return False, (f"recent-form gate: only {evidence['venue_n']}/3 recent {evidence['venue']} matches available; "
                       "need 3/3")
    if evidence["venue_scored"] < TEAM_GOAL_MIN_VENUE_SCORED:
        return False, (f"recent-form gate: team scored in {evidence['venue_scored']}/3 recent {evidence['venue']} matches; "
                       f"need at least {TEAM_GOAL_MIN_VENUE_SCORED}/3")
    if evidence["opponent_conceded"] is None:
        return False, f"recent-form gate: only {evidence['opponent_n']}/5 opponent matches available; need 5/5"
    if evidence["opponent_conceded"] < TEAM_GOAL_MIN_OPP_CONCEDED:
        return False, (f"recent-form gate: opponent conceded in {evidence['opponent_conceded']}/5 recent matches; "
                       f"need at least {TEAM_GOAL_MIN_OPP_CONCEDED}/5")
    if sel.endswith("15"):
        if evidence["attack_multi_scored"] is None or evidence["venue_multi_scored"] is None or evidence["opponent_multi_conceded"] is None:
            return False, "recent-form gate: insufficient 5-match / 3-match multi-goal evidence for Over 1.5"
        if evidence["attack_multi_scored"] < 3:
            return False, f"Over 1.5 form gate: team scored 2+ in only {evidence['attack_multi_scored']}/5; need 3/5"
        if evidence["venue_multi_scored"] < 1:
            return False, f"Over 1.5 form gate: team scored 2+ in {evidence['venue_multi_scored']}/3 recent {evidence['venue']} matches; need 1/3"
        if evidence["opponent_multi_conceded"] < 2:
            return False, f"Over 1.5 form gate: opponent conceded 2+ in only {evidence['opponent_multi_conceded']}/5; need 2/5"
    return True, ""


def team_goal_form_ok(r, sel: str) -> bool:
    return team_goal_form_status(r, sel)[0]


# bets-of-the-day card: one section per market family, up to BOTD_PER_GROUP picks each, distinct matches per section
# (key, title, selection filter, minimum probability, picks per section). The card focuses on Over 1.5, Over 2.5, BTTS
# and bookings (user rule 2026-10-17: no team goals, no double chance, no unders). 1X2 / BTTS / Over 2.5 only enter
# with a strong signal (model at or above the section floor — 55% for 1X2, Over 2.5 and BTTS — AND recent form
# backing it — see scanner.strong_signal). One market per match across the whole card.
# Blocks of the "Bets of the day" card, in display order. A block shows only the bets that meet its
# threshold that day (1-2 is fine, never padded); a block that has no qualifying bet is hidden.
# `thr` is the section's default floor; a selection the policy names (1X2, Over 2.5 and BTTS: 55%) starts from its own floor
# (policy.min_p). Team goals now have a separate, stricter group; unders no longer exist upstream (policy.py).
BOTD_GROUPS = [
    ("result", "1X2", lambda sel: sel in ("H", "D", "A"), 0.70, 5),
    ("o25", "Total Goals · Over 2.5", lambda sel: sel == "O25", 0.70, 7),
    ("btts", "Both Teams to Score", lambda sel: sel == "BTTS", 0.70, 7),
    ("cards", "Bookings", lambda sel: sel.startswith("KO"), 0.65, 7),
    ("corners", "Corners", lambda sel: sel.startswith(("CO", "CH", "CA")), 0.65, 7),
    ("team", "Team Goals", lambda sel: sel in TEAM_GOAL_MARKETS, 0.65, 5),
    ("o15", "Total Goals · Over 1.5", lambda sel: sel == "O15", 0.70, 7),
]


def botd_floor(gkey: str) -> float:
    """The lowest probability a section accepts (what the card shows as the section's minimum)."""
    for key, _title, match, thr, _cap in BOTD_GROUPS:
        if key == gkey:
            named = [f for code, f in policy.SEL_MIN_P.items() if match(code)]
            return min([thr] + named)
    return MIN_P
SIGNAL_SECTIONS = ("result", "btts", "o25")
BOTD_PER_GROUP = 3
ACCA_COLS = ["acca_id", "created", "run", "window_end", "n_legs", "legs", "odds", "p", "status", "settled_on", "note"]


# ----------------------------------------------------------------------------- selection codes
def _line(code: str) -> float:
    """'O25' -> 2.5, 'CU105' -> 10.5"""
    digits = "".join(ch for ch in code if ch.isdigit())
    return int(digits) / 10.0


def label(sel: str, home: str = "Home", away: str = "Away") -> str:
    if sel in ("H", "D", "A"):
        return {"H": f"{home} to win", "D": "Draw", "A": f"{away} to win"}[sel]
    if sel in ("1X", "12", "X2"):
        return {"1X": f"{home} or draw", "12": f"{home} or {away}", "X2": f"Draw or {away}"}[sel]
    if sel == "BTTS":
        return "Both teams to score"
    if sel == "NBTTS":
        return "Not both teams to score"
    if sel[0] in "OU" and sel[1:].isdigit():
        return f"{'Over' if sel[0] == 'O' else 'Under'} {_line(sel):.1f} goals"
    if sel[0] in "HA" and sel[1] in "OU":
        team = home if sel[0] == "H" else away
        return f"{team} {'over' if sel[1] == 'O' else 'under'} {_line(sel):.1f} goals"
    if sel[:2] in ("CH", "CA"):
        team = home if sel[1] == "H" else away
        return f"{team} {'over' if sel[2] == 'O' else 'under'} {_line(sel):.1f} corners"
    if sel[:2] in ("KH", "KA"):
        team = home if sel[1] == "H" else away
        return f"{team} {'over' if sel[2] == 'O' else 'under'} {_line(sel):.1f} cards"
    if sel[0] == "C":
        return f"{'Over' if sel[1] == 'O' else 'Under'} {_line(sel):.1f} corners"
    if sel[0] == "K":
        return f"{'Over' if sel[1] == 'O' else 'Under'} {_line(sel):.1f} cards"
    return sel


def group(sel: str) -> str:
    if sel in ("H", "D", "A"):
        return "result"
    if sel in ("1X", "12", "X2"):
        return "dc"
    if sel in ("BTTS", "NBTTS"):
        return "btts"
    if sel[0] in "OU":
        return "goals"
    if sel[0] in "HA":
        return "team"
    if sel[0] == "C":
        return "corners"
    return "cards"


# Market codes (2026-10-21). A market is a family letter, an optional team side, over/under, and the line in tenths:
#   goals   O25 / U35 (match total),      HO05 / AU15 (that team's goals)
#   corners CO85 / CU95 (match total),    CHO35 / CAU55 (that team's corners)
#   cards   KO35 / KU35 (match total),    KHO25 / KAU25 (that team's cards, yellows + reds)
# The side letter sits between the family and the over/under, so the old code (which read sel[1] as the direction)
# graded every team corner/card market as the opposite of what it was — a home team "over 3.5 corners" was settled as
# a match-under. `settle` is the only place that decides a result, so it is the only place that must know all of them.
_SEL_RE = re.compile(r"^(C|K)?(H|A)?(O|U)(\d+)$")


def _stat(x):
    """A match statistic as a number, or None when the feed did not publish it (never 0)."""
    if x is None or _nan(x):
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def settle(sel: str, hg, ag, hc=None, ac=None, hcards=None, acards=None) -> bool | None:
    """True / False, or None when the selection cannot be graded from the available result data.

    Team markets are graded on that team's own number; totals on the match total. A statistic the feed never
    published returns None (the row stays pending, then voids) — it is never turned into a loss.
    """
    sel = str(sel or "").strip().upper()
    if hg is None or ag is None or _nan(hg) or _nan(ag):
        return None
    hg, ag = int(hg), int(ag)
    tot = hg + ag
    if sel in ("H", "D", "A", "1X", "12", "X2"):
        return {"H": hg > ag, "D": hg == ag, "A": ag > hg, "1X": hg >= ag, "12": hg != ag, "X2": ag >= hg}[sel]
    if sel == "BTTS":
        return hg > 0 and ag > 0
    if sel == "NBTTS":
        return not (hg > 0 and ag > 0)
    m = _SEL_RE.match(sel)
    if not m:
        return None
    family, side, direction, digits = m.group(1), m.group(2), m.group(3), m.group(4)
    line = int(digits) / 10.0
    if family == "C":
        if side == "H":
            value = _stat(hc)
        elif side == "A":
            value = _stat(ac)
        else:
            h, a = _stat(hc), _stat(ac)
            value = None if h is None or a is None else h + a
    elif family == "K":
        if side == "H":
            value = _stat(hcards)
        elif side == "A":
            value = _stat(acards)
        else:
            h, a = _stat(hcards), _stat(acards)
            value = None if h is None or a is None else h + a
    elif side == "H":                       # team goals — always known
        value = float(hg)
    elif side == "A":
        value = float(ag)
    else:
        value = float(tot)
    if value is None:
        return None
    return value > line if direction == "O" else value < line


def _nan(x) -> bool:
    try:
        return isinstance(x, float) and math.isnan(x)
    except TypeError:
        return False


# ----------------------------------------------------------------------------- selections per fixture
def _two_way(o1, o2) -> float | None:
    """De-vigged probability of the first side of a two-way market.

    2026-10-27: this is the number the published probability is anchored to, so it uses the same power method as
    the 1X2 market (`markets.fair_two_way`) instead of plain proportional scaling — with one de-vig everywhere, the
    match page's headline probability and the selection list can never disagree about what the market said.
    """
    if not o1 or not o2 or o1 <= 1 or o2 <= 1:
        return None
    p = markets.fair_two_way(o1, o2)
    return None if p is None or p != p else float(p)


def _valid(p) -> bool:
    return p is not None and not (isinstance(p, float) and math.isnan(p)) and 0 < p < 1


@dataclass
class Sel:
    sel: str
    p_model: float
    p_sb: float | None
    odds: float | None
    p_published: float | None = None

    @property
    def p(self) -> float:
        """The published probability; 1X2 uses a joint normalized distribution, other markets use publish_p."""
        if self.p_published is not None:
            return self.p_published
        return policy.publish_p(self.p_model, self.p_sb)

    @property
    def diff_pp(self) -> float | None:
        return None if self.p_sb is None else 100 * (self.p_model - self.p_sb)

    @property
    def ev(self) -> float | None:
        return None if not self.priced else self.p * self.odds - 1

    @property
    def price_check(self) -> dict | None:
        """How the offered price compares with the fair price of the probability we publish."""
        return policy.price_check(self.p, self.odds) if self.priced else None

    @property
    def group(self) -> str:
        return group(self.sel)

    @property
    def priced(self) -> bool:
        return self.odds is not None and self.odds > 1

    @property
    def diff(self) -> bool:
        return self.p_sb is not None and abs(self.p_model - self.p_sb) > DIFF_FLAG


def selections(r) -> list[Sel]:
    """All modelled selections of a MatchRow with model / Sportybet probabilities and the Sportybet price."""
    sb = r.sb or {}
    out: list[Sel] = []

    def add(code, p_model, p_sb=None, odds=None, p_published=None):
        if not policy.allowed(code):
            return      # market policy (2026-10-17): strict team-goal gates, no double chance, no unders in any market
        if not _valid(p_model):
            return
        price = float(odds) if odds and odds > 1 else None
        # 2026-10-27 price floor (policy.py): nothing priced below 1.16 is offered, whatever the model thinks.
        # At these odds the bookmaker's hold is 4-5 points of probability, so a short price cannot be beaten even
        # when the probability is right; the old "both sides under 1.15" rule let 1.15-1.15 through and was too kind.
        if price is not None and price < policy.PRICE_FLOOR:
            return
        # The unpriced BTTS forward test was materially overconfident. Keep its model probability in match analysis,
        # but do not publish a BTTS selection unless Sportybet supplies the matching two-way price.
        if code == "BTTS" and (price is None or not _valid(p_sb)):
            return
        # The historical total-cards model is supported, but live priced evidence was tiny. Require at least ten
        # card-stat matches for EACH side before publishing any bookings selection.
        if policy.is_cards(code):
            card_exp = getattr(r.extra, "cards", None)
            h_n = int(getattr(card_exp, "h_n", 0) or 0)
            a_n = int(getattr(card_exp, "a_n", 0) or 0)
            if min(h_n, a_n) < policy.CARD_MIN_MATCHES:
                return
        candidate = Sel(code, float(p_model), float(p_sb) if _valid(p_sb) else None, price, p_published)
        if policy.is_team_goal(code):
            # Team goals require a recent-form pass, both bookmaker prices, 65% published probability and +5% over fair odds.
            if code not in TEAM_GOAL_MARKETS or price is None or not _valid(p_sb):
                return
            if candidate.p < policy.TEAM_GOAL_MIN_P or not team_goal_form_ok(r, code):
                return
            check = policy.price_check(candidate.p, price)
            if check is None or check["ratio"] < policy.TEAM_GOAL_PRICE_EDGE:
                return
        out.append(candidate)

    # match result / double chance
    x12 = r.extra.x12 or {}
    h, d, a = sb.get("1X2") or (None, None, None)
    m = markets.power_demargin([h, d, a]) if all(o and o > 1 for o in (h, d, a)) else None
    model_x12 = [x12.get("H"), x12.get("D"), x12.get("A")]
    published_x12 = policy.publish_1x2(model_x12, m) if all(_valid(p) for p in model_x12) else None
    if published_x12 is not None:
        for code, o, idx in (("H", h, 0), ("D", d, 1), ("A", a, 2)):
            add(code, x12.get(code), m[idx] if m else None, o, published_x12[idx])
    dc = sb.get("DC") or {}
    for code, pair in (("1X", (0, 1)), ("12", (0, 2)), ("X2", (1, 2))):
        add(code, x12.get(code), (m[pair[0]] + m[pair[1]]) if m else None, dc.get(code))
    # total goals
    ou = sb.get("OU") or {}
    for line, key in ((0.5, "O05"), (1.5, "O15"), (2.5, "O25"), (3.5, "O35"), (4.5, "O45"), (5.5, "O55")):
        po = r.p_final.get(key)
        if not _valid(po):
            continue
        over, under = ou.get(line) or (None, None)
        p_sb_over = _two_way(over, under)
        add(key, po, p_sb_over, over)
        if line >= 1.5:
            add("U" + key[1:], 1 - po, (1 - p_sb_over) if p_sb_over is not None else None, under)
    # both teams to score
    pb = r.p_final.get("BTTS")
    yes, no = sb.get("BTTS") or (None, None)
    p_sb_b = _two_way(yes, no)
    add("BTTS", pb, p_sb_b, yes)
    add("NBTTS", 1 - pb if _valid(pb) else None, (1 - p_sb_b) if p_sb_b is not None else None, no)
    # team goals
    tg = r.extra.tg or {}
    for side, key in (("H", "TGH"), ("A", "TGA")):
        lines = sb.get(key) or {}
        for line, pk in ((0.5, f"{side}_o05"), (1.5, f"{side}_o15")):
            po = tg.get(pk)
            if not _valid(po):
                continue
            over, under = lines.get(line) or (None, None)
            p_sb_over = _two_way(over, under)
            add(f"{side}O{int(line * 10):02d}", po, p_sb_over, over)
            if line >= 1.5:
                add(f"{side}U{int(line * 10):02d}", 1 - po, (1 - p_sb_over) if p_sb_over is not None else None, under)
    # corners / cards (model; prices only when the full market list was fetched)
    full = r.sb_full or {}
    for prefix, probs, key in (("C", (r.extra.corner_p or {}).get("total"), "CORN"),
                               ("K", (r.extra.card_p or {}).get("total"), "CARDS")):
        if not probs:
            continue
        # user rule 2026-10-13: corners & bookings belong to the odds feature — the list feed now carries
        # the total lines for every priced fixture, the per-event full list adds deeper/team lines
        lines = full.get(key) or sb.get(key) or {}
        for line, po in probs.items():
            if not _valid(po):
                continue
            over, under = lines.get(float(line)) or (None, None)
            p_sb_over = _two_way(over, under)
            code = f"{int(float(line) * 10):03d}" if float(line) >= 10 else f"{int(float(line) * 10):02d}"
            add(f"{prefix}O{code}", po, p_sb_over, over)
            add(f"{prefix}U{code}", 1 - po, (1 - p_sb_over) if p_sb_over is not None else None, under)
    # team corners / cards (home/away over-under; prices come with the per-event full list)
    cp, kp = r.extra.corner_p or {}, r.extra.card_p or {}
    for prefix, pmap, lkh, lka in (("C", cp, "CORNH", "CORNA"), ("K", kp, "CARDSH", "CARDSA")):
        if not pmap:
            continue
        for side, pk, lk in (("H", "home", lkh), ("A", "away", lka)):
            tprobs = pmap.get(pk) or {}
            tlines = full.get(lk) or {}
            for line, po in tprobs.items():
                if not _valid(po):
                    continue
                over, under = tlines.get(float(line)) or (None, None)
                p_sb_over = _two_way(over, under)
                tcode = f"{int(float(line) * 10):03d}" if float(line) >= 10 else f"{int(float(line) * 10):02d}"
                add(f"{prefix}{side}O{tcode}", po, p_sb_over, over)
                add(f"{prefix}{side}U{tcode}", 1 - po, (1 - p_sb_over) if p_sb_over is not None else None, under)
    return out


def sel_dict(s: Sel, home: str, away: str) -> dict:
    """p_model is the pre-publication model probability; p is the published probability after policy anchoring.
    p_sb is the de-vigged market probability; diff_pp = model − market; fair odds and EV use published p."""
    check = s.price_check
    return {"sel": s.sel, "group": s.group, "label": label(s.sel, home, away), "p": round(s.p, 3),
            "p_model": round(s.p_model, 3), "p_sb": round(s.p_sb, 3) if s.p_sb is not None else None,
            "odds": round(s.odds, 2) if s.odds else None, "fair": round(1 / s.p, 2) if s.p > 0 else None,
            "diff": s.diff, "diff_pp": None if s.diff_pp is None else round(s.diff_pp, 1),
            "ev": None if s.ev is None else round(s.ev, 3),
            "price_check": check}


# ----------------------------------------------------------------------------- safest bets / trebles
@dataclass
class Bet:
    key: tuple           # (date, country, home, away)
    div: str
    league: str
    home: str
    away: str
    kickoff: str
    sel: str
    p: float
    p_model: float
    p_sb: float | None
    odds: float

    @property
    def label(self) -> str:
        return label(self.sel, self.home, self.away)

    @property
    def group(self) -> str:
        return group(self.sel)


def safest(rows: list, now: datetime, window_end: datetime, min_p: float = MIN_P,
           groups: tuple = SAFE_GROUPS, trebles: bool = False) -> dict:
    start = now + timedelta(minutes=10)
    bets: list[Bet] = []
    for r in rows:
        if not r.data_ok or r.fx["kickoff"] < start:
            continue
        fx = r.fx
        key = (fx["date"].strftime("%Y-%m-%d"), fx["country"], fx["home"], fx["away"])
        for s in selections(r):
            if s.sel in ("O05", "U55"):
                continue  # user decision 2026-10-01: Over 0.5 / Under 5.5 add no value on the safest board
            if not s.priced or s.p < policy.min_p(s.sel, min_p) or s.group not in groups:
                continue
            if OVERS_ONLY and is_under(s.sel):
                continue
            if s.sel in TEAM_GOAL_MARKETS and not team_goal_form_ok(r, s.sel):
                continue
            bets.append(Bet(key, fx["div"], fx["league"], fx["home"], fx["away"], fx["kickoff"].strftime("%Y-%m-%d %H:%M"),
                            s.sel, s.p, s.p_model, s.p_sb, s.odds))
    bets.sort(key=lambda b: (-b.p, -b.odds))
    if SAFE_LANES:
        # one market per match, claimed lane by lane (rarest first); within a lane the most probable matches win
        taken: set[tuple] = set()
        picked: list[Bet] = []
        for lane in SAFE_LANE_ORDER:
            n, seen = 0, set()
            for b in bets:                      # already sorted by probability
                if safe_lane(b.sel) != lane or b.key in taken or b.key in seen:
                    continue
                seen.add(b.key)
                if n >= SAFE_LANE_CAP[lane] or len(picked) >= MAX_BETS:
                    break
                picked.append(b)
                taken.add(b.key)
                n += 1
        bets = sorted(picked, key=lambda b: (-b.p, -b.odds))
    else:
        # one market per match (the most probable): a clean record of which markets perform
        seen_match: set[tuple] = set()
        one = []
        for b in bets:
            if b.key in seen_match:
                continue
            seen_match.add(b.key)
            one.append(b)
        bets = one[:MAX_BETS]

    def pool_for(cands):
        best: dict[tuple, Bet] = {}
        for b in cands:
            if b.key not in best or (b.p, b.odds) > (best[b.key].p, best[b.key].odds):
                best[b.key] = b
        return sorted(best.values(), key=lambda b: (-b.p, -b.odds))

    short = [b for b in bets if datetime.strptime(b.kickoff, "%Y-%m-%d %H:%M") <= window_end.replace(tzinfo=None)]
    pool = pool_for(short)
    extended = False
    if len(pool) < TREBLES * LEGS:
        pool = pool_for(bets)
        extended = True
    out_trebles = []
    if trebles:
        for i in range(TREBLES):
            chunk = pool[i * LEGS:(i + 1) * LEGS]
            if len(chunk) < LEGS:
                break
            out_trebles.append(sorted(chunk, key=lambda b: b.kickoff))
    return {"bets": bets, "trebles": out_trebles, "extended": extended, "min_p": min_p,
            "floors": dict(policy.SEL_MIN_P)}


def acca_odds(legs: list[Bet]) -> float:
    o = 1.0
    for l in legs:
        o *= l.odds
    return o


def acca_p(legs: list[Bet]) -> float:
    p = 1.0
    for l in legs:
        p *= l.p
    return p


# ----------------------------------------------------------------------------- ledgers
def load_csv(path: Path, cols: list[str]) -> pd.DataFrame:
    if path.exists():
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        for c in cols:
            if c not in df.columns:
                df[c] = ""
        return df[cols]
    return pd.DataFrame(columns=cols)


def add_bets(df: pd.DataFrame, bets: list[Bet], now: datetime, run: str, kind: str = "safe") -> tuple[pd.DataFrame, list[Bet]]:
    """Append bets not yet in the ledger; returns (ledger, newly added bets) so new finds can be announced."""
    if "kind" not in df.columns:
        df["kind"] = "safe"
    existing = set(zip(df["match_date"], df["home"], df["away"], df["sel"]))
    # one market per match, whichever came first — but a row for a market the policy has since dropped (2026-10-17)
    # is history, not a rival: it must not stop the match from getting its new pick on the day the rule landed
    live_rows = df[df["sel"].astype(str).map(policy.allowed)] if not df.empty else df
    matches = set(zip(live_rows["match_date"], live_rows["home"], live_rows["away"]))
    new, added = [], []
    for b in bets:
        k = (b.key[0], b.home, b.away, b.sel)
        if k in existing:
            continue
        if (b.key[0], b.home, b.away) in matches:      # one market per match, whichever came first
            continue
        existing.add(k)
        matches.add((b.key[0], b.home, b.away))
        added.append(b)
        new.append({"match_date": b.key[0], "kickoff": b.kickoff, "country": b.key[1], "div": b.div, "league": b.league,
                    "home": b.home, "away": b.away, "sel": b.sel, "label": b.label, "p": f"{b.p:.3f}",
                    "p_model": f"{b.p_model:.3f}", "p_sb": f"{b.p_sb:.3f}" if b.p_sb is not None else "",
                    "odds": f"{b.odds:.2f}", "status": "pending", "score": "", "settled_on": "", "run": run,
                    "report_date": now.strftime("%Y-%m-%d"), "botd": "", "kind": kind})
    if new:
        df = pd.concat([df, pd.DataFrame(new, columns=SAFE_BET_COLS)], ignore_index=True)
    return df, added


def bet_id(match_date: str, home: str, away: str, sel: str) -> str:
    return f"{match_date}|{home}|{away}|{sel}"


def botd_candidates(rows: list, now: datetime, signal=None) -> list[Bet]:
    """Selections eligible for the day card: priced, overs only, model probability at or above the section
    threshold — odds never filter (no minimum price, market disagreements included; user decision 2026-10-01).
    Team-goal picks need the shared recent-form and price gates; 1X2 / BTTS / Over 2.5 need `signal(r, sel)`."""
    start = now + timedelta(minutes=10)
    out: list[Bet] = []
    for r in rows:
        if not r.data_ok or r.fx["kickoff"] < start:
            continue
        fx = r.fx
        key = (fx["date"].strftime("%Y-%m-%d"), fx["country"], fx["home"], fx["away"])
        for s in selections(r):
            if not s.priced or is_under(s.sel):
                continue
            if s.sel in TEAM_GOAL_MARKETS and not team_goal_form_ok(r, s.sel):
                continue
            for gkey, _title, match, thr, _cap in BOTD_GROUPS:
                thr = policy.min_p(s.sel, thr)      # Over 2.5 / BTTS start from 55%, the rest keep the section floor
                if not match(s.sel) or s.p < thr:
                    continue
                if gkey in SIGNAL_SECTIONS:
                    if s.p_model < thr:
                        break
                    if signal is not None and not signal(r, s.sel):
                        break
                out.append(Bet(key, fx["div"], fx["league"], fx["home"], fx["away"], fx["kickoff"].strftime("%Y-%m-%d %H:%M"),
                               s.sel, s.p, s.p_model, s.p_sb, s.odds))
                break
    out.sort(key=lambda b: (-b.p, -b.odds))
    return out


def botd_group(sel: str) -> str | None:
    for gkey, _title, match, _thr, _cap in BOTD_GROUPS:
        if match(sel):
            return gkey
    return None


def pick_bets_of_the_day(df: pd.DataFrame, now: datetime, n: int = BOTD_PER_GROUP,
                         candidates: list[Bet] | None = None, run: str = "") -> pd.DataFrame:
    """Sticky, grouped 'bets of the day': for every section of BOTD_GROUPS the most probable eligible selections on
    today's matches, up to the section's cap (7 per block, never padded — a block shows only bets that meet its
    threshold and is hidden when it has none), one market per match across the whole card. Picked by the first run
    that sees them and kept for the day; a section is only topped up while it has fewer picks than its cap.
    Candidates not yet in the ledger are added with kind='botd' so they are graded like everything else
    (`n` is kept for compatibility and no longer used)."""
    today = now.strftime("%Y-%m-%d")
    df = df.copy()
    for col, default in (("botd", ""), ("kind", "safe")):
        if col not in df.columns:
            df[col] = default
    df["botd"] = df["botd"].replace({"1": "o15"})           # v4 cards were goals-only
    # market policy (2026-10-17): a PENDING pick made earlier under the old rules that the policy no longer allows
    # (team goals, double chance, unders) leaves today's card. Settled picks stay — they are history. A row that was
    # added only for the card is removed (no board shows it); one that also belongs to the safest record just loses
    # the card flag. Without this the sticky card would keep showing dropped markets until midnight.
    if not df.empty and "sel" in df.columns:
        stale = ((df["match_date"] == today) & (df["botd"].astype(str) != "") & (df["status"] == "pending")
                 & ~df["sel"].astype(str).map(policy.allowed))
        if stale.any():
            only_card = stale & (df["kind"].fillna("safe").replace("", "safe") == "botd")
            df.loc[stale & ~only_card, "botd"] = ""
            df = df[~only_card].reset_index(drop=True)
    # candidates from this run's rows (today only), most probable first
    cands = [b for b in (candidates or []) if b.key[0] == today]
    cands.sort(key=lambda b: (-b.p, -b.odds))
    df_today = df[df["match_date"] == today]
    # one market per match across the whole card
    used = set(zip(df_today.loc[df_today["botd"].astype(str) != "", "home"], df_today.loc[df_today["botd"].astype(str) != "", "away"]))
    # fill priority: 1X2 and Over 2.5 claim their matches first (Goals has the deepest candidate pool and would
    # otherwise consume every match before the signal-gated sections get a chance); display order is unchanged
    groups_by_key = {g[0]: g for g in BOTD_GROUPS}
    for gkey in ("result", "o25", "btts", "cards", "corners", "team", "o15"):
        g = groups_by_key[gkey]
        match, thr, cap = g[2], g[3], g[4]
        have = int((df_today["botd"] == gkey).sum())
        if have >= cap:
            continue
        for b in cands:
            if have >= cap:
                break
            if botd_group(b.sel) != gkey or (b.home, b.away) in used:
                continue
            same_match = (df["match_date"] == today) & (df["home"] == b.home) & (df["away"] == b.away)
            mask = same_match & (df["sel"] == b.sel)
            if mask.any():
                idx = df.index[mask][0]
                if df.loc[idx, "status"] != "pending" or df.loc[idx, "botd"]:
                    continue
                df.loc[idx, "botd"] = gkey
            elif (same_match & df["sel"].astype(str).map(policy.allowed)).any():
                # the match already carries another market in the ledger: keep one market per match
                # (ledger rows for markets the policy has since dropped do not count — they are history, not rivals)
                continue
            else:
                df, _ = add_bets(df, [b], now, run, kind="botd")
                df.loc[df.index[-1], "botd"] = gkey
            used.add((b.home, b.away))
            have += 1
    return df


def bets_of_the_day(df: pd.DataFrame, now: datetime) -> dict:
    """{"date", "groups": [{key, title, bets}], "bets": flat list} for today's card."""
    today = now.strftime("%Y-%m-%d")
    out = {"date": today, "groups": [], "bets": []}
    if df.empty or "botd" not in df.columns:
        return out
    rows = df[(df["match_date"] == today) & (df["botd"].astype(str) != "")]
    flat = []
    for r in rows.itertuples():
        flat.append({"id": bet_id(r.match_date, r.home, r.away, r.sel), "kickoff": r.kickoff, "country": r.country,
                     "league": r.league, "home": r.home, "away": r.away, "sel": r.sel, "group": group(r.sel),
                     "section": r.botd if r.botd in {g[0] for g in BOTD_GROUPS} else "o15",
                     "label": r.label, "p": float(r.p) if r.p else None, "odds": float(r.odds) if r.odds else None,
                     "status": r.status, "score": r.score or None})
    flat.sort(key=lambda b: (-(b["p"] or 0), b["kickoff"]))
    for gkey, title, _match, thr, _cap in BOTD_GROUPS:
        bets = [b for b in flat if b["section"] == gkey]
        if bets:
            out["groups"].append({"key": gkey, "title": title, "min_p": botd_floor(gkey), "bets": bets})
    out["bets"] = flat
    return out


def legs_json(legs: list[Bet]) -> str:
    return json.dumps([{"date": l.key[0], "country": l.key[1], "league": l.league, "home": l.home, "away": l.away,
                        "kickoff": l.kickoff, "sel": l.sel, "odds": round(l.odds, 2), "p": round(l.p, 4)} for l in legs])


def add_accas(df: pd.DataFrame, trebles: list[list[Bet]], now: datetime, run: str, window_end: datetime) -> tuple[pd.DataFrame, list[str]]:
    def key_of(legs):
        return "|".join(sorted(f"{l['date']}:{l['home']}:{l['away']}:{l['sel']}" for l in legs))
    existing = {}
    for r in df.itertuples():
        try:
            existing[key_of(json.loads(r.legs))] = r.acca_id
        except (TypeError, ValueError):
            continue
    day = now.strftime("%Y%m%d")
    seq = sum(1 for x in df["acca_id"] if str(x).startswith(f"S{day}-"))
    ids, new = [], []
    for legs in trebles:
        lj = json.loads(legs_json(legs))
        k = key_of(lj)
        if k in existing:
            ids.append(existing[k])
            continue
        seq += 1
        aid = f"S{day}-{seq:02d}"
        ids.append(aid)
        existing[k] = aid
        new.append({"acca_id": aid, "created": now.strftime("%Y-%m-%d %H:%M"), "run": run,
                    "window_end": window_end.strftime("%Y-%m-%d %H:%M"), "n_legs": str(len(legs)),
                    "legs": json.dumps(lj), "odds": f"{acca_odds(legs):.2f}", "p": f"{acca_p(legs):.3f}",
                    "status": "pending", "settled_on": "", "note": ""})
    if new:
        df = pd.concat([df, pd.DataFrame(new, columns=ACCA_COLS)], ignore_index=True)
    return df, ids


def _lookup(results: pd.DataFrame, country: str, home: str, away: str, date: str):
    if results is None or results.empty:
        return None
    try:
        mdate = pd.Timestamp(date)
    except (ValueError, TypeError):
        return None
    m = results[(results["home"] == home) & (results["away"] == away) & (results["country"] == country) &
                ((results["date"] - mdate).abs() <= pd.Timedelta(days=3))]
    return None if m.empty else m.iloc[0]


def _cards(row, side: str):
    y, r = row.get(f"{side}y"), row.get(f"{side}r")
    if y is None or _nan(y):
        return None
    return float(y) + (0.0 if r is None or _nan(r) else float(r))


def settle_bets(df: pd.DataFrame, results: pd.DataFrame, today: datetime) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.copy()
    for i, r in df[df["status"] == "pending"].iterrows():
        row = _lookup(results, r["country"], r["home"], r["away"], r["match_date"])
        if row is not None:
            ok = settle(r["sel"], row["hg"], row["ag"], row.get("hc"), row.get("ac"), _cards(row, "h"), _cards(row, "a"))
            if ok is not None:
                df.loc[i, ["status", "score", "settled_on"]] = ["hit" if ok else "miss", f"{int(row['hg'])}-{int(row['ag'])}",
                                                                today.strftime("%Y-%m-%d")]
                continue
        if (pd.Timestamp(today.date()) - pd.Timestamp(r["match_date"])).days > 21:
            df.loc[i, ["status", "settled_on"]] = ["void", today.strftime("%Y-%m-%d")]
    # Self-heal: a corner or card row graded before the 2026-10-21 fix is re-checked against the same archive.
    df, fixed = regrade_settled(df, results, today)
    if fixed:
        log.info("re-graded %d corner/card row(s) that had been settled the wrong way round", fixed)
    return df


# Markets whose grading needs a match statistic. Until 2026-10-21 `settle` read the side letter as the direction, so
# every team corner / team card pick was graded backwards and the record showed losses that were really wins.
STAT_MARKETS = re.compile(r"^(C|K)[HA]?[OU]\d+$")

REGRADE_COLS = ("status", "score", "settled_on")


def regrade_settled(df: pd.DataFrame, results: pd.DataFrame, today: datetime,
                    days: int = 60, status_col: str = "status") -> tuple[pd.DataFrame, int]:
    """Re-check rows already graded from a match statistic and correct them. Returns (frame, number fixed).

    Only corner / card markets are touched: goals, BTTS and 1X2 were always graded correctly, so historical rows for
    those are left exactly as they are. A row is corrected only when the archive now grades it the other way, and a
    statistic the feed does not publish leaves the row alone (never turned into a loss). Positional throughout, so a
    ledger with a repeated index cannot trip it.
    """
    if df is None or df.empty or results is None or results.empty or "sel" not in df.columns:
        return df, 0
    df = df.copy()
    n = len(df)
    cutoff = (pd.Timestamp(today.date()) - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    status = (df[status_col].astype(str).str.lower().to_numpy()
              if status_col in df.columns else pd.Series([""] * n).to_numpy())
    sels = df["sel"].astype(str).str.upper()
    dates = df["match_date"].astype(str).to_numpy() if "match_date" in df.columns else pd.Series([""] * n).to_numpy()
    mask = ((status == "hit") | (status == "miss")) & sels.str.match(STAT_MARKETS.pattern).to_numpy() & (dates >= cutoff)
    fixed = 0
    for pos in range(n):
        if not mask[pos]:
            continue
        r = df.iloc[pos]
        row = _lookup(results, r["country"], r["home"], r["away"], r["match_date"])
        if row is None:
            continue
        ok = settle(r["sel"], row["hg"], row["ag"], row.get("hc"), row.get("ac"), _cards(row, "h"), _cards(row, "a"))
        if ok is None:
            continue
        want = "hit" if ok else "miss"
        if str(r[status_col]).lower() == want:
            continue
        df.loc[df.index[pos], status_col] = want
        if "score" in df.columns and row["hg"] is not None and not _nan(row["ag"]):
            df.loc[df.index[pos], "score"] = f"{int(row['hg'])}-{int(row['ag'])}"
        if "settled_on" in df.columns and str(r.get("settled_on")) in ("", "nan", "None", "NaT"):
            df.loc[df.index[pos], "settled_on"] = today.strftime("%Y-%m-%d")
        fixed += 1
    return df, fixed


def settle_accas(df: pd.DataFrame, results: pd.DataFrame, today: datetime) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.copy()
    for i, r in df[df["status"] == "pending"].iterrows():
        try:
            legs = json.loads(r["legs"])
        except (TypeError, ValueError):
            continue
        outcomes = []
        for l in legs:
            row = _lookup(results, l["country"], l["home"], l["away"], l["date"])
            ok = None
            if row is not None:
                ok = settle(l["sel"], row["hg"], row["ag"], row.get("hc"), row.get("ac"), _cards(row, "h"), _cards(row, "a"))
                l["score"] = f"{int(row['hg'])}-{int(row['ag'])}"
            l["result"] = None if ok is None else ("won" if ok else "lost")
            outcomes.append(ok)
        if any(o is False for o in outcomes):
            status = "lost"
        elif all(o is True for o in outcomes):
            status = "won"
        else:
            oldest = min(pd.Timestamp(l["date"]) for l in legs)
            status = "void" if (pd.Timestamp(today.date()) - oldest).days > 21 else "pending"
        if status != "pending":
            df.loc[i, ["status", "settled_on", "legs"]] = [status, today.strftime("%Y-%m-%d"), json.dumps(legs)]
        else:
            df.loc[i, "legs"] = json.dumps(legs)
    return df


def _stats(df: pd.DataFrame, won_label: str) -> dict:
    settled = df[df["status"].isin([won_label, "lost" if won_label == "won" else "miss"])]
    n = len(settled)
    won = int((settled["status"] == won_label).sum())
    odds = pd.to_numeric(settled["odds"], errors="coerce")
    p = pd.to_numeric(settled["p"], errors="coerce")
    ret = float(((odds * (settled["status"] == won_label)).sum() - n) / n) if n else None
    return {"n": n, "won": won, "rate": (won / n) if n else None, "exp_rate": float(p.mean()) if n else None,
            "avg_odds": float(odds.mean()) if n else None, "roi": ret}


def summary(bets: pd.DataFrame, today: datetime) -> dict:
    """Record of the board. Accumulators are retired (2026-10-21), so no acca line is published."""
    cut = (today - timedelta(days=30)).strftime("%Y-%m-%d")
    all_bets = bets
    if not bets.empty and "kind" in bets.columns:
        bets = bets[bets["kind"].fillna("safe").replace("", "safe") != "botd"]     # the safest-bet record proper
    out = {"bets": {"all": _stats(bets, "hit"), "30d": _stats(bets[bets["match_date"] >= cut], "hit"),
                    "pending": int((bets["status"] == "pending").sum()) if not bets.empty else 0}}
    by_group = {}
    if not bets.empty:
        for g in GROUPS:
            sub = bets[bets["sel"].map(group) == g]
            if len(sub):
                by_group[g] = _stats(sub, "hit")
    out["bets"]["by_group"] = by_group
    bets = all_bets
    if not bets.empty and "botd" in bets.columns:
        bd = bets[bets["botd"].astype(str).replace({"1": "o15"}) != ""]
        out["botd"] = {"all": _stats(bd, "hit"), "30d": _stats(bd[bd["match_date"] >= cut], "hit"),
                       "pending": int((bd["status"] == "pending").sum()), "by_section": {}}
        for gkey, title, _m, _t, _c in BOTD_GROUPS:
            sub = bd[bd["botd"].astype(str).replace({"1": "o15"}) == gkey]
            if len(sub):
                out["botd"]["by_section"][gkey] = dict(_stats(sub, "hit"), title=title)
    else:
        out["botd"] = {"all": _stats(bets.iloc[0:0], "hit"), "30d": _stats(bets.iloc[0:0], "hit"), "pending": 0, "by_section": {}}
    return out
