"""Local JPEG carousel renderer. Never invents or changes original artwork photos."""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pathlib import Path
from typing import Any
import re

PALETTES = {
    'editorial': {'bg':'#F3F0E9','ink':'#172A2A','accent':'#A85E49','sub':'#526562','panel':'#E3E4DC'},
    'dark': {'bg':'#142629','ink':'#F6F1E7','accent':'#D4AB7C','sub':'#B7C7C4','panel':'#1E393B'},
    'forest': {'bg':'#24483F','ink':'#F9F3E9','accent':'#E1B87B','sub':'#C3D7C8','panel':'#355B50'},
    'light': {'bg':'#FAFAF8','ink':'#16282B','accent':'#52796C','sub':'#687775','panel':'#EDF2EE'},
}
MAX_SLIDE_LEN = 1200


def font_candidates(bold=False):
    if bold:
        return [r'C:\Windows\Fonts\arialbd.ttf', r'C:\Windows\Fonts\segoeuib.ttf',
                '/System/Library/Fonts/Supplemental/Arial Bold.ttf',
                '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
                '/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf']
    return [r'C:\Windows\Fonts\arial.ttf', r'C:\Windows\Fonts\segoeui.ttf',
            '/System/Library/Fonts/Supplemental/Arial.ttf',
            '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
            '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf']


def get_font(size, bold=False):
    for fname in font_candidates(bold):
        if Path(fname).is_file():
            return ImageFont.truetype(fname, size)
    return ImageFont.load_default(size=size)


def text_width(draw, text, font):
    return draw.textbbox((0,0), text, font=font)[2]


def wrap_text(draw, text: str, font, max_w: int) -> list[str]:
    lines=[]
    for paragraph in text.split('\n'):
        if not paragraph:
            lines.append('')
            continue
        line=''
        for word in paragraph.split():
            # Split exceptionally long words, including raw URLs, without overflow.
            if text_width(draw, word, font) > max_w:
                pieces=[]
                piece=''
                for c in word:
                    if piece and text_width(draw, piece+c, font)>max_w:
                        pieces.append(piece); piece=''
                    piece += c
                if piece: pieces.append(piece)
            else:
                pieces=[word]
            for part in pieces:
                trial=(line+' '+part).strip()
                if line and text_width(draw, trial, font)>max_w:
                    lines.append(line)
                    line=part
                else:
                    line=trial
        lines.append(line)
    return lines


def fitted(draw, text: str, max_w: int, max_h: int, initial: int, min_size: int, bold=False, spacing=1.20):
    for sz in range(initial, min_size-1, -2):
        font=get_font(sz, bold)
        lines=wrap_text(draw,text,font,max_w)
        step=int(sz*spacing)
        if len(lines)*step <= max_h:
            return font, lines, step
    raise ValueError(f'Testo troppo lungo per una slide: {text[:80]!r}. Dividilo su più slide.')


def draw_fitted(draw, xy, text, max_w, max_h, initial, min_size, color, bold=False, spacing=1.2):
    font,lines,step=fitted(draw, text, max_w,max_h,initial,min_size,bold,spacing)
    x,y=xy
    for line in lines:
        draw.text((x,y),line,font=font,fill=color,stroke_width=0)
        y+=step
    return y


def bundled_mark_path() -> Path:
    """The official mark is bundled from repertica-website/public/brand."""
    return Path(__file__).resolve().parent / 'assets' / 'repertica-mark-1024.png'


