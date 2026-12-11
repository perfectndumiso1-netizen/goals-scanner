"""Headless smoke test for the bundled PlayReport UI (run locally; not part of the app).
Stubs the native bridge, the published data files (latest.json, days/, teams/, reports/) and Livescore;
walks every tab, segment and page; screenshots to /tmp/ui_*.png; fails on console errors, missing
elements or any backend identifier leaking into the rendered UI.
Usage: DATA_ROOT=/tmp/gs-test python3 ui_test.py   (needs playwright + chromium)"""
import json, os, re, sys, pathlib, shutil, hashlib
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent
WWW = ROOT / 'app/src/main/assets/www/index.html'
DATA_ROOT = pathlib.Path(os.environ.get('DATA_ROOT', ROOT.parent))
DATA = json.load(open(DATA_ROOT / 'data/app/latest.json'))
DETAILS = {}
for source in [DATA_ROOT / 'data/app/latest.json', *sorted((DATA_ROOT / 'data/app/days').glob('*.json'))]:
    try: rows = json.loads(source.read_text()).get('fixtures', [])
    except Exception: continue
    for fixture in rows:
        if fixture.get('d'): DETAILS[str(fixture['d'])] = fixture
        if fixture.get('id'): DETAILS.setdefault(hashlib.sha1(str(fixture['id']).encode()).hexdigest()[:12], fixture)
BASE = 'https://raw.githubusercontent.com/perfectndumiso1-netizen/goals-scanner/data/'
RESP_HEADERS = {'Access-Control-Allow-Origin': '*'}
CHROMIUM = os.environ.get('CHROMIUM_EXECUTABLE_PATH') or shutil.which('chromium') or shutil.which('chromium-browser')

tracked = [f for f in DATA['fixtures'] if f['id'] in set(DATA['tracked']) and f.get('livescore_id')]
live_calls = {'n': 0}
def live_json():
    live_calls['n'] += 1
    evs = []
    for i, f in enumerate(tracked[:6]):
        hg, ag, st = (1, 0, "34'") if i == 0 else ((2, 1, 'FT') if i == 1 else (0, 0, 'NS'))
        if i == 0 and live_calls.get('goal'): hg = 2
        evs.append({'Eid': str(f['livescore_id']), 'Eps': st, 'Tr1': str(hg), 'Tr2': str(ag), 'T1': [{'Nm': f['home']}], 'T2': [{'Nm': f['away']}]})
    return {'Stages': [{'Snm': 'x', 'Cnm': 'y', 'Events': evs}]}
STATS = {'Eid': 'x', 'Stat': [{'Tnb': 1, 'Pss': 61, 'Shon': 5, 'Shof': 4, 'Shbl': 2, 'Cos': 6, 'Fls': 9, 'Ofs': 1, 'Ycs': 1, 'Rcs': 0}, {'Tnb': 2, 'Pss': 39, 'Shon': 2, 'Shof': 3, 'Shbl': 1, 'Cos': 3, 'Fls': 12, 'Ofs': 2, 'Ycs': 3, 'Rcs': 0}]}
INCS = {'Incs': {'1': [{'Min': 12, 'IT': 36, 'Nm': 1, 'Fn': 'John', 'Ln': 'Smith', 'Sc': [1, 0]}, {'Min': 40, 'IT': 39, 'Nm': 2, 'Fn': 'Peter', 'Ln': 'Jones', 'Sc': [1, 1]}]}}
import base64, io
try:
    from PIL import Image, ImageDraw
    _im = Image.new('RGBA', (64, 64), (0, 0, 0, 0)); ImageDraw.Draw(_im).ellipse((4, 4, 60, 60), fill=(30, 77, 140, 255)); _b = io.BytesIO(); _im.save(_b, 'PNG'); PNG = _b.getvalue()
except Exception:
    PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')
LEAK = re.compile(r'github|perfectndumiso|goals-scanner|goals scanner|raw\.githubusercontent|banker|guaranteed\s+(?:win|bet|profit|return)|sure win|100 ?% safe|safest bet', re.I)

errors, shots = [], []
def shot(page, name):
    page.wait_for_timeout(150)
    path = f'/tmp/ui_{name}.png'
    try: page.screenshot(path=path, full_page=True)
    except Exception: page.screenshot(path=path, full_page=False)   # very tall pages exceed Chrome's capture limit
    shots.append(path)
    txt = page.inner_text('body')
    m = LEAK.search(txt)
    if m: errors.append(f'LEAK on {name}: …{txt[max(0, m.start()-40):m.end()+40]}…')
    return txt

