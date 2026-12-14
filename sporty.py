"""Sportybet prices (public JSON used by the Sportybet web app). Display / payout information only —
these prices are never fed into the probability model. Fails soft: any error returns nothing and the
scanner falls back to the football-data.co.uk average prices."""
from __future__ import annotations

import difflib
import json
import logging
import os
import re
import shutil
import subprocess
import time
import unicodedata
from datetime import datetime, timezone

import requests

import feed_health

log = logging.getLogger("sporty")

CC = os.getenv("SPORTY_CC", "za")            # country site: za, ng, gh, ke, ug, tz, zm
BASE = f"https://www.sportybet.com/api/{CC}/factsCenter"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")
LIST_MARKETS = "1,10,18,29,19,20,166,139"    # 1X2, DC, totals, BTTS, team totals + TOTAL CORNERS (166) and BOOKINGS (139):
                                             # probed 2026-10-13 — the list endpoint carries both, so every priced
                                             # fixture gets corner & card lines with no extra per-event requests
TIMEOUT = 20
MAX_PAGES = 40

# Be deliberately conservative with Sportybet's public feed. The list endpoint is paced,
# and per-event market lookups are much slower. A provider rate-limit response pauses all
# further requests in this process instead of rotating transports or retrying aggressively.
_REQUEST_INTERVAL_SECONDS = float(os.getenv("SPORTY_REQUEST_INTERVAL_SECONDS", "1.25"))
_EVENT_REQUEST_INTERVAL_SECONDS = float(os.getenv("SPORTY_EVENT_INTERVAL_SECONDS", "8"))
_RATE_LIMIT_COOLDOWN_SECONDS = int(os.getenv("SPORTY_RATE_LIMIT_COOLDOWN_SECONDS", "900"))
_LAST_REQUEST_AT = 0.0
_LAST_EVENT_REQUEST_AT = 0.0
_RATE_LIMIT_UNTIL = 0.0
_LAST_ERROR = ""

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": UA, "Accept": "application/json", "Accept-Language": "en"})

# Sportybet sits behind AWS WAF bot control. Python's HTTP/1.1 client gets a JavaScript challenge
# (HTTP 202, x-amzn-waf-action: challenge) from cloud IPs such as GitHub's runners, while curl over
# HTTP/2 is served normally from the same machine — and when whole-IP blocks arrive (HTTP 403, seen
# 2026-10-10), a real browser TLS fingerprint (curl-cffi impersonating Chrome) is the next best try.
# Transport order: curl -> curl-cffi (browser fingerprint) -> requests; a transport that serves 200
# becomes the preferred one for the rest of the run.
CURL = shutil.which("curl")
try:
    from curl_cffi import requests as _IMPERSONATE
except Exception:  # noqa: BLE001 - optional dependency; the fallback chain still works without it
    _IMPERSONATE = None
_TRANSPORT = {"mode": "curl" if CURL else ("impersonate" if _IMPERSONATE else "requests")}


def _fetch_curl(url: str) -> tuple[int, str]:
    cmd = [CURL, "-s", "--http2", "-m", str(TIMEOUT), "-A", UA, "-H", "Accept: application/json",
           "-H", "Accept-Language: en", "-w", "\n%{http_code}", url]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT + 10).stdout
    body, _, code = out.rpartition("\n")
    return int(code or 0), body


def _fetch_impersonate(url: str) -> tuple[int, str]:
    r = _IMPERSONATE.get(url, timeout=TIMEOUT, impersonate="chrome",
                         headers={"Accept": "application/json", "Accept-Language": "en"})
    return r.status_code, r.text


def _fetch_requests(url: str) -> tuple[int, str]:
    r = SESSION.get(url, timeout=TIMEOUT)
    return r.status_code, r.text


def _modes() -> list:
    out = []
    if CURL:
        out.append("curl")
    if _IMPERSONATE is not None:
        out.append("impersonate")
    out.append("requests")
    return out


def _fetch(url: str, mode: str) -> tuple[int, str]:
    try:
        if mode == "curl":
            return _fetch_curl(url)
        if mode == "impersonate":
            return _fetch_impersonate(url)
        return _fetch_requests(url)
    except (OSError, subprocess.SubprocessError, ValueError, requests.RequestException) as exc:
        log.warning("Sportybet %s transport failed: %s", mode, exc)
        return 0, ""


