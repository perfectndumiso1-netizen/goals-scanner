"""Current primary article photos, not stock searches or AI imagery.

Owner requested editorial publication. This records origin/context, NOT a claim
that the publisher granted a licence. No paywall, authentication or watermark
removal. Credentials are never sent to media hosts.
"""
import hashlib
import io
import ipaddress
import re
from pathlib import Path
import socket
from urllib.parse import urlsplit, urljoin
from urllib.request import Request, build_opener
from urllib.error import HTTPError
from facebook_post import _NoRedirect

# Exact publishers and established image CDNs; no arbitrary hosts from HTML.
MEDIA_ROOTS={'psl.co.za','orlandopiratesfc.com','kaizerchiefs.com','premierleague.com',
    'pulselive.com','arsenal.com','liverpoolfc.com','laliga.com','legaseriea.it',
    'bundesliga.com','ligue1.com','bbc.com','bbci.co.uk','skysports.com','365dm.com',
    'lfcimages.com','kc-media.co.za','res.cloudinary.com','cdn.bundesliga.com'}
MAX_BYTES=8*1024*1024


def media_url(value):
    try:
        p=urlsplit(value);host=(p.hostname or '').lower()
        if (p.scheme!='https' or p.username or p.password or p.port not in (None,443) or
            not any(host==r or host.endswith('.'+r) for r in MEDIA_ROOTS)):
            return None
        if re.search(r'(^|[/_.-])(logos?|placeholder|favicon|avatar|badge|crest|sprite|default-image)([/_.-]|$)',p.path,re.I):return None
        if re.search(r'(^|&)(token|auth|signature|x-amz-[^=]*|expires)=',p.query,re.I):return None
        if len(value)>2000 or any(ord(c)<32 for c in value):return None
        return value
    except (TypeError,ValueError,AttributeError):return None


def read(value):
    """Bounded public HTTPS only; all redirect destinations rechecked, no auth."""
    opener=build_opener(_NoRedirect())
    for _ in range(3):
        if not media_url(value):raise ValueError('Untrusted photo location')
        host=urlsplit(value).hostname
        addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(r[4][0]).is_global for r in addresses):
            raise ValueError('Non-public photo address')
        try:
            response=opener.open(Request(value,headers={'User-Agent':'Mr2OddsNews/1.0','Accept':'image/jpeg,image/png,image/webp'}),timeout=15)
        except HTTPError as error:
            if error.code not in (301,302,303,307,308):raise ValueError('Photo unavailable') from None
            value=urljoin(value,error.headers.get('Location',''));continue
        with response:
            if response.status!=200 or response.headers.get('Content-Type','').split(';')[0].lower() not in ('image/jpeg','image/png','image/webp'):
                raise ValueError('Photo response is not a supported image')
            raw=response.read(MAX_BYTES+1)
        if not 0<len(raw)<=MAX_BYTES:raise ValueError('Photo size bound')
        return raw,value
    raise ValueError('Photo redirect bound')


def acquire(story,destination,reader=None,budget=None):
    """Only article-declared primary imagery from THIS verified story; no old stock fallback."""
    from PIL import Image,ImageOps
    reader=reader or read
    budget=budget if budget is not None else {'remaining':4}
    candidates=story.get('image_candidates',[])
    for item in candidates[:2]:
        if budget['remaining']<=0:break
        if not isinstance(item,dict) or item.get('article_url')!=story['url'] or not media_url(item.get('url')):continue
        budget['remaining']-=1
        try:
            raw,final_url=reader(item['url'])
            if not media_url(final_url) or not 0<len(raw)<=MAX_BYTES:continue
            with Image.open(io.BytesIO(raw)) as original:
                w,h=original.size
                if original.format not in ('JPEG','PNG','WEBP') or getattr(original,'is_animated',False) or w*h>24_000_000 or min(w,h)<360 or max(w,h)<640 or not .4<=w/h<=3:continue
                original.load()
                photo=ImageOps.exif_transpose(original).convert('RGB')
                # Preserve the entire image including any visible credits/watermarks.
                photo.thumbnail((2400,2400))
                target=Path(destination);target.parent.mkdir(parents=True,exist_ok=True)
                photo.save(target,'JPEG',quality=94)
            if target.stat().st_size>MAX_BYTES:target.unlink();continue
            return {'article_url':story['url'],'image_url':item['url'],'final_url':final_url,
                    'article_published_at':story['published_at'],'selection':'article-primary-image',
                    'rights_status':'owner_requested_editorial_use_licence_not_verified',
                    'original_sha256':hashlib.sha256(raw).hexdigest(),
                    'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}
        except Exception:
            continue  # No raw URLs, responses or exceptions in logs; no repeated download.
    return None
