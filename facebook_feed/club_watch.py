"""Daily factual API club-form list, independent of upcoming app fixtures."""
from .form_api import build


def is_post(post):
    return post.get('kind')=='editorial' and post.get('topic','').startswith('clubwatch:') and post.get('graphic',{}).get('kind')=='club-watch' and bool(post.get('snapshot'))