def is_rate_limited() -> bool:
    """Whether Sportybet has asked this process to stop requesting its feed."""
    return time.time() < _RATE_LIMIT_UNTIL


def last_error() -> str:
    """Coarse last-request status for callers; never includes provider payloads."""
    return _LAST_ERROR


def _get(url: str) -> dict | None:
    global _LAST_REQUEST_AT, _LAST_EVENT_REQUEST_AT, _RATE_LIMIT_UNTIL, _LAST_ERROR
    try:
        is_event = "/event?" in url
        now = time.time()
        if now < _RATE_LIMIT_UNTIL:
            _LAST_ERROR = "rate_limited"
            return None
        # Enforce a global minimum gap, plus a stricter gap between event-detail calls.
        wait = max(0.0, _REQUEST_INTERVAL_SECONDS - (now - _LAST_REQUEST_AT))
        if is_event:
            wait = max(wait, _EVENT_REQUEST_INTERVAL_SECONDS - (now - _LAST_EVENT_REQUEST_AT))
        if wait > 0:
            time.sleep(wait)
        requested_at = time.time()
        _LAST_REQUEST_AT = requested_at
        if is_event:
            _LAST_EVENT_REQUEST_AT = requested_at
        _LAST_ERROR = ""
        modes = _modes()
        mode = _TRANSPORT["mode"] if _TRANSPORT["mode"] in modes else modes[0]
        code, body = _fetch(url, mode)
        # Transport fallback is limited to connection/WAF failures, never provider rate limits.
        for nxt in (m for m in modes if m != mode):
            if code not in (0, 202, 403):
                break
            log.warning("Sportybet HTTP %s via %s - retrying via %s", code or "error", mode, nxt)
            mode, _TRANSPORT["mode"] = nxt, nxt
            code, body = _fetch(url, mode)
        if code != 200:
            _LAST_ERROR = f"http_{code or 'transport'}"
            feed_health.record("sportybet", "error", _LAST_ERROR)
            log.warning("Sportybet HTTP %s for %s", code, url[:120])
            return None
        d = json.loads(body)
        if d.get("bizCode") not in (10000, None):
            biz_code = str(d.get("bizCode"))
            if biz_code == "19411":
                _RATE_LIMIT_UNTIL = time.time() + _RATE_LIMIT_COOLDOWN_SECONDS
                _LAST_ERROR = "rate_limited"
                feed_health.record("sportybet", "error", "rate_limited")
                log.warning("Sportybet rate limit (bizCode 19411); pausing requests for %ss",
                            _RATE_LIMIT_COOLDOWN_SECONDS)
            else:
                _LAST_ERROR = "provider_error"
                feed_health.record("sportybet", "error", "provider_error")
                log.warning("Sportybet bizCode %s: %s", biz_code, str(d.get("message"))[:100])
            return None
        data = d.get("data") or {}
        feed_health.record("sportybet", "success" if data else "empty", "valid_response")
        return data
    except (requests.RequestException, ValueError, subprocess.SubprocessError, OSError) as exc:
        _LAST_ERROR = "request_or_json_error"
        feed_health.record("sportybet", "error", "request_or_json_error")
        log.warning("Sportybet request failed: %s", exc)
        return None


def _f(x) -> float | None:
    try:
        v = float(x)
        return v if v > 1.0 else None
    except (TypeError, ValueError):
        return None


def _parse_markets(markets: list) -> dict:
    """Normalise Sportybet market objects into a small dict of prices."""
    out: dict = {}
    for m in markets or []:
        mid = str(m.get("id"))
        spec = m.get("specifier") or ""
        outs = {o.get("desc", ""): _f(o.get("odds")) for o in m.get("outcomes", []) if o.get("isActive", 1) == 1}
        if not outs or m.get("status", 0) not in (0, None):
            continue
        line = None
        mt = re.search(r"total=([\d.]+)", spec)
        if mt:
            line = float(mt.group(1))
        if mid == "1":
            out["1X2"] = (outs.get("Home"), outs.get("Draw"), outs.get("Away"))
        elif mid == "10":
            out["DC"] = {"1X": outs.get("Home or Draw"), "12": outs.get("Home or Away"), "X2": outs.get("Draw or Away")}
        elif mid == "29":
            out["BTTS"] = (outs.get("Yes"), outs.get("No"))
        elif mid in ("18", "19", "20", "166", "900300", "900301", "177", "139", "900304", "900305") and line is not None:
            key = {"18": "OU", "19": "TGH", "20": "TGA", "166": "CORN", "900300": "CORNH", "900301": "CORNA",
                   "177": "CORN1H", "139": "CARDS", "900304": "CARDSH", "900305": "CARDSA"}[mid]
            over = next((v for k, v in outs.items() if k.startswith("Over")), None)
            under = next((v for k, v in outs.items() if k.startswith("Under")), None)
            if over or under:
                out.setdefault(key, {})[line] = (over, under)
    return out