def draw_wordmark(im: Image.Image, logo_path: str | None, color: str, brand: dict | None = None):
    """The top of a slide: the user's logo, or their name. ``brand`` None (or 'house') is the Repertica look."""
    d=ImageDraw.Draw(im)
    if logo_path:
        path=Path(logo_path).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() not in ('.png','.jpg','.jpeg','.webp'):
            raise ValueError('Logo: file PNG/JPEG/WebP non trovato')
        with Image.open(path) as src:
            src=src.convert('RGBA')
            if src.width*src.height > 15_000_000:
                raise ValueError('Logo troppo grande')
            src.thumbnail((310,75),Image.Resampling.LANCZOS)
            im.paste(src,(88,72),src)
        return
    if brand is not None and not brand.get('house'):
        if brand.get('name'):
            draw_fitted(d,(88,78),brand['name'],900,60,34,22,color,True)
        return
    # Repertica's own look: official symbol + legible typographic wordmark.
    # The fallback stays available when running an old source ZIP without the asset.
    mark = bundled_mark_path()
    if mark.is_file():
        with Image.open(mark) as src:
            if src.width*src.height > 15_000_000:
                raise ValueError('Marchio Repertica troppo grande')
            src = src.convert('RGBA')
            src.thumbnail((72,72), Image.Resampling.LANCZOS)
            im.paste(src,(86,72),src)
        d.text((177,79),'R E P E R T I C A',font=get_font(27,True),fill=color)
    else:
        d.text((86,77),'R E P E R T I C A',font=get_font(29,True),fill=color)


def art_image(path_str: str, rect, im):
    path=Path(path_str).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() not in ('.jpg','.jpeg','.png','.webp','.tif','.tiff'):
        raise ValueError(f'Immagine opera non trovata o formato non supportato: {path}')
    if path.stat().st_size>30_000_000:
        raise ValueError('Immagine opera superiore a 30 MB')
    x,y,w,h=rect
    with Image.open(path) as source:
        source.load()
        source=ImageOps.exif_transpose(source).convert('RGB')
        if source.width*source.height>35_000_000:
            raise ValueError('Immagine opera superiore a 35 megapixel')
        # Preserve *all* artwork pixels. Never use a crop for an artwork photo.
        fitted=ImageOps.contain(source,(w,h),Image.Resampling.LANCZOS)
        left=x+(w-fitted.width)//2
        top=y+(h-fitted.height)//2
        im.paste(fitted,(left,top))


