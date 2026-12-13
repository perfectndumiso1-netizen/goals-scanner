"""Generate Punter’s Paradise Android icon assets."""
from pathlib import Path
from PIL import Image, ImageOps, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / 'android/app/src/main'


def artwork():
    im = Image.new('RGBA', (512, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    navy, blue, white, silver, green, lime = '#071326', '#15365B', '#F4F8FF', '#AFC2D8', '#07985E', '#39F36B'
    shield = [(256,24),(304,70),(366,60),(389,111),(458,130),(440,202),(476,257),(446,327),(428,397),(256,490),(84,397),(66,327),(36,257),(72,202),(54,130),(123,111),(146,60),(208,70)]
    d.polygon(shield, fill=navy, outline=lime, width=12)
    d.line(shield+[shield[0]], fill=white, width=4, joint='curve')
    crown = [(112,150),(146,104),(198,139),(256,48),(314,139),(366,104),(400,150),(352,166),(310,156),(256,190),(202,156),(160,166)]
    d.polygon(crown, fill=silver, outline=navy, width=10)
    d.polygon([(244,132),(256,111),(268,132),(256,154)], fill=lime, outline=navy)
    for x,y in ((139,111),(256,32),(372,111)):
        d.ellipse((x-17,y-17,x+17,y+17), fill=white, outline=navy, width=7)
    d.ellipse((118,154,394,430), fill=blue, outline=white, width=12)
    d.polygon([(256,220),(296,249),(281,296),(231,296),(216,249)], fill=navy, outline=white)
    for pts in [[(256,220),(256,165),(307,180),(335,224),(296,249)],[(216,249),(177,224),(190,181),(256,165),(256,220)],[(231,296),(190,326),(151,299),(177,224),(216,249)],[(281,296),(322,326),(361,299),(335,224),(296,249)],[(231,296),(256,356),(281,296),(322,326),(256,405),(190,326)]]:
        d.polygon(pts, fill=white, outline=silver)
    d.arc((48,150,474,472),190,342,fill=green,width=30)
    d.arc((50,144,470,466),190,342,fill=lime,width=15)
    d.arc((60,157,455,458),198,333,fill=white,width=4)
    d.arc((74,194,444,478),28,158,fill=lime,width=8)
    return im


def build():
    logo = artwork().resize((512,512), Image.Resampling.LANCZOS)
    for path in (ROOT/'assets/reel/logo.png', MAIN/'assets/www/logo.png', MAIN/'res/drawable-nodpi/splash_logo.png'):
        path.parent.mkdir(parents=True, exist_ok=True)
        logo.save(path, optimize=True)
    for density, scale in (('mdpi',1),('hdpi',1.5),('xhdpi',2),('xxhdpi',3),('xxxhdpi',4)):
        folder = MAIN/'res'/f'mipmap-{density}'
        folder.mkdir(parents=True, exist_ok=True)
        side, art_side = round(108*scale), round(92*scale)
        foreground = Image.new('RGBA',(side,side),(0,0,0,0))
        foreground.alpha_composite(logo.resize((art_side,art_side),Image.Resampling.LANCZOS),((side-art_side)//2,(side-art_side)//2))
        foreground.save(folder/'ic_launcher_foreground.png',optimize=True)
        logo.resize((round(48*scale),round(48*scale)),Image.Resampling.LANCZOS).save(folder/'ic_launcher.png',optimize=True)
    art=logo.resize((368,368),Image.Resampling.LANCZOS)
    alpha=ImageOps.grayscale(art).point(lambda value:max(0,min(255,(value-35)*3)))
    mono=Image.new('RGBA',(432,432),(255,255,255,0))
    layer=Image.new('RGBA',art.size,(255,255,255,0)); layer.putalpha(alpha)
    mono.alpha_composite(layer,(32,32))
    mono.save(MAIN/'res/drawable-nodpi/ic_launcher_monochrome.png',optimize=True)


if __name__ == '__main__':
    build()