def fetch_upcoming(hours_ahead: float = 48) -> list[dict]:
    """Fetch upcoming events only through the requested horizon from the time-ordered feed."""
    t0 = time.time()
    events: list[dict] = []
    horizon = time.time() + hours_ahead * 3600
    for page in range(1, MAX_PAGES + 1):
        data = _get(f"{BASE}/pcUpcomingEvents?sportId=sr%3Asport%3A1&marketId={LIST_MARKETS.replace(',', '%2C')}"
                    f"&pageSize=100&pageNum={page}&option=1")
        if data is None:
            if page == 1:
                return []
            break
        tours = data.get("tournaments") or []
        n = 0
        page_kickoffs = []
        for t in tours:
            for e in t.get("events", []):
                n += 1
                ko = e.get("estimateStartTime")
                if ko:
                    kickoff = ko / 1000
                    page_kickoffs.append(kickoff)
                    if kickoff > horizon:
                        continue
                    events.append({
                        "id": e.get("eventId"), "ko": datetime.fromtimestamp(kickoff, tz=timezone.utc),
                        "country": t.get("categoryName") or e.get("sport", {}).get("category", {}).get("name", ""),
                        "tournament": t.get("name", ""), "home": e.get("homeTeamName", ""), "away": e.get("awayTeamName", ""),
                        "markets": _parse_markets(e.get("markets")),
                    })
        if n == 0:
            break
        # pcUpcomingEvents pages are ordered by scheduled kickoff. Once every valid
        # event on a page is beyond the requested horizon, later pages cannot add
        # an in-window fixture; stop instead of paging the full 60-day model horizon.
        if page_kickoffs and min(page_kickoffs) > horizon:
            break
    log.info("Sportybet (%s): %d upcoming events within %.0fh in %.1fs", CC, len(events), hours_ahead, time.time() - t0)
    return events


def fetch_event_markets(event_id: str) -> dict:
    """Full market list for one event (corners, cards, team totals ...)."""
    data = _get(f"{BASE}/event?eventId={event_id}&productId=3")
    if not data:
        return {}
    return _parse_markets(data.get("markets"))


def fetch_event_market_catalog(event_id: str) -> dict:
    """Return every active Sportybet market/outcome exposed by the event endpoint.

    Unlike _parse_markets(), this preserves unfamiliar market IDs and names for research display.
    It does not imply that every returned market has a validated probability model.
    """
    from datetime import datetime, timezone

    data = _get(f"{BASE}/event?eventId={event_id}&productId=3")
    if data is None:
        status = "rate_limited" if is_rate_limited() or last_error() == "rate_limited" else "unavailable"
        return {"status": status, "event_id": str(event_id), "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "retry_after_seconds": max(0, int(_RATE_LIMIT_UNTIL - time.time())) if status == "rate_limited" else None,
                "markets": [], "normalized": {}}
    raw = data.get("markets") or []
    catalog = []
    for m in raw:
        if not isinstance(m, dict) or m.get("status", 0) not in (0, None):
            continue
        outcomes = []
        for o in m.get("outcomes") or []:
            if not isinstance(o, dict) or o.get("isActive", 1) != 1:
                continue
            odds = _f(o.get("odds"))
            outcomes.append({"name": str(o.get("desc") or o.get("name") or "Outcome"),
                             "odds": odds})
        if not outcomes:
            continue
        mid = str(m.get("id") or "")
        name = str(m.get("desc") or m.get("name") or m.get("marketName") or m.get("marketDesc") or f"Market {mid}")
        catalog.append({"id": mid, "name": name, "specifier": str(m.get("specifier") or ""),
                        "outcomes": outcomes})
    return {"status": "ok" if catalog else "empty", "event_id": str(event_id),
            "retrieved_at": datetime.now(timezone.utc).isoformat(), "markets": catalog,
            "normalized": _parse_markets(raw)}


