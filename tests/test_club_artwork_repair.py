"""Targeted crest/standing regressions. No network, provider keys or publishing."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path

from PIL import Image, ImageDraw
import pytest

import club_crests as clubs
import crest_sources as sources
import reel_insights as ri
import shortlist_reel as reel


def png(size=(80, 100), color='red'):
    output = io.BytesIO()
    Image.new('RGBA', size, color).save(output, format='PNG')
    return output.getvalue()


class Opener:
    def __init__(self, raw=None):
        self.raw = png() if raw is None else raw
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request, timeout))
        return io.BytesIO(self.raw)


SPEC = {'home': 'Ulinzi Stars', 'away': 'Mathare United', 'country': 'Kenya', 'kickoff': '2026-11-02 15:00'}
FIXTURE = {**SPEC, 'id': 'published-id', 'date': '2026-11-02', 'div': 'LS:kenya/premier-league',
           'badges': {'home': 'enet/164926.png', 'away': 'enet/164923.png'},
           'fixture_badges': {'home': 'enet/164926.png', 'away': 'enet/164923.png'}}


@pytest.mark.parametrize('rel', ['https://evil.test/a.png', '//evil.test/x.png', '../x.png', 'enet/../1.png',
                                'enet/1.png?key=secret', 'enet/1.svg', '1', 'team/1.png', None, 123])
def test_public_crest_never_guesses_ids_or_loads_arbitrary_urls(tmp_path, rel):
    opener = Opener()
    assert sources.fetch(rel, tmp_path, opener=opener) is None
    assert opener.calls == []


def test_public_crest_is_bounded_png_only_cached_without_credentials(tmp_path):
    opener = Opener()
    assert sources.fetch('enet/164926.png', tmp_path, opener=opener).size == (80, 100)
    assert sources.fetch('enet/164926.png', tmp_path, opener=opener).size == (80, 100)
    assert len(opener.calls) == 1
    request, timeout = opener.calls[0]
    assert request.full_url == sources.BASE + 'enet/164926.png' and timeout == 4
    assert set(k.lower() for k in request.headers) == {'accept', 'user-agent'}


@pytest.mark.parametrize('raw', [b'<html>' * 300, b'not png' * 40, png((1025, 1)),
                               png() + b'x' * (512 * 1024), png(color=(0, 0, 0, 0))])
def test_bad_cdn_responses_are_not_club_badges_or_retried_for_each_card(tmp_path, raw):
    opener = Opener(raw)
    assert sources.fetch('enet/164926.png', tmp_path, opener=opener) is None
    assert sources.fetch('enet/164926.png', tmp_path, opener=opener) is None
    assert len(opener.calls) == 1


def test_invalid_cached_png_is_replaced_and_symlinks_are_refused(tmp_path):
    key = hashlib.sha256(b'enet/164926.png').hexdigest()
    cached = tmp_path / (key + '.png')
    cached.write_bytes(b'not a PNG')
    opener = Opener()
    assert sources.fetch('enet/164926.png', tmp_path, opener=opener) is not None
    cached.unlink()
    target = tmp_path / 'unrelated.png'
    target.write_bytes(png(color='blue'))
    cached.symlink_to(target)
    assert sources.fetch('enet/164926.png', tmp_path, opener=opener) is None
    assert target.read_bytes() == png(color='blue')
    assert len(opener.calls) == 1


def test_network_failure_is_optional_and_does_not_install_redirect_handler(tmp_path, monkeypatch):
    handlers = []
    def build(*args):
        handlers.extend(args)
        class Fail:
            def open(self, *args, **kwargs):
                raise OSError('unavailable')
        return Fail()
    monkeypatch.setattr(sources, 'build_opener', build)
    assert sources.fetch('enet/164926.png', tmp_path) is None
    assert len(handlers) == 1 and isinstance(handlers[0], sources._NoRedirect)


def test_fixture_artwork_requires_both_teams_country_and_kickoff(tmp_path):
    assert sources.fixture_for(SPEC, [FIXTURE]) == FIXTURE
    assert sources.fixture_for({**SPEC, 'kickoff': '2026-11-02T13:00:00Z'}, [FIXTURE]) == FIXTURE
    assert sources.fixture_for(SPEC, [FIXTURE, FIXTURE]) is None
    for change in ({'country': 'Brazil'}, {'away': 'Another United'}, {'home': SPEC['away'], 'away': SPEC['home']},
                   {'kickoff': '2026-11-03 15:00'}, {'kickoff': '2026-11-02 15:06'}, {'kickoff': None}):
        opener = Opener()
        assert sources.prepare([{**SPEC, **change}], [FIXTURE], tmp_path, opener=opener) == {}
        assert opener.calls == []


def test_four_image_package_downloads_each_missing_club_once_and_scopes_all_renderers(tmp_path):
    from facebook_feed import comparison_graphic, h2h_graphic, recent_results_graphic
    import facebook_cover
    opener = Opener()
    before = deepcopy(SPEC)
    prepared = sources.prepare([SPEC] * 4, [FIXTURE], tmp_path, opener=opener)
    assert len(opener.calls) == 2 and len(prepared) == 2 and SPEC == before
    assert clubs.read(SPEC['home'], SPEC['country']) is None
    with clubs.using_prepared(prepared):
        assert clubs.read(SPEC['home'], SPEC['country']) is not None
        assert clubs.read(SPEC['home'], 'Brazil') is None
        for module in (comparison_graphic, h2h_graphic, recent_results_graphic):
            canvas = Image.new('RGBA', (200, 200))
            assert module.paste(canvas, SPEC['home'], SPEC['country'], (100, 100), 70)
            assert canvas.getbbox()
        picks = [{**SPEC, 'odds': 1.3}]
        assert facebook_cover.render_matches(picks, tmp_path / 'cover.jpg').is_file()
    assert clubs.read(SPEC['home'], SPEC['country']) is None


def test_offline_registered_clubs_do_not_spend_public_requests(tmp_path):
    spec = {**SPEC, 'home': 'Newcastle', 'away': 'Everton', 'country': 'England'}
    opener = Opener()
    assert sources.prepare([spec], [{**FIXTURE, **spec}], tmp_path, opener=opener) == {}
    assert opener.calls == []


def test_video_uses_registered_crest_and_overwrites_old_slide_badge(tmp_path, monkeypatch):
    dest, brand = tmp_path / 'h1.png', tmp_path / 'brand.png'
    dest.write_bytes(png(color='blue')); brand.write_bytes(png(color='green'))
    monkeypatch.setattr(sources, 'fetch', lambda *args, **kwargs: pytest.fail('offline club must not fetch'))
    assert reel.fetch_badge(None, dest, brand, name='Arsenal', country='England') == dest
    crest = clubs.read('Arsenal', 'England')
    expected = Image.new('RGBA', (256, 256))
    expected.alpha_composite(crest, ((256-crest.width)//2, (256-crest.height)//2))
    assert Image.open(dest).convert('RGBA').tobytes() == expected.tobytes()


def test_video_failed_badge_never_copies_app_logo_or_previous_match(tmp_path, monkeypatch):
    dest, brand = tmp_path / 'h1.png', tmp_path / 'brand.png'
    dest.write_bytes(png(color='blue')); brand.write_bytes(png(color='green'))
    monkeypatch.setattr(sources, 'fetch', lambda *args, **kwargs: None)
    assert reel.fetch_badge('enet/1.png', dest, brand) == dest
    assert Image.open(dest).convert('RGBA').getbbox() is None


@pytest.mark.parametrize('pick', [
    {**SPEC, 'fixture': '2026-11-02|Kenya|Ulinzi Stars|Mathare United'},
    {**SPEC, 'fixture': 'published-id'},
    {**SPEC, 'key': ['2026-11-02', 'Kenya', 'Ulinzi Stars', 'Mathare United']}, SPEC])
def test_video_fixture_lookup_accepts_app_id_serialized_key_and_kickoff(pick):
    assert reel.fixture_for_pick(pick, [FIXTURE]) == FIXTURE
    assert reel.badges_for_pick(pick, [FIXTURE]) == FIXTURE['badges']


def test_video_fixture_lookup_never_drops_country_or_accepts_ambiguous_names():
    assert reel.fixture_for_pick({**SPEC, 'country': 'Brazil'}, [FIXTURE]) is None
    assert reel.fixture_for_pick({**SPEC, 'fixture': 'published-id', 'country': 'Brazil'}, [FIXTURE]) is None
    assert reel.fixture_for_pick({**SPEC, 'fixture': 'published-id', 'home': 'Other Club'}, [FIXTURE]) is None
    assert reel.fixture_for_pick(SPEC, [FIXTURE, FIXTURE]) is None


def row(name, pos=1):
    return {'team': name, 'pos': pos, 'p': 10, 'pts': 18, 'form': 'WWDWL'}


@pytest.mark.parametrize('country,league,home,away,table_league,table_home,table_away', [
    ('England', 'Premier League', 'Newcastle', 'Everton', 'Premier League', 'Newcastle United', 'Everton'),
    ('Greece', 'Super League', 'Atromitos', 'Volos NFC', 'Super League', 'Atromitos', 'NFC Volos'),
    ('Spain', 'Segunda División', 'Valladolid', 'Leganes', 'LaLiga 2', 'Real Valladolid', 'Leganes'),
    ('Turkey', 'Süper Lig', 'Genclerbirligi', 'Alanyaspor', 'Süper Lig', 'Genclerbirligi', 'Alanyaspor'),
    ('Portugal', 'Primeira Liga', 'Gil Vicente', 'Guimaraes', 'Primeira Liga', 'Gil Vicente', 'Vitoria de Guimaraes'),
])
def test_real_app_alias_regressions_show_both_verified_standings(country, league, home, away, table_league, table_home, table_away):
    nation = 'Turkiye' if country == 'Turkey' else country
    tables = {(ri.norm(nation), ri.norm(table_league)): [row(table_home), row(table_away, 2)]}
    result = ri.standing(tables, {'country': country, 'league': league, 'home': home, 'away': away})
    assert result and set(result['teams']) == {'home', 'away'} and result['league'] == ri.norm(table_league)
    assert result['teams']['home']['team'] == table_home and result['teams']['away']['team'] == table_away


def test_standings_never_use_substring_other_country_or_cup_tables():
    table = [row('A'), row('B', 2)]
    pick = {'country': 'Kenya', 'league': 'Premier League', 'home': 'A', 'away': 'B'}
    assert ri.standing({('england', 'premier league'): table}, pick) is None
    assert ri.standing({('kenya', 'premier league 2'): table}, pick) is None
    assert ri.standing({('kenya', 'premier league'): table}, {**pick, 'league': 'Cup'}) is None
    assert ri.standing({('', 'premier league'): table}, pick) is None


def test_partial_or_ambiguous_standings_never_invent_an_opponent_rank():
    pick = {'country': 'Kenya', 'league': 'Premier League', 'home': 'A', 'away': 'B'}
    result = ri.standing({('kenya', 'premier league'): [row('A'), row('C', 2)]}, pick)
    assert result and set(result['teams']) == {'home'}
    assert ri.standing({('kenya', 'premier league'): [row('A'), row('A', 2)]}, pick) is None
    for bad in (0, -1, 3, True, '1'):
        result = ri.standing({('kenya', 'premier league'): [row('A', bad), row('C', 2)]}, pick)
        assert result is None


def test_duplicate_app_table_labels_use_exact_fixture_div_or_remain_unavailable(tmp_path):
    entries = []
    for slug, div, points in [('old.json', 'LS:japan/j-league-2025', 12), ('new.json', 'LS:japan/j-league', 18)]:
        table = [row('A'), row('B', 2)]; table[0]['pts'] = points
        detail = {'country': 'Japan', 'league': 'J1 League', 'table': table, 'teams_div': div}
        (tmp_path / slug).write_text(json.dumps(detail))
        entries.append({'country': 'Japan', 'league': 'J1 League', 'table': True, 'slug': slug})
    (tmp_path / 'index.json').write_text(json.dumps({'leagues': entries}))
    tables = ri.league_tables(tmp_path)
    pick = {'country': 'Japan', 'league': 'J1 League', 'home': 'A', 'away': 'B'}
    assert ri.standing(tables, pick) is None
    result = ri.standing(tables, {**pick, 'div': 'LS:japan/j-league'})
    assert result['teams']['home']['pts'] == 18
    assert ri.standing(tables, {**pick, 'div': 'LS:japan/missing-source'}) is None


def test_video_absence_text_does_not_claim_a_league_never_published_a_table(tmp_path, monkeypatch):
    texts = []; original = ImageDraw.ImageDraw.text
    def capture(self, xy, text, *args, **kwargs):
        texts.append(str(text));return original(self, xy, text, *args, **kwargs)
    monkeypatch.setattr(ImageDraw.ImageDraw, 'text', capture)
    reel.render_pick_evidence({**SPEC, 'league': 'Premier League'}, 1, 5,
                              Path('assets/reel/bg_stadium.jpg'), tmp_path / 'evidence.jpg')
    assert any('Standing unavailable in current data' in t for t in texts)
    assert not any('No league table published' in t for t in texts)


def test_event_badge_evidence_never_reads_the_unqualified_name_cache(tmp_path):
    import appdata
    assert appdata.fixture_badges({'home_img': 'enet/164926.png', 'away_img': 'enet/164923.png'}) == FIXTURE['fixture_badges']
    assert appdata.fixture_badges(None) == {'home': None, 'away': None}
    legacy = {k: v for k, v in FIXTURE.items() if k != 'fixture_badges'}
    opener = Opener()
    assert sources.prepare([SPEC], [legacy], tmp_path, opener=opener) == {}
    assert opener.calls == []


@pytest.mark.parametrize('country,short,full', [
    ('Germany', 'Freiburg', 'SC Freiburg'), ('Italy', 'Monza', 'AC Monza'),
    ('Italy', 'Frosinone', 'Frosinone Calcio'), ('Italy', 'Verona', 'Hellas Verona'),
    ('Italy', 'Pisa', 'Pisa Sporting Club'), ('Italy', 'Cremonese', 'US Cremonese'),
    ('Germany', 'Heidenheim', '1.FC Heidenheim 1846'), ('Germany', 'Wolfsburg', 'VfL Wolfsburg'),
    ('Germany', 'Hamburg', 'Hamburger SV'),
])
def test_existing_short_names_share_one_reviewed_club_identity(country, short, full):
    assert clubs.identity(short, country) == clubs.identity(full, country)
    assert clubs.read(short, country).tobytes() == clubs.read(full, country).tobytes()
