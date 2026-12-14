/* Mr 2 Odds — Leagues tab: worldwide football league tables, previous results and fixtures.
   Data: data/app/leagues/index.json + one detail file per competition, published from the public
   feed's stage archive on every scan. Read-only for the app; cached on the phone like every other
   data file, refreshed in the background when the publication is newer. */
(function (PR) {
  'use strict';
  const { $, $$, esc, state, toast, segmented, select, icon, flag, badge, skeleton, parseLocal, niceDate, koTime, dayName, koShort, getJson, rawUrl, formBadges, wdl } = PR;
  const view = () => $('#view');
  const head = (title, sub, right) => `<div class="detail-head"><button class="back" id="back" aria-label="Back">${icon('back')}</button><div class="grow"><div class="b">${title}</div>${sub ? `<div class="tiny muted">${sub}</div>` : ''}</div>${right || ''}</div>`;
  function wireBack() { const b = $('#back'); if (b) b.onclick = () => PR.back(); }
  const LG = state.lg = state.lg || { idx: null, idxStale: false, loading: false, error: null, det: {} };
  state.lgSeg = state.lgSeg || 'table';
  state.lgTab = state.lgTab || 'comps';

  // ------------------------------------------------------------------ data (on-phone cache first, network second)
  async function loadIndex(force) {
    if (PR.resources) {
      await PR.migrateResource(rawUrl('data/app/leagues/index.json'), 'leag/idx');
      try { LG.idx = await getJson(rawUrl('data/app/leagues/index.json'), null, { force: !!force }); LG.error = null; }
      catch (e) { if (!LG.idx) LG.error = e.message; }
      return LG.idx;
    }
    if (LG.idx && !force) return LG.idx;
    if (LG.loading) return LG.idx;
    LG.loading = true; LG.error = null;
    try {
      const j = await getJson(rawUrl('data/app/leagues/index.json') + '?t=' + Math.floor(Date.now() / 600000));
      PR.cache.put('leag/idx', j, j.generated || '');
      LG.idx = j; LG.idxStale = false;
    } catch (e) {
      const c = PR.cache.get('leag/idx');
      if (c && c.d) { LG.idx = c.d; LG.idxStale = true; }
      else { LG.error = e.message; }
    } finally { LG.loading = false; }
    return LG.idx;
  }
  function detailCached(slug) { return LG.det[slug] || null; }
  async function loadDetail(slug) {
    if (PR.resources) {
      await PR.migrateResource(rawUrl('data/app/leagues/' + slug), 'leag/' + slug);
      const j = await getJson(rawUrl('data/app/leagues/' + slug)); LG.det[slug] = j; return j;
    }
    const c = PR.cache.get('leag/' + slug);
    const fetchIt = async () => {
      const j = await getJson(rawUrl('data/app/leagues/' + slug) + '?t=' + Math.floor(Date.now() / 600000));
      LG.det[slug] = j; PR.cache.put('leag/' + slug, j, j.generated || ''); return j;
    };
    if (c && c.d) {
      LG.det[slug] = c.d;
      if (c.s !== (LG.idx && LG.idx.generated) && Date.now() - c.t > 10 * 60000) fetchIt().catch(() => { /* keep cache */ });
      return c.d;
    }
    return fetchIt();
  }
  function ensureDetail(slug) {
    if (detailCached(slug)) { if (PR.resources) loadDetail(slug).catch(() => {}); return; }
    loadDetail(slug).then(() => PR.render()).catch((e) => { LG.det[slug] = { error: e.message }; PR.render(); });
  }
  async function loadFixtures(force) {
    if (PR.resources) {
      await PR.migrateResource(rawUrl('data/app/leagues/fixtures.json'), 'leag/fx');
      try { LG.fx = await getJson(rawUrl('data/app/leagues/fixtures.json'), null, { force: !!force }); LG.fxError = null; }
      catch (e) { if (!LG.fx) LG.fxError = e.message; }
      return LG.fx;
    }
    if (LG.fx && !force) return LG.fx;
    if (LG.fxLoading) return LG.fx;
    LG.fxLoading = true; LG.fxError = null;
    try {
      const j = await getJson(rawUrl('data/app/leagues/fixtures.json') + '?t=' + Math.floor(Date.now() / 600000));
      PR.cache.put('leag/fx', j, j.generated || '');
      LG.fx = j; LG.fxStale = false;
    } catch (e) {
      const c = PR.cache.get('leag/fx');
      if (c && c.d) { LG.fx = c.d; LG.fxStale = true; }
      else { LG.fxError = e.message; }
    } finally { LG.fxLoading = false; }
    return LG.fx;
  }
  const fetchStamp = (s) => { const d = parseLocal(s); return d ? `${niceDate(s)} · ${koTime(s)}` : (s || 'unknown'); };

  const INTEL = state.lgIntel = state.lgIntel || { data: null, loading: false, error: null, stale: false };
  async function loadInsights(force) {
    // Shared single-flight/cache guard for both native-resource and browser-cache paths.
    // Without this, a failed Home preview request can restart on every render.
    if (INTEL.data && !force) return INTEL.data;
    if (INTEL.loading) return INTEL.data;
    if (PR.resources) {
      INTEL.loading = true; INTEL.error = null;
      try {
        await PR.migrateResource(rawUrl('data/app/leagues/insights.json'), 'leag/insights');
        INTEL.data = await getJson(rawUrl('data/app/leagues/insights.json'), null, { force: !!force });
      } catch (e) { if (!INTEL.data) INTEL.error = e.message; }
      finally { INTEL.loading = false; }
      return INTEL.data;
    }
    INTEL.loading = true; INTEL.error = null;
    try {
      const j = await getJson(rawUrl('data/app/leagues/insights.json') + '?t=' + Math.floor(Date.now() / 600000));
      INTEL.data = j; INTEL.stale = false; PR.cache.put('leag/insights', j, j.generated || '');
    } catch (e) {
      const cached = PR.cache.get('leag/insights');
      if (cached && cached.d) { INTEL.data = cached.d; INTEL.stale = true; }
      else INTEL.error = e.message;
    } finally { INTEL.loading = false; }
    return INTEL.data;
  }
  function teamWatchlist() {
    try {
      const raw = localStorage.getItem('pr_team_watchlist') || (PR.native && PR.native.getString ? PR.native.getString('team_watchlist') : null) || '[]';
      const rows = JSON.parse(raw);
      return Array.isArray(rows) ? rows : [];
    } catch (_) { return []; }
  }
  function saveTeamWatchlist(rows) {
    const raw = JSON.stringify(rows.slice(0, 100));
    try { localStorage.setItem('pr_team_watchlist', raw); } catch (_) { /* native copy remains available */ }
    if (PR.native && PR.native.setString) { try { PR.native.setString('team_watchlist', raw); } catch (_) { /* browser preview */ } }
  }
  function watchKey(x) { return String(x.slug || '') + '|' + String(x.team || ''); }
  function strength(x) {
    const p=Number(x && x.p || 0); if(!p) return null;
    const form=String(x.form||'').slice(-5).split('').reduce((n,c)=>n+(c==='W'?3:c==='D'?1:0),0)/15;
    const gd=Math.max(0,Math.min(1,((Number(x.gd||0)/p)+1.5)/3));
    return 100*(0.35*(Number(x.pts||0)/p/3)+0.25*(Number(x.w||0)/p)+0.25*form+0.15*gd);
  }
  function intelTeamRow(x, kind, followingView) {
    const watched = teamWatchlist().some((w) => watchKey(w) === watchKey(x));
    const streak = kind ? (kind === 'W' ? 'W' : 'L') + x.streak : '';
    const last = x.last ? `Last result: ${x.last.gf}-${x.last.ga} vs ${x.last.opponent} · ${x.last.ko}` : '';
    const pct = x.p > 0 ? Math.max(0, Math.min(100, Math.round((x.pts || 0) / (x.p * 3) * 100))) : 0;
    const next = x.next ? `<div class="tiny" style="margin-top:5px"><b>Next:</b> ${esc(x.next.ko)} · ${esc(x.next.home)} v ${esc(x.next.away)}</div>` : `<div class="tiny muted" style="margin-top:5px">Next fixture not published</div>`;
    const action = followingView
      ? `<button class="btn sm" data-unwatch-team="${esc(watchKey(x))}">Unfollow</button>`
      : `<button class="btn sm ${watched ? '' : 'primary'}" data-watch-team="${esc(watchKey(x))}">${watched ? 'Following ✓' : '＋ Follow'}</button>`;
    return `<div class="lg-row"><div class="lg-ic">${badge(x.team, null, 25)}</div>
      <div class="grow tap" data-intel-team="${esc(x.team)}" data-intel-country="${esc(x.country || '')}" data-intel-div="${esc(x.teams_div || '')}">
        <div class="row" style="gap:6px;align-items:center"><div class="b">${esc(x.team)}</div>${kind ? `<b class="${kind === 'W' ? 'good' : 'bad'}">${streak}</b>` : ''}<span class="tiny muted">${x.pos ? '#' + x.pos : ''}</span></div>
        <div class="tiny muted">${flag(x.country)} ${esc(x.league)} · ${esc(x.country)} · ${x.p || 0} played · ${x.pts || 0} pts · W${x.w || 0} D${x.d || 0} L${x.l || 0} · GD ${(x.gd || 0) > 0 ? '+' : ''}${x.gd || 0} · ${strength(x)==null?'Strength N/A':'Strength '+Math.round(strength(x))+'/100'}</div>
        <div class="row" style="gap:6px;margin-top:5px;align-items:center"><div class="grow" style="height:6px;background:var(--line);border-radius:8px;overflow:hidden"><div style="height:6px;width:${pct}%;background:var(--green,#22c55e);border-radius:8px"></div></div><span class="tiny muted">${pct}% pts</span></div>
        <div class="tiny muted">${esc(last)} · Form ${esc(x.form || 'N/A')}</div>${next}
      </div>${action}</div>`;
  }
  function intelligenceTab(parts) {
    const wireTop = () => Array.from(document.querySelectorAll('[data-lgtab]')).forEach((b) => { b.onclick = () => { state.lgTab = b.dataset.lgtab; PR.render(); window.scrollTo(0, 0); }; });
    const data = INTEL.data;
    if (!data) {
      parts.push(INTEL.loading ? skeleton(7) : `<div class="card empty">${esc(INTEL.error || 'Loading team intelligence…')}<br><button class="btn" id="intel-retry">Try again</button></div>`);
      view().innerHTML = parts.join(''); wireTop();
      const retry = $('#intel-retry'); if (retry) retry.onclick = () => loadInsights(true).then(() => PR.render());
      if (!INTEL.loading && !INTEL.error) loadInsights(false).then(() => PR.render());
      return;
    }
    const tab = state.lgIntelTab || 'leaders';
    const tabs = [['leaders','All teams'],['fixtures','Upcoming matchups'],['winning','Winning streaks'],['losing','Losing streaks'],['following','Following']];
    parts.push(`<div class="card compact"><div class="row" style="gap:6px;flex-wrap:wrap">${tabs.map(([id,label]) => `<button class="btn sm ${tab === id ? 'primary' : ''}" data-intel-tab="${id}">${label}</button>`).join('')}</div>
      <div class="tiny muted" style="margin-top:7px">Verified current-season tables · ${data.league_count || 0} eligible leagues · ${(data.fixtures || []).length} upcoming matchups · updated ${esc(data.generated || 'unknown')}${INTEL.stale ? ' · saved copy' : ''}</div></div>`);
    const q = (state.q || '').trim().toLowerCase();
    const matches = x => !q || [x.team,x.league,x.country].some(v => String(v || '').toLowerCase().includes(q));
    const allTeams = (data.leaders || []).flatMap((l) => (l.teams || []).map((t) => ({...t, league:l.league, country:l.country, slug:l.slug, teams_div:l.teams_div, season:l.season})));
    const pct = (n,d) => d > 0 && n != null ? Math.round(n/d*100) + '%' : 'N/A';
    const profile = (name,p,venue) => {
      if (!p) return '<div class="tiny muted">Verified profile unavailable for this club.</div>';
      const split = venue === 'home' ? p.h : p.a;
      return `<div class="card compact"><div class="b">${esc(name)} · ${venue === 'home' ? 'Home' : 'Away'} profile</div>
        <div class="tiny muted">League position #${p.pos || 'N/A'} · ${p.p || 0} played · ${p.pts || 0} pts · GD ${p.gd > 0 ? '+' : ''}${p.gd ?? 'N/A'} · form ${esc(p.form || 'N/A')}</div>
        <div class="tiny">Overall: ${p.gf ?? 'N/A'} scored / ${p.ga ?? 'N/A'} conceded · W${p.w ?? 'N/A'} D${p.d ?? 'N/A'} L${p.l ?? 'N/A'}</div>
        <div class="tiny muted">${venue === 'home' ? 'Home' : 'Away'} split: ${split && split.p ? split.gf + ' scored / ' + split.ga + ' conceded · ' + split.w + 'W ' + split.d + 'D ' + split.l + 'L in ' + split.p + ' matches' : 'No venue-specific matches published'}</div></div>`;
    };
    if (tab === 'leaders') {
      const sort = state.intelSort || 'strength';
      const venue = state.intelVenue || 'all';
      const minimum = Number(state.intelMin || 0);
      let rows = allTeams.filter(x => (!q || [x.team,x.league,x.country].some(v => String(v || '').toLowerCase().includes(q))) &&
        (venue === 'all' || (x[venue] && x[venue].p > 0)) && (x.p || 0) >= minimum);
      const formScore = x => String(x.form || '').split('').reduce((n,c,i)=>n+(c==='W'?(5-i):c==='D'?0:-(5-i)),0);
      const rate=(x,n,d)=>Number(d>0?Number(x[n]||0)/d:0);
      const metric = {strength:(a,b)=>(strength(b)||0)-(strength(a)||0), ppg:(a,b)=>rate(b,'pts',b.p)-rate(a,'pts',a.p),
        winrate:(a,b)=>rate(b,'w',b.p)-rate(a,'w',a.p), points:(a,b)=>(b.pts||0)-(a.pts||0),
        position:(a,b)=>(a.pos||999)-(b.pos||999), form:(a,b)=>formScore(b)-formScore(a),
        goals:(a,b)=>rate(b,'gf',b.p)-rate(a,'gf',a.p), defence:(a,b)=>rate(a,'ga',a.p)-rate(b,'ga',b.p),
        gd:(a,b)=>rate(b,'gd',b.p)-rate(a,'gd',a.p),
        home:(a,b)=>rate(b.home||{},'pts',(b.home||{}).p)-rate(a.home||{},'pts',(a.home||{}).p),
        away:(a,b)=>rate(b.away||{},'pts',(b.away||{}).p)-rate(a.away||{},'pts',(a.away||{}).p),
        fixtures:(a,b)=>String(a.next&&a.next.ko||'9999').localeCompare(String(b.next&&b.next.ko||'9999'))};
      rows.sort(metric[sort] || metric.points);
      parts.push(`<div class="card compact"><div class="row" style="gap:7px;flex-wrap:wrap">
        <label class="tiny muted">Sort <select id="intel-sort" class="select"><option value="strength">Overall strength</option><option value="ppg">Points per game</option><option value="winrate">Win rate</option><option value="gd">Goal difference / game</option><option value="position">League position</option><option value="form">Recent form</option><option value="goals">Scoring rate</option><option value="defence">Defensive rate</option><option value="home">Home points / game</option><option value="away">Away points / game</option><option value="fixtures">Next fixture</option><option value="points">Total points</option></select></label>
        <label class="tiny muted">Venue <select id="intel-venue" class="select"><option value="all">All teams</option><option value="home">Home sample</option><option value="away">Away sample</option></select></label>
        <label class="tiny muted">Minimum played <select id="intel-min" class="select"><option value="0">Any</option><option value="5">5+</option><option value="10">10+</option><option value="15">15+</option></select></label>
      </div><div class="tiny muted" style="margin-top:6px">${rows.length} teams · overall strength blends points-per-game, win rate, recent form and goal difference per game. Venue rates use published home/away samples; missing samples remain N/A.</div></div>`);
      if (!rows.length) parts.push('<div class="card empty">No teams match these filters.</div>');
      rows.forEach(x => parts.push(`<div class="card compact">${intelTeamRow(x,null)}</div>`));
    } else if (tab === 'fixtures') {
      const sort = state.intelFixtureSort || 'soonest';
      const now = Date.now();
      const stamp = x => { const d = new Date(String(x.ko || '').replace(' ','T') + ':00+02:00'); return Number.isNaN(d.getTime()) ? 0 : d.getTime(); };
      let fixtures = (data.fixtures || []).filter(x => !q || [x.home,x.away,x.league,x.country].some(v => String(v || '').toLowerCase().includes(q)));
      fixtures = fixtures.filter(x => stamp(x) > now - 2*3600000);
      if (sort === 'today') fixtures = fixtures.filter(x => new Date(stamp(x)).toLocaleDateString('en-CA',{timeZone:'Africa/Johannesburg'}) === new Date().toLocaleDateString('en-CA',{timeZone:'Africa/Johannesburg'}));
      if (sort === '24h') fixtures = fixtures.filter(x => stamp(x) <= now + 86400000);
      if (sort === '48h') fixtures = fixtures.filter(x => stamp(x) <= now + 172800000);
      if (sort === 'week') fixtures = fixtures.filter(x => stamp(x) <= now + 7*86400000);
      if (sort === 'balanced') fixtures.sort((a,b)=>Math.abs((strength(a.home_profile)||0)-(strength(a.away_profile)||0))-Math.abs((strength(b.home_profile)||0)-(strength(b.away_profile)||0)));
      else if (sort === 'dominant') fixtures.sort((a,b)=>Math.abs((strength(b.home_profile)||0)-(strength(b.away_profile)||0))-Math.abs((strength(a.home_profile)||0)-(strength(a.away_profile)||0)));
      else fixtures.sort((a,b)=>stamp(a)-stamp(b));
      parts.push(`<div class="card compact"><div class="row" style="gap:7px;flex-wrap:wrap"><label class="tiny muted">Fixture window <select id="intel-fixture-sort" class="select"><option value="soonest">All upcoming</option><option value="today">Playing today</option><option value="24h">Next 24 hours</option><option value="48h">Next 48 hours</option><option value="week">This week</option><option value="balanced">Most evenly matched</option><option value="dominant">Biggest strength gap</option></select></label></div><div class="tiny muted" style="margin-top:6px">${fixtures.length} scheduled fixtures with both clubs present in a verified current-season table. Kick-off times are published in South African time (SAST).</div></div>`);
      if (!fixtures.length) parts.push('<div class="card empty">No verified upcoming matchups in this time window.</div>');
      fixtures.forEach((x,i) => {
        const hp=x.home_profile, ap=x.away_profile;
        const h2h=(x.h2h||[]).length ? (x.h2h||[]).map(h=>`<div class="tiny muted">${esc(h.ko)} · ${esc(h.home)} ${h.hg}–${h.ag} ${esc(h.away)}</div>`).join('') : '<div class="tiny muted">No current-season head-to-head results published.</div>';
        parts.push(`<details class="card compact"><summary class="tap"><div class="b">${esc(x.home)} v ${esc(x.away)}</div><div class="tiny muted">${esc(x.ko)} SAST · ${esc(x.league)} · ${esc(x.country)}</div><div class="tiny muted">Home #${hp.pos} · ${hp.pts} pts vs Away #${ap.pos} · ${ap.pts} pts · expand matchup research</div></summary>
          <div class="divider" style="margin:8px 0"></div><div class="lineup">${profile(x.home,hp,'home')}${profile(x.away,ap,'away')}</div>
          <div class="card compact"><div class="b">Recent head-to-head (current season)</div>${h2h}</div>
          <div class="tiny muted">Comparison is descriptive, not a bet recommendation. It uses current-season standings and home/away splits only; it does not imply a probability edge or substitute for confirmed line-ups, opponent-strength review, or live SportyBet prices.</div>
        </details>`);
      });
    } else if (tab === 'winning' || tab === 'losing') {
      const kind = tab === 'winning' ? 'W' : 'L';
      const rows = (tab === 'winning' ? data.winning_streaks : data.losing_streaks || []).filter(matches => !q || [matches.team,matches.league,matches.country].some(v=>String(v||'').toLowerCase().includes(q)));
      parts.push(`<div class="card tiny muted">${kind === 'W' ? 'Winning' : 'Losing'} runs are consecutive results in the current season. Only runs of 3+ completed matches are listed.</div>`);
      if (!rows.length) parts.push(`<div class="card empty">No qualifying ${kind === 'W' ? 'winning' : 'losing'} streaks match this search.</div>`);
      rows.forEach(x => parts.push(`<div class="card compact">${intelTeamRow(x,kind)}</div>`));
    } else {
      const rows=teamWatchlist();
      parts.push(`<div class="card tiny muted">Follow a team to receive one reminder when its next fixture is scheduled for today or tomorrow. ${rows.length}/100 teams followed.</div>`);
      if (!rows.length) parts.push('<div class="card empty">You are not following any teams yet. Use Follow beside a team.</div>');
      const detailMap=new Map(allTeams.map(x=>[watchKey(x),x]));
      rows.forEach(x=>parts.push(`<div class="card compact">${intelTeamRow({...x,...(detailMap.get(watchKey(x))||{})},null,true)}</div>`));
    }
    view().innerHTML=parts.join(''); wireTop();
    Array.from(document.querySelectorAll('[data-intel-tab]')).forEach(b=>{b.onclick=()=>{state.lgIntelTab=b.dataset.intelTab;PR.render();};});
    const bindSelect=(id,key)=>{const el=$('#'+id);if(el)el.value=state[key]||el.value; if(el)el.onchange=()=>{state[key]=el.value;PR.render();};};
    bindSelect('intel-sort','intelSort'); bindSelect('intel-venue','intelVenue'); bindSelect('intel-min','intelMin'); bindSelect('intel-fixture-sort','intelFixtureSort');
    Array.from(document.querySelectorAll('[data-intel-team]')).forEach(el=>{el.onclick=()=>PR.openTeam(el.dataset.intelTeam,el.dataset.intelCountry,el.dataset.intelDiv);});
    Array.from(document.querySelectorAll('[data-watch-team]')).forEach(b=>{b.onclick=e=>{e.stopPropagation();const key=b.dataset.watchTeam;const x=allTeams.find(r=>watchKey(r)===key);if(!x)return;const rows=teamWatchlist();if(!rows.some(r=>watchKey(r)===key)){if(rows.length>=100){toast('Maximum 100 followed teams');return;}rows.push({team:x.team,league:x.league,country:x.country,slug:x.slug,teams_div:x.teams_div||''});}saveTeamWatchlist(rows);PR.render();toast('Team added to your followed teams');};});
    Array.from(document.querySelectorAll('[data-unwatch-team]')).forEach(b=>{b.onclick=()=>{saveTeamWatchlist(teamWatchlist().filter(x=>watchKey(x)!==b.dataset.unwatchTeam));PR.render();};});
  }

  // Home-page entry point and compact Team Intelligence preview. Keep navigation independent
  // of the league-browser subtab so this destination is reachable with one tap from anywhere.
  PR.refreshTeamIntelligence = async function (force) { return await loadInsights(!!force); };
  PR.openTeamIntelligence = function () {
    state.lgTab = 'intel';
    state.lgIntelTab = state.lgIntelTab || 'leaders';
    if (state.tab === 'leagues' && !state.stack.length) PR.render();
    else PR.setTab('leagues');
  };
  PR.teamIntelligenceCard = function () {
    if (!INTEL.data && !INTEL.loading && !INTEL.error) {
      loadInsights(false).then(() => { if (state.tab === 'home' && !state.stack.length) PR.render(); });
    }
    const data = INTEL.data;
    const wins = data && Array.isArray(data.winning_streaks) ? data.winning_streaks : [];
    const losses = data && Array.isArray(data.losing_streaks) ? data.losing_streaks : [];
    const leaders = data && Array.isArray(data.leaders) ? data.leaders : [];
    const winPreview = wins.slice(0, 2).map((x) => `<span class="home-intel-chip win">${esc(x.team)} <b>W${esc(x.streak || 0)}</b></span>`).join('');
    const lossPreview = losses.slice(0, 2).map((x) => `<span class="home-intel-chip loss">${esc(x.team)} <b>L${esc(x.streak || 0)}</b></span>`).join('');
    const stamp = data && data.generated ? `Updated ${esc(data.generated)}` : (INTEL.loading ? 'Refreshing worldwide team research…' : (INTEL.error ? 'Research temporarily unavailable' : 'Loading current-season research…'));
    return `<section class="card home-team-intel">
      <div class="row" style="align-items:center;gap:10px">
        <div class="lg-ic">${icon('trophy')}</div>
        <div class="grow"><div class="b">Team Intelligence</div><div class="tiny muted">League standings · form · winning and losing streaks · next fixtures</div></div>
        <button type="button" class="btn sm primary" id="home-team-intel-open">Explore</button>
      </div>
      <div class="home-intel-stats">
        <div><b>${data ? leaders.length : '–'}</b><span>Leagues</span></div>
        <div><b>${data ? wins.length : '–'}</b><span>Winning runs</span></div>
        <div><b>${data ? losses.length : '–'}</b><span>Losing runs</span></div>
      </div>
      ${data ? `<div class="home-intel-preview">${winPreview || '<span class="tiny muted">No qualifying winning streaks</span>'}</div><div class="home-intel-preview">${lossPreview || '<span class="tiny muted">No qualifying losing streaks</span>'}</div>` : ''}
      <div class="tiny muted" style="margin-top:7px">${stamp} · research refreshes every 30 minutes</div>
    </section>`;
  };

  // ------------------------------------------------------------------ TAB: league browser
  PR.views.leagues = function () {
    if (PR.resources && LG.idx) loadIndex(false).catch(() => {});
    const parts = [];
    const sum = LG.idx && LG.idx.summary;
    parts.push(`<div class="lg-head"><div class="grow"><div class="b">${icon('trophy', 'sm')} Leagues</div><div class="tiny muted">Tables, results &amp; fixtures — every competition on the public feed</div></div>
      ${LG.idx ? `<span class="tiny muted">${LG.idx.count} competitions · ${new Set((LG.idx.leagues || []).map((x) => x.country)).size} countries${LG.idxStale ? ' · saved copy' : ''}</span>` : ''}</div>`);
    if (sum) parts.push(`<div class="tiny muted" style="margin:2px 4px 0">Data collection: <b>${sum.active}</b> active · <b>${sum.eligible}</b> model-eligible${sum.collecting ? ` · <b>${sum.collecting}</b> still collecting stats` : ''}${sum.no_stats ? ` · <b>${sum.no_stats}</b> where the provider publishes no stats (corners/cards N/A)` : ''}${sum.data_error ? ` · ${sum.data_error} data error${sum.data_error === 1 ? '' : 's'}` : ''}. One bad league never stops the worldwide scan.</div>`);
    parts.push(`<div class="card compact" style="margin-bottom:8px">${segmented([['comps', `${icon('trophy', 'sm')} Competitions`], ['fixtures', `${icon('calendar', 'sm')} Fixtures`], ['intel', `${icon('trend', 'sm')} Team Intelligence`]], state.lgTab, 'lgtab')}</div>`);
    const wireSeg = () => Array.from(document.querySelectorAll('[data-lgtab]')).forEach((b) => { b.onclick = () => { state.lgTab = b.dataset.lgtab; PR.render(); window.scrollTo(0, 0); }; });
    if (state.lgTab === 'fixtures') { fixturesTab(parts); return; }
    if (state.lgTab === 'intel') { if (PR.resources && INTEL.data) loadInsights(false).catch(() => {}); intelligenceTab(parts); return; }
    parts.push(`<div class="row" style="padding:0 4px 6px;gap:8px"><div class="grow tiny muted">${LG.idx ? `${LG.idx.count} competitions` : ''} · tap a league to open it · the search bar above filters everything</div>${select('lg-sort', [['country', 'Sort: Country'], ['name', 'Sort: Name'], ['next', 'Sort: Next fixture'], ['played', 'Sort: Most played'], ['teams', 'Sort: Most teams']], state.lgSort || 'country')}</div>`);
    if (!LG.idx) {
      if (!LG.loading) parts.push(LG.error ? `<div class="card empty">Could not load the league data (${esc(LG.error)}).<br><button class="btn" id="lg-retry">Try again</button></div>` : skeleton(8));
      else parts.push(skeleton(8));
      view().innerHTML = parts.join('');
      const r = $('#lg-retry'); if (r) r.onclick = () => loadIndex(true).then(() => PR.render());
      wireSeg();
      if (!LG.loading && !LG.error) loadIndex(false).then(() => PR.render());
      return;
    }
    const q = (state.q || '').trim().toLowerCase();
    const sort = state.lgSort || 'country';
    let rows = (LG.idx.leagues || []).filter((x) => !q || (x.league || '').toLowerCase().includes(q) || (x.country || '').toLowerCase().includes(q));
    if (!rows.length) parts.push(`<div class="card empty small">No league matches the search.</div>`);
    const rowCard = (x, showCountry) => `<div class="lg-row tap" data-lg="${esc(x.slug)}"><div class="lg-ic">${x.table ? icon('trophy') : flag(x.country)}</div>
      <div class="grow"><div class="b">${showCountry ? `${flag(x.country)} ` : ''}${esc(x.league)}</div><div class="tiny muted">${showCountry ? (x.country || '') : ''}${showCountry && x.teams ? ' · ' : ''}${x.teams ? `${x.teams} teams` : ''}${x.played ? ` · ${x.played} played` : ''}${x.season ? ` · ${x.season}` : ''}</div></div>
      <div class="lg-right">${x.next ? `<div class="tiny muted">next</div><div class="b" style="font-size:13px">${esc(koShort(x.next))}</div>` : ''}</div></div>`;
    if (sort === 'country') {
      let lastCountry = null;
      rows.forEach((x) => {
        if (x.country !== lastCountry) {
          if (lastCountry !== null) parts.push('</div>');
          parts.push(`<div class="card compact"><div class="comp-head">${flag(x.country)} ${esc(x.country || 'Other')}</div>`);
          lastCountry = x.country;
        }
        parts.push(rowCard(x, false));
      });
      if (lastCountry !== null) parts.push('</div>');
    } else {
      const srt = rows.slice().sort((a, b) =>
        sort === 'name' ? (a.league || '').localeCompare(b.league || '') :
        sort === 'next' ? String(a.next || '9999-12-31').localeCompare(String(b.next || '9999-12-31')) :
        sort === 'played' ? (b.played || 0) - (a.played || 0) || (a.league || '').localeCompare(b.league || '') :
        (b.teams || 0) - (a.teams || 0) || (a.league || '').localeCompare(b.league || ''));
      parts.push(`<div class="card compact">${srt.map((x) => rowCard(x, true)).join('')}</div>`);
    }
    // team search: the query matches clubs worldwide (not just leagues)
    if (q) {
      if (!state.teamIdx) PR.loadTeamIndex().then((j) => { if (j) PR.render(); });
      const tIdx = state.teamIdx;
      const hits = tIdx ? (tIdx.teams || []).filter((t) => (t.n || '').toLowerCase().includes(q)).slice(0, 12) : [];
      if (hits.length) {
        parts.push(`<div class="card compact"><div class="comp-head">Teams (${hits.length}${tIdx && hits.length >= 12 ? '+' : ''})</div>${hits.map((t) => `<div class="lg-row tap" data-lgtm="${esc(t.n)}|${esc(t.c)}|${esc(t.d)}"><div class="lg-ic">${badge(t.n, null, 24)}</div><div class="grow"><div class="b">${esc(t.n)}</div><div class="tiny muted">${flag(t.c)} ${esc(t.c || '')} · ${esc(t.l || '')}</div></div></div>`).join('')}</div>`);
      } else if (tIdx && !rows.length) parts.push(`<div class="card empty small">No club matches the search either.</div>`);
    }
    parts.push(`<div class="tiny muted" style="margin:10px 4px 18px">Updated every 30 minutes from the public live-score archive · ${LG.idx.count} competitions · season history accumulates each matchday.</div>`);
    view().innerHTML = parts.join('');
    const so = $('#lg-sort'); if (so) so.onchange = (e) => { state.lgSort = e.target.value; PR.render(); };
    $$('#view [data-lg]').forEach((el) => { el.onclick = () => openLeague(el.dataset.lg); });
    $$('[data-lgtm]').forEach((el) => { el.onclick = () => { const p = el.dataset.lgtm.split('|'); PR.openTeam(p.slice(0, -2).join('|'), p[p.length - 2], p[p.length - 1]); }; });
    wireSeg();
  };

  // ------------------------------------------------------------------ TAB: fixtures across all competitions
  // One list of every upcoming fixture the public feed publishes (fixtures.json, published with the
  // league data every scan) — fixtures used to be visible only by opening leagues one by one.
  function fixturesTab(parts) {
    const q = (state.q || '').trim().toLowerCase();
    if (PR.resources && LG.fx) loadFixtures(false).catch(() => {});
    if (!LG.fx && !LG.fxError) {
      parts.push(skeleton(8));
      view().innerHTML = parts.join('');
      loadFixtures(true).then(() => PR.render()).catch(() => PR.render());
      return;
    }
    if (!LG.fx) {
      parts.push(`<div class="card empty">Could not load the fixtures list (${esc(LG.fxError || 'unavailable')}).<br><button class="btn" id="lg-fx-retry">Try again</button></div>`);
      view().innerHTML = parts.join('');
      const r = $('#lg-fx-retry'); if (r) r.onclick = () => { LG.fxError = null; loadFixtures(true).then(() => PR.render()).catch(() => PR.render()); };
      return;
    }
    const all = LG.fx.fixtures || [];
    const rows = all.filter((f) => !q || (f.home || '').toLowerCase().includes(q) || (f.away || '').toLowerCase().includes(q) || (f.league || '').toLowerCase().includes(q) || (f.country || '').toLowerCase().includes(q));
    // fixtures inside the analysis window get the Match Center; the rest open their league page
    const winKeys = new Set();
    (state.data.fixtures || []).forEach((f) => { const day = String(f.kickoff).slice(0, 10); winKeys.add(`${day}|${f.home}|${f.away}`); winKeys.add(`${day}|${f.away}|${f.home}`); });
    const inWin = (f) => { const day = String(f.ko).slice(0, 10); return winKeys.has(`${day}|${f.home}|${f.away}`); };
    parts.push(`<div class="card small"><b>Every upcoming fixture, all competitions</b> — ${all.length} matches in the next ${LG.fx.days || 10} days${LG.fxStale ? ' (saved copy)' : ''}. Matches in today's analysis open the Match Center; the rest open their league.</div>`);
    if (!rows.length) parts.push(`<div class="card empty small">No fixture matches the search.</div>`);
    const byDay = {};
    rows.forEach((f) => { const day = String(f.ko).slice(0, 10); (byDay[day] = byDay[day] || []).push(f); });
    const days = Object.keys(byDay).sort();
    const dayParts = [];
    for (const day of days) {
      const list = byDay[day];
      dayParts.push(`<div class="comp-head">${esc(dayName(day))} · ${list.length}</div><table class="tbl" style="margin-top:2px">${list.map((f) => {
        const fixtureId = `${String(f.ko).slice(0, 10)}|${f.country}|${f.home}|${f.away}`;
        return `<tr class="tap" data-lgfx2="1" data-day="${esc(String(f.ko).slice(0, 10))}" data-home="${esc(f.home)}" data-away="${esc(f.away)}" data-slug="${esc(f.slug)}"><td class="tiny muted nowrap">${esc(koTime(f.ko))}</td><td><div class="res-line">${badge(f.home, null, 20)}<span class="tm">${esc(f.home)}</span><span class="sc muted">v</span><span class="tm">${esc(f.away)}</span>${badge(f.away, null, 20)}</div><div class="tiny muted">${flag(f.country)} ${esc(f.league)}${inWin(f) ? ' · <b class="good">in today&#8217;s analysis</b>' : ''}</div></td><td style="width:34px"><button type="button" class="icon-btn" data-lg-fav="1" data-fav-id="${esc(fixtureId)}" data-fav-eid="${esc(f.eid || '')}" data-fav-ko="${esc(f.ko)}" data-fav-home="${esc(f.home)}" data-fav-away="${esc(f.away)}" data-fav-league="${esc(f.league)}" data-fav-country="${esc(f.country)}" aria-label="Favourite fixture">${PR.isFav(fixtureId) ? '★' : '☆'}</button></td></tr>`;
      }).join('')}</table>`);
    }
    if (days.length) parts.push(`<div class="card compact">${dayParts.join('')}</div>`);
    parts.push(`<div class="tiny muted" style="margin:10px 4px 18px">Same public live-score archive as the league pages · updated every 30 minutes with each scan.</div>`);
    view().innerHTML = parts.join('');
    $('[data-lg-fav]').forEach((b) => {
      b.onclick = (e) => {
        e.preventDefault(); e.stopPropagation();
        PR.toggleFavRecord({id:b.dataset.favId, eid:b.dataset.favEid, ko:b.dataset.favKo, home:b.dataset.favHome,
          away:b.dataset.favAway, league:b.dataset.favLeague, country:b.dataset.favCountry});
      };
    });
    $('[data-lgfx2]').forEach((el) => {
      el.onclick = (e) => { if (e.target.closest('[data-lg-fav]')) return;
        const day = el.dataset.day, home = el.dataset.home, away = el.dataset.away;
        const w = (state.data.fixtures || []).find((f) => f.kickoff.slice(0, 10) === day && ((f.home === home && f.away === away) || (f.home === away && f.away === home)));
        if (w) PR.openMatch(w.id, w.d); else PR.openLeague(el.dataset.slug);
      };
    });
    Array.from(document.querySelectorAll('[data-lgtab]')).forEach((b) => { b.onclick = () => { state.lgTab = b.dataset.lgtab; PR.render(); window.scrollTo(0, 0); }; });
  }

  // ------------------------------------------------------------------ PAGE: one league
  function openLeague(slug) {
    state.lgSeg = 'table';
    PR.push({ type: 'league', slug });
  }
  PR.openLeague = openLeague;
  PR.pages.league = function (page) {
    if (PR.resources && detailCached(page.slug)) loadDetail(page.slug).catch(() => {});
    const d = detailCached(page.slug);
    const idxRow = (LG.idx && (LG.idx.leagues || []).find((x) => x.slug === page.slug)) || null;
    const parts = [head(
      esc(idxRow ? idxRow.league : (d ? d.league : 'League')),
      `${flag(idxRow ? idxRow.country : (d && d.country))} ${esc((idxRow && idxRow.country) || (d && d.country) || '')}${idxRow && idxRow.season ? ` · ${esc(idxRow.season)}` : ''} · ${(idxRow && idxRow.teams) || (d && d.teams) || '–'} teams · ${(idxRow && idxRow.played) || (d && d.played) || '–'} played`,
      `<span class="tiny muted">updated ${esc(fetchStamp((idxRow && idxRow.fetched) || (d && d.fetched)))}</span>`
    )];
    if (!d) {
      ensureDetail(page.slug);
      parts.push(skeleton(8));
      view().innerHTML = parts.join(''); wireBack(); return;
    }
    if (d.error) { parts.push(`<div class="card empty">Could not load this league (${esc(d.error)}).<br><button class="btn" id="lg-retry">Try again</button></div>`); view().innerHTML = parts.join(''); wireBack(); return; }
    // data-quality status from the coverage registry (the scanner's machine-readable registry)
    const st = d.status || (idxRow && idxRow.status);
    const sq = (idxRow && idxRow.stats) || d.stats || null;
    const reason = d.status_reason || '';
    if (st) {
      const cls = st === 'ACTIVE' ? 'good' : (st === 'FINISHED' ? '' : 'warn');
      const label = { ACTIVE: 'active', UPCOMING: 'upcoming', FINISHED: 'finished', DATA_ERROR: 'data error' }[st] || st;
      let statsChip = '';
      if (sq) {
        if (sq.publishes === false) statsChip = '<span class="chip warn">provider publishes no stats</span>';
        else if (sq.total == null) statsChip = '<span class="chip">no stats window yet</span>';
        else if (sq.pct >= 0.99) statsChip = `<span class="chip good">stats ${sq.n}/${sq.total} · up to date</span>`;
        else statsChip = `<span class="chip">stats ${sq.n}/${sq.total} (${Math.round(sq.pct * 100)}%) · collecting</span>`;
      }
      const earlier = (idxRow && idxRow.earlier) || d.earlier || {};
      const earlierTxt = Object.entries(earlier).slice(0, 2).map(([s, n]) => `${n} from ${s}`).join(' · ');
      parts.push(`<div class="chips small-chips" style="margin-top:-4px"><span class="chip ${cls}">${icon('shield', 'sm')} ${label}</span>${idxRow && idxRow.eligible === true ? '<span class="chip good">model-eligible</span>' : (idxRow && idxRow.eligible === false ? '<span class="chip warn">not model-eligible</span>' : '')}${statsChip}${earlierTxt ? `<span class="chip">${esc(earlierTxt)}</span>` : ''}${reason && !/^latest result \d{4}/.test(reason) ? `<span class="chip">${esc(reason)}</span>` : ''}</div>`);
    }
    let seg = state.lgSeg;
    if (seg === 'table' && !(d.table && d.table.length)) seg = 'results';
    const items = [];
    if (d.table && d.table.length) items.push(['table', `${icon('chart', 'sm')} Table`]);
    items.push(['trends', `${icon('trend', 'sm')} Trends`], ['results', `${icon('ball', 'sm')} Results`], ['fixtures', `${icon('calendar', 'sm')} Fixtures`], ['teams', `${icon('users', 'sm')} Teams`], ['news', `${icon('doc', 'sm')} News`]);
    parts.push(`<div class="card compact">${segmented(items, seg, 'lseg')}</div>`);
    if (seg === 'trends') {
      leagueTrends(parts, d);
    } else if (seg === 'teams') {
      leagueTeams(parts, d);
    } else if (seg === 'news') {
      leagueNews(parts, d);
    } else if (seg === 'table') {
      const teamAttrs = (name) => ` class="tap" data-lgteam="${esc(name)}" data-country="${esc(d.country || '')}" data-div="${esc(d.teams_div || '')}"`;
      const ts = state.lgTableSort || 'pts';
      const tbl = d.table.slice().sort((a, b) =>
        ts === 'gd' ? (b.gd - a.gd) || (b.pts - a.pts) || (a.team || '').localeCompare(b.team || '') :
        ts === 'gf' ? (b.gf - a.gf) || (b.pts - a.pts) || (a.team || '').localeCompare(b.team || '') :
        ts === 'name' ? (a.team || '').localeCompare(b.team || '') :
        (a.pos - b.pos));
      const gd = (x) => (x.gd > 0 ? '+' : '') + x.gd;
      parts.push(`<div class="card compact"><div class="row" style="gap:8px"><div class="grow"><div class="b">Standings</div><div class="tiny muted">pts · gd · gf · form = last five · tap a team for its profile</div></div>${select('lg-tsort', [['pts', 'Sort: Points'], ['gd', 'Sort: GD'], ['gf', 'Sort: Goals for'], ['name', 'Sort: Name']], ts)}</div>
        <div class="league-standings-wrap" role="region" aria-label="League standings table" tabindex="0"><div class="tiny muted standings-scroll-hint">Swipe sideways to view all columns</div><table class="tbl head table league-standings" style="margin-top:6px"><tr><th>#</th><th>Team</th><th class="right">P</th><th class="right">W-D-L</th><th class="right">GF</th><th class="right">GA</th><th class="right">GD</th><th class="right">Pts</th><th class="right">Form</th></tr>
        ${tbl.map((x) => `<tr${teamAttrs(x.team)}><td class="muted">${x.pos}</td><td><div class="tname">${badge(x.team, null, 22)}<span class="nm">${esc(x.team)}</span></div></td><td class="right">${x.p}</td><td class="right">${x.w}-${x.d}-${x.l}</td><td class="right">${x.gf}</td><td class="right">${x.ga}</td><td class="right">${gd(x)}</td><td class="right b">${x.pts}</td><td class="right">${x.form ? formBadges(x.form.split('')) : '<span class="tiny muted">–</span>'}</td></tr>`).join('')}</table></div></div>`);
      const half = (key, title) => {
        const rows = tbl.map((x) => ({ team: x.team, h: x[key] })).filter((r) => r.h && r.h.p)
          .sort((a, b) => (b.h.pts - a.h.pts) || ((b.h.gf - b.h.ga) - (a.h.gf - a.h.ga)) || (b.h.gf - a.h.gf));
        if (!rows.length) return '';
        return `<div class="b tiny" style="margin-top:10px">${title} record</div><div class="league-splits-wrap"><table class="tbl head league-splits" style="margin-top:2px"><tr><th>Team</th><th class="right">P</th><th class="right">W-D-L</th><th class="right">GF</th><th class="right">GA</th><th class="right">Pts</th></tr>
          ${rows.map((r) => `<tr${teamAttrs(r.team)}><td><div class="tname">${badge(r.team, null, 20)}<span class="nm">${esc(r.team)}</span></div></td><td class="right">${r.h.p}</td><td class="right">${r.h.w}-${r.h.d}-${r.h.l}</td><td class="right">${r.h.gf}</td><td class="right">${r.h.ga}</td><td class="right b">${r.h.pts}</td></tr>`).join('')}</table></div>`;
      };
      if (d.table.some((x) => x.h && x.h.p)) {
        parts.push(`<div class="card compact"><div class="b">Home &amp; away splits</div>${half('h', 'Home')}${half('a', 'Away')}</div>`);
      }
    } else if (seg === 'results') {
      if (!(d.results && d.results.length)) parts.push(`<div class="card empty">No finished matches in the archive yet.</div>`);
      else {
        // the day archive only covers days the scanner analysed (newest first) — gate taps on that
        const availDays = new Set(((state.data.history || {}).days || []).map((x) => x.date));
        const oldest = [...availDays].sort()[0] || null;
        const byDay = {};
        d.results.forEach((r) => { const day = r.ko.slice(0, 10); (byDay[day] = byDay[day] || []).push(r); });
        const resRow = (r) => {
          const day = r.ko.slice(0, 10);
          const tap = availDays.has(day) ? ` class="tap" data-lgday="${day}" data-lghome="${esc(r.home)}" data-lgaway="${esc(r.away)}"` : '';
          return `<tr${tap}><td class="tiny muted nowrap">${esc(koTime(r.ko))}</td><td><div class="res-line">${badge(r.home, null, 20)}<span class="tm ${r.hg > r.ag ? 'won' : ''} tap" data-lgteam="${esc(r.home)}" data-country="${esc(d.country || '')}" data-div="${esc(d.teams_div || '')}">${esc(r.home)}</span><span class="sc">${r.hg} – ${r.ag}</span><span class="tm ${r.ag > r.hg ? 'won' : ''} tap" data-lgteam="${esc(r.away)}" data-country="${esc(d.country || '')}" data-div="${esc(d.teams_div || '')}">${esc(r.away)}</span>${badge(r.away, null, 20)}</div>${r.hth != null ? `<div class="tiny muted">HT ${r.hth}–${r.hta}</div>` : ''}</td></tr>`;
        };
        const days = Object.keys(byDay).sort((a, b) => b.localeCompare(a));
        parts.push(`<div class="card tiny muted" style="margin-top:-6px">Tap a match for the Match Center or that day's full archive${oldest ? ` (day archive from ${esc(dayName(oldest))})` : ''} — earlier results show the score here.</div>`);
        parts.push(`<div class="card compact">${days.map((day) => `<div class="comp-head">${esc(dayName(day))} · ${byDay[day].length}${availDays.has(day) ? '' : ' <span class="tiny muted">· final scores</span>'}</div><table class="tbl" style="margin-top:2px">${byDay[day].map(resRow).join('')}</table>`).join('')}</div>`);
      }
    } else {
      if (!(d.fixtures && d.fixtures.length)) parts.push(`<div class="card empty">No scheduled fixtures in the next three days.</div>`);
      else {
        const byDay = {};
        d.fixtures.forEach((f, i) => { const day = f.ko.slice(0, 10); (byDay[day] = byDay[day] || []).push([f, i]); });
        const days = Object.keys(byDay).sort((a, b) => a.localeCompare(b));
        parts.push(`<div class="card tiny muted" style="margin-top:-6px">Tap a fixture to open its Match Center once it enters the 24-hour analysis window.</div>`);
        parts.push(`<div class="card compact">${days.map((day) => `<div class="comp-head">${esc(dayName(day))}</div><table class="tbl" style="margin-top:2px">${byDay[day].map(([f, i]) => `<tr class="tap" data-lgfx="${i}"><td class="tiny muted nowrap">${esc(koTime(f.ko))}</td><td><div class="res-line">${badge(f.home, null, 20)}<span class="tm tap" data-lgteam="${esc(f.home)}" data-country="${esc(d.country || '')}" data-div="${esc(d.teams_div || '')}">${esc(f.home)}</span><span class="sc muted">v</span><span class="tm tap" data-lgteam="${esc(f.away)}" data-country="${esc(d.country || '')}" data-div="${esc(d.teams_div || '')}">${esc(f.away)}</span>${badge(f.away, null, 20)}</div></td></tr>`).join('')}</table>`).join('')}</div>`);
      }
    }
    parts.push(`<div class="tiny muted" style="margin:10px 4px 18px">Source: public live-score archive (all competitions it publishes). ${d.played} matches on record${d.table && d.table.length ? ' · knockout rounds have no table' : ''}.</div>`);
    view().innerHTML = parts.join('');
    wireBack();
    $$('[data-lseg]').forEach((b) => { b.onclick = () => { state.lgSeg = b.dataset.lseg; PR.render(); }; });
    const r = $('#lg-retry'); if (r) r.onclick = () => { delete LG.det[page.slug]; ensureDetail(page.slug); };
    if (seg === 'news' && PR.wireNewsLinks) PR.wireNewsLinks();
    const tsel = $('#lg-tsort'); if (tsel) tsel.onchange = (e) => { state.lgTableSort = e.target.value; PR.render(); };
    $$('[data-lgteam]').forEach((el) => { el.onclick = (e) => { e.stopPropagation(); PR.openTeam(el.dataset.lgteam, el.dataset.country, el.dataset.div); }; });
    $$('[data-lgday]').forEach((el) => {
      el.onclick = () => {
        const day = el.dataset.lgday;
        const fid = `${day}|${d.country || ''}|${el.dataset.lghome}|${el.dataset.lgaway}`;
        if (PR.fx(fid) || PR.dayRecord(fid)) PR.openMatch(fid);
        else { state.dayView = 'results'; PR.push({ type: 'day', date: day }); }
      };
    });
    $$('[data-lgfx]').forEach((el) => {
      const f = (d.fixtures || [])[+el.dataset.lgfx];
      if (!f) return;
      const day = f.ko.slice(0, 10);
      const inWin = (state.data.fixtures || []).find((x) => x.kickoff.slice(0, 10) === day && ((x.home === f.home && x.away === f.away) || (x.home === f.away && x.away === f.home)));
      // inside the app window: the index fixture; beyond it: the fixture id resolves the detail file or day archive
      if (inWin) PR.openMatch(inWin.id, inWin.d);
      else PR.openMatch(`${day}|${d.country || ''}|${f.home}|${f.away}`);
    });
  };

  // ------------------------------------------------------------------ league TREND tab (simplified: last 10 vs season)
  function leagueTrends(parts, d) {
    const t = d.trends;
    if (!t) { parts.push(`<div class="card empty">No finished matches on record yet — trends appear as results come in.</div>`); return; }
    const w10 = t.last10 || null, ws = t.season || null;
    if (!w10 && !ws) { parts.push(`<div class="card empty">Not enough finished matches for a trend yet (a window needs 5).</div>`); return; }
    const pctf = (v) => (v == null ? 'N/A' : Math.round(v * 100) + '%');
    const num2 = (v) => (v == null ? 'N/A' : String(Math.round(v * 100) / 100));
    const val = (w, k, fmt) => (w ? fmt(w[k]) : 'N/A');
    const note = (w, k) => (w && w.n && w[k + '_n'] != null && w[k + '_n'] < w.n ? ` <span class="tiny muted">(${w[k + '_n']}/${w.n})</span>` : '');
    const rowm = (label, k, fmt, notes) => `<tr><td>${label}</td><td class="right b">${val(w10, k, fmt)}${notes ? note(w10, k) : ''}</td><td class="right">${val(ws, k, fmt)}${notes ? note(ws, k) : ''}</td></tr>`;
    const th = (w, lbl) => `${lbl}${w && w.n ? ` <span class="tiny muted">· ${w.n} matches</span>` : ''}`;
    parts.push(`<div class="card compact"><div class="b">${icon('trend', 'sm')} Last 10 matches vs season</div>
      <table class="tbl head" style="margin-top:4px"><tr><th></th><th class="right">${th(w10, 'Last 10')}</th><th class="right">${th(ws, 'Season')}</th></tr>
      ${rowm('Avg goals', 'avg_goals', num2)}
      ${rowm('Over 1.5 goals', 'o15', pctf)}
      ${rowm('Over 2.5 goals', 'o25', pctf)}
      ${rowm('Over 3.5 goals', 'o35', pctf)}
      ${rowm('BTTS', 'btts', pctf)}
      ${rowm('Home win', 'home_win', pctf)}
      ${rowm('Draw', 'draw', pctf)}
      ${rowm('Away win', 'away_win', pctf)}
      ${rowm('Avg corners', 'avg_corners', num2, true)}
      ${rowm('Avg cards', 'avg_cards', num2, true)}
      </table></div>`);
    parts.push(`<div class="card tiny muted">Computed from published results only — a window needs at least 5 finished matches, thinner windows show N/A rather than a guess. Corners/cards use only matches whose statistics the provider publishes. Descriptive only — the prediction model does not use these numbers.</div>`);
  }

  // ------------------------------------------------------------------ league TEAMS tab
  function leagueTeams(parts, d) {
    const attrs = (name) => ` data-lgteam="${esc(name)}" data-country="${esc(d.country || '')}" data-div="${esc(d.teams_div || '')}"`;
    if (d.table && d.table.length) {
      const ts = state.lgTableSort || 'pts';
      const tbl = d.table.slice().sort((a, b) =>
        ts === 'gd' ? (b.gd - a.gd) || (b.pts - a.pts) || (a.team || '').localeCompare(b.team || '') :
        ts === 'gf' ? (b.gf - a.gf) || (b.pts - a.pts) || (a.team || '').localeCompare(b.team || '') :
        ts === 'name' ? (a.team || '').localeCompare(b.team || '') :
        (a.pos - b.pos));
      parts.push(`<div class="card compact"><div class="b">Teams (${d.table.length})</div><div class="tiny muted" style="margin-bottom:4px">tap a team for its profile, form and season numbers</div>
        <table class="tbl head table" style="margin-top:4px"><tr><th>#</th><th>Team</th><th class="right">P</th><th class="right">GF</th><th class="right">GA</th><th class="right">GD</th><th class="right">Pts</th><th class="right">Form</th></tr>
        ${tbl.map((x) => `<tr class="tap"${attrs(x.team)}><td class="muted">${x.pos}</td><td><div class="tname">${badge(x.team, null, 22)}<span class="nm">${esc(x.team)}</span></div></td><td class="right">${x.p}</td><td class="right">${x.gf}</td><td class="right">${x.ga}</td><td class="right">${x.gd > 0 ? '+' : ''}${x.gd}</td><td class="right b">${x.pts}</td><td class="right">${x.form ? formBadges(x.form.split('')) : '<span class="tiny muted">–</span>'}</td></tr>`).join('')}</table></div>`);
      return;
    }
    // knockout / insufficient data: list the teams that appear in the archived results
    const cnt = {};
    (d.results || []).forEach((r) => { cnt[r.home] = (cnt[r.home] || 0) + 1; cnt[r.away] = (cnt[r.away] || 0) + 1; });
    const teams = Object.entries(cnt).sort((a, b) => b[1] - a[1]).slice(0, 24);
    if (!teams.length) { parts.push(`<div class="card empty">No teams on record yet.</div>`); return; }
    parts.push(`<div class="card compact"><div class="b">Teams seen in the archive</div><div class="tiny muted" style="margin-bottom:4px">knockout / round format — no league table applies · matches in the archive</div>
      ${teams.map(([t, n]) => `<div class="lg-row tap"${attrs(t)}><div class="lg-ic">${badge(t, null, 24)}</div><div class="grow b">${esc(t)}</div><div class="lg-right tiny muted">${n} match${n === 1 ? '' : 'es'}</div></div>`).join('')}</div>`);
  }

  // ------------------------------------------------------------------ league NEWS tab
  function leagueNews(parts, d) {
    const news = d.news || {};
    const teams = Object.entries(news.teams || {}).filter(([, a]) => (a || []).length);
    if (!(news.league || []).length && !teams.length) {
      parts.push(`<div class="card empty">No recent headlines for this competition yet. News refreshes at most every 6 hours with each scan.</div>`);
      return;
    }
    const item = (it) => (PR.newsItem ? PR.newsItem(it) : `<div class="news-item"><b style="font-size:13px">${esc(it.title || '')}</b><div class="tiny muted">${esc(it.source || '')}</div></div>`);
    parts.push(`<div class="card tiny muted">Recent reporting about this competition and its leading teams — headlines only, from Google News. Clicking opens the original source. News is never used by the prediction model.</div>`);
    if ((news.league || []).length) parts.push(`<div class="card compact"><div class="b" style="margin-bottom:4px">${icon('trophy', 'sm')} ${esc(d.league || 'This competition')}</div>${news.league.map(item).join('')}</div>`);
    teams.forEach(([t, list]) => parts.push(`<div class="card compact"><div class="b" style="margin-bottom:4px">${badge(t, null, 20)} ${esc(t)}</div>${list.map(item).join('')}</div>`));
  }

  // expose for the universal search + tests
  PR.leaguesIndex = () => LG.idx;
  PR.leaguesApi = { loadIndex, loadDetail };
})(window.PR);
