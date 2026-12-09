"""Bounded official-site reader; article evidence, not Google/RSS headlines alone."""
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
import json
import hashlib
import re
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, build_opener
from urllib.error import HTTPError

from facebook_post import _NoRedirect

LEAGUES = {'epl':'Premier League', 'laliga':'LaLiga', 'seriea':'Serie A',
           'bundesliga':'Bundesliga', 'ligue1':'Ligue 1', 'psl':'PSL'}
# Exact official domains. A source name, Google wrapper or self-claimed publisher
# is never enough. No user-provided hosts, ports, credentials or redirect proxies.
HOSTS = {'psl.co.za','orlandopiratesfc.com','kaizerchiefs.com','premierleague.com',
         'arsenal.com','liverpoolfc.com','laliga.com','legaseriea.it','bundesliga.com','ligue1.com','bbc.com','skysports.com'}
UNCERTAIN = re.compile(r'\b(rumou?rs?|reportedly|could|might|allegedly|betting|odds|sponsored|giveaway|predicted)\b', re.I)
TOPICS = [('interview',r'\b(interview|press conference|pre-match conference)\b'),('transfer',r'\b(signs?|signed|signing|contract|transfer)\b'),
          ('team',r'\b(injury|injured|fitness|squad|team news|ruled out)\b'),
          ('manager',r'\b(appoints?|appointed|appointment|manager|coach)\b'),
          ('reaction',r'\b(reaction|reacts?|reflects?|verdict|press conference|warns?|says|said|insists?|comments?)\b'),
          ('match',r'\b(win|wins|won|draw|defeat|victory|report|result|goals?|spoils|triumph|beaten|thrashed)\b')]


def clean(value):
    return ' '.join(unescape(re.sub(r'<[^>]+>', ' ', str(value or ''))).split())


def url(value, source):
    try:
        parsed = urlsplit(value); expected = urlsplit(source['url'])
        host = (parsed.hostname or '').lower().removeprefix('www.')
        if (parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port or
            parsed.query or parsed.fragment or host not in HOSTS or
            host != (expected.hostname or '').lower().removeprefix('www.')):
            return None
        return urlunsplit(('https', parsed.netloc.lower(), parsed.path or '/', '', ''))
    except (ValueError, TypeError):
        return None


