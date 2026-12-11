"""Synchronise the scanner's worldwide fixture manifest into Supabase.

The manifest is published on the existing data branch. This job only writes the
server-side research database; it never touches Android data or betting outputs.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = os.environ.get("GITHUB_REPOSITORY", "perfectndumiso1-netizen/goals-scanner")
MANIFEST_URL = os.environ.get(
    "FIXTURE_MANIFEST_URL",
    f"https://raw.githubusercontent.com/{REPO}/data/data/app/leagues/research-queue.json",
)
BATCH_SIZE = 1000
MAX_MANIFEST_AGE = timedelta(hours=2)
SAST = ZoneInfo("Africa/Johannesburg")


def _fixture_identity(date: str, country: str, home: str, away: str) -> str:
    return f"{date}|{country}|{home}|{away}"


def _priority(kickoff: datetime, now: datetime) -> int:
    hours = (kickoff.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds() / 3600
    if hours <= 24:
        return 10
    if hours <= 72:
        return 8
    if hours <= 168:
        return 6
    return 4


def prepare_fixtures(document: dict, now: datetime | None = None) -> list[dict]:
    """Validate the manifest and produce idempotent Supabase RPC payload rows."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if not isinstance(document, dict):
        raise ValueError("manifest must be a JSON object")

    generated_raw = document.get("generated_at")
    if not isinstance(generated_raw, str):
        raise ValueError("manifest generated_at is missing")
    try:
        generated = datetime.fromisoformat(generated_raw)
    except ValueError as exc:
        raise ValueError("manifest generated_at is invalid") from exc
    if generated.tzinfo is None:
        raise ValueError("manifest generated_at must include a timezone offset")
    age = now.astimezone(timezone.utc) - generated.astimezone(timezone.utc)
    if age < timedelta(minutes=-5) or age > MAX_MANIFEST_AGE:
        raise ValueError("fixture manifest is stale or has a future timestamp")

    raw_fixtures = document.get("fixtures")
    if not isinstance(raw_fixtures, list):
        raise ValueError("manifest fixtures must be an array")
    if len(raw_fixtures) > 20000:
        raise ValueError("manifest exceeds the 20,000-fixture safety limit")
    if document.get("count") != len(raw_fixtures):
        raise ValueError("manifest count does not match fixture array length")

    prepared: dict[str, dict] = {}
    for raw in raw_fixtures:
        if not isinstance(raw, dict):
            raise ValueError("fixture entry must be an object")
        country = str(raw.get("country") or "").strip()
        competition = str(raw.get("competition") or "").strip()
        home = str(raw.get("home_team") or "").strip()
        away = str(raw.get("away_team") or "").strip()
        fixture_date = str(raw.get("fixture_date") or "").strip()
        kickoff_raw = raw.get("kickoff_at")
        if not all((country, competition, home, away, fixture_date, isinstance(kickoff_raw, str))):
            raise ValueError("fixture is missing a required identity or scheduling field")
        try:
            datetime.strptime(fixture_date, "%Y-%m-%d")
            kickoff = datetime.fromisoformat(kickoff_raw)
        except ValueError as exc:
            raise ValueError("fixture date or kickoff_at is invalid") from exc
        if kickoff.tzinfo is None:
            raise ValueError("fixture kickoff_at must include a timezone offset")
        if kickoff.astimezone(SAST).date().isoformat() != fixture_date:
            raise ValueError("fixture_date does not match kickoff_at in South African time")

        fixture_id = _fixture_identity(fixture_date, country, home, away)
        if raw.get("fixture_id") != fixture_id:
            raise ValueError("fixture_id does not match the existing app identity convention")

        provider_id = raw.get("provider_fixture_id")
        provider_id = str(provider_id).strip() if provider_id is not None else None
        canonical_kickoff = kickoff.astimezone(timezone.utc).isoformat()
        hash_payload = {
            "fixture_id": fixture_id,
            "kickoff_at": canonical_kickoff,
            "competition": competition,
            "provider_fixture_id": provider_id,
        }
        input_hash = hashlib.sha256(
            json.dumps(hash_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        row = {
            "fixture_id": fixture_id,
            "fixture_date": fixture_date,
            "kickoff_at": kickoff.isoformat(),
            "country": country,
            "competition": competition,
            "home_team": home,
            "away_team": away,
            "provider_fixture_id": provider_id,
            "fixture_status": "scheduled",
            "input_hash": input_hash,
            "priority": _priority(kickoff, now),
        }
        previous = prepared.get(fixture_id)
        if previous is not None and previous != row:
            raise ValueError(f"duplicate fixture identity has conflicting data: {fixture_id}")
        prepared[fixture_id] = row

    return sorted(prepared.values(), key=lambda row: (row["kickoff_at"], row["fixture_id"]))


def _request(url: str, key: str, payload: dict | None = None) -> bytes:
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8") if payload is not None else None
    headers = {"apikey": key, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        # Never print the response body or request headers; they can contain sensitive data.
        raise RuntimeError(f"Supabase request failed with HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"network request failed ({type(exc).__name__})") from None


def load_manifest(url: str = MANIFEST_URL) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mr2Odds-ResearchQueue/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            if response.status != 200:
                raise RuntimeError(f"fixture manifest returned HTTP {response.status}")
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"fixture manifest returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"fixture manifest fetch failed ({type(exc).__name__})") from None
    except json.JSONDecodeError:
        raise RuntimeError("fixture manifest is not valid JSON") from None


def sync_fixtures(rows: list[dict], base_url: str, secret_key: str) -> tuple[int, int]:
    if not base_url.startswith("https://"):
        raise ValueError("SUPABASE_URL must use HTTPS")
    if not secret_key:
        raise ValueError("SUPABASE_SECRET_KEY is missing")
    endpoint = base_url.rstrip("/") + "/rest/v1/rpc/sync_research_fixtures"
    changed = queued = 0
    for start in range(0, len(rows), BATCH_SIZE):
        batch = rows[start : start + BATCH_SIZE]
        response = _request(endpoint, secret_key, {"p_fixtures": batch})
        try:
            result = json.loads(response.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RuntimeError("Supabase returned an unreadable sync result") from None
        if not isinstance(result, dict):
            raise RuntimeError("Supabase returned an unexpected sync result")
        changed += int(result.get("fixture_rows_changed") or 0)
        queued += int(result.get("jobs_queued") or 0)
    return changed, queued


def main() -> int:
    base_url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    secret_key = os.environ.get("SUPABASE_SECRET_KEY", "").strip()
    if not base_url or not secret_key:
        print("FAIL: SUPABASE_URL or SUPABASE_SECRET_KEY is missing.")
        return 2
    try:
        document = load_manifest()
        rows = prepare_fixtures(document)
        changed, queued = sync_fixtures(rows, base_url, secret_key)
    except (RuntimeError, ValueError) as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"Manifest fixtures validated: {len(rows)}")
    print(f"Fixture rows inserted or changed: {changed}")
    print(f"New research jobs queued: {queued}")
    print("RESULT: fixture synchronisation completed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
