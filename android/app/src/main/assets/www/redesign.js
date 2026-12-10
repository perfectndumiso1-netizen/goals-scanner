/* PlayReport hybrid navigation and editorial screens. Uses the existing model/data layer. */
(function(PR){
'use strict';
const {$,$$,state,settings,esc,icon,flag,koTime,koShort,pct,fxBadge,fx,openMatch,push,setTab,render,tzNow,isLive,liveVerdict,tickets,favList}=PR;
const original={home:PR.views.home,bets:PR.views.bets,live:PR.views.live,matches:PR.views.matches,more:PR.views.more};
const goMatch=(id)=>{if(!id)return;openMatch(id);render();};
const futureFixtures=()=>((state.data&&state.data.fixtures)||[]).filter(f=>f&&f.kickoff&&new Date(f.kickoff).getTime()>Date.now()).sort((a,b)=>a.kickoff.localeCompare(b.kickoff));
function matchItem(f){
 const p=f.safe&&f.safe[1]!=null?pct(f.safe[1]):(f.p&&f.p.O15!=null?pct(f.p.O15):'');
 return '<button class="pr-match-item" data-pr-match="'+esc(f.id)+'"><span class="pr-match-time">'+esc(koTime(f.kickoff))+'</span><span class="pr-match-main"><span class="pr-match-teams">'+esc(f.home)+' <span style="color:var(--muted);font-weight:500">vs</span> '+esc(f.away)+'</span><span class="pr-match-comp">'+flag(f.country)+' '+esc(f.competition||'Fixture')+'</span></span><span class="pr-match-p">'+(p||'VIEW')+'</span></button>';
}
function wireMatches(){ $$('[data-pr-match]').forEach(b=>b.onclick=()=>goMatch(b.dataset.prMatch)); }
function section(title,meta,action){return '<div class="pr-section"><div><span>'+(meta||'')+'</span><h2>'+title+'</h2></div>'+(action||'')+'</div>';}
PR.views.home=function(){
 const d=state.data||{},fs=futureFixtures(),live=(state.liveAll||[]),safe=(d.safe&&d.safe.bets)||[],featured=fs.find(f=>f.safe)||fs[0],today=(d.fixtures||[]).filter(f=>f.kickoff&&f.kickoff.slice(0,10)===PR.ymd(tzNow()));
 let html='<div class="pr-editorial-intro"><div class="pr-kicker">PLAYREPORT / THE DAILY EDITION</div><div class="pr-title">Football,<br>beyond the score.</div><div class="pr-subtitle">A sharper view of the matches, the evidence and the moments that matter.</div></div>';
 if(featured){
  html+='<section class="pr-feature"><div class="pr-feature-meta">FEATURED FIXTURE · '+esc(featured.competition||'MATCH PREVIEW')+'</div><div class="pr-feature-title">The match<br>in focus.</div><div class="pr-teams"><div class="pr-team">'+fxBadge(featured,'home')+'<br>'+esc(featured.home)+'</div><div class="pr-vs">VS</div><div class="pr-team">'+fxBadge(featured,'away')+'<br>'+esc(featured.away)+'</div></div><div class="pr-feature-foot"><span>'+esc(koShort(featured.kickoff))+' · '+esc(featured.country||'')+'</span><button class="pr-open" data-pr-match="'+esc(featured.id)+'">Explore match ↗</button></div></section>';
 } else {html+='<section class="pr-feature"><div class="pr-feature-meta">MATCHDAY INTELLIGENCE</div><div class="pr-feature-title">Your next<br>football story.</div><div class="pr-feature-foot"><span>Fixture information will appear when available.</span></div></section>';}
 html+=section('The football briefing','TODAY AT A GLANCE');
 html+='<div class="pr-editorial-grid"><button class="pr-editorial-tile" data-pr-tab="bets"><span class="tile-icon">'+icon('chart')+'</span><span><strong>Model insights</strong><small>Evidence, probabilities and markets</small></span></button><button class="pr-editorial-tile" data-pr-tab="live"><span class="tile-icon">'+icon('activity')+'</span><span><strong>Live centre</strong><small>'+live.length+' matches in the live feed</small></span></button><button class="pr-editorial-tile" data-pr-tab="matches"><span class="tile-icon">'+icon('calendar')+'</span><span><strong>Fixture desk</strong><small>'+fs.length+' upcoming fixtures in view</small></span></button><button class="pr-editorial-tile" data-pr-tab="more"><span class="tile-icon">'+icon('bookmark')+'</span><span><strong>My Play</strong><small>Tickets, favourites and records</small></span></button></div>';
 html+=section('On the schedule','UPCOMING FIXTURES','<button class="link" data-pr-tab="matches">All fixtures →</button>');
 html+='<div class="pr-match-list">'+(fs.length?fs.slice(0,6).map(matchItem).join(''):'<div class="empty">No upcoming fixtures are currently available.</div>')+'</div>';
 html+='<div class="pr-briefing"><div class="pr-kicker">MODEL TRANSPARENCY</div><strong>Evidence first. Conclusions second.</strong><p>Model outputs are estimates, not guarantees. Check sample size, source freshness, market prices and missing information before interpreting a selection.</p></div>';
 html+=section('Your matchday','MATCHES IN TODAY’S WINDOW');
 html+='<div class="pr-match-list">'+(today.length?today.slice(0,5).map(matchItem).join(''):'<div class="empty">No matches in today’s published fixture window.</div>')+'</div>';
 $('#view').innerHTML=html;wireMatches();$$('[data-pr-tab]').forEach(b=>b.onclick=()=>setTab(b.dataset.prTab));
};
PR.views.bets=function(){
 original.bets();
 const v=$('#view'); if(!v)return;
 v.insertAdjacentHTML('afterbegin','<div class="pr-page-intro"><div class="pr-kicker">PLAYREPORT / INTELLIGENCE</div><div class="pr-title">Analysis desk.</div><div class="pr-subtitle">Explore the model, inspect its evidence and compare the available markets.</div></div>');
};
PR.views.live=function(){
 original.live();
 const v=$('#view');if(!v)return;
 v.insertAdjacentHTML('afterbegin','<div class="pr-page-intro"><div class="pr-kicker">PLAYREPORT / IN PLAY</div><div class="pr-title">Live centre.</div><div class="pr-subtitle">Follow match states, events and tracked fixtures. Check update times and data freshness.</div></div>');
};
PR.views.matches=function(){
 original.matches();
 const v=$('#view');if(!v)return;
 v.insertAdjacentHTML('afterbegin','<div class="pr-page-intro"><div class="pr-kicker">PLAYREPORT / SCHEDULE</div><div class="pr-title">Fixture desk.</div><div class="pr-subtitle">Find a match by date, competition, team or status, then open its full investigation.</div></div>');
};
PR.views.more=function(){
 const d=state.data||{},fav=(favList?favList():[]),tk=(tickets?tickets():[]),pending=tk.filter(t=>t.status==='pending').length,tracked=(d.tracked||[]).length;
 const row=(ico,title,sub,page)=>'<button class="pr-action-row" data-pr-page="'+page+'"><span class="tile-icon">'+icon(ico)+'</span><span class="grow"><strong>'+title+'</strong><small>'+sub+'</small></span>'+icon('next')+'</button>';
 let html='<div class="pr-page-intro"><div class="pr-kicker">PLAYREPORT / PERSONAL SPACE</div><div class="pr-title">My Play.</div><div class="pr-subtitle">Your saved football activity, selections and performance record.</div></div>';
 html+='<div class="pr-play-summary"><div class="pr-play-stat"><b>'+fav.length+'</b><span>Favourites</span></div><div class="pr-play-stat"><b>'+tk.length+'</b><span>Tickets</span></div><div class="pr-play-stat"><b>'+pending+'</b><span>Pending</span></div></div>';
 html+=section('Your activity','PERSONAL RECORD');
 html+=row('ticket','My tickets',pending?pending+' awaiting result':'Selections and settlement history','tickets');
 html+=row('star','Saved matches',fav.length+' matches in your favourites','fav');
 html+=row('activity','Tracked matches',tracked+' tracked in the current data index','tracked');
 html+=row('chart','Performance','Results, calibration and model history','performance');
 html+=section('Explore the model','TOOLS & KNOWLEDGE');
 html+=row('shield','Bet Advisor','Daily advised selections and staking','advisor');
 html+=row('sparkles','Best of the day','Grounded daily shortlist','best');
 html+=row('book-open','Market guide','How markets and probabilities work','guide');
 html+=row('file-text','Full analysis','Daily model report','analysis');
 html+=section('Application','PREFERENCES & SUPPORT');
 html+=row('settings','Settings','Appearance, notifications and preferences','settings');
 html+='<button class="pr-action-row" id="pr-export"><span class="tile-icon">'+icon('download')+'</span><span class="grow"><strong>Export today’s data</strong><small>Download the current match window as CSV</small></span>'+icon('next')+'</button>';
 html+='<div class="tiny muted" style="padding:18px 2px">PlayReport · '+esc(PR.APP_VERSION||'')+' · Football intelligence</div>';
 $('#view').innerHTML=html;
 $$('[data-pr-page]').forEach(b=>b.onclick=()=>{if(b.dataset.prPage==='fav'){state.matchFilter='fav';setTab('matches');return;}if(b.dataset.prPage==='tracked'){state.liveView='tracked';setTab('live');return;}push({type:b.dataset.prPage});});
 const ex=$('#pr-export');if(ex)ex.onclick=()=>PR.downloadDayCsv();
};
})(window.PR);
