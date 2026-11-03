"""Reviewed prose for specific owner-selected stories, re-corroborated on every fetch.

This is not a headline-only fallback. Every supporting excerpt must still occur
in the freshly verified primary article; changed/unavailable evidence fails closed.
"""
import json
from pathlib import Path
import re
import unicodedata

REGISTRY=Path(__file__).resolve().parents[1]/'config/football-news-editorial.json'


def normalize(value):
    value=unicodedata.normalize('NFKC',value).casefold()
    return ' '.join(value.translate(str.maketrans({'’':"'",'‘':"'",'“':'"','”':'"','\u00a0':' '})).split())


def reviewed(url,body):
    data=json.loads(REGISTRY.read_text())
    if data.get('version')!=1 or not isinstance(data.get('entries'),list):raise ValueError('Invalid editorial registry')
    rows=[r for r in data['entries'] if r.get('url')==url]
    if not rows:return None
    if len(rows)!=1:raise ValueError('Duplicate editorial story')
    row=rows[0];paragraph=row.get('paragraph');support=row.get('support')
    if (not isinstance(paragraph,str) or not 30<=len(paragraph.split())<=85 or '\n' in paragraph or
        re.search(r'https?://|www\.|according to',paragraph,re.I) or
        not isinstance(support,list) or not 3<=len(support)<=12 or
        any(not isinstance(s,str) or not 4<=len(s)<=160 for s in support)):
        raise ValueError('Invalid reviewed paragraph/evidence')
    text=normalize(body)
    missing=[i for i,s in enumerate(support) if normalize(s) not in text]
    if missing:return {'paragraph':'','support_verified':False,'missing_support_indexes':missing}
    return {'paragraph':paragraph,'support_verified':True,'support':support,'short_url':row.get('short_url')}
