"""Optional genuine Livescore artwork from an identity-matched app fixture.

Public image CDN only: no football API calls, credentials, searches by numeric ID,
redirects, SVGs or app-logo substitutes. Renderers remain offline; callers prepare
artwork once before rendering and scope it with club_crests.using_prepared().
"""
from datetime import datetime
import hashlib
from pathlib import Path
import re
from time import time
from urllib.request import Request, build_opener

import club_crests
from facebook_feed.crest_cache import decode, read_crest
from facebook_post import _NoRedirect

BASE = 'https://lsm-static-prod.livescore.com/medium/'
MAX_BYTES = 512 * 1024
TTL = 30 * 86400
NEGATIVE_TTL = 15 * 60
MAX_CACHE_FILES = 512


def fetch(rel, directory, *, opener=None, now=None):
    """A validated app badge path, never a URL or a foreign provider's team ID."""
    if not isinstance(rel, str) or not re.fullmatch(r'(?:enet/[1-9][0-9]*|teambadge/[a-zA-Z0-9_-]+)\.png', rel):
        return None
    directory = Path(directory)
    try:
        if directory.is_symlink():
            return None
        directory.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(rel.encode()).hexdigest()
        path, negative = directory / (key + '.png'), directory / (key + '.missing')
        stamp = time() if now is None else now
        if path.is_symlink() or negative.is_symlink():
            return None
        if path.is_file() and 0 <= stamp - path.stat().st_mtime < TTL:
            image = read_crest(path)
            if image is not None:
                return image
        if negative.is_file() and 0 <= stamp - negative.stat().st_mtime < NEGATIVE_TTL:
            return None
        request = Request(BASE + rel, headers={'Accept': 'image/png', 'User-Agent': 'Mr2Odds-club-artwork'})
        with (opener or build_opener(_NoRedirect())).open(request, timeout=4) as response:
            raw = response.read(MAX_BYTES + 1)
        image = decode(raw)
        if not image.getbbox():
            raise ValueError('Empty crest')
        temporary = directory / (key + '.tmp')
        temporary.unlink(missing_ok=True)
        temporary.write_bytes(raw)
        temporary.replace(path)
        negative.unlink(missing_ok=True)
        return image
    except Exception:
        # Optional artwork must not disrupt posting or substitute a different club.
        try:
            if not negative.is_symlink():
                negative.write_text('unavailable', encoding='utf-8')
        except (OSError, UnboundLocalError):
            pass
        return None
    finally:
        # Bound only our own disposable cache, never posting state or other files.
        try:
            files = [p for p in directory.iterdir() if re.fullmatch(r'[a-f0-9]{64}\.(?:png|missing)', p.name) and not p.is_symlink()]
            for old in sorted(files, key=lambda p: p.stat().st_mtime)[:-MAX_CACHE_FILES]:
                old.unlink(missing_ok=True)
        except OSError:
            pass


def _kickoff(value):
    try:
        from zoneinfo import ZoneInfo
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return (stamp.replace(tzinfo=ZoneInfo('Africa/Johannesburg')) if stamp.tzinfo is None else stamp).timestamp()
    except (ValueError, TypeError):
        return None


def fixture_for(spec, fixtures):
    """Match BOTH names, country and kickoff; never use an unqualified team cache."""
    country = club_crests.country_key(spec.get('country'))
    kickoff = _kickoff(spec.get('kickoff'))
    if not country or kickoff is None:
        return None
    wanted = [club_crests.identity(spec.get(side), country) for side in ('home', 'away')]
    if not all(wanted) or wanted[0] == wanted[1]:
        return None
    found = []
    for fixture in fixtures or []:
        if not isinstance(fixture, dict) or club_crests.country_key(fixture.get('country')) != country:
            continue
        stamp = _kickoff(fixture.get('kickoff'))
        if stamp is None or abs(stamp - kickoff) > 300:
            continue
        if [club_crests.identity(fixture.get(side), country) for side in ('home', 'away')] == wanted:
            found.append(fixture)
    # Duplicate/conflicting identities do not pick an arbitrary source badge.
    return found[0] if len(found) == 1 else None


def prepare(specs, fixtures, directory, *, opener=None):
    """Offline registry first, then at most one public image read per missing club."""
    prepared, attempted = {}, set()
    for spec in specs:
        fixture = fixture_for(spec, fixtures)
        if fixture is None:
            continue
        for side in ('home', 'away'):
            name, country = spec.get(side), spec.get('country')
            key = (club_crests.country_key(country), club_crests.normal(name))
            if key in attempted or club_crests.read(name, country) is not None:
                continue
            attempted.add(key)
            # The legacy badges field came from a global name-only cache.
            # New app exports preserve this specific matched event's artwork.
            rel = (fixture.get('fixture_badges') or {}).get(side)
            image = fetch(rel, directory, opener=opener)
            if image is not None:
                prepared[key] = image
    return prepared