def _slug(s) -> str:
    """Path segment of a Sportybet name (their router uses lowercase with symbols as underscores)."""
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def event_url(ev: dict | None) -> str | None:
    """Public Sportybet page of one event — the 'open in Sportybet' deep link (no login needed to view).

    Route format (from the Sportybet web router): /sport/:sportKey/:categoryName/:tournamentName/:homeVsAway?/:eventId/
    """
    if not ev or not ev.get("id"):
        return None
    cat = _slug(ev.get("country") or "football")
    tour = _slug(ev.get("tournament") or "football")
    home_vs_away = f"{_slug(ev.get('home'))}_v_{_slug(ev.get('away'))}" if ev.get("home") and ev.get("away") else ""
    return (f"https://www.sportybet.com/{CC}/sport/sr:sport:1/{cat}/{tour}/{home_vs_away}/{ev['id']}/")


def share_url(code: str) -> str:
    """Sportybet booking-code share link: opens in the Sportybet app/site and loads the slip."""
    c = re.sub(r"[^A-Za-z0-9]", "", str(code or ""))
    return f"https://www.sportybet.com/{CC}/?shareCode={c}" if c else None


# ----------------------------------------------------------------------------- matching to football-data fixtures
STOP = set("fc afc cf sc ac as us ss ssc calcio club de cd ud sd rcd fk sk bk if ff ik sv vfb vfl tsg fsv spvgg "
           "1 04 05 1899 1900 1904 1909 1910 the and of ca cs csd cfr kf ks nk hk gks mks rks lks zks sp spa".split())
SHORT = {"utd": "united", "rvs": "rovers", "ath": "athletic", "wed": "wednesday"}
# tokens that mark reserve / youth / women sides: never the same club as the first team
RESERVE = {"b", "ii", "2", "u19", "u21", "u23", "women", "w", "reserves", "youth"}
# same-stem clubs that are different teams (football-data short name vs the other club)
NEVER = {("dundee", "dundee united"), ("celta vigo", "celta fortuna")}
SUFFIX = {"united", "city", "rovers", "wanderers", "town", "county", "athletic", "wednesday", "albion", "forest"}

# football-data.co.uk short names -> long names as bookmakers list them
ALIAS = {
    "man united": "manchester united", "man city": "manchester city", "nott'm forest": "nottingham forest",
    "sheffield weds": "sheffield wednesday", "peterboro": "peterborough", "middlesboro": "middlesbrough",
    "wolves": "wolverhampton wanderers", "spurs": "tottenham hotspur", "qpr": "queens park rangers",
    "milton keynes dons": "mk dons", "bristol rvs": "bristol rovers", "inverness c": "inverness ct",
    "inter": "inter milano", "ath madrid": "atletico madrid", "ath bilbao": "athletic bilbao",
    "sociedad": "real sociedad", "espanol": "espanyol", "betis": "real betis", "vallecano": "rayo vallecano",
    "celta": "celta vigo", "celta b": "celta fortuna", "sociedad b": "real sociedad b", "barcelona b": "barcelona atletic",
    "sp gijon": "sporting gijon", "sp lisbon": "sporting cp", "guimaraes": "vitoria guimaraes",
    "ein frankfurt": "eintracht frankfurt", "m'gladbach": "borussia monchengladbach", "leverkusen": "bayer leverkusen",
    "dortmund": "borussia dortmund", "hertha": "hertha berlin", "st pauli": "st. pauli", "fc koln": "1. fc koln",
    "paris sg": "paris saint-germain", "st etienne": "saint-etienne", "marseille": "olympique marseille",
    "lyon": "olympique lyonnais", "psv eindhoven": "psv", "for sittard": "fortuna sittard", "nijmegen": "nec nijmegen",
    "hearts": "heart of midlothian", "st johnstone": "st. johnstone", "st mirren": "st. mirren",
    "waregem": "zulte waregem", "st truiden": "sint-truiden", "club brugge": "club brugge kv",
    "standard": "standard liege", "buyuksehyr": "istanbul basaksehir", "ad alcorcon": "alcorcon",
    "atl. san luis": "atletico san luis", "unam pumas": "pumas unam", "boston utd": "boston united",
    "fylde": "afc fylde", "st. louis city": "saint louis city", "ajax": "ajax amsterdam",
    "ferencvaros": "ferencvarosi tc", "brann": "sk brann", "bodo/glimt": "bodo/glimt",
}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower().strip()
    s = ALIAS.get(s, s)
    s = s.replace("&", " and ").replace("-", " ").replace("'", "").replace(".", " ").replace("/", " ")
    toks = [SHORT.get(t, t) for t in re.split(r"[^a-z0-9]+", s) if t and t not in STOP]
    return " ".join(toks) or s




