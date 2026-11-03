"""Optional genuine short source URLs; no keys, paid accounts or fake truncation."""
import json
import re
from urllib.parse import urlencode,urljoin
from urllib.request import Request,build_opener
from urllib.error import HTTPError
from facebook_post import _NoRedirect

SHORT=re.compile(r'https://is\.gd/[A-Za-z0-9_]{1,30}')


def verify(short_url,article_url,opener=None):
    """Inspect just the shortener redirect, without following it or sending credentials."""
    if not isinstance(short_url,str) or not SHORT.fullmatch(short_url):raise ValueError('Untrusted short link')
    opener=opener or build_opener(_NoRedirect())
    try:
        response=opener.open(Request(short_url,headers={'User-Agent':'Mr2OddsNews/1.0'}),timeout=15)
    except HTTPError as error:
        if error.code not in (301,302,303,307,308):raise ValueError('Short-link redirect unavailable') from None
        destination=urljoin(short_url,error.headers.get('Location',''))
        if destination!=article_url:raise ValueError('Short link does not resolve to this exact article')
        return True
    else:
        response.close()
        raise ValueError('Short link did not return a direct article redirect')


def obtain(article_url,state,now,opener=None,preferred=None):
    from .sources import HOSTS
    from urllib.parse import urlsplit
    p=urlsplit(article_url)
    if p.scheme!='https' or p.username or p.password or p.port or p.query or p.fragment or (p.hostname or '').removeprefix('www.') not in HOSTS:
        raise ValueError('Unapproved source link destination')
    opener=opener or build_opener(_NoRedirect())
    registry=state.setdefault('news_source_links',{})
    cached=registry.get(article_url)
    if cached:
        if cached.get('article_url')!=article_url:raise ValueError('Corrupt cached source link')
        verify(cached.get('short_url'),article_url,opener)
        return dict(cached,verified_at=now.isoformat())
    if preferred:
        verify(preferred,article_url,opener)
        result={'article_url':article_url,'short_url':preferred,'provider':'is.gd','verified_at':now.isoformat()}
        registry[article_url]=result
        return result
    # One creation request, no retries or alternate service on restriction/error.
    request=Request('https://is.gd/create.php?'+urlencode({'format':'json','url':article_url}),
                    headers={'User-Agent':'Mr2OddsNews/1.0','Accept':'application/json'})
    try:
        with opener.open(request,timeout=20) as response:
            if response.status!=200:raise ValueError()
            raw=response.read(16385)
            if len(raw)>16384:raise ValueError()
            value=json.loads(raw)
        short=value['shorturl']
        if value.get('errorcode') or not isinstance(short,str) or not SHORT.fullmatch(short):raise ValueError()
    except Exception:raise ValueError('Source link unavailable; no long-link substitution or shortener retry') from None
    verify(short,article_url,opener)
    result={'article_url':article_url,'short_url':short,'provider':'is.gd','verified_at':now.isoformat()}
    registry[article_url]=result
    return result
