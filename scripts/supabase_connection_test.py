"""Safe connectivity smoke test for the Supabase football research database.

Uses the server-side Supabase secret key only in GitHub Actions. Never prints keys,
request headers, response bodies, or database records. On HTTP errors, prints only
the structured error code and a short, sanitized message.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

TABLES = (
    ("fixtures", "fixture_id"),
    ("research_jobs", "id"),
    ("research_sources", "id"),
    ("fixture_articles", "id"),
    ("article_versions", "id"),
    ("research_events", "id"),
)


def safe_error_summary(exc: urllib.error.HTTPError, secret_key: str) -> str:
    """Extract only safe diagnostic fields; never print raw response content."""
    try:
        payload = json.loads(exc.read().decode("utf-8", errors="replace"))
    except (ValueError, OSError):
        return "error response was not readable JSON"

    if not isinstance(payload, dict):
        return "error response was not a JSON object"

    code = payload.get("code")
    message = payload.get("message")
    parts = []
    if isinstance(code, (str, int)):
        parts.append(f"code={str(code)[:80]}")
    if isinstance(message, str):
        cleaned = message.replace(secret_key, "[REDACTED]")
        cleaned = " ".join(cleaned.split())[:200]
        if cleaned:
            parts.append(f"message={cleaned}")
    return "; ".join(parts) if parts else "no safe error fields supplied"


def main() -> int:
    base_url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    secret_key = os.environ.get("SUPABASE_SECRET_KEY", "").strip()

    if not base_url or not secret_key:
        print("FAIL: SUPABASE_URL or SUPABASE_SECRET_KEY is missing.")
        return 2
    if not base_url.startswith("https://"):
        print("FAIL: SUPABASE_URL must use HTTPS.")
        return 2

    print("Checking Supabase REST access (credentials and records are hidden).")
    failures = 0

    for table, key_column in TABLES:
        query = urllib.parse.urlencode({"select": key_column, "limit": "1"})
        url = f"{base_url}/rest/v1/{table}?{query}"
        request = urllib.request.Request(
            url,
            headers={
                "apikey": secret_key,
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                if response.status == 200:
                    print(f"PASS: {table} is reachable.")
                else:
                    print(f"FAIL: {table} returned HTTP {response.status}.")
                    failures += 1
        except urllib.error.HTTPError as exc:
            summary = safe_error_summary(exc, secret_key)
            print(f"FAIL: {table} returned HTTP {exc.code} ({summary}).")
            failures += 1
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"FAIL: {table} connection error ({type(exc).__name__}).")
            failures += 1

    if failures:
        print(f"RESULT: {failures} table check(s) failed.")
        return 1

    print("RESULT: GitHub Actions can securely reach all six Supabase tables.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