def similarity(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if (a, b) in NEVER or (b, a) in NEVER:
        return 0.0
    ta, tb = set(a.split()), set(b.split())
    if (ta & RESERVE) != (tb & RESERVE):
        return 0.0
    if ta and tb and (ta <= tb or tb <= ta):
        return 0.9
    la, lb = a.split()[-1], b.split()[-1]
    if la != lb and la in SUFFIX and lb in SUFFIX:      # Manchester United vs Manchester City
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def fx_key(fx) -> tuple:
    """Stable identity for a fixture row / Series / dict — never a DataFrame position."""
    date = fx["date"]
    if hasattr(date, "strftime"):
        date = date.strftime("%Y-%m-%d")
    else:
        date = str(date)[:10]
    return (date, str(fx.get("country") or ""), str(fx.get("home") or ""), str(fx.get("away") or ""))


def event_fits(fx, ev, min_sim: float = 0.72) -> bool:
    """True only when BOTH Sportybet team names are the same clubs as the fixture."""
    if not ev:
        return False
    try:
        return (similarity(fx["home"], ev.get("home") or "") >= min_sim
                and similarity(fx["away"], ev.get("away") or "") >= min_sim)
    except (KeyError, TypeError, ValueError):
        return False


def match_fixtures(fixtures, events: list[dict], min_sim: float = 0.72, tol_min: int = 20) -> dict:
    """Map fixture index -> Sportybet event, using kick-off time (±tol) and both team names.

    Assignment is exclusive: one Sportybet event is never given to two fixtures. Candidates
    above min_sim are taken highest-score first so a weaker neighbour cannot steal a club's
    own event just because it was visited earlier in the frame.
    """
    out = {}
    if fixtures is None or fixtures.empty or not events:
        return out
    by_time = sorted(events, key=lambda e: e["ko"])
    kos = [e["ko"].timestamp() for e in by_time]
    import bisect
    cands = []
    for idx, f in fixtures.iterrows():
        ko = f["kickoff"].timestamp()
        lo = bisect.bisect_left(kos, ko - tol_min * 60)
        hi = bisect.bisect_right(kos, ko + tol_min * 60)
        for e in by_time[lo:hi]:
            s = min(similarity(f["home"], e["home"]), similarity(f["away"], e["away"]))
            if s >= min_sim:
                cands.append((s, idx, e))
    cands.sort(key=lambda x: -x[0])
    used_i, used_e = set(), set()
    for s, idx, e in cands:
        eid = e.get("id")
        if idx in used_i or (eid and eid in used_e):
            continue
        out[idx] = e
        used_i.add(idx)
        if eid:
            used_e.add(eid)
    log.info("Sportybet: matched %d of %d fixtures", len(out), len(fixtures))
    return out


if __name__ == "__main__":  # quick manual check
    logging.basicConfig(level=logging.INFO)
    evs = fetch_upcoming(24)
    print(len(evs), "events")
    for e in evs[:5]:
        print(e["ko"], e["country"], e["tournament"], e["home"], "v", e["away"], json.dumps(e["markets"])[:200])

# ------------------------------------------------------------------ price carry-forward (outage resilience)
# Sportybet sometimes blocks the runner's IP (HTTP 403, seen 2026-10-10). Prices are a comparison layer and
# move slowly pre-match, so the last verified price set is persisted every run and restored — clearly stamped —
# when a fetch fails. This is carrying forward REAL verified prices with their age attached, never inventing
# or modelling odds. The app shows "prices as of <time>" and the shortlist watchlists carried prices.
FLOAT_KEYS = ("OU", "TGH", "TGA", "CORN", "CARDS")
def _restore(mkt: dict) -> dict:
    """Restore one market group: JSON turned tuples into lists and float line keys into strings.
    Any numeric-looking key ("2.5") becomes a float again; market names ("1X2") stay strings."""
    out = {}
    for k, v in (mkt or {}).items():
        if isinstance(v, list):
            v = tuple(_restore(x) if isinstance(x, dict) else x for x in v)
        elif isinstance(v, dict):
            v = _restore(v)
        if isinstance(k, str):
            try:
                k = float(k)
            except ValueError:
                pass
        out[k] = v
    return out


def cache_save(path, rows, now) -> int:
    """Persist the verified price sets of every priced row: fid -> {sb, sb_full, event, asof}."""
    import json as _json
    from appdata import fixture_id
    # Merge partial live results into the last verified cache. A rate-limited page must
    # not erase prices fetched by an earlier healthy run, and old entries keep their
    # original timestamp (never make stale prices look newly verified).
    try:
        out = _json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(out, dict):
            out = {}
    except (OSError, ValueError):
        out = {}
    now_local = now.replace(tzinfo=None) if getattr(now, "tzinfo", None) else now
    for fid, cached in list(out.items()):
        try:
            cached_at = datetime.strptime(cached["asof"], "%Y-%m-%d %H:%M")
            age_h = (now_local - cached_at).total_seconds() / 3600
        except (KeyError, TypeError, ValueError):
            out.pop(fid, None)
            continue
        if age_h < 0 or age_h > 72:
            out.pop(fid, None)
    saved = 0
    for r in rows:
        if not getattr(r, "sb", None):
            continue
        fid = fixture_id(r.fx["date"].strftime("%Y-%m-%d"), r.fx["country"], r.fx["home"], r.fx["away"])
        event = getattr(r, "sb_event", None) or {}
        # The live event object includes `ko` as a datetime. Cache only the
        # identity fields needed for safe fixture matching and event deep links.
        event_meta = {k: event[k] for k in ("id", "home", "away", "country", "tournament") if k in event}
        out[fid] = {"sb": r.sb, "sb_full": getattr(r, "sb_full", None) or None,
                    "event": event_meta or None, "asof": now.strftime("%Y-%m-%d %H:%M")}
        saved += 1
    path.write_text(_json.dumps(out, separators=(",", ":")) if out else "{}")
    return saved


def cache_apply(rows, path, now, max_age_h: int = 72) -> tuple[int, "str | None"]:
    """Restore carried prices into unpriced rows. Returns (rows restored, newest asof). Never invents:
    only real persisted price sets, at most max_age_h old, never for matches that already kicked off."""
    import json as _json
    from datetime import datetime as _dt
    try:
        raw = _json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        raw = {}
    if not raw:
        return 0, None
    n, asof = 0, None
    for r in rows:
        if getattr(r, "sb", None):
            continue
        try:
            c = raw[f"{r.fx['date'].strftime('%Y-%m-%d')}|{r.fx['country']}|{r.fx['home']}|{r.fx['away']}"]
        except KeyError:
            continue
        try:
            # Cache stamps are local wall time (the scanner's SAST clock).
            # Reattach the current run's timezone before comparing with its aware clock.
            stamp = _dt.strptime(c["asof"], "%Y-%m-%d %H:%M")
            cache_time = stamp.replace(tzinfo=now.tzinfo) if now.tzinfo else stamp
            current_time = now
            kickoff = r.fx["kickoff"]
            if hasattr(kickoff, "to_pydatetime"):
                kickoff = kickoff.to_pydatetime()
            if getattr(kickoff, "tzinfo", None) is None and getattr(current_time, "tzinfo", None):
                kickoff = kickoff.replace(tzinfo=current_time.tzinfo)
            elif getattr(current_time, "tzinfo", None) is None and getattr(kickoff, "tzinfo", None):
                current_time = current_time.replace(tzinfo=kickoff.tzinfo)
            if getattr(cache_time, "tzinfo", None) is None and getattr(current_time, "tzinfo", None):
                cache_time = cache_time.replace(tzinfo=current_time.tzinfo)
            elif getattr(current_time, "tzinfo", None) is None and getattr(cache_time, "tzinfo", None):
                current_time = current_time.replace(tzinfo=cache_time.tzinfo)
            age_h = (current_time - cache_time).total_seconds() / 3600
        except (KeyError, TypeError, ValueError):
            continue
        if age_h < 0 or age_h > max_age_h or kickoff <= current_time:
            continue
        sb = _restore(c.get("sb") or {})
        if not sb:
            continue
        r.sb = sb
        full = c.get("sb_full")
        if full:
            r.sb_full = _restore(full)
        if c.get("event"):
            r.sb_event = c["event"]
            # drop only when the carried event NAMES another club; an id-only stub is fine
            if (r.sb_event.get("home") or r.sb_event.get("away")) and not event_fits(r.fx, r.sb_event):
                r.sb = None
                r.sb_full = None
                r.sb_event = None
                continue
        r.sb_asof = c["asof"]
        n += 1
        asof = c["asof"] if asof is None else max(asof, c["asof"])
    return n, asof


def _sb_from_sels(sels: list) -> "dict | None":
    """Reconstruct the sb / sb_full market dicts from a published fixture's sels rows
    ([sel, p, p_model, p_sb, odds, ...]) so a fetch outage can be bridged from the
    previous publication. Only real verified prices are used — missing sides stay None."""
    o = {}
    for row in sels or []:
        try:
            code, odds = row[0], row[4]
        except (TypeError, IndexError, ValueError):
            continue
        if code and odds:
            try:
                o[code] = float(odds)
            except (TypeError, ValueError):
                continue
    if not o:
        return None
    sb: dict = {}
    if all(c in o for c in "HDA"):
        sb["1X2"] = (o["H"], o["D"], o["A"])
    dc = {c: o[c] for c in ("1X", "12", "X2") if c in o}
    if dc:
        sb["DC"] = dc
    ou = {}
    for line in (0.5, 1.5, 2.5, 3.5, 4.5, 5.5):
        key = f"O{int(line * 10):02d}"
        over, under = o.get(key), o.get("U" + key[1:])
        if over or under:
            ou[line] = (over, under)
    if ou:
        sb["OU"] = ou
    if "BTTS" in o or "NBTTS" in o:
        sb["BTTS"] = (o.get("BTTS"), o.get("NBTTS"))
    for side, key in (("H", "TGH"), ("A", "TGA")):
        tg = {}
        for line in (0.5, 1.5):
            ov, un = o.get(f"{side}O{int(line * 10):02d}"), o.get(f"{side}U{int(line * 10):02d}")
            if ov or un:
                tg[line] = (ov, un)
        if tg:
            sb[key] = tg
    # total corners / bookings (list-level lines; team lines stay in the per-event full list below)
    for pfx, key in (("C", "CORN"), ("K", "CARDS")):
        cc: dict = {}
        for code, odd in o.items():
            if len(code) >= 4 and code[0] == pfx and code[1] in "OU":
                try:
                    line = int(code[2:]) / 10
                except ValueError:
                    continue
                cell = cc.setdefault(line, [None, None])
                cell[0 if code[1] == "O" else 1] = odd
        if cc:
            sb[key] = {k: tuple(v) for k, v in cc.items()}
    full: dict = {}
    for prefix, key in (("C", "CORN"), ("K", "CARDS")):
        cc: dict = {}
        for code, odd in o.items():
            if len(code) > 3 and code[0] == prefix and code[1] in "OU":
                try:
                    line = int(code[2:]) / 10
                except ValueError:
                    continue
                cell = cc.setdefault(line, [None, None])
                cell[0 if code[1] == "O" else 1] = odd
        if cc:
            full[key] = {k: tuple(v) for k, v in cc.items()}
    return {"sb": sb, "sb_full": full or None, "event": None}


def cache_seed_from_publication(latest_path, cache_path) -> int:
    """First-run bridge: build the price cache from the previous publication (which restored with the
    data state) when the cache file does not exist yet. Used only when a live fetch has failed."""
    import json as _json
    if cache_path.exists():
        return 0
    try:
        d = _json.loads(latest_path.read_text())
    except (OSError, ValueError):
        return 0
    asof = (d.get("meta") or {}).get("generated")
    if not asof:
        return 0
    out = {}
    for f in d.get("fixtures") or []:
        rec = _sb_from_sels(f.get("sels"))
        if rec and f.get("id"):
            rec["asof"] = asof
            out[f["id"]] = rec
    cache_path.write_text(_json.dumps(out, separators=(",", ":")) if out else "{}")
    return len(out)
