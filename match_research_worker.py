"""Independent match research worker.

Consumes the scanner's already-screened shortlist, refreshes SportyBet event markets,
reuses attributed research facts, and publishes a separate expandable research report.
It never edits scanner probabilities or the original shortlist.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import news
import sporty

log = logging.getLogger("match_research_worker")
SAST = ZoneInfo("Africa/Johannesburg")
MAX_CANDIDATES = 12
MAX_LIVE_MARKET_REFRESHES = 1  # one extra event lookup per 30-minute scanner cycle
MAX_NEWS_PER_TEAM = 5


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d.replace(tzinfo=SAST) if d.tzinfo is None else d
    except (TypeError, ValueError):
        return None


def _selection_price(code: str, markets: dict) -> float | None:
    """Map only selections for which the existing scanner has a probability model."""
    code = str(code or "").upper()
    if code in ("H", "D", "A"):
        vals = markets.get("1X2") or ()
        idx = {"H": 0, "D": 1, "A": 2}[code]
        return vals[idx] if len(vals) == 3 and all(v is not None for v in vals) else None
    if code == "BTTS":
        vals = markets.get("BTTS") or ()
        return vals[0] if len(vals) == 2 and all(v is not None for v in vals) else None
    if code.startswith("O") and code[1:].isdigit():
        pair = (markets.get("OU") or {}).get(int(code[1:]) / 10)
        return pair[0] if pair and len(pair) == 2 and all(v is not None for v in pair) else None
    prefix = None
    key = None
    if code.startswith("CHO") and code[3:].isdigit():
        key, prefix = "CORNH", code[3:]
    elif code.startswith("CAO") and code[3:].isdigit():
        key, prefix = "CORNA", code[3:]
    elif code.startswith("CO") and code[2:].isdigit():
        key, prefix = "CORN", code[2:]
    elif code.startswith("KO") and code[2:].isdigit():
        key, prefix = "CARDS", code[2:]
    if key and prefix:
        pair = (markets.get(key) or {}).get(int(prefix) / 10)
        return pair[0] if pair and len(pair) == 2 and all(v is not None for v in pair) else None
    return None


def _selection_label(code: str, home: str, away: str) -> str:
    code = str(code or "").upper()
    if code == "H":
        return f"{home} to win"
    if code == "D":
        return "Draw"
    if code == "A":
        return f"{away} to win"
    if code == "BTTS":
        return "Both teams to score"
    if code.startswith("O") and code[1:].isdigit():
        return f"Over {int(code[1:]) / 10:g} total goals"
    if code.startswith("CHO") and code[3:].isdigit():
        return f"{home} over {int(code[3:]) / 10:g} corners"
    if code.startswith("CAO") and code[3:].isdigit():
        return f"{away} over {int(code[3:]) / 10:g} corners"
    if code.startswith("CO") and code[2:].isdigit():
        return f"Over {int(code[2:]) / 10:g} total corners"
    if code.startswith("KO") and code[2:].isdigit():
        return f"Over {int(code[2:]) / 10:g} total bookings"
    return code


def _market_floor(code: str, rules: dict) -> float:
    bars = rules.get("bars_by_selection") or {}
    if code in bars:
        return float(bars[code])
    group = "result" if code in ("H", "D", "A") else "btts" if code == "BTTS" else \
            "corners" if code.startswith(("CO", "CHO", "CAO")) else "cards" if code.startswith("KO") else "goals"
    return float((rules.get("bars") or {}).get(group, 0.70))


def _serial_fact(fact: dict) -> dict:
    return {
        "text": str(fact.get("text") or ""),
        "source": str(fact.get("source") or "Unknown source"),
        "url": str(fact.get("url") or ""),
        "checked_at": str(fact.get("retrieved_at") or ""),
        "published_at": str(fact.get("effective_at") or ""),
        "confidence": str(fact.get("confidence") or "unknown"),
        "verified": bool(fact.get("verified")),
        "status": str(fact.get("status") or ("stale" if fact.get("stale") else "current")),
        "category": str(fact.get("category") or ""),
        "subject": str(fact.get("subject") or ""),
    }


def _news_for(team: str, country: str) -> list[dict]:
    try:
        items = news.team_headlines(team, country, days=3, limit=MAX_NEWS_PER_TEAM,
                                    query_hint="football injury suspension team news")
    except Exception as exc:  # fail soft; a news outage must not cancel publication
        log.warning("news research failed for %s: %s", team, exc)
        return []
    out = []
    for item in items or []:
        when = item.get("when")
        out.append({
            "text": str(item.get("title") or ""),
            "source": str(item.get("source") or "News source"),
            "url": str(item.get("link") or ""),
            "published_at": when.isoformat() if hasattr(when, "isoformat") else "",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "confidence": "press",
            "verified": False,
            "status": "reported",
        })
    return out


def _catalog_summary(catalog: dict) -> list[dict]:
    out = []
    for market in catalog.get("markets") or []:
        out.append({
            "id": market.get("id"),
            "name": market.get("name") or "Unnamed market",
            "line": market.get("specifier") or "",
            "outcomes": [{"name": o.get("name"), "odds": o.get("odds")}
                         for o in (market.get("outcomes") or [])],
        })
    return out


def _snapshot_catalogue(normalized: dict) -> list[dict]:
    """Build a clearly partial catalogue from the scanner's normalized, timestamped snapshot."""
    out = []

    def add(name: str, market_id: str, outcomes: list[dict], specifier: str = "") -> None:
        active = [{"name": str(x.get("name") or "Outcome"), "odds": x.get("odds")}
                  for x in outcomes if x.get("odds") is not None]
        if active:
            out.append({"id": f"snapshot:{market_id}", "name": name,
                        "specifier": specifier, "outcomes": active})

    x12 = normalized.get("1X2") or ()
    if len(x12) == 3:
        add("Match result (1X2)", "1X2",
            [{"name": "Home", "odds": x12[0]}, {"name": "Draw", "odds": x12[1]},
             {"name": "Away", "odds": x12[2]}])
    dc = normalized.get("DC") or {}
    if dc:
        add("Double chance", "DC", [{"name": k, "odds": v} for k, v in dc.items()])
    btts = normalized.get("BTTS") or ()
    if len(btts) == 2:
        add("Both teams to score", "BTTS",
            [{"name": "Yes", "odds": btts[0]}, {"name": "No", "odds": btts[1]}])
    groups = (
        ("OU", "Total goals", "Over", "Under"),
        ("TGH", "Home team goals", "Home over", "Home under"),
        ("TGA", "Away team goals", "Away over", "Away under"),
        ("CORN", "Total corners", "Over", "Under"),
        ("CORN1H", "First-half total corners", "Over", "Under"),
        ("CORNH", "Home team corners", "Home over", "Home under"),
        ("CORNA", "Away team corners", "Away over", "Away under"),
        ("CARDS", "Total bookings", "Over", "Under"),
        ("CARDSH", "Home team bookings", "Home over", "Home under"),
        ("CARDSA", "Away team bookings", "Away over", "Away under"),
    )
    for key, name, over_label, under_label in groups:
        for line, pair in (normalized.get(key) or {}).items():
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                continue
            try:
                line_value = float(line)
            except (TypeError, ValueError):
                continue
            add(name, f"{key}:{line_value:g}",
                [{"name": f"{over_label} {line_value:g}", "odds": pair[0]},
                 {"name": f"{under_label} {line_value:g}", "odds": pair[1]}],
                f"total={line_value:g}")
    return out


