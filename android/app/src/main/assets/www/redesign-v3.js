/* PlayReport 1.6.92 — finishing layer for all five primary destinations. */
(function(PR){'use strict';
const $=s=>document.querySelector(s), names={home:'DISCOVER / MATCHDAY EDITION',bets:'ANALYSIS / MODEL INTELLIGENCE',live:'LIVE / MATCH CENTRE',matches:'FIXTURES / THE SCHEDULE',more:'MY PLAY / PERSONAL WORKSPACE'};
function decorate(tab){const root=$('#view');if(!root)return;root.classList.add('v4-screen');root.dataset.prScreen=tab;
const old=root.querySelector('.pr92-dayline');if(old)old.remove();
if(tab==='home'){const hero=root.querySelector('.v3-discover-hero');if(hero){const d=document.createElement('div');d.className='pr92-dayline';d.textContent=names.home;hero.parentNode.insertBefore(d,hero);}}
if(tab==='bets'){root.querySelectorAll('.v2-analysis-row').forEach(row=>{if(row.querySelector('.pr92-meter'))return;const label=row.querySelector('.v2-prob');if(!label)return;const m=label.textContent.match(/\d+(?:\.\d+)?/);if(!m)return;const n=Number(m[0]);const meter=document.createElement('span');meter.className='pr92-meter';const fill=document.createElement('i');fill.style.width=Math.max(0,Math.min(100,n))+'%';meter.appendChild(fill);label.appendChild(meter);});}
if(tab==='live'){root.querySelectorAll('.v2-live-event,.v2-live-card').forEach(el=>el.classList.add('pr92-live-card'));}
if(tab==='matches'){const list=root.querySelector('.v2-fixture-list');if(list&&list.children.length){const d=document.createElement('div');d.className='pr92-dayline';d.textContent='PUBLISHED FIXTURE INDEX';list.parentNode.insertBefore(d,list);}}
}
['home','bets','live','matches','more'].forEach(tab=>{const original=PR.views[tab];if(typeof original!=='function')return;PR.views[tab]=function(){const result=original.apply(this,arguments);decorate(tab);return result;};});
})(window.PR);