def open_more_tab(page, tab):
    page.click('#tabs button[data-tab="more"]'); page.wait_for_timeout(180)
    page.click(f'#view [data-tab-go="{tab}"]'); page.wait_for_timeout(220)
    assert page.locator('#tabs button.active[data-tab="more"]').count() == 1, f'{tab} remains nested under More'

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROMIUM) if CHROMIUM else p.chromium.launch()
    ctx = b.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2)
    page = ctx.new_page()
    page.on('console', lambda m: errors.append('console: ' + m.text) if m.type == 'error' else None)
    page.on('pageerror', lambda e: errors.append('pageerror: ' + str(e)))
    page.on('response', lambda r: errors.append(f'http {r.status}: {r.url}') if r.status >= 400 else None)
    page.add_init_script("""
      window.__notified = [];
      window.Android = {
        version: () => '1.1.0', dataUrl: () => 'https://raw.githubusercontent.com/perfectndumiso1-netizen/goals-scanner/data/data/app/latest.json', rawBase: () => 'https://raw.githubusercontent.com/perfectndumiso1-netizen/goals-scanner/data/', setPref: () => {}, setTheme: () => {},
        notificationsAllowed: () => true, requestNotifications: () => {}, refreshDone: () => {}, openUrl: (u) => { window.__opened = u; },
        notifyGoal: (eid, score, title, text) => window.__notified.push({eid, score, title, text}),
        notify: (ch, id, title, text, tab) => window.__notified.push({ch, id, title, text, tab}), setString: (k, v) => { window.__str = window.__str || {}; window.__str[k] = v; },
        checkUpdate: () => setTimeout(() => window.__updateInfo({version: '1.1.1', url: 'https://raw.githubusercontent.com/perfectndumiso1-netizen/goals-scanner/data/PlayReport.apk', notes: '## What is new\\n- Instant pages from the on-phone cache\\n- CSV downloads\\n\\nPlayReport for Android v1.1.1 (build 9). Download PlayReport.apk and install it.'}), 200),
        getString: (k) => (window.__str || {})[k] == null ? null : window.__str[k],
        saveText: (name, mime, text) => { window.__saved = { name, mime, text }; setTimeout(() => window.__saveDone(true), 50); },
        installUpdate: (u) => { window.__installed = u; setTimeout(() => window.__updateProgress('downloading'), 50); },
      };
    """)
    def handle(route):
        url = route.request.url
        if url.startswith(BASE):
            rel = url[len(BASE):].split('?')[0]
            f = DATA_ROOT / rel
            if f.exists(): route.fulfill(body=f.read_bytes(), content_type='application/json' if rel.endswith('.json') else 'text/plain; charset=utf-8', headers=RESP_HEADERS)
            elif rel.startswith('reports/') and rel.endswith('.csv'):
                route.fulfill(body='kickoff,home,away\n2026-10-14 18:45,Feyenoord,Como 1907\n', content_type='text/csv; charset=utf-8', headers=RESP_HEADERS)
            elif rel.startswith('data/app/fx/') and rel.endswith('.json'):
                detail = dict(DETAILS.get(pathlib.Path(rel).stem) or {})
                if not isinstance(detail.get('p'), dict): detail['p'] = {}
                if not isinstance(detail.get('xg'), dict): detail['xg'] = {}
                if not isinstance(detail.get('teams'), dict): detail['teams'] = {}
                detail['teams'].setdefault('home', {}); detail['teams'].setdefault('away', {})
                if not isinstance(detail.get('league_avg'), dict): detail['league_avg'] = {}
                detail.setdefault('sels', []); detail.setdefault('trends', {}); detail.setdefault('h2h', [])
                route.fulfill(json=detail, headers=RESP_HEADERS)
            elif rel.startswith('data/app/teams/') and rel.endswith('.json'):
                route.fulfill(json={'teams': {}, 'table': []}, headers=RESP_HEADERS)
            elif rel.startswith('reports/') and rel.endswith('.md'):
                route.fulfill(body='# Test report\n\nReport content is stubbed for this UI smoke test.\n', content_type='text/markdown; charset=utf-8', headers=RESP_HEADERS)
            else: route.fulfill(status=404, body='missing', headers=RESP_HEADERS)
        elif 'lsm-static-prod.livescore.com' in url:
            route.fulfill(body=PNG, content_type='image/png', headers=RESP_HEADERS)
        elif 'livescore.com' in url:
            route.fulfill(json=INCS if '/incidents/' in url else STATS if '/statistics/' in url else {} if '/lineups/' in url else live_json(), headers=RESP_HEADERS)
        elif 'tennis-data/' in url:   # tennis card on the home screen: minimal valid stub here, exercised for real by tennis_ui_test.py
            route.fulfill(json={'meta': {'sport': 'tennis', 'generated': '2026-09-28 05:00 UTC', 'generated_sast': '2026-09-28 07:00', 'coverage': 'ATP, WTA', 'lookahead_hours': 36}, 'matches': [], 'selections': [], 'sections': [], 'strong': [], 'highlights': [], 'tracker': {}}, headers=RESP_HEADERS)
        else:
            errors.append('unexpected request: ' + url); route.abort()
    page.route(re.compile(r'^https?://'), handle)
    page.goto(WWW.as_uri())
    page.wait_for_selector('#view .card', timeout=10000)
    page.wait_for_timeout(800)

    # ---- home
    t = shot(page, 'home')
    for needle in ['Matchday', 'Daily overview', 'Bets of the day', 'High probability']: assert needle.lower() in t.lower(), f'home missing {needle}'
    assert page.locator('#tabs button').count() == 5, 'five primary destinations fit the bottom bar'
    assert page.locator('#tabs button.active[data-tab="home"]').count() == 1, 'Home is the active primary destination'
    assert page.locator('#view .tbl tr.tap').count() >= 1, 'match rows rendered in the Home board'
    assert page.locator('#view .whatsnew').count() == 1, "what's new card"
    page.click('#wn-close'); page.wait_for_timeout(150); assert page.locator('#view .whatsnew').count() == 0, "what's new dismissed"
    assert 'updated' in page.locator('#view .updated-pill').inner_text().lower(), 'Home update timestamp'
    # ---- automatic update checks stay silent; Android notifications are the only background surface
    page.wait_for_timeout(4300)
    assert page.evaluate('() => !!window.app.state.update'), 'background update details received'
    assert page.locator('#modal:not([hidden])').count() == 0 and page.locator('#banner .update').count() == 0, 'background update remains silent'
    # ---- bets segments
    page.click('#tabs button[data-tab=bets]'); page.wait_for_timeout(200)
    for seg in ['today', 'top', 'safest', 'goals', 'corners', 'cards', 'picks']:
        page.click(f'[data-bv={seg}]'); page.wait_for_timeout(150); t = shot(page, f'bets_{seg}')
        if seg == 'today': assert 'How the card is picked' in t and page.locator('#view .botd tr.tap').count() >= 1 and page.locator('#view .botd-sec').count() >= 1, 'grouped bets of the day card'
        if seg == 'top':
            assert page.locator('#view [data-board]').count() == 7 and page.locator('#view .tbl tr.tap').count() >= 5, 'top leagues board'
            page.click('[data-board=A]'); page.wait_for_timeout(150); t = shot(page, 'bets_top_away'); assert 'Away wins' in t
    page.click('[data-bv=goals]'); page.select_option('#f-hip', '0.8'); page.wait_for_timeout(150); shot(page, 'bets_goals_80')
    page.click('[data-bv=safest]'); page.click('[data-lg=major]'); page.wait_for_timeout(150); t = shot(page, 'bets_safest_major')
    page.click('[data-lg=all]'); page.wait_for_timeout(150)
    safe_rows = page.locator('#view .tbl tr.tap').count(); safe_text = page.inner_text('#view').lower()
    assert safe_rows >= 1 or 'no high-probability selection' in safe_text, 'safest list or explicit empty state'
    page.click('#guide-link'); page.wait_for_timeout(200); t = shot(page, 'guide'); assert 'Both teams to score' in t and 'Corners' in t, 'guide page'
    page.evaluate('window.app.back()'); page.wait_for_timeout(100)
    # ---- live
    page.click('#tabs button[data-tab=live]'); page.wait_for_timeout(600); t = shot(page, 'live')
    assert "34'" in t and 'In play'.upper() in t.upper(), 'live tab shows no in-play match'
    page.click('[data-lv=all]'); page.wait_for_timeout(400); t = shot(page, 'live_all'); assert 'in play worldwide' in t and "34'" in t, 'all-in-play view'
    page.click('[data-lv=tracked]'); page.wait_for_timeout(150)
    # ---- matches
    page.click('#tabs button[data-tab=matches]'); page.wait_for_timeout(200); shot(page, 'matches')
    page.fill('#fx-search', DATA['fixtures'][0]['home'][:5]); page.wait_for_timeout(200); t = shot(page, 'matches_search')
    assert DATA['fixtures'][0]['home'] in t, 'search filter'
    page.fill('#fx-search', ''); page.wait_for_timeout(200)
    page.select_option('#fx-sort', 'O25'); page.wait_for_timeout(150); shot(page, 'matches_sort')
    page.select_option('#fx-sort', 'ko'); page.click('[data-mf=safe]'); page.wait_for_timeout(150); t = shot(page, 'matches_safe'); assert '📈' in t or 'High prob' in t
    page.click('[data-mf=major]'); page.wait_for_timeout(150); shot(page, 'matches_major'); page.click('[data-mf=all]'); page.wait_for_timeout(150)
    assert page.locator('#view .hour-head').count() >= 2, 'hour headers in the time view'
    page.click('[data-mmode=comp]'); page.wait_for_timeout(200); t = shot(page, 'matches_comp')
    assert page.locator('#view .acc-head').count() >= 1, 'country accordions render for the available fixture set'
    page.click('#acc-all'); page.wait_for_timeout(300); shot(page, 'matches_comp_all')
    heads = page.locator('#view .acc-head'); heads.nth(0).click(); page.wait_for_timeout(150)
    page.click('[data-mmode=time]'); page.wait_for_timeout(150)
    page.click('#tabs button[data-tab=home]'); page.wait_for_timeout(100)
    # ---- back from a match restores Matches (sort + scroll), not Home
    page.click('#tabs button[data-tab=matches]'); page.wait_for_timeout(200)
    page.select_option('#fx-sort', 'O25'); page.wait_for_timeout(80)
    page.evaluate('window.scrollTo(0, 360)')
    fid_back = page.evaluate("""(() => { const P = window.app.PR; const f = (P.state.data.fixtures || [])[2]; return f && f.id; })()""")
    assert fid_back, 'a fixture exists to open from Matches'
    page.evaluate(f'window.app.PR.openMatch({json.dumps(fid_back)})'); page.wait_for_timeout(400)
    assert page.locator('#back').count() == 1, 'match page shows the back arrow'
    assert page.evaluate('window.app.back()') is True
    page.wait_for_timeout(200)
    assert page.evaluate('window.app.state.tab') == 'matches', 'back returns to Matches, not Home'
    assert page.evaluate('window.app.state.sort') == 'O25' and page.locator('#fx-sort').input_value() == 'O25', 'sort remembered'
    assert page.evaluate('window.scrollY') >= 200, 'scroll position restored'
    page.click('#btn-search'); page.wait_for_timeout(200)
    assert page.evaluate('window.app.state.tab') == 'matches' and page.evaluate("document.activeElement && document.activeElement.id") == 'fx-search', 'search button focuses the search box'
    # ---- match page: the first priced match that has not kicked off yet (so the slip can be used)
    fid = page.evaluate("""(() => { const P = window.app.PR; const now = P.tzNow(); const f = P.state.data.fixtures.filter((x) => x.priced && x.data_ok && P.parseLocal(x.kickoff) > now).sort((a, b) => a.kickoff.localeCompare(b.kickoff))[0]; return f && f.id; })()""")
    assert fid, 'an upcoming priced fixture exists'
    page.evaluate(f'window.app.PR.openMatch({json.dumps(fid)})'); page.wait_for_timeout(700); t = shot(page, 'match_overview')
    assert 'model xg' in t.lower() and 'over 2.5' in t.lower(), 'match overview'
    page.click('#fav-btn'); page.wait_for_timeout(200); assert page.locator('#fav-btn.on').count() == 1, 'favourite toggled on'
    assert 'favs' in (page.evaluate('window.__str || {}') or {}), 'favourites shared with the native side'
    for seg in ['trends', 'data', 'markets', 'stats', 'h2h', 'lineups']:
        page.click(f'[data-mv={seg}]'); page.wait_for_timeout(300); t = shot(page, f'match_{seg}')
        if seg == 'data': assert 'Data quality' in t and 'Model xG' in t and 'Market xG' in t and 'Sample' in t and ('Why' in t or 'λ' in t), 'data audit segment'
        if seg == 'trends': assert 'Trends' in t and ('of 10' in t or 'of 5' in t or 'Not enough' in t or 'in the last' in t), 'trends segment'
        if seg == 'h2h': assert 'last 5' in t.lower(), 'h2h/form segment'
        if seg == 'lineups': assert 'line-ups' in t.lower(), 'lineups segment'
        if seg == 'markets':
            assert page.locator('#view .addsel').count() >= 3, 'add-to-slip buttons on markets'
            page.click('#view .addsel >> nth=0'); page.wait_for_timeout(200)
            assert page.locator('#slipbar.show').count() == 1, 'slip bar appears'
            assert page.locator('#view .addsel.on').count() == 1, 'selection marked as added'
            page.click('#view .addsel >> nth=1'); page.wait_for_timeout(200)   # same match -> replaces
            assert page.locator('#view .addsel.on').count() == 1, 'one selection per match'
    page.click('[data-mv=stats]'); page.wait_for_timeout(600); t = shot(page, 'match_stats2')
    assert 'this season' in t.lower() or 'not available' in t or 'Loading' in t, 'season block'
    # ---- CSV export of the match + on-phone cache of the detail file
    page.click('#dl-csv'); page.wait_for_timeout(300)
    saved = page.evaluate('window.__saved')
    assert saved and saved['name'].endswith('.csv') and saved['text'].startswith('\ufeffPlayReport match analysis') and 'Base model probability (%)' in saved['text'] and 'Published probability (%)' in saved['text'] and 'Market selection,Code,Model before publication %,Published %,Market implied %' in saved['text'] and 'Published fair odds' in saved['text'] and 'Published EV' in saved['text'] and 'Model xG' in saved['text'] and 'Data quality' in saved['text'] and 'Recent form' in saved['text'], f'match csv: {saved and saved["name"]}'
    open('/tmp/ui_match.csv', 'w', encoding='utf-8').write(saved['text'])
    csv_rows = [r for r in saved['text'].split('\r\n') if r.startswith('Over 1.5 goals,')]
    assert csv_rows and float(csv_rows[0].split(',')[1]) > 0, 'csv probabilities are numeric percentages'
    assert page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('pr_d:fx/')).length") >= 1, 'detail cached on the phone'
    # ---- bet slip: add a second match from the Bets tab, lock the ticket, check pages
    page.click('#tabs button[data-tab=bets]'); page.click('[data-bv=safest]'); page.wait_for_timeout(200)
    page.click('[data-scope=all]'); page.wait_for_timeout(200)
    btns = page.locator('#view .addsel:not(.on)')
    # The 60-day archive may contain stale safe bets; choose only a second fixture still in this analysis.
    second_leg = btns.evaluate_all('(els, first) => { const ids = new Set(window.app.PR.state.data.fixtures.map((f) => f.id)); return els.findIndex((el) => el.dataset.addFx !== first && ids.has(el.dataset.addFx)); }', fid)
    assert second_leg >= 0, 'an upcoming safe bet from a different match exists'
    btns.nth(second_leg).click(); page.wait_for_timeout(200)
    page.click('#slip-open'); page.wait_for_timeout(300); t = shot(page, 'slip')
    assert 'Total odds' in t and page.locator('#view .tbl tr').count() >= 2, 'slip page with two legs'
    page.fill('#slip-stake', '50'); page.wait_for_timeout(100)
    page.click('#slip-place'); page.wait_for_timeout(200)
    assert page.locator('#modal:not([hidden])').count() == 1, 'in-app confirm modal shown'
    shot(page, 'slip_confirm')
    page.click('#modal-ok'); page.wait_for_timeout(400); t = shot(page, 'today_after_ticket')
    assert page.evaluate('window.app.state.tab') == 'bets' and 'my tickets' in t.lower() and page.locator('#view [data-ticket]').count() >= 1, 'ticket appears under Bets > Today'
    assert page.locator('#slipbar.show').count() == 0, 'slip bar hidden after locking'
    page.click('#view [data-ticket] >> nth=0'); page.wait_for_timeout(300); t = shot(page, 'ticket')
    assert 'Ticket T' in t and any(k in t.lower() for k in ('pending', 'lost', 'won')), 'ticket page after locking'
    assert 'tickets' in (page.evaluate('window.__str || {}') or {}), 'tickets shared with the native side'
    page.evaluate('window.app.back()'); page.wait_for_timeout(100)
    page.click('#btn-menu'); page.click('#menu [data-page=tickets]'); page.wait_for_timeout(200); t = shot(page, 'tickets')
    assert 'my tickets' in t.lower() and '1 ticket' in t.lower(), 'tickets list'
    page.click('#view [data-ticket]'); page.wait_for_timeout(200); assert 'Total odds' in shot(page, 'ticket2')
    while page.evaluate('window.app.back()'): page.wait_for_timeout(60)
    page.click('#tabs button[data-tab=matches]'); page.wait_for_timeout(200)
    page.click('#view .mrow.tap[data-fx] >> nth=0'); page.wait_for_timeout(600)
    # ---- team page via team link
    page.click('#view [data-team] >> nth=0'); page.wait_for_timeout(600); t = shot(page, 'team_overview')
    assert 'Season splits' in t or 'No season data' in t, 'team page'
    if 'Season splits' in t:
        page.click('[data-tv=matches]'); page.wait_for_timeout(200); shot(page, 'team_matches')
        page.click('[data-tv=table]'); page.wait_for_timeout(200); t = shot(page, 'team_table'); assert 'pts' in t.lower(), 'team table'
        # click another team in the table -> pushes a second team page
        page.click('#view .tbl.table a.team >> nth=3'); page.wait_for_timeout(300); shot(page, 'team_other')
        assert page.evaluate('window.app.state.stack.length') == 3, 'team->team push'
    # back navigation through the stack
    while page.evaluate('window.app.back()'): page.wait_for_timeout(80)
    assert page.evaluate('window.app.state.tab') == 'home', 'back returns to home'
    # ---- days
    page.click('#tabs button[data-tab=home]'); page.wait_for_timeout(200); t = shot(page, 'home2')
    assert 'your matches' in t.lower() and 'Ndumiso Msani' in t, 'home shows favourites and the editor card'
    page.click('#tabs button[data-tab=matches]'); page.click('[data-mf=fav]'); page.wait_for_timeout(200); assert page.locator('#view .mrow').count() >= 1, 'favourites filter'
    page.click('[data-mf=all]'); page.wait_for_timeout(100)
    open_more_tab(page, 'lowodds'); t = shot(page, 'lowodds'); assert 'low odds' in t.lower(), 'low odds remains reachable under More'
    open_more_tab(page, 'shortlist'); t = shot(page, 'shortlist'); assert 'shortlist' in t.lower(), 'shortlist remains reachable under More'
    open_more_tab(page, 'x12'); t = shot(page, 'x12'); assert '1x2' in t.lower() or 'match result' in t.lower(), '1X2 tab remains reachable under More'
    open_more_tab(page, 'sequences'); t = shot(page, 'sequences'); assert 'sequences' in t.lower(), 'sequences remains reachable under More'
    open_more_tab(page, 'days'); t = shot(page, 'days')
    assert page.locator('[data-day]').count() >= 1, 'days list'
    page.click('[data-day] >> nth=0'); page.wait_for_timeout(700); t = shot(page, 'day_results')
    assert 'results' in t.lower() and 'bets' in t.lower(), 'day page'
    page.click('[data-dv=bets]'); page.wait_for_timeout(200); shot(page, 'day_bets')
    # match page from a day row (only if present in current analysis)
    if page.locator('#view .tap[data-fx]').count():
        page.click('#view .tap[data-fx] >> nth=0'); page.wait_for_timeout(600); t = shot(page, 'day_to_match')
        assert 'overview' in t.lower(), 'day row opens the match page'
        page.evaluate('window.app.back()'); page.wait_for_timeout(100)
    page.evaluate('window.app.back()'); page.wait_for_timeout(100)
    # ---- leagues: worldwide tables / results / fixtures (data/app/leagues, published from the stage archive)
    open_more_tab(page, 'leagues'); page.wait_for_timeout(1000); t = shot(page, 'leagues')
    assert page.locator('#view .lg-row').count() >= 1, 'league list renders for the available archive'
    assert page.locator('#view .comp-head').count() >= 10, 'country groups'
    assert 'updated every 30 minutes' in t.lower() or 'public live-score archive' in t.lower(), 'source note'
    page.fill('#gq', 'premier'); page.wait_for_timeout(400); t = shot(page, 'leagues_search')
    assert page.locator('#gq-res [data-gslg]').count() >= 1, 'global search finds league results'
    assert 'premier' in t.lower(), 'search shows premier leagues'
    page.fill('#gq', ''); page.wait_for_timeout(300)
    # open a league that has a table (first with a table in the index)
    slug = page.evaluate("(() => { const L = window.app.PR.state.lg; const r = L.idx.leagues.find((x) => x.table); return r ? r.slug : null; })()")
    assert slug, 'a table league exists in the index'
    page.evaluate(f'window.app.PR.push({{ type: "league", slug: {json.dumps(slug)} }})'); page.wait_for_timeout(1500); t = shot(page, 'league_table')
    assert page.locator('#view .tbl.table tr').count() >= 4, 'standings rows'
    assert 'standings' in t.lower(), 'standings header'
    page.click('[data-lseg=results]'); page.wait_for_timeout(400); t = shot(page, 'league_results')
    assert page.locator('#view .res-line').count() >= 5, 'result rows'
    page.click('[data-lseg=fixtures]'); page.wait_for_timeout(400); shot(page, 'league_fixtures')
    page.evaluate('window.app.back()'); page.wait_for_timeout(200)
    # a knockout competition (no table) must not offer the Table segment
    cup = page.evaluate("(() => { const L = window.app.PR.state.lg; const r = L.idx.leagues.find((x) => !x.table && x.played >= 2); return r ? r.slug : null; })()")
    if cup:
        page.evaluate(f'window.app.PR.push({{ type: "league", slug: {json.dumps(cup)} }})'); page.wait_for_timeout(1500); t = shot(page, 'league_cup')
        assert page.locator('[data-lseg=table]').count() == 0, 'cup has no table segment'
        assert page.locator('[data-lseg=results]').count() == 1, 'cup shows results'
        page.evaluate('window.app.back()'); page.wait_for_timeout(200)
    # ---- menu pages
    page.click('#btn-menu'); page.wait_for_timeout(100); shot(page, 'menu')
    assert page.locator('#menu.open').count() == 1, 'menu opens'
    page.click('#menu [data-page=analysis]'); page.wait_for_timeout(800); t = shot(page, 'analysis')
    assert 'PlayReport' in t or 'High-probability' in t or 'analysis' in t.lower(), 'analysis page'
    page.evaluate('window.app.back()')
    page.click('#btn-menu'); page.click('#menu [data-page=guide]'); page.wait_for_timeout(200); t = shot(page, 'guide_menu'); assert 'how the probabilities are made' in t.lower()
    page.evaluate('window.app.back()')
    page.click('#btn-menu'); page.click('#menu [data-page=performance]'); page.wait_for_timeout(200); t = shot(page, 'performance')
    assert 'bets of the day' in t.lower() and 'high-probability selections' in t.lower() and 'parlay' not in t.lower() and 'treble' not in t.lower(), 'performance'
    page.evaluate('window.app.back()')
    page.click('#btn-menu'); page.click('#menu [data-page=settings]'); page.wait_for_timeout(200); t = shot(page, 'settings')
    for sel in ['#s-goals', '#s-ht', '#s-ft', '#s-ko', '#s-bets', '#s-reports', '#s-live', '#s-tz', '#s-save', '#s-clear']: assert page.locator(sel).count() == 1, f'settings control {sel}'
    page.click('[data-th=dark]'); page.wait_for_timeout(200)
    assert page.evaluate("document.documentElement.dataset.theme") == 'dark', 'dark theme applied'
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == 'rgb(7, 17, 14)', 'dark background'
    shot(page, 'settings_dark')
    page.evaluate('window.app.back()'); page.evaluate("window.app.setTab('home')"); page.wait_for_timeout(300); shot(page, 'home_dark')
    page.click('#tabs button[data-tab=matches]'); page.wait_for_timeout(200); shot(page, 'matches_dark')
    page.click('#view .mrow.tap >> nth=0'); page.wait_for_timeout(400); shot(page, 'match_dark')
    while page.evaluate('window.app.back()'): page.wait_for_timeout(50)
    page.click('#btn-menu'); page.click('#menu [data-page=settings]'); page.wait_for_timeout(200)
    page.click('[data-th=light]'); page.wait_for_timeout(200)
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == 'rgb(243, 246, 243)', 'light background'
    page.click('[data-th=system]'); page.wait_for_timeout(100)
    assert 'WhatsApp' in t and 'msanindumiso@gmail.com' in t, 'contact card'
    # update flow
    assert page.locator('#banner .update').count() == 0, 'background updates stay silent instead of showing a banner'
    page.reload(); page.wait_for_selector('#view .card', timeout=10000); page.wait_for_timeout(4600)
    assert page.locator('#modal:not([hidden])').count() == 0, 'update pop-up shown only once per version'
    page.click('#btn-menu'); page.click('#menu [data-page=settings]'); page.wait_for_timeout(300); t = shot(page, 'settings_update')
    assert "What's new in 1.1.1" in t and 'CSV downloads' in t and 'analysed pages saved on this phone' in t, 'settings shows release notes and cache size'
    assert 'SHA-256' in t and 'Android then asks you to install' in t and 'Your tickets, favourites and settings are kept' in t, 'secure update verification and user data preservation remain documented'
    shot(page, 'settings_update_flow')
    page.click('#s-install'); page.wait_for_timeout(200)
    assert page.evaluate('window.__installed') == 'https://raw.githubusercontent.com/perfectndumiso1-netizen/goals-scanner/data/PlayReport.apk', 'install url'
    page.click('#s-save'); page.wait_for_timeout(200)
    # ---- Android back from home returns false (lets the activity finish)
    while page.evaluate('window.app.back()'): page.wait_for_timeout(50)
    assert page.evaluate('window.app.state.tab') == 'home' and page.evaluate('window.app.back()') is False, 'back chain'
    # ---- goal alert: second live poll moves 1-0 -> 2-0
    page.click('#tabs button[data-tab=live]'); page.wait_for_timeout(400)
    live_calls['goal'] = True
    page.evaluate('window.app.PR.live.refresh(true)'); page.wait_for_timeout(800)
    notified = page.evaluate('window.__notified')
    goals = [n for n in notified if n.get('score')]
    assert goals and goals[-1]['score'] == '2-0', f'goal alert not fired: {notified}'
    notified = goals
    shot(page, 'live_after_goal')
    # external link routing
    page.click('#btn-menu'); page.click('#menu [data-contact]'); page.wait_for_timeout(100)
    assert page.evaluate('window.__opened') == 'https://wa.me/27738212664', 'whatsapp link'
    # ---- day CSV from the menu
    page.click('#btn-menu'); page.click('#menu [data-csv]'); page.wait_for_timeout(500)
    saved = page.evaluate('window.__saved')
    assert saved and saved['name'].startswith('PlayReport_') and saved['name'].endswith('_analysis.csv') and 'kickoff' in saved['text'][:300], f'day csv: {saved and saved["name"]}'
    # ---- history survives a wiped WebView: tickets / favourites / settings restored from the native copy
    n_tickets = page.evaluate('window.app.PR.tickets().length'); assert n_tickets >= 1
    page.evaluate("window.__keep = Object.assign({}, window.__str); localStorage.clear();")
    page.add_init_script("window.__str = " + json.dumps(page.evaluate('window.__str')) + ";")
    page.reload(); page.wait_for_selector('#view .card', timeout=10000); page.wait_for_timeout(500)
    assert page.evaluate('window.app.PR.tickets().length') == n_tickets, 'tickets restored from native preferences'
    assert page.evaluate('window.app.PR.favList().length') >= 1, 'favourites restored from native preferences'
    assert page.evaluate("window.app.settings.seenVersion") == '1.1.0', 'settings restored from native preferences'
    # notification tab extra path
    page.evaluate("window.app.setTab('today')"); assert page.evaluate('window.app.state.tab') == 'home'
    b.close()

print('\n'.join(shots))
if errors:
    print('ERRORS:'); print('\n'.join(errors)); sys.exit(1)
print('OK — no console errors, no leaks; goal alert:', notified[-1]['title'], '|', notified[-1]['text'])