def _modelled_options(detail: dict, normalized: dict, rules: dict, *, price_verified_now: bool = True,
                      price_source: str = "sportybet_event_refresh", price_age_minutes: float = 0.0) -> list[dict]:
    """Compare supported scanner selections with live prices or a clearly aged scan snapshot."""
    low = float(rules.get("min_odds") or 1.16)
    high = float(rules.get("max_odds") or 1.90)
    out = []
    seen = set()
    for row in detail.get("sels") or []:
        if not isinstance(row, list) or len(row) < 5:
            continue
        code = str(row[0] or "").upper()
        if not code or code in seen:
            continue
        seen.add(code)
        try:
            published_p = float(row[1])
            model_p = float(row[2])
        except (TypeError, ValueError):
            continue
        if not 0 < model_p < 1 or not 0 < published_p < 1:
            continue
        odds = _selection_price(code, normalized)
        if odds is None or not low <= float(odds) <= high:
            continue
        floor = _market_floor(code, rules)
        if published_p < floor:
            continue
        fair = 1.0 / model_p
        ev = model_p * float(odds) - 1.0
        out.append({
            "selection": code,
            "label": code,
            "published_probability": round(published_p, 4),
            "model_probability": round(model_p, 4),
            "sportybet_odds": round(float(odds), 3),
            "fair_odds_model": round(fair, 3),
            "model_expected_value": round(ev, 4),
            "probability_floor": floor,
            "price_verified_now": bool(price_verified_now),
            "price_source": price_source,
            "price_age_minutes": round(float(price_age_minutes), 1),
        })
    return sorted(out, key=lambda x: (x["model_expected_value"], x["model_probability"]), reverse=True)