def fetch(target, source):
    """Only bounded same-official-host redirects; no retries/cookies/API keys."""
    if not url(target, source):
        raise ValueError('Untrusted news URL')
    opener=build_opener(_NoRedirect())
    for _ in range(3):
        request = Request(target, headers={'User-Agent':'Mr2OddsNews/1.0', 'Accept':'text/html'})
        try:response=opener.open(request,timeout=10)
        except HTTPError as error:
            if error.code not in (301,302,303,307,308):raise ValueError('Official news unavailable') from None
            next_url=urljoin(target,error.headers.get('Location',''))
            if not url(next_url,source):raise ValueError('Untrusted news redirect') from None
            target=next_url;continue
        with response:
            if response.status != 200 or 'text/html' not in response.headers.get('Content-Type','').lower():
                raise ValueError('News response not HTML')
            raw=response.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:raise ValueError('News response too large')
        return raw.decode('utf-8',errors='replace')
    raise ValueError('Too many official-site redirects')


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.links=[]; self.content_links=[]; self.structured=[]; self.meta={}; self.script=None; self.parts=[]; self.article=0; self.body=[]; self.nav=0; self.canonical=None; self.excluded=0; self.div_depth=0; self.body_divs=[]
        self.paragraph_parts=None;self.paragraphs=[];self.block_parts=[];self.text_blocks=[]
        self.feed(text)
    def flush_block(self):
        value=clean(' '.join(self.block_parts))
        if value and len(self.text_blocks)<250:self.text_blocks.append(value)
        self.block_parts=[]
    def handle_starttag(self, tag, attrs):
        if tag in ('div','p','section','h1','h2','h3','h4','nav'):self.flush_block()
        a=dict(attrs)
        if tag in ('script','style'):self.excluded+=1
        if tag=='div':
            self.div_depth+=1
            if (a.get('itemprop')=='articleBody' or set(a.get('class','').split()) &
                {'entry-content','post-content','et_pb_post_content','elementor-widget-theme-post-content','article-body'}):
                self.body_divs.append(self.div_depth)
        if tag in ('article','main'):self.article+=1
        if tag=='p' and (self.article or self.body_divs) and not self.nav and not self.excluded:self.paragraph_parts=[]
        if tag=='nav':self.nav+=1
        if tag=='link' and a.get('rel','').lower()=='canonical':self.canonical=a.get('href')
        if tag=='a' and not self.nav and a.get('href'):
            self.links.append(a['href'])
            if self.article or self.body_divs:self.content_links.append(a['href'])
        if tag=='meta':self.meta[a.get('property') or a.get('name')]=a.get('content','')
        if tag=='script' and a.get('type','').lower()=='application/ld+json':
            self.script=True;self.parts=[]
    def handle_data(self, data):
        if self.script:self.parts.append(data)
        elif (self.article or self.body_divs) and not self.nav and not self.excluded:
            self.body.append(data);self.block_parts.append(data)
            if self.paragraph_parts is not None:self.paragraph_parts.append(data)
    def handle_endtag(self, tag):
        if tag in ('div','p','section','h1','h2','h3','h4','main','article','nav'):self.flush_block()
        if tag=='p' and self.paragraph_parts is not None:
            if len(self.paragraphs)<100:self.paragraphs.append(clean(' '.join(self.paragraph_parts)))
            self.paragraph_parts=None
        if tag in ('script','style'):self.excluded=max(0,self.excluded-1)
        if tag=='div':
            self.body_divs=[d for d in self.body_divs if d<self.div_depth]
            self.div_depth=max(0,self.div_depth-1)
        if tag in ('article','main'):self.article=max(0,self.article-1)
        if tag=='nav':self.nav=max(0,self.nav-1)
        if tag=='script' and self.script:
            try:self.structured.append(json.loads(''.join(self.parts)))
            except (ValueError,TypeError):pass
            self.script=None;self.parts=[]


def nodes(value, depth=0):
    if depth>8:return
    if isinstance(value, list):
        for item in value[:100]:yield from nodes(item,depth+1)
    elif isinstance(value, dict):
        yield value
        for key in ('@graph','mainEntity','itemListElement','item'):
            if key in value:yield from nodes(value[key],depth+1)



def equivalent(a,b,source):
    a=url(a,source);b=url(b,source)
    if not a or not b:return False
    a=urlsplit(a);b=urlsplit(b)
    def path(value):
        value=value.path.rstrip('/')
        # Liverpool's legacy /news links declare /en/news canonicals.
        if source['id']=='liverpool' and value.startswith('/en/news/'):value=value[3:]
        return value
    return (a.hostname.removeprefix('www.'),path(a))==(b.hostname.removeprefix('www.'),path(b))


def evidence_nodes(page):
    yield from nodes(page.structured)
    # Independently useful semantic article metadata; no search snippets,
    # descriptions, modified dates, arbitrary divs or guessed time zones.
    if page.meta.get('og:type')=='article' and page.canonical:
        yield {'@type':'Article','url':page.canonical,'headline':page.meta.get('og:title'),
               'datePublished':page.meta.get('article:published_time') or page.meta.get('datePublished'),
               'articleBody':' '.join(page.body),'_body_from_page':True}


def article_body(obj,page):
    body=obj.get('articleBody') if isinstance(obj.get('articleBody'),str) else ''
    return max(clean(body),clean(' '.join(page.body)),key=len)


