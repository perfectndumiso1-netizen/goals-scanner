"""One readable 4:5 Bet Advisor card; no invented odds or combined slip."""
import math
from pathlib import Path
from football_artwork import background, brand, text, GOLD, MUTED, GREEN
from .advisor_predictions import GROUPS, SOURCE, category, selection_label
from .content import local


def render(spec,path):
    rows=spec.get('rows')
    expected=[group for group,count,_ in GROUPS for _ in range(count)]
    if not isinstance(rows,list) or len(rows)!=9:raise ValueError('Exactly nine Advisor selections required')
    seen=set()
    for row,group in zip(rows,expected):
        if row.get('source')!=SOURCE or row.get('category')!=group or category(row.get('sel'))!=group:
            raise ValueError('Advisor market composition mismatch')
        key=tuple(row.get(k) for k in ('country','home','away','kickoff'))
        if key in seen:raise ValueError('Duplicate Advisor fixture')
        seen.add(key)
        odds=row.get('odds');prob=row.get('p')
        if (isinstance(odds,bool) or isinstance(prob,bool) or not math.isfinite(float(odds)) or
            not math.isfinite(float(prob)) or not 1.16<=float(odds)<1000 or not 0<float(prob)<1):
            raise ValueError('Unverified Advisor price/probability')
        if local(row['kickoff']).strftime('%d %B %Y')!=spec['date']:
            raise ValueError('Advisor card must contain today only')
    image,draw=background(1350)
    brand(image,draw)
    text(draw,'BET ADVISOR',540,139,46,True)
    text(draw,"TODAY'S BET SELECTIONS",540,199,30,True,fill=GOLD)
    text(draw,spec['date'],540,241,24,fill=MUTED)
    y=281;index=0
    for group,count,title in GROUPS:
        text(draw,f'{count} {title}',540,y,25,True,fill=GREEN)
        y+=39
        for row in rows[index:index+count]:
            draw.rounded_rectangle((62,y,1018,y+73),radius=12,fill=(7,23,32,240),outline=(61,87,91,255))
            text(draw,f"{row['home']} vs {row['away']}",540,y+5,28,True,width=910)
            text(draw,f"{local(row['kickoff']):%H:%M} SAST · {selection_label(row)}",459,y+42,24,width=745)
            text(draw,f"@ {float(row['odds']):.2f}",936,y+40,27,True,fill=GOLD,width=130)
            y+=81
        index+=count;y+=13
    text(draw,"Don't put all 9 selections in one slip.",540,1178,26,True,fill=GOLD)
    text(draw,'Odds may change before you place your bet.',540,1220,24,fill=MUTED)
    text(draw,'18+ · No guarantees. Bet responsibly.',540,1261,23,fill=MUTED)
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    image.convert('RGB').save(path,quality=95)
    return path
