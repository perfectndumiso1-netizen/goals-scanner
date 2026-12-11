/* PlayReport 2.0 — Home identity and navigation refresh. Presentation-only; existing data and prediction logic remain intact. */
(function(PR){'use strict';
  const $=s=>document.querySelector(s);
  function textNodeReplace(root, from, to){
    if(!root)return;
    const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
    const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);
    nodes.forEach(n=>{if(n.nodeValue.includes(from))n.nodeValue=n.nodeValue.replace(from,to);});
  }
  function decorateHome(){
    const root=$('#view');if(!root)return;
    root.classList.add('pr20-home');
    const oldHero=root.querySelector('.v3-discover-hero');if(oldHero)oldHero.remove();
    const dayStats=root.querySelector('.v2-stats');
    const today=new Date();
    const dateLabel=new Intl.DateTimeFormat(undefined,{weekday:'long',day:'numeric',month:'long'}).format(today);
    const hero=document.createElement('section');hero.className='pr20-welcome';
    hero.innerHTML='<div class="pr20-welcome-top"><span class="pr20-kicker">PLAYREPORT · MATCHDAY</span><span class="pr20-date"></span></div>'+
      '<h1>Every match.<br><em>More insight.</em></h1>'+
      '<p>Your daily home for live football, researched selections and the numbers behind every match.</p>'+
      '<div class="pr20-actions">'+
      '<button type="button" class="pr20-action primary" data-pr20-page="advisor"><span class="pr20-action-icon">✦</span><span><b>Match Insights</b><small>Research, reasoning &amp; analysis</small></span><i>↗</i></button>'+
      '<button type="button" class="pr20-action" data-pr20-page="best"><span class="pr20-action-icon">★</span><span><b>Today’s Picks</b><small>Top researched selections</small></span><i>↗</i></button>'+
      '</div>';
    hero.querySelector('.pr20-date').textContent=dateLabel;
    root.insertBefore(hero,root.firstChild);
    if(dayStats){dayStats.classList.add('pr20-home-stats');hero.appendChild(dayStats);}
    const cover=root.querySelector('.v3-match-cover,.v2-cover');
    if(cover)cover.classList.add('pr20-featured-match');
    root.querySelectorAll('.v2-section').forEach(section=>{
      const copy=(section.textContent||'').toUpperCase();
      const h=section.querySelector('h2');if(!h)return;
      if(copy.includes('THE LIVE DESK'))h.textContent='Live Centre';
      else if(copy.includes('THE MODEL DESK'))h.textContent='Today’s Form Guide';
      else if(copy.includes('COMING UP'))h.textContent='Coming Up';
      else if(copy.includes('TODAY, AT A GLANCE'))h.textContent='Matchday Overview';
    });
    root.querySelectorAll('.v2-live-card').forEach(card=>card.classList.add('pr20-live-match'));
    root.querySelectorAll('.v2-signal-row').forEach(card=>card.classList.add('pr20-insight-row'));
    root.querySelectorAll('.v2-fixture').forEach(card=>card.classList.add('pr20-upcoming-match'));
    hero.querySelectorAll('[data-pr20-page]').forEach(button=>button.addEventListener('click',()=>{
      const page=button.getAttribute('data-pr20-page');
      if(page==='advisor')PR.push({type:'advisor'});
      else if(page==='best')PR.push({type:'best'});
    }));
    const menu=$('#menu');
    textNodeReplace(menu,'Bet advisor of the day','Match Insights');
    textNodeReplace(menu,'Best of the day','Today’s Picks');
  }
  const original=PR.views.home;
  if(typeof original==='function')PR.views.home=function(){const result=original.apply(this,arguments);decorateHome();return result;};
})(window.PR);
