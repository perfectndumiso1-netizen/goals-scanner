#!/usr/bin/env python3
"""Dedicated, fail-closed Team Intelligence refresh from the existing Livescore archive.

The app consumes data/app/leagues/insights.json. This worker rebuilds that payload using
leagues.build(), validates every published leader against its generated league table, and
atomically replaces ONLY insights.json. A failed/empty/inconsistent refresh leaves the
last known-good app payload untouched.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def load_allowed_leagues(index_path: Path) -> set[tuple[str, str]]:
    """Reuse the main scanner's already-published league diet; never widen app coverage here."""
    if not index_path.is_file():
        raise RuntimeError(f"Required published league index is missing: {index_path}")
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    rows = payload.get("leagues")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("Published league index is empty or malformed")
    allowed = {
        (str(row.get("country") or "").strip(), str(row.get("league") or "").strip())
        for row in rows
        if str(row.get("country") or "").strip() and str(row.get("league") or "").strip()
    }
    if not allowed:
        raise RuntimeError("Published league index contains no valid competition identities")
    return allowed


def load_upcoming_fixtures(fixtures_path: Path, stages_dir: Path) -> list[dict]:
    """Reuse the scanner-published 10-day fixture window; never invent fixture identities."""
    if not fixtures_path.is_file():
        return []
    try:
        payload = json.loads(fixtures_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = payload.get("fixtures")
    if not isinstance(rows, list):
        return []
    stage_keys = {}
    for path in stages_dir.glob("*.json"):
        try:
            stage = json.loads(path.read_text(encoding="utf-8"))
            if stage.get("key"):
                stage_keys[path.name] = str(stage["key"])
        except (OSError, ValueError):
            continue
    out = []
    for row in rows:
        key = stage_keys.get(str(row.get("slug") or ""))
        if not key or "/" not in key:
            continue
        try:
            kickoff = datetime.strptime(str(row.get("ko") or ""), "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        country = str(row.get("country") or "").strip()
        league = str(row.get("league") or "").strip()
        home = str(row.get("home") or "").strip()
        away = str(row.get("away") or "").strip()
        if not all((country, league, home, away)):
            continue
        ccd, scd = key.split("/", 1)
        out.append({"status": "NS", "kickoff": kickoff, "ccd": ccd, "scd": scd,
                    "country": country, "league": league, "home": home, "away": away,
                    "eid": str(row.get("eid") or "")})
    return out


def validate_insights(out_dir: Path, expected_files: int, allowed_competitions: int) -> dict:
    path = out_dir / "insights.json"
    if not path.is_file():
        raise RuntimeError("leagues.build did not create insights.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    leaders = payload.get("leaders")
    if not isinstance(leaders, list) or not leaders:
        raise RuntimeError("Team Intelligence contains no verified league leaders; refusing to publish")
    if int(payload.get("league_count") or 0) != len(leaders):
        raise RuntimeError("league_count does not match the leaders collection")

    checked = 0
    seen_leagues: set[tuple[str, str, str]] = set()
    for group in leaders:
        slug = str(group.get("slug") or "")
        if not slug:
            raise RuntimeError("A Team Intelligence group has no source league file")
        identity = (str(group.get("country") or ""), str(group.get("league") or ""), slug)
        if identity in seen_leagues:
            raise RuntimeError(f"Duplicate Team Intelligence league group: {identity}")
        seen_leagues.add(identity)

        rows = group.get("teams")
        if not isinstance(rows, list) or not rows:
            raise RuntimeError(f"Invalid leaders list for {identity}")
        table_path = out_dir / slug
        if not table_path.is_file():
            raise RuntimeError(f"Missing generated league detail for {slug}")
        detail = json.loads(table_path.read_text(encoding="utf-8"))
        table = detail.get("table") or []
        if not table:
            raise RuntimeError(f"Leader group {slug} has no corresponding standings table")
        by_team = {str(row.get("team")): row for row in table}
        positions = []
        for leader in rows:
            name = str(leader.get("team") or "")
            if not name or name not in by_team:
                raise RuntimeError(f"Leader {name!r} is absent from {slug} standings")
            official_row = by_team[name]
            for key in ("pos", "p", "w", "d", "l", "gd", "pts", "form"):
                if leader.get(key) != official_row.get(key):
                    raise RuntimeError(f"{slug}: {name} has mismatched {key}: insight={leader.get(key)!r}, table={official_row.get(key)!r}")
            positions.append(int(leader["pos"]))
            checked += 1
        if positions != sorted(positions) or positions != list(range(1, len(positions) + 1)):
            raise RuntimeError(f"{slug}: leader positions are not sequential from first place")

    if expected_files <= 0:
        raise RuntimeError("No source stage archives were found")
    return {
        "status": "validated",
        "generated": payload.get("generated"),
        "league_count": len(leaders),
        "leader_rows_checked": checked,
        "source_stage_files": expected_files,
        "allowed_competitions": allowed_competitions,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stages-dir", required=True, type=Path)
    parser.add_argument("--publish-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--timezone", default="Africa/Johannesburg")
    args = parser.parse_args()

    stages = args.stages_dir
    stage_files = list(stages.glob("*.json")) if stages.is_dir() else []
    if not stage_files:
        raise SystemExit(f"No archived stage JSON files found in {stages}")

    # Keep the application timestamp aligned to the scanner's SAST convention.
    now = datetime.now(ZoneInfo(args.timezone)).replace(tzinfo=None)
    args.publish_dir.mkdir(parents=True, exist_ok=True)
    status_source = args.publish_dir / "status.json"
    if not status_source.is_file():
        raise SystemExit(f"Required competition eligibility registry is missing: {status_source}")

    allowed_leagues = load_allowed_leagues(args.publish_dir / "index.json")

    with tempfile.TemporaryDirectory(prefix="team-intelligence-") as tmp:
        generated_dir = Path(tmp)
        # Exclude FINISHED, DATA_ERROR and ineligible competitions from the Team Intelligence feed.
        shutil.copy2(status_source, generated_dir / "status.json")
        import leagues

        upcoming = load_upcoming_fixtures(args.publish_dir / "fixtures.json", stages)
        count = leagues.build(
            stages, now, generated_dir, tz_hours=2, events=upcoming,
            allow=lambda country, league: (
                str(country or "").strip(), str(league or "").strip()
            ) in allowed_leagues,
        )
        if count <= 0:
            raise RuntimeError(f"leagues.build generated no league detail files (returned {count})")
        audit = validate_insights(generated_dir, len(stage_files), len(allowed_leagues))
        source = generated_dir / "insights.json"
        destination = args.publish_dir / "insights.json"
        # Atomic replacement: readers see either the previous complete payload or the new one.
        temp_destination = destination.with_suffix(".json.tmp")
        temp_destination.write_bytes(source.read_bytes())
        os.replace(temp_destination, destination)
        audit.update({
            "published_file": str(destination),
            "detail_files_generated": count,
            "refreshed_at": datetime.now(ZoneInfo(args.timezone)).isoformat(),
            "timezone": args.timezone,
        })
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(audit, ensure_ascii=False))


if __name__ == "__main__":
    main()
