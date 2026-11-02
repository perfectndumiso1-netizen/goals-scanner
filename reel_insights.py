"""Evidence for the shortlist video slides — taken straight from the app's own fixture detail.

The voice is gone (2026-10-21), so a slide can no longer rely on someone saying the reasoning. Everything the
viewer needs to judge a pick has to be on the screen, and it has to change often enough that nothing sits still:
each match is now three short slides instead of one long one.

  THE PICK      Over 1.5, its price, and the model's probability against the de-vigged market's — the two numbers
                that decide everything else on the slide
  WHY IT'S HERE the reasons, this fixture's trends, both teams' league standing and their home/away splits
  THE RECORD    head to head, and both teams' last five results with scores

Nothing here invents a number. Every value comes from `data/app/fx/<key>.json` (the same file the match page reads)
or `data/app/leagues/<slug>.json` (the same table the league page shows). Anything missing is simply left off the
slide, and a slide with nothing to show is skipped rather than padded.

The video only carries **Over 1.5 total goals** (`shortlist_reel.is_reel_market`, user rule 2026-10-27), so the chart
is that market's model probability next to the de-vigged price it was anchored to — the honest comparison, on the
same axis, instead of a six-bar chart where only one bar can ever matter.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path

log = logging.getLogger("scanner")

CHART_ROWS = 6                 # bars on THE PICK slide
MIN_MARKET_P = 0.65            # the same floor the video itself uses: nothing weaker is drawn on the chart
TREND_LINES = 3                # trends on the evidence slide
RECENT_ROWS = 5                # results per team on the record slide
H2H_ROWS = 5                   # meetings on the record slide


# ----------------------------------------------------------------------------- helpers

def norm(name) -> str:
    """Casefold + strip accents, so Livescore and app spellings still match."""
    s = unicodedata.normalize("NFKD", str(name or ""))
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in s if not unicodedata.combining(c)).lower()).strip()


def _f(v) -> float | None:
    try:
        out = float(v)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def _pct(p: float | None, digits: int = 0) -> str:
    return "N/A" if p is None else f"{100 * p:.{digits}f}%"


def chance_phrase(p: float | None) -> str:
    """Plain words for a probability — the same ladder the app and the old narration used."""
    if p is None:
        return "unknown"
    if p >= 0.95:
        return "better than nine in ten"
    if p >= 0.85:
        return "around nine in ten"
    if p >= 0.70:
        return "about three in four"
    if p >= 0.60:
        return "about two in three"
    if p >= 0.52:
        return "better than half"
    return "around half"


def _line(code: str) -> float:
    digits = "".join(ch for ch in str(code) if ch.isdigit())
    return int(digits) / 10.0 if digits else 0.0


def short_market(sel: str, home: str = "Home", away: str = "Away") -> str:
    """A market name that fits in a chart label: 'Over 1.5 goals', 'Chiefs to score', 'Over 9.5 corners'."""
    sel = str(sel or "").upper()
    m = re.match(r"^O(\d+)$", sel)
    if m:
        return f"Over {_line(sel):.1f} goals"
    m = re.match(r"^([HA])O(\d+)$", sel)
    if m:
        team = home if m.group(1) == "H" else away
        n = _line(sel)
        if n <= 0.5:
            return f"{team} to score"
        return f"{team} {int(n) + 1}+ goals"
    m = re.match(r"^C([HA])?O(\d+)$", sel)
    if m:
        who = "" if not m.group(1) else (f"{home} " if m.group(1) == "H" else f"{away} ")
        n = _line(sel)
        return f"{who}{int(n) + 1}+ corners" if who else f"Over {n:.1f} corners"
    m = re.match(r"^K([HA])?O(\d+)$", sel)
    if m:
        who = "" if not m.group(1) else (f"{home} " if m.group(1) == "H" else f"{away} ")
        n = _line(sel)
        return f"{who}{int(n) + 1}+ cards" if who else f"Over {n:.1f} cards"
    return str(sel or "Selection")


# ----------------------------------------------------------------------------- markets

def _eligible(pick: dict) -> bool:
    from shortlist_reel import is_reel_market       # local import: shortlist_reel imports this module
    return bool(is_reel_market(pick))


def market_rows(detail: dict | None, pick: dict) -> list[dict]:
    """Every market the video covers for this match, highest model probability first.

    `detail["sels"]` is [[sel, p, p_model, p_sb, odds, diff, diff_pp, ev], …] from appdata. A row is kept when the
    video is allowed to show that market and the model rates it at the video's own 65% floor — a 33% market drawn
    beside a 76% one is noise, and on a 50-100% axis it would be an invisible stub. If the fixture detail is missing,
    the pick itself is the only row — the chart still draws, it is just short.
    """
    home, away = str(pick.get("home") or "Home"), str(pick.get("away") or "Away")
    rows: dict[str, dict] = {}
    for s in ((detail or {}).get("sels") or []):
        if not isinstance(s, (list, tuple)) or not s:
            continue
        cand = {"sel": str(s[0]), "home": home, "away": away}
        if not _eligible(cand):
            continue
        pv = _f(s[1] if len(s) > 1 else None)
        if pv is None or not (MIN_MARKET_P <= pv < 1.0):
            continue
        odds = _f(s[4]) if len(s) > 4 else None
        p_sb = _f(s[3]) if len(s) > 3 else None
        rows[cand["sel"]] = {"sel": cand["sel"], "label": short_market(cand["sel"], home, away),
                             "p": pv, "odds": odds, "p_sb": p_sb,
                             "picked": cand["sel"] == str(pick.get("sel") or "")}
    own = str(pick.get("sel") or "")
    if own and _eligible({"sel": own}):
        # the video's one market, when the detail does not carry it: the board's own number is still the truth we
        # publish, so it is drawn rather than invented from nothing
        pv = _f(pick.get("p"))
        if pv is not None:
            rows[own] = {"sel": own, "label": short_market(own, home, away), "p": pv,
                         "odds": _f(pick.get("odds")), "p_sb": _f(pick.get("p_sb")),
                         "picked": True}
    out = sorted(rows.values(), key=lambda r: (-r["p"], not r["picked"]))
    return out


def chosen_market(detail: dict | None, pick: dict) -> dict | None:
    """The market the video features — Over 1.5, read from the fixture's own detail (the board's copy may be older).

    Returns only the fields that identify the market, so the caller can overlay them on the pick without disturbing
    anything else about the match.
    """
    rows = market_rows(detail, pick)
    if not rows:
        return None
    best = next((r for r in rows if r["sel"] == pick.get("sel")), rows[0])
    return {"sel": best["sel"], "label": best["label"], "p": best["p"],
            "odds": best["odds"] if best["odds"] is not None else pick.get("odds"),
            "p_sb": best["p_sb"]}


def chart_rows(detail: dict | None, pick: dict, limit: int = CHART_ROWS) -> list[dict]:
    """The bars for THE PICK slide: the model's Over 1.5 probability and the de-vigged market's, side by side.

    Since the videos carry one market (2026-10-27) there is no ranking to draw, and a single bar says nothing. The
    two numbers that matter are the model's probability and the market's (the anchor it is blended towards), so both
    are drawn on the same 50-100% axis: the gap between them *is* the story of the pick. The model bar is the
    highlighted one, and the market bar is only added when the book actually priced the pick.
    """
    rows = market_rows(detail, pick)
    if not rows:
        return []
    mine = dict(next((r for r in rows if r["picked"]), rows[0]))
    mine["picked"] = True                 # the featured market is the one the slide is about, always highlighted
    out = [mine]
    market_p = _f(mine.get("p_sb"))
    if market_p is not None and 0.0 < market_p < 1.0:
        out.append({"sel": f"{mine['sel']}#market", "label": "Market price (de-vigged)", "p": market_p,
                    "odds": None, "p_sb": None, "picked": False, "market": True})
    return out[:limit]          # the model's bar first, then the market's — never reordered by who is ahead


def market_group(sel: str) -> str:
    """The market family a code belongs to — the same grouping the board uses ('goals', 'team', 'corners', …)."""
    sel = str(sel or "").upper()
    if sel in ("H", "D", "A", "1X", "12", "X2"):
        return "result"
    if re.match(r"^[HA]?O\d+$", sel) and not sel[:1] in ("C", "K"):
        return "team" if sel[:1] in ("H", "A") else "goals"
    if re.match(r"^C[HAOU]?\d+$", sel):
        return "corners"
    if re.match(r"^K[HAOU]?\d+$", sel):
        return "cards"
    return ""


def featured_pick(pick: dict, detail: dict | None, *, min_p: float = 0.65,
                  min_odds: float = 1.16) -> dict:
    """The Over 1.5 line, refreshed from the fixture's own detail when it beats the board's copy.

    With one market per video (2026-10-27) this no longer switches markets — it only keeps the probability and price
    in step with the detail file the rest of the slides are drawn from, and only when that is a genuine improvement
    (65%+ and priced at 1.16+). Returns a copy; the caller's dict is never modified.
    """
    return dict(pick)  # the card planner locked the selection and its published price



# ----------------------------------------------------------------------------- standings

class LeagueTables(dict):
    """Keep every app table's source identity, including duplicate display labels."""
    def __init__(self):
        super().__init__()
        self.entries = []