def _candidate_report(candidate: dict, fixture: dict, detail: dict, now: datetime, rules: dict,
                      *, allow_refresh: bool = True) -> dict:
    home, away = str(fixture.get("home") or ""), str(fixture.get("away") or "")
    country = str(fixture.get("country") or "")
    event = fixture.get("sportybet_event") or {}
    eid = event.get("id")
    base = {
        "fixture": fixture.get("id"),
        "home": home,
        "away": away,
        "country": country,
        "league": fixture.get("league") or fixture.get("competition") or "",
        "kickoff": fixture.get("kickoff") or candidate.get("kickoff") or "",
        "original_scanner_selection": {
            "selection": candidate.get("sel"),
            "label": candidate.get("label"),
            "odds_at_scan": candidate.get("odds"),
            "published_probability": candidate.get("p"),
            "model_probability": candidate.get("p_model"),
            "shortlist_status": candidate.get("status"),
        },
        "researched_at": now.astimezone(timezone.utc).isoformat(),
        "sportybet_event_url": sporty.event_url({
            "id": eid, "country": event.get("country") or country,
            "tournament": event.get("tournament") or fixture.get("league"),
            "home": event.get("home") or home, "away": event.get("away") or away,
        }) if eid else "",
    }

    # Always gather research, even if SportyBet is temporarily unavailable.
    raw_facts = detail.get("context_facts") or (detail.get("context") or {}).get("facts") or []
    facts = [_serial_fact(x) for x in raw_facts if isinstance(x, dict) and x.get("text")]
    headlines = _news_for(home, country) + _news_for(away, country)
    findings = facts + headlines
    unique, seen = [], set()
    for item in findings:
        key = item.get("url") or (item.get("source"), item.get("text"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    findings = unique[:24]

    # Prefer a live event-market refresh when the scanner's feed health permits it.
    catalog = {"status": "skipped_degraded" if not allow_refresh else "no_event_id",
               "retrieved_at": "", "markets": [], "normalized": {}}
    if allow_refresh and eid:
        catalog = sporty.fetch_event_market_catalog(str(eid))
    live_refresh = catalog.get("status") == "ok"
    snapshot_time = _dt(detail.get("analysis_asof") or detail.get("generated"))
    snapshot_age = ((now - snapshot_time).total_seconds() / 60.0) if snapshot_time else None
    snapshot_valid = (
        bool(fixture.get("priced"))
        and not fixture.get("odds_asof")
        and not detail.get("odds_asof")
        and snapshot_time is not None
        and snapshot_age is not None
        and 0 <= snapshot_age <= 30
        and isinstance(detail.get("sportybet"), dict)
        and bool(detail.get("sportybet"))
    )

    if live_refresh:
        normalized = catalog.get("normalized") or {}
        available = _catalog_summary(catalog)
        price_source = "sportybet_event_refresh"
        price_age = 0.0
        price_verified_now = True
        catalogue_complete = True
        catalogue_note = (
            "Complete active-market catalogue returned by SportyBet for this event. "
            "Only selections with an existing supported probability model are eligible for recommendation."
        )
        feed_status = "ok"
        feed_retrieved_at = catalog.get("retrieved_at")
    elif snapshot_valid:
        normalized = sporty._restore(detail.get("sportybet") or {})
        available = _snapshot_catalogue(normalized)
        price_source = "scanner_snapshot"
        price_age = float(snapshot_age)
        price_verified_now = False
        catalogue_complete = False
        catalogue_note = (
            "SportyBet's full event-market endpoint was unavailable or rate-limited. This is a partial catalogue "
            f"from the scanner's verified snapshot at {snapshot_time.isoformat(timespec='minutes')} SAST "
            f"({price_age:.0f} minutes old); it is not exhaustive and these prices were not rechecked by this worker. "
            "Any positive option remains Watchlist until its live SportyBet price is reconfirmed."
        )
        feed_status = "snapshot_fallback"
        feed_retrieved_at = snapshot_time.isoformat()
    else:
        normalized = {}
        available = []
        price_source = "unavailable"
        price_age = None
        price_verified_now = False
        catalogue_complete = False
        catalogue_note = (
            "No live SportyBet event catalogue or recent non-carried scanner price snapshot was available. "
            "No market or price has been assumed."
        )
        feed_status = catalog.get("status") or "unavailable"
        feed_retrieved_at = catalog.get("retrieved_at") or None

    options = _modelled_options(detail, normalized, rules, price_verified_now=price_verified_now,
                                price_source=price_source, price_age_minutes=price_age or 0.0)
    for option in options:
        option["label"] = _selection_label(option["selection"], home, away)

    quality = fixture.get("q") or (detail.get("quality") or {}).get("overall") or "Unknown"
    conflicts = (detail.get("context") or {}).get("conflicts") or []
    warnings = [str(w.get("text") or "") for w in (detail.get("warnings") or []) if isinstance(w, dict)]
    support = candidate.get("support") or []
    trend_rows = []
    trends = detail.get("trends") or {}
    for item in (trends.get("match") or [])[:5]:
        if isinstance(item, dict) and item.get("t"):
            trend_rows.append(str(item["t"]))
    risks = [str(candidate.get("risk") or "No quantified risk summary was supplied.")]
    risks.extend(warnings[:6])
    for conflict in conflicts[:5]:
        if isinstance(conflict, dict):
            risks.append(f"Conflicting information: {conflict.get('subject') or 'unknown'} — {conflict.get('resolution') or 'unresolved'}")
    if not findings:
        risks.append("No fresh reputable team-news reports were returned; this does not mean both squads are fully fit.")
    if not available:
        risks.append("No usable SportyBet market outcomes were available for this fixture.")
    if snapshot_valid and not live_refresh:
        risks.append("The worker could not recheck the scanner's prices against SportyBet's live event endpoint.")

    fresh_findings = [x for x in findings if x.get("status") in ("current", "reported") and x.get("checked_at")]
    selected = options[0] if options else None
    if selected:
        selected = dict(selected)
        if selected["selection"] == candidate.get("sel"):
            selected["label"] = candidate.get("label") or selected["label"]
        if live_refresh:
            selected["why_selected"] = (
                f"Among the scanner's supported, currently priced selections, this option ranked highest by "
                f"the model's expected return at the refreshed SportyBet price ({selected['model_expected_value']:+.1%})."
            )
            if selected["model_expected_value"] >= 0.05 and quality == "High" and not conflicts and any(x.get('confidence') == 'press' or x.get('verified') for x in fresh_findings):
                decision = "Strong candidate"
                reason = "Current SportyBet price, model probability and available research passed the worker's conservative review gates."
            elif selected["model_expected_value"] >= 0:
                decision = "Watchlist"
                reason = "The best supported option is not strong enough to clear every research gate; review the risks and missing information."
            else:
                decision = "No Bet"
                reason = "The best currently priced, model-supported option does not show positive expected value at the refreshed SportyBet price."
                selected = None
        elif snapshot_valid:
            selected["why_selected"] = (
                f"This was the strongest supported option in the scanner's {price_age:.0f}-minute-old SportyBet snapshot "
                f"({selected['model_expected_value']:+.1%} model expected value). The worker could not refresh the event "
                "market, so this is not approval to bet at an unconfirmed price."
            )
            if selected["model_expected_value"] >= 0:
                decision = "Watchlist"
                reason = (
                    "The scanner snapshot shows a potentially positive option, but SportyBet rate-limited the full "
                    "event refresh. Confirm the current price before considering it; snapshot-only reviews cannot be Strong candidates."
                )
            else:
                decision = "No Bet"
                reason = "The best option in the recent scanner snapshot does not show positive model expected value."
                selected = None
        else:
            decision = "No Bet"
            reason = "A supported selection could not be checked against a current SportyBet price. No stale or carried-forward price is accepted."
            selected = None
    else:
        decision = "No Bet"
        if live_refresh:
            reason = "No selection passed both the scanner's probability floor and a fresh SportyBet price check. Other displayed markets are catalogue-only because no validated probability is available for them."
        elif snapshot_valid:
            reason = "No supported selection passed the probability and price gates in the recent scanner snapshot; the full event catalogue was not available for a live refresh."
        else:
            reason = "No selection could be assessed because neither a live SportyBet catalogue nor a recent non-carried scanner price snapshot was available."

    source_list = []
    for item in findings:
        if item.get("url"):
            source_list.append({"name": item.get("source") or "Source", "url": item["url"],
                                "published_at": item.get("published_at") or "",
                                "checked_at": item.get("checked_at") or item.get("retrieved_at")})
    return {
        **base,
        "decision": decision,
        "decision_reason": reason,
        "selected_market": selected,
        "alternatives_considered": options[:12],
        "available_markets": available,
        "available_market_count": len(available),
        "market_catalogue_complete": catalogue_complete,
        "catalogue_note": catalogue_note,
        "modelled_option_count": len(options),
        "findings": findings,
        "statistical_support": [str(x) for x in support],
        "recent_trends": trend_rows,
        "risks": list(dict.fromkeys(x for x in risks if x)),
        "conflicts": conflicts,
        "sources": source_list,
        "data_quality": quality,
        "research_completeness": "partial" if not fresh_findings or not any(x.get("confidence") == "press" or x.get("verified") for x in fresh_findings) or conflicts else "available",
        "fresh_evidence_count": len(fresh_findings),
        "independent_source_count": sum(1 for x in fresh_findings if x.get("confidence") == "press" or x.get("verified")),
        "market_feed_status": feed_status,
        "market_feed_retrieved_at": feed_retrieved_at,
        "price_source": price_source,
        "price_age_minutes": round(price_age, 1) if price_age is not None else None,
        "market_refresh_attempted": bool(allow_refresh and eid),
        "market_refresh_failed": bool(allow_refresh and eid and not live_refresh),
    }


def build_report(state_dir: Path, now: datetime | None = None) -> dict:
    now = now or datetime.now(SAST)
    app = state_dir / "data" / "app"
    latest_path = app / "latest.json"
    try:
        latest = json.loads(latest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"schema_version": 1, "generated_at": now.astimezone(timezone.utc).isoformat(),
                "status": "unavailable", "message": f"Latest scanner publication unavailable: {exc}",
                "matches": []}
    generated = _dt((latest.get("meta") or {}).get("generated"))
    if not generated or now - generated > timedelta(minutes=90):
        return {"schema_version": 1, "generated_at": now.astimezone(timezone.utc).isoformat(),
                "status": "stale_scan", "message": "Scanner publication is too old for a fresh research review.",
                "scanner_generated_at": (latest.get("meta") or {}).get("generated"), "matches": []}

    rules = (latest.get("shortlist") or {}).get("rules") or {}
    sporty_health = (((latest.get("meta") or {}).get("feed_health") or {}).get("sources") or {}).get("sportybet") or {}
    feed_status = str(sporty_health.get("status") or "").lower()
    feed_errors = int(sporty_health.get("errors") or 0)
    feed_success = int(sporty_health.get("success") or 0)
    # Do not hammer a source the main scanner already reports as degraded.
    allow_market_refresh = feed_status not in ("degraded", "unhealthy", "failed") and feed_errors <= max(5, feed_success * 2)
    fixtures = {str(x.get("id")): x for x in (latest.get("fixtures") or []) if isinstance(x, dict) and x.get("id")}
    shortlist = latest.get("shortlist") or {}
    candidates, seen = [], set()
    for status, key in (("primary", "primary"), ("watchlist", "watchlist")):
        for item in shortlist.get(key) or []:
            fid = str(item.get("fixture") or "")
            if not fid or fid in seen:
                continue
            fixture = fixtures.get(fid)
            if not fixture:
                continue
            kickoff = _dt(fixture.get("kickoff") or item.get("kickoff"))
            if not kickoff or kickoff <= now:
                continue
            seen.add(fid)
            candidates.append((dict(item, status=item.get("status") or status), fixture))
    # Primary candidates get first access to the single optional event refresh; all
    # remaining matches use only a timestamped fresh scanner snapshot or report unavailable.
    candidates.sort(key=lambda pair: (
        0 if str(pair[0].get("status") or "").lower() == "primary" else 1,
        str(pair[1].get("kickoff") or ""),
    ))
    reports = []
    live_refreshes = 0
    for candidate, fixture in candidates[:MAX_CANDIDATES]:
        key = fixture.get("d")
        if not key:
            reports.append(_candidate_report(candidate, fixture, {}, now, rules, allow_refresh=allow_market_refresh))
            continue
        try:
            detail = json.loads((app / "fx" / f"{key}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            detail = {}
        can_refresh = allow_market_refresh and live_refreshes < MAX_LIVE_MARKET_REFRESHES
        report = _candidate_report(candidate, fixture, detail, now, rules, allow_refresh=can_refresh)
        reports.append(report)
        if report.get("market_refresh_attempted"):
            live_refreshes += 1
        if report.get("market_refresh_failed"):
            allow_market_refresh = False
    order = {"Strong candidate": 0, "Watchlist": 1, "No Bet": 2}
    reports.sort(key=lambda x: (order.get(x.get("decision"), 3), x.get("kickoff") or ""))
    return {
        "schema_version": 1,
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "timezone": "Africa/Johannesburg",
        "status": "ok",
        "scanner_generated_at": (latest.get("meta") or {}).get("generated"),
        "sportybet_feed_health": sporty_health,
        "summary": {
            "researched": len(reports),
            "strong_candidates": sum(x.get("decision") == "Strong candidate" for x in reports),
            "watchlist": sum(x.get("decision") == "Watchlist" for x in reports),
            "no_bet": sum(x.get("decision") == "No Bet" for x in reports),
        },
        "matches": reports,
        "methodology": "Independent review of the scanner shortlist, SportyBet event markets or clearly timestamped fresh scanner snapshots when the event endpoint is rate-limited, the existing statistical model outputs, and attributed reputable-source reporting. No model probabilities are changed. Unmodelled SportyBet markets are listed but never assigned invented probabilities.",
    }


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    state_dir = Path(os.getenv("STATE_DIR") or ".").resolve()
    report = build_report(state_dir)
    target = state_dir / "data" / "app" / "research_approved.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log.info("Research worker: %s", report.get("summary") or report.get("status"))


if __name__ == "__main__":
    main()
