"""Single informative paragraph, not a headline/question or fabricated padding."""
import pytest
from football_news import sources,engine,photos
from test_football_news import article,SOURCE,URL,NOW,ledger

TITLE='Example United confirm new manager appointment'
LEAD='Example United have confirmed a new manager appointment, with the incoming coach set to take charge of first-team training on Tuesday.'
DETAIL='The club has agreed a two-year contract with the new manager and will introduce him to supporters at the training ground later this week.'
BODY=LEAD+' '+DETAIL


def verified(html=None):return sources.verify(html or article(headline=TITLE,articleBody=BODY),URL,SOURCE,NOW)


def test_caption_is_full_paragraph_with_details_not_headline_question_or_hashtag_footer():
    s=verified();text=engine.caption(s)
    assert text==BODY and 30<=len(text.split())<=85
    assert '\n' not in text and '?' not in text and '#' not in text
    assert 'two-year contract' in text and 'Tuesday' in text
    assert not text.startswith(TITLE) and not any(w in text for w in ('https://','According to','Full story:'))


def test_custom_publisher_divs_keep_lead_separate_from_photo_credits_and_related_furniture():
    html=article(headline=TITLE,articleBody='')
    html+='<main><div>Example United manager appointment photograph. © IMAGO / Example.</div>'
    html+='<div>'+LEAD+'</div><div>'+DETAIL+'</div>'
    html+='<div>Related news</div><div>Other United have signed a player in an unrelated story.</div></main>'
    s=verified(html)
    assert s and s['paragraph']==BODY
    assert 'IMAGO' not in engine.caption(s) and 'unrelated' not in engine.caption(s)


def test_no_metadata_summary_as_substitute_for_missing_article_details():
    html=article(headline=TITLE,articleBody=TITLE+' This is a repeated headline. '*6)
    html+='<meta name="description" content="'+BODY+'">'
    s=verified(html)
    assert s and not s['paragraph']
    with pytest.raises(ValueError,match='full source-supported'):engine.caption(s)


def test_headline_only_story_skipped_before_photo_acquisition(tmp_path,monkeypatch):
    s=verified();s['paragraph']=''
    monkeypatch.setattr(photos,'acquire',lambda *a,**k:pytest.fail('No photo download for headline-only caption'))
    post,_=engine.prepare([s],ledger(),{'posts':[]},NOW,engine.config(),tmp_path,'preview')
    assert post is None and not (tmp_path/'plan.json').exists()


def test_rumour_label_stays_with_the_same_paragraph_without_a_claim_of_confirmation():
    s=dict(verified(),topic='rumour',paragraph='Example United are reportedly considering a new manager appointment, but no agreement has been announced by the club. Discussions remain unconfirmed and the current manager continues to lead the team in training this week.')
    text=engine.caption(s)
    assert text.startswith('TRANSFER RUMOUR — UNCONFIRMED: ') and '\n' not in text
    assert 'no agreement has been announced' in text and 'What do you' not in text


def test_paragraph_does_not_repeat_sentences_or_exceed_bounded_extract():
    s=verified(article(headline=TITLE,articleBody=BODY+' '+BODY+' '+BODY))
    text=engine.caption(s)
    assert text.count(LEAD)==1 and text.count(DETAIL)==1 and len(text.split())<=85


def test_structured_html_keeps_adverts_out_of_a_following_supported_sentence():
    html='<p>'+LEAD+'</p><div>Latest sports deals or stream live games with no contract.</div><p>'+DETAIL+'</p>'
    s=verified(article(headline=TITLE,articleBody=html))
    assert s['paragraph']==BODY and 'stream' not in engine.caption(s)


def test_inline_advert_and_quote_are_not_republished_together():
    body=LEAD+' '+DETAIL+' Latest sports deals or stream PL games with no contract. '
    s=verified(article(headline=TITLE,articleBody=body))
    assert s['paragraph']==BODY and 'deals' not in engine.caption(s)