def observations(text):
    page=Page(text);result=[]
    for obj in evidence_nodes(page):
        kind=obj.get('@type',[])
        if not any(k in str(kind) for k in ('Article',)):continue
        canonical=obj.get('url') or obj.get('mainEntityOfPage')
        if isinstance(canonical,dict):canonical=canonical.get('@id') or canonical.get('url')
        result.append({'type':clean(kind)[:40],'published_at':clean(obj.get('datePublished'))[:40],
                       'canonical':clean(canonical)[:220],
                       'headline':clean(obj.get('headline'))[:150],
                       'body_chars':len(article_body(obj,page))})
        if len(result)==2:break
    return result


def primary_images(obj,page,canonical):
    """Use only this article's declared primary image, never related-story thumbnails."""
    from .photos import media_url
    result=[]
    values=obj.get('image',[])
    values=values if isinstance(values,list) else [values]
    values=values[:4]+[page.meta.get('og:image'),page.meta.get('twitter:image')]
    for value in values:
        if isinstance(value,dict):value=value.get('url') or value.get('contentUrl')
        if not isinstance(value,str):continue
        value=media_url(urljoin(canonical,value))
        if value and value not in [r['url'] for r in result]:result.append({'url':value,'article_url':canonical})
    return result[:2]


def context_sentence(obj,headline,page=None):
    # A short, source-supported detail, not an invented summary or quotation.
    # Prefer explicit articleBody, otherwise actual article/main paragraphs;
    # never metadata descriptions, nav or arbitrary main-page text. Max 40 words.
    body=clean(obj.get('articleBody'))
    if not body and page:body=' '.join(page.paragraphs[:20])
    words=set(re.findall(r'[a-z]{4,}',headline.lower()))
    for sentence in re.split(r'(?<=[.!?])\s+',body)[:8]:
        if not 50<=len(sentence)<=280 or len(sentence.split())>40:continue
        if sentence.casefold().rstrip('.!?')==headline.casefold().rstrip('.!?'):continue
        if re.search(r'https?://|www\.|according to|subscribe|newsletter|read more|copyright|all rights reserved',sentence,re.I):continue
        if len(words & set(re.findall(r'[a-z]{4,}',sentence.lower())))<min(3,len(words)):continue
        return sentence
    return ''


def news_paragraph(obj,headline,page):
    """A full, bounded paragraph of source-supported detail, never headline filler.

    Keep whole sentences and source order. The lead must be grounded in the
    verified headline; follow-up sentences must share its subjects or be an
    immediate pronoun continuation in the same paragraph. No invented prose.
    """
    explicit=obj.get('articleBody') if not obj.get('_body_from_page') else None
    blocks=[]
    if isinstance(explicit,str) and clean(explicit):
        if re.search(r'<(?:p|div|section)\b',explicit,re.I):
            blocks=Page('<article>'+explicit+'</article>').text_blocks
        else:blocks=[clean(explicit)]
    if not blocks:blocks=[p for p in page.text_blocks if p]
    # Some publishers use custom rich-text elements instead of HTML <p>.
    # The article/main body is already independently verified, not a snippet.
    if not blocks:blocks=[clean(' '.join(page.body))]
    words=set(re.findall(r'[a-z]{4,}',headline.lower()))-{'with','this','that','from','says','said','news','after'}
    selected=[];count=0;lead=False;prior=False
    banned=re.compile(r'https?://|www\.|according to|subscribe|newsletter|read more|copyright|all rights reserved|cookies?|privacy|external content|allow .*content|recommended editorial|watch:|related (news|videos)|advertisement|getty|imago|latest .*deals|stream .*games|stream .*live|sign up|subscription|sponsored',re.I)
    for block in blocks[:100]:
        if re.match(r'^(Related (news|videos)|About the (clubs|players))\b',block,re.I):break
        for sentence in re.split(r'(?<=[.!?])\s+',block)[:100]:
            sentence=sentence.strip()
            # Do not lift arbitrary page furniture or incomplete sentence fragments.
            if not 35<=len(sentence)<=600 or not re.search(r'[.!?][”\"\']?$',sentence):continue
            if '?' in sentence:prior=False;continue
            if banned.search(sentence):continue
            if sentence.casefold().rstrip('.!?')==headline.casefold().rstrip('.!?'):continue
            tokens=set(re.findall(r'[a-z]{4,}',sentence.lower()))
            overlap=len(words & tokens)
            if not lead:
                if overlap<min(3,len(words)) or not re.search(r'\b(is|are|was|were|has|have|had|says|said|will|confirm|confirms|confirmed|signs|signed|announces|announced|appoints|appointed)\b',sentence,re.I):continue
            elif overlap<min(2,len(words)) and not (prior and re.match(r'(He|His|She|Her|They|Their|The club|The team|The manager|Talks)\b',sentence)):
                prior=False;continue
            size=len(sentence.split())
            if count+size>85:
                if lead:break
                continue
            if sentence.casefold() in {s.casefold() for s in selected}:continue
            selected.append(sentence);count+=size;lead=True;prior=True
            if count>=55 or len(selected)>=3:break
        if count>=55 or len(selected)>=3:break
    return ' '.join(selected) if count>=30 else ''


