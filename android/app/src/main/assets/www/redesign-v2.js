/* PlayReport v2 — five fully re-composed destinations. Data and model calculations remain in PR. */
(function(PR){
'use strict';
const {$,$$,state,settings,esc,icon,flag,koTime,koShort,pct,fxBadge,fx,openMatch,setTab,render,tzNow,isLive,isFT}=PR;
const old={home:PR.views.home,bets:PR.views.bets,live:PR.views.live,matches:PR.views.matches,more:PR.views.more};
const $view=()=>$('#view');
function primary(){document.body.classList.add('v2-primary');if(state.tab!=='bets')state.analysisMode='overview';}
const list=()=>((state.data&&state.data.fixtures)||[]);
const safe=()=>((state.data&&state.data.safe&&state.data.safe.bets)||[]).filter(b=>b&&!PR.isDropped(b.sel));
const favs=()=>PR.favList?PR.favList():[];
const tickets=()=>PR.tickets?PR.tickets():[];
const goMatch=id=>{if(!id)return;openMatch(id);render();window.scrollTo(0,0);};
const goPage=type=>PR.push({type});
const goTab=tab=>{state.stack=[];setTab(tab);window.scrollTo(0,0);};
const escv=esc;
function section(kicker,title,action){return '<div class="v2-section"><div><span>'+kicker+'</span><h2>'+title+'</h2></div>'+(action||'')+'</div>';}
function badgeMark(f,side){return fxBadge?fxBadge(f,side):'';}
function clubStamp(name,side){
 const initials=String(name||'FC').trim().split(/\s+/).slice(0,2).map(x=>x[0]||'').join('').toUpperCase()||'FC';
 return '<span class="v3-club-stamp '+(side==='away'?'away':'home')+'" aria-hidden="true">'+escv(initials)+'</span>';
}
function stadiumArtwork(){
 return '<svg class="v3-stadium-art" viewBox="0 0 360 250" role="img" aria-label="Illustrated football stadium and pitch"><defs><linearGradient id="v3-field" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#a9e879" stop-opacity=".26"/><stop offset="1" stop-color="#4bc68b" stop-opacity=".04"/></linearGradient><linearGradient id="v3-light" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#d8f7b5" stop-opacity=".8"/><stop offset="1" stop-color="#d8f7b5" stop-opacity="0"/></linearGradient></defs><path d="M25 63 180 8l155 55v132l-155 47L25 195Z" fill="url(#v3-field)" stroke="#b8e9b9" stroke-opacity=".42"/><path d="M25 63 180 111 335 63M25 195l155-48 155 48M180 111v84" fill="none" stroke="#c6f1d0" stroke-opacity=".48" stroke-width="1.5"/><path d="M105 92v76l75 24 75-24V92l-75-24Z" fill="none" stroke="#c6f1d0" stroke-opacity=".36"/><ellipse cx="180" cy="130" rx="28" ry="15" fill="none" stroke="#c6f1d0" stroke-opacity=".55"/><path d="M25 105 66 118v34l-41 13M335 105l-41 13v34l41 13" fill="none" stroke="#c6f1d0" stroke-opacity=".38"/><path d="M34 28 85 45M326 28l-51 17" stroke="url(#v3-light)" stroke-width="8" stroke-linecap="round"/><g fill="#e5f8cf"><circle cx="85" cy="45" r="3"/><circle cx="275" cy="45" r="3"/></g><circle cx="180" cy="130" r="6" fill="#e5f8cf"/><path d="m176 126 4-3 4 3v5l-4 3-4-3Z" fill="#174b37"/></svg>';
}
function liveScore(f){return f&&PR.live&&PR.live.for?PR.live.for(f):null;}
function matchCard(f,mode){
 const s=liveScore(f),live=s&&isLive(s),score=s&&s.hg!=null;
 const market=f.safe&&f.safe[0]?f.safe[0]:null;
 const p=market&&f.safe[1]!=null?pct(f.safe[1]):(f.p&&f.p.O15!=null?pct(f.p.O15):'');
 return '<button class="v2-fixture" data-v2-match="'+escv(f.id)+'">'+
 '<div class="v2-fixture-top"><span>'+flag(f.country)+' '+escv(f.competition||f.league||'Football')+'</span><span class="'+(live?'v2-live':'')+'">'+(live?'● LIVE '+escv(s.status||''):escv(koShort(f.kickoff)))+'</span></div>'+
 '<div class="v2-fixture-teams"><div class="v2-side">'+badgeMark(f,'home')+'<b>'+escv(f.home)+'</b></div><div class="v2-score">'+(score?escv(s.hg+' – '+s.ag):'<small>VS</small>')+'</div><div class="v2-side away">'+badgeMark(f,'away')+'<b>'+escv(f.away)+'</b></div></div>'+
 '<div class="v2-fixture-foot"><span>'+escv(f.div||f.competition||'Match centre')+'</span><span>'+(p?'Model '+p:'Open match')+' <i>↗</i></span></div></button>';
}
function bind(){
 $$('[data-v2-match]').forEach(b=>b.onclick=()=>goMatch(b.dataset.v2Match));
 $$('[data-v2-tab]').forEach(b=>b.onclick=()=>goTab(b.dataset.v2Tab));
 $$('[data-v2-page]').forEach(b=>b.onclick=()=>goPage(b.dataset.v2Page));
 if(PR.wireTickets)PR.wireTickets();
}
function pageHead(kicker,title,copy,tag){
 return '<div class="v2-pagehead"><div class="v2-kicker">'+kicker+'</div><h1>'+title+'</h1><p>'+copy+'</p>'+(tag?'<div class="v2-page-tag">'+tag+'</div>':'')+'</div>';
}
function stat(label,value,sub,ico){return '<div class="v2-stat"><span class="v2-stat-icon">'+icon(ico)+'</span><b>'+value+'</b><small>'+label+'</small><em>'+sub+'</em></div>';}
function empty(title,copy){return '<div class="v2-empty"><span>'+icon('search')+'</span><b>'+title+'</b><p>'+copy+'</p></div>';}
function dataStatus(){
 const m=(state.data||{}).meta||{},stamp=m.generated||'';
 const d=stamp?PR.parseLocal(stamp):null,age=d?Math.max(0,Math.round((tzNow()-d)/60000)):null;
 return '<span class="v2-status-dot"></span>'+(age==null?'Data status unavailable':age<45?'Updated '+age+' min ago':'Last publication '+escv(koShort(stamp)));
}
function future(){
 const now=tzNow();
 return list().filter(f=>{const d=PR.parseLocal(f.kickoff);return d&&d>=now;}).sort((a,b)=>String(a.kickoff).localeCompare(String(b.kickoff)));
}
if(!PR.useNativeHomeLive)PR.views.home=function(){
 primary();
 const d=state.data||{},fs=future(),tod=fs.filter(f=>String(f.kickoff).slice(0,10)===PR.ymd(tzNow()));
 const live=PR.live&&PR.live.inPlay?PR.live.inPlay():[];
 const signals=safe().filter(b=>String(b.kickoff||'').slice(0,10)===PR.ymd(tzNow())).sort((a,b)=>(b.p||0)-(a.p||0));
 const featured=fs.find(f=>f.data_ok&&f.priced)||fs[0]||null;
 let h='<div class="v3-discover-hero"><div class="v3-hero-copy"><div class="v2-kicker">PLAYREPORT / DAILY INTELLIGENCE</div><div class="v2-wordmark">The game.<br><i>In context.</i></div><div class="v2-deck">The fixtures, form and model evidence shaping today’s football.</div><div class="v2-feed">'+dataStatus()+'</div></div><div class="v3-art-wrap">'+stadiumArtwork()+'<span class="v3-art-caption">90 MINUTES<br>OF POSSIBILITY</span></div><div class="v3-hero-index"><span>01</span><i></i><span>THE DAILY EDITION</span></div></div>';
 if(featured){
  h+='<section class="v3-match-cover"><div class="v2-cover-kicker"><span>THE MATCH IN FOCUS</span><span>'+escv(featured.competition||'FIXTURE')+'</span></div><div class="v3-cover-layout"><div class="v3-cover-copy"><div class="v2-cover-title">A closer look<br>at the contest.</div><div class="v2-cover-teams"><div>'+((badgeMark(featured,'home'))||clubStamp(featured.home,'home'))+'<b>'+escv(featured.home)+'</b></div><span>VS</span><div>'+((badgeMark(featured,'away'))||clubStamp(featured.away,'away'))+'<b>'+escv(featured.away)+'</b></div></div></div><div class="v3-match-graphic" aria-hidden="true"><span class="v3-ring r1"></span><span class="v3-ring r2"></span><span class="v3-ring r3"></span><span class="v3-graphic-ball">✦</span><small>THE<br>CONTEST</small></div></div><div class="v2-cover-bottom"><span>'+escv(koShort(featured.kickoff))+' · '+escv(featured.country||'')+'</span><button data-v2-match="'+escv(featured.id)+'">Read match report <b>↗</b></button></div><div class="v2-cover-lines"></div></section>';
 }else h+='<section class="v2-cover v2-cover-empty"><div class="v2-cover-kicker">THE MATCH IN FOCUS</div><div class="v2-cover-title">Your next<br>football story.</div><p>Fixture information will appear when the next publication is available.</p></section>';
 h+=section('TODAY, AT A GLANCE','The matchday picture');
 h+='<div class="v2-stats">'+stat('Fixtures',tod.length,'Today','calendar')+stat('Model signals',signals.length,'Qualified','target')+stat('Live now',live.length,'In play','live')+'</div>';
 h+=section('THE LIVE DESK','Games unfolding','<button class="v2-text-link" data-v2-tab="live">Open live centre ↗</button>');
 if(live.length){
  h+='<div class="v2-live-rail">'+live.slice(0,3).map(f=>'<button class="v2-live-card" data-v2-match="'+escv(f.id)+'"><span class="v2-live-label">● LIVE · '+escv((liveScore(f)||{}).status||'')+'</span><b>'+escv(f.home)+'</b><strong>'+escv((liveScore(f)||{}).hg)+' – '+escv((liveScore(f)||{}).ag)+'</strong><b>'+escv(f.away)+'</b><small>'+escv(f.competition||'')+'</small></button>').join('')+'</div>';
 }else h+=empty('No tracked match is live','The live centre updates when score data is available.');
 h+=section('THE MODEL DESK','Signals worth examining','<button class="v2-text-link" data-v2-tab="bets">Explore analysis ↗</button>');
 if(signals.length){
  h+='<div class="v2-signal-stack">'+signals.slice(0,4).map(b=>'<button class="v2-signal-row" data-v2-match="'+escv(b.fixture)+'"><span class="v2-signal-index">'+String(Math.round((b.p||0)*100)).padStart(2,'0')+'<small>%</small></span><span class="v2-signal-main"><b>'+escv(b.home)+' <i>v</i> '+escv(b.away)+'</b><small>'+escv(b.label||'Model selection')+' · '+escv(b.league||'')+'</small></span><span class="v2-signal-arrow">↗</span></button>').join('')+'</div>';
 }else h+=empty('No qualifying signals','The model does not lower its thresholds to fill a shortlist.');
 h+=section('COMING UP','Next fixtures','<button class="v2-text-link" data-v2-tab="matches">Full fixture list ↗</button>');
 h+='<div class="v2-fixture-list">'+(fs.length?fs.slice(0,5).map(f=>matchCard(f)).join(''):empty('No upcoming fixtures','Try refreshing the published data.'))+'</div>';
 h+='<div class="v2-editor-note"><span>THE PLAYREPORT STANDARD</span><b>Evidence before opinion.</b><p>Probabilities are estimates, not guarantees. Check the underlying data, market price, sample size and missing context before drawing conclusions.</p></div>';
 $view().innerHTML=h;bind();
};

PR.views.bets=function(){
 primary();
 if(state.analysisMode==='board'){old.bets();bind();return;}
 const d=state.data||{},all=safe().sort((a,b)=>(b.p||0)-(a.p||0));
 const filter=state.v2AnalysisFilter||'all';
 const filtered=all.filter(b=>filter==='all'||(filter==='goals'?/goal|over|btts/i.test((b.group||'')+' '+(b.label||'')):filter==='corners'?/corner/i.test((b.group||'')+' '+(b.label||'')):filter==='result'?/result|1x2|home|away|draw/i.test((b.group||'')+' '+(b.label||'')):b.q==='High'));
 const fixtureN=(d.fixtures||[]).length,priced=(d.fixtures||[]).filter(f=>f.priced).length;
 let h=pageHead('PLAYREPORT / ANALYSIS','Read the numbers.','A match-by-match view of model outputs, market prices and data quality. No probability is presented as certainty.',dataStatus());
 h+='<div class="v2-analysis-metrics">'+stat('Analysed fixtures',fixtureN,'Published window','chart')+stat('Qualified signals',all.length,'After model filters','target')+stat('With prices',priced,'Bookmaker coverage','tag')+'</div>';
 const top=filtered[0];
 if(top){
  h+='<section class="v2-analysis-lead"><div class="v2-kicker">HIGHEST RANKED · CURRENT FILTER</div><div class="v2-lead-market">'+escv(top.label||'Model selection')+'</div><div class="v2-lead-match">'+escv(top.home)+' <span>v</span> '+escv(top.away)+'</div><div class="v2-lead-data"><div><b>'+pct(top.p)+'</b><small>Model</small></div><div><b>'+(top.p_sb!=null?pct(top.p_sb):'N/A')+'</b><small>Market implied</small></div><div><b>'+(top.odds?PR.f2(top.odds):'N/A')+'</b><small>Price</small></div></div><button data-v2-match="'+escv(top.fixture)+'">Open full match investigation ↗</button></section>';
 }
 h+=section('FILTER THE EVIDENCE','Market lens');
 h+='<div class="v2-filter-rail">'+[['all','All'],['goals','Goals'],['corners','Corners'],['result','1X2'],['quality','High data']].map(([k,l])=>'<button class="'+(filter===k?'active':'')+'" data-v2-filter="'+k+'">'+l+'</button>').join('')+'</div>';
 h+=section('MODEL SHORTLIST',filtered.length+' qualifying rows');
 h+='<div class="v2-analysis-list">'+(filtered.length?filtered.slice(0,35).map((b,i)=>'<button class="v2-analysis-row" data-v2-match="'+escv(b.fixture)+'"><span class="v2-rank">'+String(i+1).padStart(2,'0')+'</span><span class="v2-analysis-copy"><b>'+escv(b.home)+' <i>v</i> '+escv(b.away)+'</b><small>'+escv(b.label||'Selection')+' · '+escv(b.league||'')+' · Data '+escv(b.q||'not stated')+'</small></span><span class="v2-prob">'+pct(b.p)+'<small>model</small></span><span class="v2-chevron">↗</span></button>').join(''):empty('No signal passes this filter','Try another market. A blank list is preferable to invented selections.'))+'</div>';
 h+='<div class="v2-analysis-foot"><b>Want the full model workspace?</b><p>Open the established analysis board for detailed market filters, price comparisons, slip controls and selection rules.</p><button id="v2-full-board">Open complete model board ↗</button></div>';
 $view().innerHTML=h;bind();
 $$('[data-v2-filter]').forEach(b=>b.onclick=()=>{state.v2AnalysisFilter=b.dataset.v2Filter;PR.render();});
 const fb=$('#v2-full-board');if(fb)fb.onclick=()=>{state.analysisMode='board';state.betsView='today';old.bets();bind();};
};

if(!PR.useNativeHomeLive)PR.views.live=function(){
 primary();
 const all=Array.isArray(state.liveAll)?state.liveAll:[],tracked=PR.live&&PR.live.tracked?PR.live.tracked():[];
 const mode=state.v2LiveMode||'all';
 const trackedLive=tracked.filter(f=>isLive(liveScore(f)));
 let h=pageHead('PLAYREPORT / LIVE DESK','The game, as it happens.','Live scores, match states and tracked fixtures. Always check the latest update time before relying on a score.',state.lastLive?'Updated '+new Date(state.lastLive).toTimeString().slice(0,5):'Waiting for live feed');
 h+='<div class="v2-live-summary"><div><span class="v2-live-pulse"></span><b>'+all.length+'</b><small>Live worldwide</small></div><div><b>'+trackedLive.length+'</b><small>Your tracked games</small></div><button id="v2-live-refresh">'+icon('refresh')+' Refresh</button></div>';
 h+='<div class="v2-filter-rail"><button class="'+(mode==='all'?'active':'')+'" data-v2-live-mode="all">All live</button><button class="'+(mode==='tracked'?'active':'')+'" data-v2-live-mode="tracked">Tracked</button></div>';
 if(mode==='all'){
  h+='<div class="v2-live-grid">'+(all.length?all.map(x=>'<button class="v2-live-event" '+(x.fixture?'data-v2-match="'+escv(x.fixture)+'"':'')+'><div class="v2-live-label">● '+escv(x.status||'LIVE')+' <span>'+escv(x.league||'')+'</span></div><div class="v2-live-score"><b>'+escv(x.home)+'</b><strong>'+escv(x.hg)+' – '+escv(x.ag)+'</strong><b>'+escv(x.away)+'</b></div><small>'+escv(x.country||'Live match')+'</small></button>').join(''):empty('No live matches in the feed','Refresh the live centre or check again during match hours.'))+'</div>';
 }else{
  h+='<div class="v2-fixture-list">'+(tracked.length?tracked.map(f=>{const s=liveScore(f);return '<button class="v2-tracked-row" data-v2-match="'+escv(f.id)+'"><span class="v2-tracked-time">'+(s&&isLive(s)?'<i>LIVE</i>':escv(koTime(f.kickoff)))+'</span><span><b>'+escv(f.home)+' <i>v</i> '+escv(f.away)+'</b><small>'+escv(f.competition||'')+'</small></span><strong>'+(s&&s.hg!=null?escv(s.hg+' – '+s.ag):'↗')+'</strong></button>';}).join(''):empty('Nothing tracked yet','Add a favourite or track a fixture to keep it in this workspace.'))+'</div>';
 }
 h+='<div class="v2-live-disclaimer">Live data can be delayed or temporarily unavailable. A score shown here is informational and may differ from the official match centre.</div>';
 $view().innerHTML=h;bind();
 $$('[data-v2-live-mode]').forEach(b=>b.onclick=()=>{state.v2LiveMode=b.dataset.v2LiveMode;PR.render();});
 const rf=$('#v2-live-refresh');if(rf)rf.onclick=()=>{rf.disabled=true;PR.live.refresh(true).then(()=>PR.render()).catch(()=>PR.render());};
};

PR.views.matches=function(){
 primary();
 const fs=list(),q=(state.v2FixtureQuery||'').trim().toLowerCase(),day=state.v2FixtureDay||'all',filter=state.v2FixtureFilter||'all';
 let rows=fs.filter(f=>(!q||(f.home+' '+f.away+' '+(f.competition||'')+' '+(f.country||'')).toLowerCase().includes(q)));
 if(day!=='all')rows=rows.filter(f=>String(f.kickoff||'').slice(0,10)===day);
 if(filter==='analysed')rows=rows.filter(f=>f.data_ok);
 if(filter==='priced')rows=rows.filter(f=>f.priced);
 if(filter==='live')rows=rows.filter(f=>isLive(liveScore(f)));
 if(filter==='favourites'){const ids=new Set(favs().map(x=>x.fixture));rows=rows.filter(f=>ids.has(f.id));}
 rows.sort((a,b)=>String(a.kickoff||'').localeCompare(String(b.kickoff||'')));
 const days=[...new Set(fs.map(f=>String(f.kickoff||'').slice(0,10)).filter(Boolean))].sort();
 let h=pageHead('PLAYREPORT / FIXTURE DESK','Every fixture has a story.','Search by club or competition. Filter the schedule, then open any match for its full report and evidence.',fs.length+' fixtures in the published window');
 h+='<div class="v2-fixture-tools"><label>'+icon('search')+'<input id="v2-fixture-search" value="'+escv(state.v2FixtureQuery||'')+'" placeholder="Search teams or competitions"></label><select id="v2-fixture-day"><option value="all">All dates</option>'+days.map(d=>'<option value="'+d+'" '+(day===d?'selected':'')+'>'+d+'</option>').join('')+'</select></div>';
 h+='<div class="v2-filter-rail">'+[['all','All'],['analysed','Analysed'],['priced','Priced'],['live','Live'],['favourites','Saved']].map(([k,l])=>'<button class="'+(filter===k?'active':'')+'" data-v2-fixture-filter="'+k+'">'+l+'</button>').join('')+'</div>';
 h+=section('THE SCHEDULE',rows.length+' matches');
 h+='<div class="v2-fixture-list">'+(rows.length?rows.slice(0,100).map(f=>matchCard(f)).join(''):empty('No fixtures match','Change the date, search or filter to see more matches.'))+'</div>';
 h+='<div class="v2-fixture-note">Fixture coverage depends on the latest published data. “Analysed” and “Priced” are separate states; a fixture without a verified price is never shown as priced.</div>';
 $view().innerHTML=h;bind();
 const si=$('#v2-fixture-search');if(si)si.oninput=()=>{state.v2FixtureQuery=si.value;const p=si.selectionStart;PR.render();const n=$('#v2-fixture-search');if(n){n.focus();n.setSelectionRange(p,p);}};
 const di=$('#v2-fixture-day');if(di)di.onchange=()=>{state.v2FixtureDay=di.value;PR.render();};
 $$('[data-v2-fixture-filter]').forEach(b=>b.onclick=()=>{state.v2FixtureFilter=b.dataset.v2FixtureFilter;PR.render();});
};

PR.views.more=function(){
 primary();
 const d=state.data||{},fv=favs(),tk=tickets(),pending=tk.filter(t=>t.status==='pending').length,tracked=(d.tracked||[]).length;
 let h=pageHead('PLAYREPORT / YOUR SPACE','Your football workspace.','Keep the matches you follow, review your selections and understand how the model has performed.');
 h+='<div class="v2-myplay-hero"><div><span>YOUR RECORD</span><b>'+tk.length+'</b><small>Saved tickets</small></div><div><span>FOLLOWING</span><b>'+fv.length+'</b><small>Favourite matches</small></div><div><span>OPEN</span><b>'+pending+'</b><small>Pending tickets</small></div></div>';
 h+=section('YOUR MATCHES','Saved and followed');
 h+='<div class="v2-workspace-list"><button data-v2-page="tickets"><span class="v2-workspace-icon">'+icon('ticket')+'</span><span><b>My tickets</b><small>'+pending+' pending · '+tk.length+' total</small></span><i>↗</i></button><button data-v2-my-favs><span class="v2-workspace-icon">'+icon('star')+'</span><span><b>Favourite matches</b><small>'+fv.length+' saved fixtures</small></span><i>↗</i></button><button data-v2-my-tracked><span class="v2-workspace-icon">'+icon('live')+'</span><span><b>Tracked matches</b><small>'+tracked+' in the current index</small></span><i>↗</i></button><button data-v2-page="performance"><span class="v2-workspace-icon">'+icon('chart')+'</span><span><b>Performance & calibration</b><small>Settled outcomes and model record</small></span><i>↗</i></button></div>';
 h+=section('RESEARCH LIBRARY','Explore the wider game');
 const tools=[['advisor','Match Insights','Daily analysis and staking review','page'],['best','Today’s Picks','The day’s published shortlist','page'],['guide','Market guide','How markets and probabilities work','page'],['analysis','Full analysis report','Read the model’s written report','page'],['days','Match archive','Results and past analysis','tab'],['leagues','Leagues & tables','Competition standings','tab'],['teams','Team research','Form, statistics and trends','page'],['marketsboard','All markets','Compare the full market board','page']];
 h+='<div class="v2-library-grid">'+tools.map(x=>'<button '+(x[3]==='tab'?'data-v2-tab':'data-v2-page')+'="'+x[0]+'"><span>'+icon(x[0]==='advisor'?'shield':x[0]==='days'?'calendar':x[0]==='leagues'?'trophy':x[0]==='teams'?'users':x[0]==='guide'?'info':x[0]==='analysis'?'doc':x[0]==='marketsboard'?'chart':'sparkle')+'</span><b>'+x[1]+'</b><small>'+x[2]+'</small><i>↗</i></button>').join('')+'</div>';
 h+=section('APPLICATION','Preferences and support');
 h+='<div class="v2-workspace-list"><button data-v2-page="settings"><span class="v2-workspace-icon">'+icon('settings')+'</span><span><b>Settings</b><small>Appearance, notifications and preferences</small></span><i>↗</i></button><button id="v2-export"><span class="v2-workspace-icon">'+icon('download')+'</span><span><b>Export match data</b><small>Download today’s published data as CSV</small></span><i>↗</i></button><button id="v2-contact"><span class="v2-workspace-icon">'+icon('chat')+'</span><span><b>Contact support</b><small>Questions and feedback</small></span><i>↗</i></button></div>';
 h+='<div class="v2-version">PLAYREPORT <span>·</span> '+escv(PR.APP_VERSION||'')+'<br><small>Football intelligence, beyond the score.</small></div>';
 $view().innerHTML=h;bind();
 const ff=$('[data-v2-my-favs]');if(ff)ff.onclick=()=>{state.v2FixtureFilter='favourites';state.v2FixtureQuery='';state.v2FixtureDay='all';goTab('matches');};
 const tt=$('[data-v2-my-tracked]');if(tt)tt.onclick=()=>{state.v2LiveMode='tracked';goTab('live');};
 const ex=$('#v2-export');if(ex)ex.onclick=()=>PR.downloadDayCsv();
 const ct=$('#v2-contact');if(ct)ct.onclick=()=>{if(PR.native&&PR.native.openUrl)PR.native.openUrl('https://wa.me/'+PR.CONTACT.whatsapp);else window.open('https://wa.me/'+PR.CONTACT.whatsapp);};
};
})(window.PR);
