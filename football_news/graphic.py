"""Original branded news cards. No AI images or scraped article photos."""
import hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def approved_photo(story, entries):
    """Only separately documented, reuse-cleared local assets; never download on send."""
    from PIL import Image
    for item in entries:
        try:
            if item['source_id']!=story['source_id'] or item.get('rights_verified') is not True:continue
            if item['license'] not in ('CC0','CC-BY-4.0'):continue
            expected={'CC0':'https://creativecommons.org/publicdomain/zero/1.0/',
                      'CC-BY-4.0':'https://creativecommons.org/licenses/by/4.0/'}[item['license']]
            if item.get('license_url')!=expected or not item.get('credit') or not item.get('depicts'):continue
            # Owner approval or an official website alone is not a photo licence.
            from urllib.parse import urlsplit
            evidence=urlsplit(item['rights_evidence'])
            if evidence.scheme!='https' or not evidence.hostname or evidence.username or evidence.password:continue
            path=ROOT/item['path'];base=ROOT/'assets/news-photos'
            if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):continue
            if not path.is_file() or not 0<path.stat().st_size<=8*1024*1024:continue
            if hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:continue
            with Image.open(path) as image:image.verify()
            return path,item
        except (KeyError,TypeError,ValueError,OSError):continue
    return None,None


def render(story,path,photos=()):
    from PIL import Image,ImageDraw,ImageFont,ImageOps
    image=Image.new('RGB',(1080,1350),'#071521');draw=ImageDraw.Draw(image)
    for y in range(1350):
        draw.line((0,y,1080,y),fill=(7+int(y/1350*9),21+int(y/1350*7),33+int(y/1350*10)))
    photo,licence=approved_photo(story,photos)
    if photo:
        with Image.open(photo) as source:image.paste(ImageOps.fit(source.convert('RGB'),(1080,850)),(0,130))
        # All displayed credit/depiction text must remain with the derivative.
    draw=ImageDraw.Draw(image)
    if not photo:
        draw.ellipse((500,830,1200,1530),outline='#1a3645',width=5)
        draw.ellipse((630,960,1070,1400),outline='#1a3645',width=3)
        draw.line((850,830,850,1350),fill='#1a3645',width=3)
        draw.polygon(((980,340),(1080,240),(1080,480)),fill='#c9323d')
    def font(size,bold=False):
        return ImageFont.truetype(str(ROOT/'assets/fonts'/('LiberationSans-Bold.ttf' if bold else 'LiberationSans-Regular.ttf')),size)
    logo=Image.open(ROOT/'assets/reel/logo.png').convert('RGBA');logo.thumbnail((85,85))
    image.paste(logo,(50,26),logo)
    draw.text((160,47),'MR 2 ODDS',font=font(32,True),fill='#e8dfbd')
    draw.rectangle((0,126,1080,133),fill='#e43d46')
    from .sources import LEAGUES
    draw.text((62,185),LEAGUES[story['league']].upper(),font=font(29,True),fill='#e8dfbd',stroke_width=1,stroke_fill='#071521')
    draw.text((62,250),'FOOTBALL NEWS',font=font(52,True),fill='white',stroke_width=1,stroke_fill='#071521')
    # A proper rights-cleared photo is optional; an empty registry gives an
    # original typographic card, not a fake player or an unlicensed thumbnail.
    headline=story['headline'].upper();size=64 if photo else 88
    while size>=32:
        lines=[];line=''
        for word in headline.split():
            candidate=(line+' '+word).strip()
            if draw.textlength(candidate,font=font(size,True))>950:
                if not line:break
                lines.append(line);line=word
            else:line=candidate
        else:
            if line:lines.append(line)
            if len(lines)<=6 and all(draw.textlength(x,font=font(size,True))<=950 for x in lines):break
        size-=2
    if size<32:raise ValueError('News headline cannot fit safely')
    top=930 if photo else 450
    if photo:
        draw.rectangle((0,top-30,1080,1350),fill='#071521')
        # A photo headline gets at most 4 lines in the fixed footer.
        while len(lines)>4 and size>32:
            size-=2;lines=[];line=''
            for word in headline.split():
                candidate=(line+' '+word).strip()
                if draw.textlength(candidate,font=font(size,True))>950:lines.append(line);line=word
                else:line=candidate
            if line:lines.append(line)
        if len(lines)>4:raise ValueError('Photo headline cannot fit safely')
    for index,line in enumerate(lines):draw.text((62,top+index*(size+12)),line,font=font(size,True),fill='white')
    # Small, factual attribution, not a generation/assessment footer.
    draw.text((62,1260),story['source'][:48],font=font(25),fill='#b5c8d2')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);image.save(path,quality=94)
    return licence
