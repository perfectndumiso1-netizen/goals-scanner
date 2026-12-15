/* Punter's Paradise — one-shot seven-day accumulator research. */
(function (PR) {
  'use strict';
  const KEY = 'pr_train_runs';
  const TARGET_ODDS = 10;
  const DAYS = 7;
  const MAX_PER_DAY = 3;
  const MAX_LEGS = DAYS * MAX_PER_DAY;
  const $ = PR.$, $$ = PR.$$;
  const read = () => { try { return JSON.parse(PR.stored(KEY) || '[]') || []; } catch (_) { return []; } };
  const write = (v) => PR.persist(KEY, JSON.stringify(v));
  const dayKey = (s) => String(s || '').slice(0, 10);
  const dayNumber = (s) => { const p = dayKey(s).split('-').map(Number); return p.length === 3 ? Math.floor(Date.UTC(p[0], p[1]-1, p[2]) / 86400000) : NaN; };
  const family = (sel) => {
    if (['H','D','A'].includes(sel)) return '1X2';
    if (sel === 'BTTS') return 'BTTS';
    if (/^[OU]/.test(sel)) return 'Total goals';
    if (/^[HA][OU]/.test(sel)) return 'Team goals';
    if (/^C/.test(sel)) return 'Corners';
    if (/^K/.test(sel)) return 'Bookings';
    return 'Other';
  };
  const marketAllowed = (sel) => {
    if (!sel || PR.isUnder(sel) || ['1X','12','X2','NBTTS'].includes(sel)) return false;
    return ['1X2','BTTS','Total goals','Team goals','Corners','Bookings'].includes(family(sel));
  };
  function normalizeSelection(raw) {
    // appdata.py publishes [sel, p, p_model, p_market, odds, diff, diff_pp, ev].
    if (!Array.isArray(raw)) return raw || {};
    return { sel: raw[0], p: raw[1], p_model: raw[2], p_sb: raw[3], odds: raw[4], diff: !!raw[5], diff_pp: raw[6], ev: raw[7] };
  }
  const normTeam = (s) => String(s || '').trim().toLocaleLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  function teamStrength(p) {
    if (!p || !(Number(p.p) > 0)) return null;
    const played=Number(p.p), ppg=Number(p.pts||0)/played, win=Number(p.w||0)/played;
    const form=String(p.form||'').slice(-5).split('').reduce((n,c)=>n+(c==='W'?3:c==='D'?1:0),0)/15;
    const gd=Math.max(0,Math.min(1,(Number(p.gd||0)/played+1.5)/3));
    return 100*(0.35*(ppg/3)+0.25*win+0.25*form+0.15*gd);
  }
  function researchPool() {
    const d=PR.state.data, intel=PR.state.lgIntel&&PR.state.lgIntel.data;
    if(!d||!Array.isArray(d.fixtures)||!intel||!Array.isArray(intel.fixtures))
      return {rows:[],fixtures:0,intelFixtures:0,days:[],reason:'Team Intelligence is not loaded.'};
    const intelMap=new Map();
    (intel.fixtures||[]).forEach(x=>intelMap.set([dayKey(x.ko),normTeam(x.country),normTeam(x.league),normTeam(x.home),normTeam(x.away)].join('|'),x));
    const now=PR.tzNow(),today=PR.ymd(now),first=dayNumber(today),cutoff=now.getTime()+15*60000;
    const days=new Set(),byFixture=new Map(); let fixtures=0,intelFixtures=0;
    (d.fixtures||[]).forEach(f=>{
      const date=dayKey(f.kickoff),dn=dayNumber(date),offset=dn-first;
      if(!Number.isFinite(dn)||offset<0||offset>=DAYS)return;
      days.add(date);
      const ko=PR.parseLocal(f.kickoff);
      if(!ko||ko.getTime()<cutoff||!f.data_ok||!f.priced)return;
      const ti=intelMap.get([date,normTeam(f.country),normTeam(f.league),normTeam(f.home),normTeam(f.away)].join('|'));
      if(!ti||!ti.home_profile||!ti.away_profile)return;
      intelFixtures++;
      const hs=teamStrength(ti.home_profile),as=teamStrength(ti.away_profile);
      if(hs==null||as==null)return;
      fixtures++;
      (f.sels||[]).forEach(raw=>{
        const s=normalizeSelection(raw),p=Number(s.p),odds=Number(s.odds);
        if(!marketAllowed(s.sel)||!Number.isFinite(p)||p<0.62||p>=0.995||
           !Number.isFinite(odds)||odds<1.16||odds>5||s.diff)return;
        const ev=Number.isFinite(Number(s.ev))?Number(s.ev):(p*odds-1),gap=Math.abs(hs-as),edge=hs-as;
        const context=s.sel==='H'?hs:s.sel==='A'?as:s.sel==='D'?100-Math.min(100,gap):(hs+as)/2;
        const score=p*100+context*0.12+Math.max(-0.2,Math.min(0.25,ev))*8+Math.log(odds)*1.2+
          (s.sel==='H'?edge*0.04:s.sel==='A'?-edge*0.04:0);
        const row={f,s,date,p,odds,ev,group:family(s.sel),kickoff:f.kickoff,strength:score,homeStrength:hs,awayStrength:as};
        const old=byFixture.get(f.id); if(!old||score>old.strength)byFixture.set(f.id,row);
      });
    });
    const end=new Date((first+DAYS-1)*86400000).toISOString().slice(0,10);
    return {rows:Array.from(byFixture.values()),fixtures,intelFixtures,days:Array.from(days).sort(),start:today,end,generated:d.meta&&d.meta.generated||''};
  }
  function ranked(pool, trainIndex) {
    return pool.rows.map((r) => {
      const value = Math.max(-0.25, Math.min(0.3, r.ev));
      const price = Math.log(r.odds);
      const base = Number.isFinite(r.strength) ? r.strength : r.p * 100;
      const strategy = trainIndex === 0 ? base + value * 5 + price :
        trainIndex === 1 ? base + value * 11 + price * 1.5 :
          base + value * 15 + price * 1.8;
      return Object.assign({}, r, { rank: strategy });
    }).sort((a, b) => b.rank - a.rank || a.kickoff.localeCompare(b.kickoff));
  }
  function assemble(pool, trainIndex, reservedFixtures) {
    const chosen = [], perDay = {}, fixtures = new Set();
    const reserved = reservedFixtures || new Set();
    let odds = 1;
    for (const r of ranked(pool, trainIndex)) {
      if (chosen.length >= MAX_LEGS || odds >= TARGET_ODDS) break;
      // A fixture belongs to one train only. This is portfolio-level diversification,
      // not merely a different sort order over the same candidate list.
      if (reserved.has(String(r.f.id)) || fixtures.has(String(r.f.id)) ||
          (perDay[r.date] || 0) >= MAX_PER_DAY) continue;
      chosen.push(r); fixtures.add(String(r.f.id)); perDay[r.date] = (perDay[r.date] || 0) + 1;
      odds *= r.odds;
    }
    return { chosen, odds, perDay, reached: odds >= TARGET_ODDS && chosen.length >= 3, fixtures: pool.fixtures };
  }
  function toLeg(r) {
    const f = r.f, s = r.s;
    return { fixture: f.id, d: null, eid: f.livescore_id || null, home: f.home, away: f.away,
      kickoff: f.kickoff, competition: f.competition, country: f.country, div: f.div || '',
      badges: f.badges || null, sb: f.sportybet_event || null, sel: s.sel,
      label: PR.selLabel(s.sel, f.home, f.away), odds: r.odds, p: r.p,
      p_model: s.p_model, p_sb: s.p_sb, status: 'pending' };
  }
  function render() {
    if (PR.settleTickets) PR.settleTickets(false);
    const runs = read(), tickets = PR.tickets ? PR.tickets().filter((t) => t.kind === 'train') : [];
    const latest = runs[0] || null;
    const parts = [
      '<section class="pp-train-hero"><div class="pp-eyebrow">PUNTER’S PARADISE · TEAM INTELLIGENCE TRAINS</div><h1>Your trains.<br><span>Built from verified teams.</span></h1><p>Team Intelligence verifies both clubs and ranks each priced matchup. Each ticket uses different matches from the other tickets, with no more than three legs per matchday.</p><div class="pp-train-stats"><div><b>7</b><small>Days</small></div><div><b>3</b><small>Max legs/day</small></div><div><b>10.00+</b><small>Combined odds</small></div></div></section>',
      '<div class="pp-train-actions"><button class="btn primary" id="pp-build-trains">Research &amp; build trains</button><span class="tiny muted">Up to 21 legs per ticket · no match is reused across the three tickets</span></div>'
    ];
    if (latest) {
      parts.push('<div class="pp-run-meta">Last full scan: ' + PR.esc(latest.created || '') + ' · ' + Number(latest.intelFixtures || 0) + ' Team Intelligence matchups · ' + Number(latest.fixtures || 0) + ' priced fixtures · ' + Number(latest.candidates || 0) + ' qualifying candidates</div>');
      latest.trains.forEach((tr) => {
        const t = tickets.find((x) => x.id === tr.ticketId);
        const ok = !!t;
        if (ok) {
          parts.push('<article class="pp-train-card"><div class="pp-train-card-head"><div><div class="pp-eyebrow">SEVEN-DAY TRAIN ' + tr.number + '</div><h2>' + PR.esc(tr.name) + '</h2></div><span class="pp-train-status ready">Ticket locked</span></div><div class="pp-train-odds"><b>' + Number(t.final_odds || t.odds).toFixed(2) + '</b><small>combined odds</small></div><div class="pp-train-progress"><i style="width:' + Math.min(100, Number(t.final_odds || t.odds) / TARGET_ODDS * 100) + '%"></i></div><div class="pp-train-meta">' + t.legs.length + ' legs · ' + Number(tr.daysUsed || 0) + ' matchdays used · 7-day ticket created on ' + PR.esc(t.created || '') + '</div><button class="btn pp-open-train" data-train-ticket="' + PR.esc(t.id) + '">Open complete ticket ' + PR.icon('next','sm') + '</button></article>');
        } else {
          parts.push('<article class="pp-train-card"><div class="pp-train-card-head"><div><div class="pp-eyebrow">SEVEN-DAY TRAIN ' + tr.number + '</div><h2>' + PR.esc(tr.name) + '</h2></div><span class="pp-train-status hold">Not built</span></div><div class="pp-train-meta">No complete ticket was created. ' + Number(tr.legs || 0) + ' distinct qualifying leg(s) found across ' + Number(tr.daysUsed || 0) + ' matchdays; each ticket needs at least 3 legs and combined odds of 10.00 or more.</div><div class="pp-train-warning">No weak selections were added to force the odds target. Partial odds are hidden so they cannot be mistaken for a completed ticket.</div></article>');
        }
      });
    } else {
      parts.push('<div class="card empty">No trains have been researched yet. Tap <b>Research &amp; build trains</b> to scan all available fixtures across the next seven days and assemble the complete tickets now.</div>');
    }
    if (tickets.length) parts.push('<div class="pp-train-history"><h2>Previous trains</h2>' + tickets.slice(0, 12).map((t) => '<button class="pp-train-history-row" data-train-ticket="' + PR.esc(t.id) + '"><span><b>' + PR.esc(t.train_name || 'Seven-day train') + '</b><small>' + PR.esc(t.created || '') + ' · ' + t.legs.length + ' legs</small></span><strong>' + Number(t.final_odds || t.odds).toFixed(2) + '</strong><span>' + PR.esc(t.status) + '</span></button>').join('') + '</div>');
    parts.push('<p class="note">Selections are based on the app’s published, priced analysis. Combined odds are the product of the selected prices, not a promise of profit. The ticket is a record only; it is not placed with a bookmaker.</p>');
    $('#view').innerHTML = parts.join('');
    $('#pp-build-trains').onclick = build;
    $$('[data-train-ticket]').forEach((b) => { b.onclick = () => PR.push({ type: 'ticket', id: b.dataset.trainTicket }); });
    if (PR.reconcileTickets) PR.reconcileTickets();
  }
  async function build() {
    const button = $('#pp-build-trains');
    if (button) { button.disabled = true; button.textContent = 'Refreshing fixtures and research…'; }
    const before = PR.state.data && PR.state.data._loadedAt || 0;
    try { await PR.loadData(true); } catch (_) { /* loadData retains the last published copy */ }
    const after = PR.state.data && PR.state.data._loadedAt || 0;
    if (!after || (before && after === before)) {
      PR.toast('A fresh publication could not be confirmed. Refresh the analysis before building trains.');
      render(); return;
    }
    if (PR.refreshTeamIntelligence) await PR.refreshTeamIntelligence(false);
    const pool = researchPool();
    if (!pool.days.length || !pool.rows.length) { PR.toast(pool.reason || ('No SportyBet-priced fixtures matched verified Team Intelligence teams (' + Number(pool.intelFixtures || 0) + ' matchups).')); render(); return; }
    const names = ['Paradise Express', 'Emerald Express', 'Lime Line'];
    const reservedFixtures = new Set();
    const outputs = names.map((name, i) => {
      const a = assemble(pool, i, reservedFixtures);
      const daysUsed = Object.keys(a.perDay).length;
      let ticket = null;
      // A train is complete only with at least three distinct matches and 10.00+ odds.
      if (a.reached && a.chosen.length >= 3 && PR.createTrainTicket) {
        const legs = a.chosen.map(toLeg);
        ticket = PR.createTrainTicket('Train ' + (i + 1) + ' · ' + name, legs, {
          start: pool.start, end: pool.end, days: DAYS, maxPerDay: MAX_PER_DAY,
          targetOdds: TARGET_ODDS, fixturesChecked: pool.fixtures, generatedFrom: pool.generated,
          strategy: ['Confidence-led','Balanced value','Price-aware confidence'][i],
          diversification: 'No fixture shared with another ticket in this build'
        });
        // Reserve fixtures only after a ticket was successfully saved. If a build
        // fails, its candidates remain available to the next strategy.
        if (ticket) a.chosen.forEach((r) => reservedFixtures.add(String(r.f.id)));
      }
      return { number: i + 1, name, odds: Number(a.odds.toFixed(2)), legs: a.chosen.length, daysUsed,
        ticketId: ticket ? ticket.id : null, created: ticket ? ticket.created : '', reached: !!ticket };
    });
    const run = { created: PR.tzNow().toISOString().slice(0,16).replace('T',' '), fixtures: pool.fixtures,
      intelFixtures: pool.intelFixtures, candidates: pool.rows.length, days: pool.days, trains: outputs };
    const runs = read(); runs.unshift(run); write(runs.slice(0, 20));
    PR.toast(outputs.filter((x) => x.ticketId).length + ' complete train ticket(s) created. No weak legs were added.');
    render();
  }
  PR.pages.trains = render;
  PR.openTrains = () => { PR.push({ type: 'trains' }); };
})(window.PR);