def verify(text, target, source, now, max_age=12):
    if source.get('league') not in LEAGUES or not url(target,source):return None
    page=Page(text)
    for obj in evidence_nodes(page):
        types=obj.get('@type',[]);types=[types] if isinstance(types,str) else types
        if not isinstance(types,list) or not any(t in ('NewsArticle','SportsArticle','Article') for t in types):continue
        canonical=obj.get('url') or obj.get('mainEntityOfPage')
        if isinstance(canonical,dict):canonical=canonical.get('@id') or canonical.get('url')
        if isinstance(canonical,str):canonical=urljoin(target,canonical)
        if isinstance(canonical,str) and urlsplit(canonical).fragment in ('webpage','article'):
            canonical=canonical.rsplit('#',1)[0]
        if not isinstance(canonical,str) or not equivalent(canonical,target,source):continue
        if page.canonical and not equivalent(page.canonical,target,source):continue
        if page.meta.get('og:url') and not equivalent(page.meta['og:url'],target,source):continue
        try:
            stamp=datetime.fromisoformat(obj['datePublished'].replace('Z','+00:00'))
            if stamp.tzinfo is None or not -timedelta(minutes=2)<=now-stamp<=timedelta(hours=max_age):continue
        except (KeyError,AttributeError,TypeError,ValueError):continue
        if not isinstance(obj.get('headline'),str):continue
        headline=clean(obj.get('headline'))
        body=article_body(obj,page)
        # A metadata description/Google snippet is not enough to verify a story.
        if not 10<=len(headline)<=150 or len(headline.split())>22 or len(body)<max(120,len(headline)+80):continue
        uncertain=bool(UNCERTAIN.search(headline) or re.search(r'\b(gossip|linked|transfer interest)\b',headline,re.I))
        rumour=(uncertain and source.get('allow_rumours') is True and (source['id'],(urlsplit(source['url']).hostname or '').removeprefix('www.')) in (('bbc','bbc.com'),('sky','skysports.com')) and bool(re.search(r'\b(transfer|gossip|sign|signing|linked|interest)\b',headline,re.I)))
        if (uncertain and not rumour) or re.search(r"\b(women|academy|youth|esports|under[- ]?\d+|u[- ]?(?:18|19|21|23))\b",headline,re.I):continue
        if source.get('required_context') and not re.search(source['required_context'],headline+' '+body,re.I):continue
        if rumour and re.search(r'\b(betting|odds|sponsored|giveaway)\b',headline,re.I):continue
        topic='rumour' if rumour else next((name for name,pattern in TOPICS if re.search(pattern,headline,re.I)),None)
        if not topic and re.search(r'\b(press conference|pre-match conference|interview)\b',body,re.I):topic='interview'
        if not topic:continue
        words={w.lower() for w in re.findall(r'[A-Za-z]{4,}',headline)}
        if len(words & set(re.findall(r'[a-z]{4,}',body.lower())))<min(3,len(words)):continue
        # Quoted headline fragments must actually appear in the source body.
        quotes=re.findall(r'[“\"]([^”\"]{8,})[”\"]',headline)
        if any(q.casefold() not in body.casefold() for q in quotes):continue
        from .editorial import reviewed
        review=reviewed(url(canonical,source),body)
        return {'url':url(canonical,source),'source_id':source['id'],'source':source['name'],
                'league':source['league'],'headline':headline,'published_at':stamp.isoformat(),
                'verified_at':now.isoformat(),'topic':topic,'content_sha256':hashlib.sha256(text.encode()).hexdigest(),
                'image_candidates':primary_images(obj,page,url(canonical,source)),
                'context':context_sentence(obj,headline,page),
                'paragraph':review['paragraph'] if review is not None else news_paragraph(obj,headline,page),
                'editorial_review':review}
    return None


