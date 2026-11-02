"""Standby KickoffAPI Free transport; never an interchangeable primary API key.

No production caller is enabled. A future host must serialize callers and provide
an acknowledged DURABLE checkpoint before every physical request. Neither keys
nor key fingerprints define quota namespaces. Public output remains gated.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
import math
import os
from pathlib import Path
import re
from threading import RLock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = 'https://api.kickoffapi.com/api/v2/'
_LOCK = RLock()
MAX_BYTES = 2 * 1024 * 1024
ATTRIBUTION = {'text': 'Powered by KickoffAPI', 'url': 'https://kickoffapi.com/'}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class KickoffError(RuntimeError):
    """Fixed safe diagnostics only, never raw provider exceptions or payloads."""


def validate_settings(cfg):
    try:
        if (type(cfg['version']) is not int or cfg['version'] != 1 or cfg['provider'] != 'kickoffapi' or cfg['role'] != 'secondary' or
            type(cfg['verification_enabled']) is not bool or cfg['public_use_enabled'] is not False or
            type(cfg['daily_request_budget']) is not int or not 1 <= cfg['daily_request_budget'] <= 100 or
            type(cfg['requests_per_minute']) is not int or not 1 <= cfg['requests_per_minute'] <= 30 or
            cfg['attribution_required'] is not True or cfg['attribution_text'] != ATTRIBUTION['text'] or
            cfg['attribution_url'] != ATTRIBUTION['url']):
            raise ValueError()
        return cfg
    except (ValueError, KeyError, TypeError):
        raise KickoffError('Invalid secondary-provider settings; public use remains blocked') from None


def settings(path='config/kickoff-secondary.json'):
    try:
        return validate_settings(json.loads(Path(path).read_text()))
    except (OSError, ValueError):
        raise KickoffError('Secondary settings cannot be read') from None


def utc(now):
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise KickoffError('An aware UTC clock is required')
    return now.astimezone(timezone.utc)


def initial_state(now):
    """Explicit NEW-provider initialization only; never repair lost/corrupt state."""
    return {'kickoff_api': {'version': 1, 'utc_date': utc(now).date().isoformat(),
                           'requests': 0, 'remaining': None, 'minute': [], 'after': 0, 'pending': False, 'cache': {}}}


def _route(path, params):
    rules = {'account/status': set(), 'leagues': {'country', 'search', 'limit', 'cursor'},
             'teams': {'country', 'limit', 'cursor'}, 'standings': {'league', 'season'},
             'fixtures': {'league', 'season', 'date', 'team', 'from', 'to', 'live', 'limit', 'cursor'}}
    stats = isinstance(path, str) and re.fullmatch(r'fixtures/fx_[A-Za-z0-9]{1,64}/statistics', path)
    if not isinstance(path, str) or (path not in rules and not stats):
        raise KickoffError('Unsupported factual secondary-provider route')
    if not isinstance(params, dict) or set(params) - (set() if stats else rules[path]):
        raise KickoffError('Unsupported secondary-provider query')
    for key, value in params.items():
        if type(value) not in (str, int) or len(str(value)) > 150 or any(ord(c) < 32 for c in str(value)):
            raise KickoffError('Invalid secondary-provider query')
        if key in ('league', 'team') and not re.fullmatch(('lg' if key == 'league' else 'tm') + r'_[A-Za-z0-9]{1,64}', str(value)):
            raise KickoffError('Native KickoffAPI identity required; no foreign numeric IDs')
        if key == 'season' and (type(value) is not int or not 1900 <= value <= 2100):
            raise KickoffError('Explicit valid season required')
        if key in ('limit', 'cursor') and (type(value) is not int or not (1 <= value <= 2000 if key == 'limit' else 0 <= value <= 100000)):
            raise KickoffError('Unsafe pagination bound')
    if path == 'standings' and set(params) != {'league', 'season'}:
        raise KickoffError('Standings require the exact league and season')
    return 3600 if path == 'standings' else 86400 if path in ('teams', 'leagues') else 60 if path == 'fixtures' else 120 if stats else 0


class Client:
    def __init__(self, cfg, state, *, checkpoint, clock=None, opener=None):
        self.cfg = deepcopy(validate_settings(cfg))
        if not callable(checkpoint):
            raise KickoffError('Durable checkpoint acknowledgement required')
        self.state, self.checkpoint = state, checkpoint
        self._checkpoint_failed = False
        self.last_rate_observation = {}
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.opener = opener or build_opener(_NoRedirect())

    def _budget(self, now):
        try:
            book = self.state['kickoff_api']
            day = datetime.strptime(book['utc_date'], '%Y-%m-%d').date()
            if (type(book['version']) is not int or book['version'] != 1 or day.isoformat() != book['utc_date'] or type(book['pending']) is not bool or type(book['requests']) is not int or not 0 <= book['requests'] <= 100 or
                book['remaining'] is not None and (type(book['remaining']) is not int or not 0 <= book['remaining'] <= 100) or
                not isinstance(book['minute'], list) or len(book['minute']) > 30 or
                any(type(t) not in (float, int) or not math.isfinite(t) or t > now.timestamp() for t in book['minute']) or
                type(book['after']) not in (float, int) or not math.isfinite(book['after']) or book['after'] < 0 or
                not isinstance(book['cache'], dict) or len(book['cache']) > 16 or day > now.date()):
                raise ValueError()
            if 'month' in book:
                month = datetime.strptime(book['month'], '%Y-%m').strftime('%Y-%m')
                if month != book['month'] or month > now.strftime('%Y-%m'):
                    raise ValueError()
            if 'monthly_remaining' in book and ('month' not in book or
                type(book['monthly_remaining']) is not int or book['monthly_remaining'] < 0):
                raise ValueError()
            for key, entry in book['cache'].items():
                if (not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{64}', key) or not isinstance(entry, dict) or
                    type(entry.get('at')) not in (int, float) or not math.isfinite(entry['at']) or entry['at'] > now.timestamp()):
                    raise ValueError()
                result = entry['result']
                if (not isinstance(result, dict) or result.get('provider') != 'kickoffapi' or
                    result.get('public_use_enabled') is not False or result.get('required_attribution') != ATTRIBUTION or
                    not isinstance(result.get('payload'), dict) or len(json.dumps(result).encode()) > 128 * 1024):
                    raise ValueError()
            if day < now.date():
                # UTC rollover only; retain an authentication/access cooldown.
                book.update(utc_date=now.date().isoformat(), requests=0, remaining=None, minute=[])
                book.pop('verified_date', None)
            if book.get('month') != now.strftime('%Y-%m'):
                book.pop('monthly_remaining', None)
            return book
        except (KeyError, ValueError, TypeError, AttributeError):
            raise KickoffError('Secondary quota state missing/corrupt; no bootstrap or reset') from None

    def _save(self):
        try:
            if self.checkpoint(deepcopy(self.state)) is not True:
                raise ValueError()
        except Exception:
            self._checkpoint_failed = True
            raise KickoffError('Durable secondary checkpoint not acknowledged; requests blocked') from None

    def request(self, path, params=None, *, cached=True):
        if params is not None and not isinstance(params, dict):
            raise KickoffError('Unsupported secondary-provider query')
        params = {} if params is None else dict(params)
        ttl = _route(path, params)
        with _LOCK:
            validate_settings(self.cfg)
            now = utc(self.clock()); book = self._budget(now)
            if self._checkpoint_failed or book['pending']:
                raise KickoffError('Unresolved secondary checkpoint/attempt; no retry or reset')
            if self.cfg.get('verification_enabled') is not True:
                raise KickoffError('Secondary provider is standby; verification not enabled')
            if now.timestamp() < book['after']:
                raise KickoffError('Secondary-provider cooldown active; no retry or key switching')
            import hashlib
            cache_key = hashlib.sha256(json.dumps([path, params], sort_keys=True).encode()).hexdigest()
            hit = book['cache'].get(cache_key)
            if cached and ttl and isinstance(hit, dict) and type(hit.get('at')) in (int, float) and 0 <= now.timestamp() - hit['at'] < ttl:
                return deepcopy(hit['result'])
            if path != 'account/status' and book.get('verified_date') != now.date().isoformat():
                raise KickoffError('Verify the Free account allowance before factual requests')
            key = os.getenv('KICKOFF_API_KEY', '').strip()
            if not key or any(ord(c) < 33 or ord(c) > 126 for c in key):
                raise KickoffError('KICKOFF_API_KEY is not configured or invalid; no request sent')
            minute = [t for t in book['minute'] if now.timestamp() - t < 60]
            if book['requests'] >= self.cfg['daily_request_budget'] or book['remaining'] == 0 or book.get('monthly_remaining') == 0:
                raise KickoffError('Secondary daily allowance unavailable; no request sent')
            if len(minute) >= self.cfg['requests_per_minute']:
                raise KickoffError('Secondary per-minute allowance unavailable; wait, do not retry-loop')
            book['pending'] = True
            book['requests'] += 1
            if book.get('monthly_remaining') is not None: book['monthly_remaining'] -= 1
            if book['remaining'] is not None: book['remaining'] -= 1
            book['minute'] = minute + [now.timestamp()]
            self._save()  # MUST be durably acknowledged before even an uncertain physical attempt.
            request = Request(BASE + path + ('?' + urlencode(params) if params else ''),
                              headers={'x-api-key': key, 'Accept': 'application/json'})
            phase = 'transport'
            try:
                with self.opener.open(request, timeout=15) as response:
                    received = utc(self.clock())
                    book['minute'][-1] = received.timestamp()
                    phase = 'rate_headers'
                    headers = response.headers
                    for label, header in (('daily_limit', 'X-RateLimit-Daily-Limit'),
                        ('daily_remaining', 'X-RateLimit-Daily-Remaining'), ('daily_reset', 'X-RateLimit-Daily-Reset'),
                        ('minute_limit', 'X-RateLimit-Limit'), ('minute_remaining', 'X-RateLimit-Remaining'),
                        ('minute_reset', 'X-RateLimit-Reset')):
                        value = headers.get(header, '')
                        self.last_rate_observation[label] = int(value) if isinstance(value, str) and re.fullmatch(r'[0-9]{1,13}', value) else None
                    self.last_rate_observation['received_at'] = int(received.timestamp())
                    self.last_rate_observation['expected_daily_reset'] = int((now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp())
                    try:
                        self.last_rate_observation['server_date'] = int(utc(parsedate_to_datetime(headers['Date'])).timestamp())
                    except Exception:
                        self.last_rate_observation['server_date'] = None
                    limit = int(headers['X-RateLimit-Daily-Limit'])
                    remaining = int(headers['X-RateLimit-Daily-Remaining'])
                    reset = int(headers['X-RateLimit-Daily-Reset'])
                    minute_limit = int(headers['X-RateLimit-Limit'])
                    minute_remaining = int(headers['X-RateLimit-Remaining'])
                    minute_reset = int(headers['X-RateLimit-Reset'])
                    if not self.cfg['requests_per_minute'] <= minute_limit <= 600 or not 0 <= minute_remaining <= minute_limit or not received.timestamp() < minute_reset <= received.timestamp() + 61:
                        raise ValueError()
                    if minute_remaining == 0: book['after'] = max(book['after'], minute_reset)
                    expected = int((now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp())
                    stamp = parsedate_to_datetime(headers['Date'])
                    if limit != 100 or not 0 <= remaining <= limit or reset != expected or stamp.tzinfo is None or not -30 <= (utc(self.clock()) - stamp).total_seconds() <= 120:
                        raise ValueError()
                    book['requests'] = max(book['requests'], limit - remaining)
                    book['remaining'] = min(book['remaining'] if book['remaining'] is not None else remaining, remaining, 100 - book['requests'])
                    phase = 'response_envelope'
                    raw = response.read(MAX_BYTES + 1)
                    if len(raw) > MAX_BYTES: raise ValueError()
                    data = json.loads(raw)
                    if not isinstance(data, dict) or 'error' in data or 'errors' in data or not isinstance(data.get('meta'), dict) or not isinstance(data.get('data'), (list, dict)):
                        raise ValueError()
                    if path == 'account/status':
                        phase = 'account_usage'
                        usage = data['data']['usage']; daily = usage['daily']; monthly = usage['monthly']
                        if (type(daily['limit']) is not int or daily['limit'] != 100 or type(daily['used']) is not int or
                            not 0 <= daily['used'] <= 100 or any(type(monthly[k]) is not int or monthly[k] < 0 for k in ('used', 'limit')) or
                            monthly['limit'] <= 0 or monthly['used'] > monthly['limit']):
                            raise ValueError()
                        book['requests'] = max(book['requests'], daily['used'])
                        book['remaining'] = min(book['remaining'], 100 - daily['used'])
                        book['verified_date'] = now.date().isoformat()
                        reported = max(0, monthly['limit'] - max(monthly['used'], book['requests']))
                        book.update(month=now.strftime('%Y-%m'),
                                    monthly_remaining=min(book.get('monthly_remaining', reported), reported))
                        # Never retain the account id, email or arbitrary account fields.
                        data = {'data': {'daily': {k: daily[k] for k in ('used', 'limit')},
                                         'monthly': {k: monthly[k] for k in ('used', 'limit')}}, 'meta': {}}
                    result = {'provider': 'kickoffapi', 'fetched_at': stamp.isoformat(), 'public_use_enabled': False,
                              'required_attribution': deepcopy(ATTRIBUTION), 'payload': data}
                    if ttl and len(raw) <= 128 * 1024 and len(json.dumps(result).encode()) <= 128 * 1024:
                        if len(book['cache']) >= 16: book['cache'].pop(next(iter(book['cache'])))
                        book['cache'][cache_key] = {'at': now.timestamp(), 'result': deepcopy(result)}
                    book['pending'] = False
                    self._save()
                    return result
            except HTTPError as error:
                book['pending'] = False
                book.pop('verified_date', None)
                try: retry = max(60, min(86400, int(error.headers.get('Retry-After', '600'))))
                except (ValueError, TypeError, AttributeError): retry = 600
                if error.code in (401, 403): retry = max(21600, retry)
                ended = utc(self.clock()).timestamp()
                book['minute'][-1] = ended
                book['after'] = max(book['after'], ended + retry)
                if error.code == 429 and error.headers and error.headers.get('X-RateLimit-Daily-Remaining') == '0':
                    book['remaining'] = 0
                self._save()
                raise KickoffError('Secondary request rejected; response omitted, no automatic retry/failover') from None
            except KickoffError:
                raise
            except Exception:
                book['pending'] = False
                book.pop('verified_date', None)
                ended = utc(self.clock()).timestamp()
                book['minute'][-1] = ended
                book['after'] = max(book['after'], ended + 600)
                self._save()
                raise KickoffError(f'Secondary {phase} unverified; raw response omitted') from None
