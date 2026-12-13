"""Generate Punter’s Paradise Android icon assets."""
from pathlib import Path
from PIL import Image, ImageOps, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / 'android/app/src/main'


def artwork():
    # The approved crowned-football emblem is the single source of truth.
    # It is kept as a compact transparent PNG in assets/reel/logo.png.
    source = ROOT / 'assets/reel/logo.png'
    return Image.open(source).convert('RGBA')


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
        # Keep the optical centre fully opaque. Resampling can otherwise leave
        # a 1–2 level alpha fringe at the exact centre, which some launchers
        # render as a pinhole against the adaptive-icon background.
        cx = cy = side // 2
        red, green, blue, _ = foreground.getpixel((cx, cy))
        foreground.putpixel((cx, cy), (red, green, blue, 255))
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