def collect(config, now, reader=fetch):
    stories=[]; diagnostics=[]; reads=0; extras=[]
    def read_article(target,source):
        html=reader(target,source)
        story=verify(html,target,source,now,config['max_age_hours'])
        if story and config.get('daily_news') and story['topic'] not in config['allowed_topics']:story=None
        if story:stories.append(story)
        diagnostics.append({'source':source['id'],'status':'verified' if story else 'no_verified_article',
                            'candidate_url':target,'article_metadata':observations(html)})
    # One league source each before additional club sources. Rotate non-PSL
    # order daily so a global read cap never permanently starves a league.
    others=[k for k in LEAGUES if k!='psl']; shift=now.date().toordinal()%len(others)
    order=['psl']+others[shift:]+others[:shift]; ranked=[]
    for league in order:
        group=[s for s in config['sources'] if s['league']==league]
        if group:ranked.append(group[now.date().toordinal()%len(group)])
    ranked += [s for s in config['sources'] if s not in ranked]
    for source in ranked:
        try:
            listing=Page(reader(source['url'],source)); links=[]
            for link in listing.content_links+listing.links:
                target=url(urljoin(source['url'],link),source)
                if (target and urlsplit(target).path.startswith(source['article_prefix']) and
                    target.rstrip('/')!=source['url'].rstrip('/') and target not in links):
                    slug=urlsplit(target).path.rstrip('/').rsplit('/',1)[-1]
                    if re.search(r'calendar-import|membership|hospitality|newsletter|cookie|privacy',slug,re.I):continue
                    if (slug.isdecimal() and len(slug)>=4) or (len(slug)>=10 and '-' in slug) or (source['id']=='bbc' and re.fullmatch(r'[a-z0-9]{10,16}',slug)):links.append(target)
            # Fair first candidate per source; a second candidate may use spare
            # budget below. Never retry a failed access or exceed the shared cap.
            if links and reads<config['max_article_reads']:
                reads+=1
                read_article(links[0],source)
                if len(links)>1:extras.append((source,links[1]))
            else:diagnostics.append({'source':source['id'],'status':'no_article_admitted'})
        except Exception:
            diagnostics.append({'source':source['id'],'status':'source_unavailable'})
    # A fair first read per site precedes a second candidate; share the SAME hard cap.
    # Prioritise bounded credible reporting over an old pinned official-site article.
    for source,target in sorted(extras,key=lambda pair:pair[0]['id'] not in ('bbc','sky')):
        if reads>=config['max_article_reads']:break
        reads+=1
        try:read_article(target,source)
        except Exception:diagnostics.append({'source':source['id'],'status':'source_unavailable'})
    stories.sort(key=lambda s:(datetime.fromisoformat(s['published_at']).timestamp(),s['league']=='psl'),reverse=True)
    return stories,diagnostics