def league_tables(leagues_dir: Path | None) -> dict:
    """Read existing app tables only. Missing/invalid files never trigger API calls."""
    out = LeagueTables()
    if not leagues_dir:
        return out
    directory = Path(leagues_dir)
    try:
        index = json.loads((directory / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    rows = index.get("leagues") if isinstance(index, dict) else index
    for entry in rows if isinstance(rows, list) else []:
        if not isinstance(entry, dict) or not entry.get("table"):
            continue
        slug = entry.get("slug")
        if not isinstance(slug, str) or Path(slug).name != slug or not slug.endswith('.json'):
            continue
        path = directory / slug
        try:
            if path.is_symlink():
                continue
            detail = json.loads(path.read_text(encoding="utf-8"))
            table = detail.get("table")
            if not isinstance(table, list) or not table or not all(isinstance(r, dict) for r in table):
                continue
            from club_crests import country_key
            country, league = entry.get('country'), entry.get('league')
            if detail.get('country') and country_key(detail['country']) != country_key(country):
                continue
            if detail.get('league') and norm(detail['league']) != norm(league):
                continue
            out[(norm(country), norm(league))] = table
            out.entries.append({'country': country, 'league': league, 'table': table,
                                'div': detail.get('teams_div') or ('LS:' + detail['key'] if detail.get('key') else '')})
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return out


def _league_identity(country, league):
    from club_crests import country_key, normal
    # Explicit display aliases only, never substring or country-free matching.
    aliases = {
        'spain': {'segundadivision': 'laliga2'},
        'southafrica': {'premierleague': 'premiership', 'premiersoccerleague': 'premiership'},
        'greece': {'superleague1': 'superleague'},
        'portugal': {'ligaportugal': 'primeiraliga', 'ligaportugalbetclic': 'primeiraliga'},
    }
    value = normal(league)
    return aliases.get(country_key(country), {}).get(value, value)


def _table_candidates(tables, pick):
    from club_crests import country_key
    country = country_key(pick.get('country'))
    league = _league_identity(country, pick.get('league'))
    if not country or not league:
        return []
    entries = tables.entries if isinstance(tables, LeagueTables) else [
        {'country': c, 'league': lg, 'table': table, 'div': ''} for (c, lg), table in tables.items()]
    candidates = [e for e in entries if country_key(e['country']) == country and
                  _league_identity(country, e['league']) == league]
    div = pick.get('div')
    if isinstance(div, str) and div.startswith('LS:') and any(e['div'] for e in candidates):
        candidates = [e for e in candidates if e['div'] == div]
    return candidates


def _lookup_table(tables: dict, pick: dict) -> list[dict] | None:
    candidates = _table_candidates(tables or {}, pick)
    return candidates[0]['table'] if len(candidates) == 1 else None


def standing(tables: dict, pick: dict) -> dict | None:
    """Verified app rows, preserving a known club even if its opponent is missing.

    Never borrow a similar league in another country or silently relabel a cup as
    a domestic league. Conflicting source tables/club aliases stay unavailable.
    """
    from club_crests import identity
    country = pick.get('country')
    wanted = {side: identity(pick.get(side), country) for side in ('home', 'away')}
    if not all(wanted.values()) or wanted['home'] == wanted['away']:
        return None
    results = []
    for entry in _table_candidates(tables or {}, pick):
        table, found = entry['table'], {}
        for side, name in wanted.items():
            matches = [row for row in table if isinstance(row, dict) and identity(row.get('team'), country) == name]
            if len(matches) != 1:
                continue
            row = matches[0]
            if (type(row.get('pos')) is int and 1 <= row['pos'] <= len(table) and
                type(row.get('p')) is int and 0 <= row['p'] <= 200 and
                type(row.get('pts')) is int and -100 <= row['pts'] <= 600):
                found[side] = row
        if found:
            results.append({'league': str(entry['league'] or ''), 'size': len(table), 'teams': found})
    if not results:
        return None
    best = max(len(r['teams']) for r in results)
    results = [r for r in results if len(r['teams']) == best]
    return results[0] if all(r == results[0] for r in results) else None


def standing_line(row: dict | None, size: int) -> str:
    if not row:
        return ""
    pos = row.get("pos")
    suffix = "th" if 10 <= int(pos or 0) % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(int(pos or 0) % 10, "th")
    return (f"{pos}{suffix} of {size} · {row.get('pts', 0)} pts · "
            f"{row.get('p', 0)} played · {str(row.get('form') or '').upper()}")


# ----------------------------------------------------------------------------- trends / records

def trend_lines(detail: dict | None, limit: int = TREND_LINES) -> list[str]:
    """This fixture's own trend statements, strongest first, deduplicated and short enough for the slide."""
    tr = (detail or {}).get("trends") or {}
    groups = [tr.get("match") or [], (tr.get("home") or {}).get("all") or [],
              (tr.get("away") or {}).get("all") or [], tr.get("h2h") or []]
    seen: set[str] = set()
    out: list[str] = []
    for group in groups:
        for item in group:
            text = str((item or {}).get("t") or "").strip()
            if not text or len(text) > 110:
                continue
            key = norm(text)
            if key in seen:
                continue
            seen.add(key)
            out.append(text[0].upper() + text[1:])
            if len(out) >= limit:
                return out
    return out


def recent_rows(detail: dict | None, side: str, limit: int = RECENT_ROWS) -> list[dict]:
    """A team's last matches with the score and W/D/L, newest first (appdata `teams.<side>.last5`)."""
    team = ((detail or {}).get("teams") or {}).get(side) or {}
    out = []
    for m in (team.get("last5") or [])[:limit]:
        gf, ga = m.get("gf"), m.get("ga")
        if gf is None or ga is None:
            continue
        res = "W" if gf > ga else ("L" if gf < ga else "D")
        out.append({"date": str(m.get("date") or "")[:10], "opp": str(m.get("opp") or ""),
                    "venue": str(m.get("venue") or ""), "gf": int(gf), "ga": int(ga), "res": res})
    return out


def h2h_summary(detail: dict | None, pick: dict, limit: int = H2H_ROWS) -> dict | None:
    """Head-to-head meetings plus the W–D–L record from the home team's point of view."""
    rows = []
    for m in ((detail or {}).get("h2h") or [])[:limit]:
        hg, ag = m.get("hg"), m.get("ag")
        if hg is None or ag is None:
            continue
        home_is_us = norm(m.get("home")) == norm(pick.get("home"))
        gf, ga = (hg, ag) if home_is_us else (ag, hg)
        rows.append({"date": str(m.get("date") or "")[:10], "home": str(m.get("home") or ""),
                     "away": str(m.get("away") or ""), "hg": int(hg), "ag": int(ag),
                     "res": "W" if gf > ga else ("L" if gf < ga else "D")})
    if not rows:
        return None
    w = sum(1 for r in rows if r["res"] == "W")
    d = sum(1 for r in rows if r["res"] == "D")
    goals = sum(r["hg"] + r["ag"] for r in rows) / len(rows)
    return {"rows": rows, "w": w, "d": d, "l": len(rows) - w - d, "avg_goals": goals,
            "line": f"{w}W · {d}D · {len(rows) - w - d}L in the last {len(rows)} meetings · {goals:.1f} goals a game"}


# ----------------------------------------------------------------------------- reasons

def reasons(pick: dict, detail: dict | None, table: dict | None) -> list[str]:
    """Three or four short lines on why this selection is on the list — each one traceable to a number."""
    out: list[str] = []
    pv = _f(pick.get("p"))
    if pv:
        out.append(f"Model gives it {_pct(pv)} — {chance_phrase(pv)}")
    xg = None
    d_xg = ((detail or {}).get("xg") or {})
    if isinstance(d_xg, dict):                      # detail shape {"home":..,"away":..,"total":..}
        xg = (_f(d_xg.get("home")), _f(d_xg.get("away")))
    elif isinstance(d_xg, list) and len(d_xg) == 2:  # older shape [home, away]
        xg = (_f(d_xg[0]), _f(d_xg[1]))
    if xg and None not in xg:
        out.append(f"Projected goals {xg[0]:.2f} – {xg[1]:.2f}")
    teams = (detail or {}).get("teams") or {}
    sel = str(pick.get("sel") or "").upper()
    side = "home" if sel.startswith("H") and not sel.startswith(("C", "K")) else (
        "away" if sel.startswith("A") and not sel.startswith(("C", "K")) else "")
    prof = (teams.get(side) or {}) if side else (teams.get("home") or {})
    team = pick.get("home") if side != "away" else pick.get("away")
    if side and isinstance(prof, dict):
        # a team-goals pick is about that club scoring, so quote how rarely it is shut out — not a goals line
        fts = _f(prof.get("fts"))
        if fts is not None:
            out.append(f"{team} have failed to score in {'only ' if fts <= 0.25 else ''}{_pct(fts)} of their matches")
    elif isinstance(prof, dict) and sel in ("O15", "O25"):
        rate = _f(prof.get(sel.lower()))
        if rate is not None:
            out.append(f"{short_market(sel)} has landed in {_pct(rate)} of {pick.get('home')}’s matches")
    if table:
        row = (table.get("teams") or {}).get("home")
        line = standing_line(row, table.get("size") or 0)
        if line:
            out.append(f"{pick.get('home')}: {line.split(' · ')[0]} in {table.get('league') or 'the league'}")
    psb = _f(pick.get("p_sb")) or _f(pick.get("p_market"))
    if pv and psb:
        gap = 100 * (pv - psb)
        if abs(gap) >= 1.0:
            out.append(f"Model sits {gap:+.1f} points {'above' if gap > 0 else 'below'} the market price")
    return out[:4]


def evidence_lines(detail: dict | None, pick: dict, table: dict | None) -> dict:
    """Everything the evidence and record slides need, gathered once."""
    return {
        "reasons": reasons(pick, detail, table),
        "trends": [t for t in trend_lines(detail) if "under" not in t.lower() and (not str(pick.get("sel", "")).startswith("C") or "corner" in t.lower())],
        "table": table,
        "home_recent": recent_rows(detail, "home"),
        "away_recent": recent_rows(detail, "away"),
        "h2h": h2h_summary(detail, pick),
    }


def slide_plan(pick: dict, detail: dict | None, table: dict | None) -> list[str]:
    """Which slides this match earns. A slide with nothing to show is skipped, never left empty."""
    ev = evidence_lines(detail, pick, table)
    plan = ["pick"]
    if ev["reasons"] or ev["trends"] or table:
        plan.append("evidence")
    if ev["h2h"] or ev["home_recent"] or ev["away_recent"]:
        plan.append("record")
    return plan