def draw_slide(spec: dict[str,Any], number: int, total: int, palette: str='editorial',
               size='portrait', logo_path: str | None=None, brand: dict | None=None) -> Image.Image:
    if not isinstance(spec,dict):
        raise ValueError('Ogni slide deve essere un oggetto')
    kind=spec.get('layout','content')
    if kind not in ('cover','content','quote','artwork','cta'):
        raise ValueError(f'Layout non valido: {kind}')
    title=str(spec.get('title','')).strip()
    body=str(spec.get('body','')).strip()
    eyebrow=str(spec.get('eyebrow','')).strip()
    image=spec.get('image_path','')
    if len(title)>220 or len(body)>MAX_SLIDE_LEN or len(eyebrow)>85:
        raise ValueError('Testo troppo lungo: usa più slide')
    if not title:
        raise ValueError('Titolo slide obbligatorio')
    if kind=='artwork' and not image:
        raise ValueError('Per layout artwork specifica image_path')
    p=PALETTES.get(palette)
    if p is None: raise ValueError('Palette: editorial, dark, forest, light')
    W,H=(1080,1350) if size=='portrait' else (1080,1080)
    if size not in ('portrait','square'): raise ValueError('Size: portrait o square')
    im=Image.new('RGB',(W,H),p['bg'])
    d=ImageDraw.Draw(im)
    draw_wordmark(im,logo_path,p['ink'],brand)
    d=ImageDraw.Draw(im)
    d.line([(86,164),(994,164)],fill=p['sub'],width=2)
    if kind=='cover':
        d.rectangle((86,247,108,344),fill=p['accent'])
        if eyebrow:
            draw_fitted(d,(138,255),eyebrow.upper(),820,60,30,22,p['accent'],True)
        top=372 if eyebrow else 292
        bottom=draw_fitted(d,(86,top),title,910,int(H*.39),98,56,p['ink'],True,1.12)
        if body:
            draw_fitted(d,(90,max(bottom+45,int(H*.72))),body,890,int(H*.16),41,26,p['sub'])
    elif kind=='content':
        if eyebrow:
            draw_fitted(d,(90,215),eyebrow.upper(),880,50,27,19,p['accent'],True)
        end=draw_fitted(d,(87,298),title,900,int(H*.30),77,44,p['ink'],True,1.17)
        d.line([(90,end+35),(240,end+35)],fill=p['accent'],width=8)
        if body:
            draw_fitted(d,(90,end+80),body,900,int(H*.85-end-80),45,28,p['ink'],False,1.4)
    elif kind=='quote':
        d.text((79,188),'“',font=get_font(205,True),fill=p['accent'])
        end=draw_fitted(d,(95,340),title,890,int(H*.56),81,42,p['ink'],True,1.22)
        if body:
            draw_fitted(d,(95,max(end+40,int(H*.75))),body,890,int(H*.11),34,24,p['sub'])
    elif kind=='artwork':
        rect=(85,200,910,int(H*.56))
        d.rectangle((rect[0]-5,rect[1]-5,rect[0]+rect[2]+5,rect[1]+rect[3]+5),fill='#FFFFFF')
        art_image(image,rect,im)
        d=ImageDraw.Draw(im)
        end=draw_fitted(d,(90,rect[1]+rect[3]+48),title,900,int(H*.15),52,30,p['ink'],True)
        if body:
            draw_fitted(d,(90,end+14),body,900,int(H*.09),30,22,p['sub'])
    elif kind=='cta':
        d.rectangle((85,290,995,int(H*.82)),fill=p['panel'])
        d.rectangle((85,290,98,int(H*.82)),fill=p['accent'])
        top=360
        if eyebrow:
            top=draw_fitted(d,(148,353),eyebrow.upper(),760,50,28,20,p['accent'],True)+35
        end=draw_fitted(d,(148,top),title,760,int(H*.30),77,43,p['ink'],True)
        if body:
            draw_fitted(d,(148,end+38),body,760,int(H*.19),37,25,p['ink'])
    # Footer and page number
    d.line([(86,H-120),(994,H-120)],fill=p['sub'],width=2)
    footer='REPERTICA  /  ARTE INDIPENDENTE' if brand is None or brand.get('house') else str(brand.get('name') or '').upper()
    if footer:
        d.text((88,H-94),footer[:44],font=get_font(23,True),fill=p['sub'])
    counter=f'{number:02d} / {total:02d}'
    d.text((994-text_width(d,counter,get_font(24,True)),H-94),counter,font=get_font(24,True),fill=p['accent'])
    return im


def render_carousel(slides: list[dict], folder: Path, *, palette='editorial',size='portrait',logo_path=None,brand=None):
    if not isinstance(slides,list) or not 2 <= len(slides) <= 20:
        raise ValueError('Carosello: da 2 a 20 slide')
    folder.mkdir(parents=True,exist_ok=True)
    output=[]
    thumbs=[]
    for i,slide in enumerate(slides,1):
        im=draw_slide(slide,i,len(slides),palette,size,logo_path,brand)
        output_path=folder/f'slide-{i:02d}.jpg'
        im.save(output_path,'JPEG',quality=92,optimize=True,subsampling=0)
        output.append(str(output_path.resolve()))
        thumb=im.copy()
        thumb.thumbnail((320,400),Image.Resampling.LANCZOS)
        thumbs.append(thumb)
    return output,contact_sheet(thumbs,folder)


def contact_sheet(thumbs: list[Image.Image], folder: Path) -> str:
    """One JPEG with every slide (already thumbnail-sized), numbered, for human review."""
    cols=3
    rows=(len(thumbs)+cols-1)//cols
    w,h=cols*350+40,rows*435+55
    sheet=Image.new('RGB',(w,h),'#E6E7E4')
    sd=ImageDraw.Draw(sheet)
    for i,thumb in enumerate(thumbs):
        x=30+(i%cols)*350; y=24+(i//cols)*435
        sheet.paste(thumb,(x,y))
        sd.text((x,y+thumb.height+6),f'SLIDE {i+1:02d}',font=get_font(16,True),fill='#263435')
    preview=folder/'anteprima.jpg'
    sheet.save(preview,'JPEG',quality=83,optimize=True)
    return str(preview.resolve())
