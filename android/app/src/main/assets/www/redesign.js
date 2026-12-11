/* PlayReport hybrid navigation and editorial screens. Uses the existing model/data layer. */
(function(PR){
'use strict';
const {$,$$,state,settings,esc,icon,flag,koTime,koShort,pct,fxBadge,fx,openMatch,push,setTab,render,tzNow,isLive,liveVerdict,tickets,favList}=PR;
const original={home:PR.views.home,bets:PR.views.bets,live:PR.views.live,matches:PR.views.matches,more:PR.views.more,match:PR.pages.match};
const goMatch=(id)=>{if(!id)return;openMatch(id);render();};
const futureFixtures=()=>((state.data&&state.data.fixtures)||[]).filter(f=>{const t=f&&f.kickoff&&PR.parseLocal(f.kickoff);return t&&t.getTime()>Date.now();}).sort((a,b)=>a.kickoff.localeCompare(b.kickoff));
function matchItem(f){
 const p=f.safe&&f.safe[1]!=null?pct(f.safe[1]):(f.p&&f.p.O15!=null?pct(f.p.O15):'');
 return '<button class="pr-match-item" data-pr-match="'+esc(f.id)+'"><span class="pr-match-time">'+esc(koTime(f.kickoff))+'</span><span class="pr-match-main"><span class="pr-match-teams">'+esc(f.home)+' <span style="color:var(--muted);font-weight:500">vs</span> '+esc(f.away)+'</span><span class="pr-match-comp">'+flag(f.country)+' '+esc(f.competition||'Fixture')+'</span></span><span class="pr-match-p">'+(p||'VIEW')+'</span></button>';
}
function wireMatches(){ $$('[data-pr-match]').forEach(b=>b.onclick=()=>goMatch(b.dataset.prMatch)); }
function section(title,meta,action){return '<div class="pr-section"><div><span>'+(meta||'')+'</span><h2>'+title+'</h2></div>'+(action||'')+'</div>';}
if(!PR.useNativeHomeLive)PR.views.home=function(){
 const d=state.data||{},fs=futureFixtures(),live=(state.liveAll||[]),safe=(d.safe&&d.safe.bets)||[],featured=fs.find(f=>f.safe)||fs[0],today=(d.fixtures||[]).filter(f=>f.kickoff&&f.kickoff.slice(0,10)===PR.ymd(tzNow()));
 let html='<div class="pr-editorial-intro"><div class="pr-kicker">PLAYREPORT / THE DAILY EDITION</div><div class="pr-title">Football,<br>beyond the score.</div><div class="pr-subtitle">A sharper view of the matches, the evidence and the moments that matter.</div><div class="tiny muted" style="margin-top:10px">'+(d.meta&&d.meta.generated?'Data published '+esc(koTime(d.meta.generated)):'Waiting for the latest publication')+'</div></div>';
 if(featured){
  html+='<section class="pr-feature"><div class="pr-feature-meta">FEATURED FIXTURE · '+esc(featured.competition||'MATCH PREVIEW')+'</div><div class="pr-feature-title">The match<br>in focus.</div><div class="pr-teams"><div class="pr-team">'+fxBadge(featured,'home')+'<br>'+esc(featured.home)+'</div><div class="pr-vs">VS</div><div class="pr-team">'+fxBadge(featured,'away')+'<br>'+esc(featured.away)+'</div></div><div class="pr-feature-foot"><span>'+esc(koShort(featured.kickoff))+' · '+esc(featured.country||'')+'</span><button class="pr-open" data-pr-match="'+esc(featured.id)+'">Explore match ↗</button></div></section>';
 } else {html+='<section class="pr-feature"><div class="pr-feature-meta">MATCHDAY INTELLIGENCE</div><div class="pr-feature-title">Your next<br>football story.</div><div class="pr-feature-foot"><span>Fixture information will appear when available.</span></div></section>';}
 html+=section('The football briefing','TODAY AT A GLANCE');
 html+='<div class="pr-editorial-grid"><button class="pr-editorial-tile" data-pr-tab="bets"><span class="tile-icon">'+icon('chart')+'</span><span><strong>Model insights</strong><small>Evidence, probabilities and markets</small></span></button><button class="pr-editorial-tile" data-pr-tab="live"><span class="tile-icon">'+icon('live')+'</span><span><strong>Live centre</strong><small>'+live.length+' matches in the live feed</small></span></button><button class="pr-editorial-tile" data-pr-tab="matches"><span class="tile-icon">'+icon('calendar')+'</span><span><strong>Fixture desk</strong><small>'+fs.length+' upcoming fixtures in view</small></span></button><button class="pr-editorial-tile" data-pr-tab="more"><span class="tile-icon">'+icon('star')+'</span><span><strong>My Play</strong><small>Tickets, favourites and records</small></span></button></div>';
 html+=section('On the schedule','UPCOMING FIXTURES','<button class="link" data-pr-tab="matches">All fixtures →</button>');
 html+='<div class="pr-match-list">'+(fs.length?fs.slice(0,6).map(matchItem).join(''):'<div class="empty">No upcoming fixtures are currently available.</div>')+'</div>';
 html+='<div class="pr-briefing"><div class="pr-kicker">MODEL TRANSPARENCY</div><strong>Evidence first. Conclusions second.</strong><p>Model outputs are estimates, not guarantees. Check sample size, source freshness, market prices and missing information before interpreting a selection.</p></div>';
 html+=section('Your matchday','MATCHES IN TODAY’S WINDOW');
 html+='<div class="pr-match-list">'+(today.length?today.slice(0,5).map(matchItem).join(''):'<div class="empty">No matches in today’s published fixture window.</div>')+'</div>';
 $('#view').innerHTML=html;wireMatches();$$('[data-pr-tab]').forEach(b=>b.onclick=()=>setTab(b.dataset.prTab));
};
PR.views.bets=function(){
 const d=state.data||{};
 if(state.analysisMode==='board'){
  original.bets();
  const v=$('#view');if(!v)return;
  v.insertAdjacentHTML('afterbegin','<div class="pr-page-intro"><button class="link" id="pr-analysis-back">← Analysis overview</button><div class="pr-kicker">PLAYREPORT / MARKET INVESTIGATION</div><div class="pr-title">Explore the model.</div><div class="pr-subtitle">This is the existing model board, with its original filters, probabilities and selection rules.</div></div>');
  const back=$('#pr-analysis-back');if(back)back.onclick=()=>{state.analysisMode='overview';PR.render();};
  return;
 }
 const all=(d.safe&&d.safe.bets||[]).filter(b=>b&&!PR.isDropped(b.sel)).sort((a,b)=>(b.p||0)-(a.p||0));
 const top=all[0],fixtures=d.fixtures||[],priced=fixtures.filter(f=>f.priced).length,coverage=d.meta&&d.meta.coverage||{};
 const market=(key,label,sub,ico)=>'<button class="pr-editorial-tile" data-pr-market="'+key+'"><span class="tile-icon">'+icon(ico)+'</span><span><strong>'+label+'</strong><small>'+sub+'</small></span></button>';
 let html='<div class="pr-editorial-intro"><div class="pr-kicker">PLAYREPORT / INTELLIGENCE</div><div class="pr-title">Read the game.<br>Test the evidence.</div><div class="pr-subtitle">Investigate model signals, compare market views and open the evidence behind each match.</div></div>';
 html+='<div class="pr-play-summary"><div class="pr-play-stat"><b>'+fixtures.length+'</b><span>Fixtures</span></div><div class="pr-play-stat"><b>'+all.length+'</b><span>Qualified signals</span></div><div class="pr-play-stat"><b>'+priced+'</b><span>Priced</span></div></div>';
 if(top){
  html+='<section class="pr-feature"><div class="pr-feature-meta">TOP QUALIFYING SIGNAL · '+esc(top.league||'MATCH')+'</div><div class="pr-feature-title">'+esc(top.label||'Model selection')+'</div><div class="pr-teams"><div class="pr-team">'+esc(top.home)+'</div><div class="pr-vs">VS</div><div class="pr-team">'+esc(top.away)+'</div></div><div class="pr-feature-foot"><span>Model '+pct(top.p)+' · '+(top.odds?'Price '+PR.f2(top.odds):'No verified price')+'</span><button class="pr-open" data-pr-match="'+esc(top.fixture)+'">Inspect evidence ↗</button></div></section>';
 }else{html+='<div class="pr-briefing"><strong>No qualifying signals in the current publication.</strong><p>That is a valid model outcome. Do not manufacture a selection when the evidence does not meet the filters.</p></div>';}
 html+=section('Choose an investigation','MARKET INTELLIGENCE');
 html+='<div class="pr-editorial-grid">'+market('safest','High probability','Strongest qualifying signal per match','target')+market('goals','Goals analysis','Scoring patterns and goal markets','ball')+market('corners','Corners analysis','Corner trends and model output','corner')+market('picks','Model comparisons','Explore the model’s match shortlist','chart')+'</div>';
 html+=section('Signals to inspect','RANKED BY MODEL PROBABILITY');
 html+='<div class="pr-match-list">'+(all.length?all.slice(0,7).map(b=>'<button class="pr-match-item" data-pr-match="'+esc(b.fixture)+'"><span class="pr-match-time">'+esc(b.odds?PR.f2(b.odds):'—')+'</span><span class="pr-match-main"><span class="pr-match-teams">'+esc(b.home)+' <span style="color:var(--muted);font-weight:500">vs</span> '+esc(b.away)+'</span><span class="pr-match-comp">'+esc(b.label||'Model selection')+' · '+esc(b.league||'')+' · '+(b.q?'Data '+esc(b.q):'Data quality not stated')+'</span></span><span class="pr-match-p">'+pct(b.p)+'</span></button>').join(''):'<div class="empty">No qualifying signals are available in this publication.</div>')+'</div>';
 html+='<div class="pr-briefing"><div class="pr-kicker">READ THE NUMBERS CORRECTLY</div><strong>Probability is not certainty.</strong><p>Model probability, bookmaker odds, expected value and data quality describe different things. A selection can have a high model probability and still lose. Missing or stale information should reduce confidence, not be hidden.</p></div>';
 html+='<button class="btn wide" id="pr-full-board">Open the complete model board →</button>';
 $('#view').innerHTML=html;wireMatches();
 $('[data-pr-market]').forEach(b=>b.onclick=()=>{state.betsView=b.dataset.prMarket;state.analysisMode='board';PR.render();});
 const full=$('#pr-full-board');if(full)full.onclick=()=>{state.betsView='today';state.analysisMode='board';PR.render();};
};
if(!PR.useNativeHomeLive)PR.views.live=function(){
 original.live();
 const v=$('#view');if(!v)return;
 v.insertAdjacentHTML('afterbegin','<div class="pr-page-intro"><div class="pr-kicker">PLAYREPORT / IN PLAY</div><div class="pr-title">Live centre.</div><div class="pr-subtitle">Follow match states, events and tracked fixtures. Check update times and data freshness.</div></div>');
};
PR.views.matches=function(){
 original.matches();
 const v=$('#view');if(!v)return;
 v.insertAdjacentHTML('afterbegin','<div class="pr-page-intro"><div class="pr-kicker">PLAYREPORT / SCHEDULE</div><div class="pr-title">Fixture desk.</div><div class="pr-subtitle">Find a match by date, competition, team or status, then open its full investigation.</div></div>');
};
PR.pages.match=function(page){
 original.match(page);
 const f=fx(page.id);
 const v=$('#view');if(!v||!f)return;
 v.insertAdjacentHTML('afterbegin','<div class="pr-page-intro"><div class="pr-kicker">PLAYREPORT / MATCH INVESTIGATION</div><div class="pr-title">'+esc(f.home)+' <span style="color:var(--brand-text)">vs</span> '+esc(f.away)+'</div><div class="pr-subtitle">'+esc(f.competition||'Football fixture')+' · '+esc(koShort(f.kickoff))+' · Inspect the evidence, model outlook and match context.</div></div>');
};
PR.views.more=function(){
 const d=state.data||{},fav=(favList?favList():[]),tk=(tickets?tickets():[]),pending=tk.filter(t=>t.status==='pending').length,tracked=(d.tracked||[]).length;
 const row=(ico,title,sub,page)=>'<button class="pr-action-row" data-pr-page="'+page+'"><span class="tile-icon">'+icon(ico)+'</span><span class="grow"><strong>'+title+'</strong><small>'+sub+'</small></span>'+icon('next')+'</button>';
 let html='<div class="pr-page-intro"><div class="pr-kicker">PLAYREPORT / PERSONAL SPACE</div><div class="pr-title">My Play.</div><div class="pr-subtitle">Your saved football activity, selections and performance record.</div></div>';
 html+='<div class="pr-play-summary"><div class="pr-play-stat"><b>'+fav.length+'</b><span>Favourites</span></div><div class="pr-play-stat"><b>'+tk.length+'</b><span>Tickets</span></div><div class="pr-play-stat"><b>'+pending+'</b><span>Pending</span></div></div>';
 html+=section('Your activity','PERSONAL RECORD');
 html+=row('ticket','My tickets',pending?pending+' awaiting result':'Selections and settlement history','tickets');
 html+=row('star','Saved matches',fav.length+' matches in your favourites','fav');
 html+=row('live','Tracked matches',tracked+' tracked in the current data index','tracked');
 html+=row('chart','Performance','Results, calibration and model history','performance');
 html+=section('Explore the model','TOOLS & KNOWLEDGE');
 html+=row('shield','Match Insights','Daily advised selections and staking','advisor');
 html+=row('sparkle','Today’s Picks','Grounded daily shortlist','best');
 html+=row('info','Market guide','How markets and probabilities work','guide');
 html+=row('doc','Full analysis','Daily model report','analysis');
 html+=section('Research tools','ADDITIONAL FOOTBALL WORKSPACES');
 html+='<div class="pr-editorial-grid"><button class="pr-editorial-tile" data-pr-tab="days"><span class="tile-icon">'+icon('calendar')+'</span><span><strong>Match archive</strong><small>Daily results and reports</small></span></button><button class="pr-editorial-tile" data-pr-tab="leagues"><span class="tile-icon">'+icon('trophy')+'</span><span><strong>Leagues</strong><small>Competitions and tables</small></span></button><button class="pr-editorial-tile" data-pr-tab="lowodds"><span class="tile-icon">'+icon('tag')+'</span><span><strong>Low odds</strong><small>Price-filtered selections</small></span></button><button class="pr-editorial-tile" data-pr-tab="shortlist"><span class="tile-icon">'+icon('star')+'</span><span><strong>Shortlist</strong><small>High-conviction selections</small></span></button><button class="pr-editorial-tile" data-pr-tab="x12"><span class="tile-icon">'+icon('trend')+'</span><span><strong>1X2</strong><small>Home, draw and away markets</small></span></button><button class="pr-editorial-tile" data-pr-tab="sequences"><span class="tile-icon">'+icon('clock')+'</span><span><strong>Sequences</strong><small>Time-window selections</small></span></button></div>';
 html+=row('users','Teams','Team form, statistics and trends','teams');
 html+=row('swap','All markets','Full daily market comparison','marketsboard');
 html+=section('Application','PREFERENCES & SUPPORT');
 html+=row('settings','Settings','Appearance, notifications and preferences','settings');
 html+='<button class="pr-action-row" id="pr-export"><span class="tile-icon">'+icon('download')+'</span><span class="grow"><strong>Export today’s data</strong><small>Download the current match window as CSV</small></span>'+icon('next')+'</button>';
 html+='<div class="tiny muted" style="padding:18px 2px">PlayReport · '+esc(PR.APP_VERSION||'')+' · Football intelligence</div>';
 $('#view').innerHTML=html;
 $('[data-pr-page]').forEach(b=>b.onclick=()=>{if(b.dataset.prPage==='fav'){state.matchFilter='fav';setTab('matches');return;}if(b.dataset.prPage==='tracked'){state.liveView='tracked';setTab('live');return;}push({type:b.dataset.prPage});});
 $('[data-pr-tab]').forEach(b=>b.onclick=()=>setTab(b.dataset.prTab));
 const ex=$('#pr-export');if(ex)ex.onclick=()=>PR.downloadDayCsv();
};
})(window.PR);
