/* PlayReport 2.0 — presentation hooks for the redesigned Home and Live Centre. */
(function(PR){'use strict';
const $=s=>document.querySelector(s);
function decorateHome(){
 const root=$('#view');if(!root)return;
 root.classList.add('pr20-home');
 const launch=root.querySelector('.home-launchpad');if(launch)launch.classList.add('pr20-launchpad');
 root.querySelectorAll('.home-quick').forEach((el,i)=>el.classList.add('pr20-home-action','pr20-home-action-'+i));
 const matchday=root.querySelector('.matchday-hero');if(matchday)matchday.classList.add('pr20-matchday-card');
 const board=root.querySelector('#home-board');if(board)board.classList.add('pr20-board-heading');
 root.querySelectorAll('.section-head').forEach(section=>{
   const h=section.querySelector('h2');if(!h)return;
   const t=(h.textContent||'').trim().toLowerCase();
   if(t==='your matches')h.textContent='Following';
   if(t==='strong markets for the day')h.textContent='Standout Markets';
 });
 root.querySelectorAll('.home-board-head h2').forEach(h=>{if(h.textContent.trim()==='Bets of the Day')h.textContent='Today’s Picks';});
}
function decorateLive(){
 const root=$('#view');if(!root)return;
 root.classList.add('pr20-live');
 root.querySelectorAll('.pr-live-league').forEach(section=>section.classList.add('pr20-league'));
 root.querySelectorAll('.live-card').forEach(card=>card.classList.add('pr20-live-card'));
}
const home=PR.views.home,live=PR.views.live;
if(typeof home==='function')PR.views.home=function(){const r=home.apply(this,arguments);decorateHome();return r;};
if(typeof live==='function')PR.views.live=function(){const r=live.apply(this,arguments);decorateLive();return r;};
})(window.PR);
