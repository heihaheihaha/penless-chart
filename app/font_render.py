"""Optional personal-font adapter for pinned Penpad. Plain text, no font fallback."""
import argparse
import hashlib
import json
import threading
import statistics
import re
from contextlib import contextmanager
from itertools import groupby
from unicodedata import east_asian_width
from dataclasses import replace
from pathlib import Path

_LOCK=threading.RLock()
ADDED_SPACING_TABLE = 'HWSP'
INK_COLOR = '#000000'


def read_added_spacing(font):
    """Read the explicit left/right additions written into an exported TTF."""
    if ADDED_SPACING_TABLE not in font:
        return {}
    try:
        spacing = json.loads(font.getTableData(ADDED_SPACING_TABLE))
    except (ValueError, RecursionError):
        return {}
    if not isinstance(spacing, dict):
        return {}
    return {
        ch: pair for ch, pair in spacing.items()
        if len(ch) == 1 and isinstance(pair, list) and len(pair) == 2
        and all(type(value) is int and 0 <= value <= 65535 for value in pair)
    }


def inspect_font(path, text=''):
    from fontTools.ttLib import TTFont
    from fontTools.pens.boundsPen import BoundsPen
    path=Path(path)
    with TTFont(path) as font:
        cmap=font.getBestCmap() or {};glyphs=font.getGlyphSet();visible=[];empty=[];bounds={}
        for code,name in cmap.items():
            ch=chr(code)
            if not ch.isprintable() or ch.isspace():continue
            pen=BoundsPen(glyphs);glyphs[name].draw(pen)
            if pen.bounds is not None and name!='.notdef':
                bounds[ch]=list(pen.bounds);visible.append(ch)
            else:empty.append(ch)
        needed={c for c in text if not c.isspace()}
        return {'family':font['name'].getDebugName(1),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                'characters':''.join(sorted(visible)),'empty_glyphs':empty,'missing':sorted(needed-set(visible)),
                'bounds':bounds,'advances':{chr(c):font['hmtx'][n][0] for c,n in cmap.items()},
                'added_spacing':read_added_spacing(font),
                'has_gsub':'GSUB' in font,'units_per_em':font['head'].unitsPerEm}


@contextmanager
def registered_font(path, digest):
    from penpad import fonts

    with _LOCK:
        name = 'personal-' + digest[:16]
        fonts.register_font(name, str(Path(path).resolve()))
        fallback = fonts.FALLBACKS
        fonts.FALLBACKS = ()
        try:
            # Penpad opens a lazy font reader. Release it before moving a snapshot on Windows.
            with fonts._load(name)[0].font:
                yield name
        finally:
            fonts.FALLBACKS = fallback
            fonts._load.cache_clear()
            fonts.outline.cache_clear()
            fonts.FONTS.pop(name, None)


def make_notebook(font_path,text,seed=1,sidebearing_factor=.10,*,allow_missing=False,x_height_mm=3):
    from penpad import Notebook
    from .paper_geometry import finite
    if not text.strip() or len(text)>12000:raise ValueError('请输入 1–12000 个字符')
    if not 0 <= sidebearing_factor <= 1:raise ValueError('留白比例必须在 0–1 之间')
    if any(ord(c)<32 and c not in '\n\r\t' for c in text):raise ValueError('文本含不支持的控制字符')
    x_height_mm=finite(x_height_mm,1,10,'小写字高')
    audit=inspect_font(font_path,text)
    if audit['missing'] and not allow_missing:raise ValueError('个人字体缺字：'+''.join(audit['missing']))
    if not audit['bounds']:raise ValueError('请先给字体添加可用字符')
    # Never enable a style's pinned/isolated/Greek fonts. Also disable final
    # fallback resolution while building the complete, already checked text.
    with registered_font(font_path, audit['sha256']) as name:
        nb=Notebook(paper='a4-lines',seed=seed,font=name,pinned={},isolated_font=None,
                    isolated={},greek_font=name,alternates=[],alternate_rate=0,
                    jitter=.18,looseness=.12,slant=0,glyph_noise=.002,digit_noise=1,
                    pressure=0,ink_gain=1,ink_softness=0,retrace=0,tone_variation=0)
        _plain_text(nb,text,audit,sidebearing_factor,x_height_mm)
        return nb,audit

def _compact_word(svg,word,scale,audit,factor):
    """Compact the font's default bearings while keeping per-character additions."""
    removed=0;shifts=[]
    spacing = audit.get('added_spacing', {})
    for ch in word:
        left,_,right,_=audit['bounds'][ch]
        extra_left, extra_right = spacing.get(ch, (0, 0))
        l=max(0,left-extra_left)*scale*(1-factor)
        r=max(0,audit['advances'][ch]-right-extra_right)*scale*(1-factor)
        shifts.append(removed+l);removed+=l+r
    positions=iter(shifts)
    pattern=r'transform="translate\(([-\d.]+) ([-\d.]+)\) rotate'
    def move(m):
        return f'transform="translate({float(m[1])-next(positions):.4f} {m[2]}) rotate'
    # Pinned Penpad emits one path per glyph (retrace and crossed-seven off).
    if len(re.findall(pattern,svg)) != len(word):
        raise ValueError('Penpad 字形结构变化，无法安全调整字距')
    return re.sub(pattern,move,svg),removed


def shape_word(write, word, size, audit, factor, x_height, *, x=0, y=0):
    """Draw supported runs only, advancing over unsupported characters in place."""
    scale = size / audit['units_per_em']
    advance = 0
    parts, blanks = [], []
    for supported, group in groupby(word, audit['bounds'].__contains__):
        if supported:
            run = ''.join(group)
            svg, width = write(x + advance, y, run, INK_COLOR, size)
            svg, removed = _compact_word(svg, run, scale, audit, factor)
            parts.append(svg)
            advance += width - removed
        else:
            for ch in group:
                width = x_height if east_asian_width(ch) in ('W', 'F') else x_height * .65
                blanks.append((ch, advance, width))
                advance += width
    return ''.join(parts), advance, blanks


def _plain_text(nb,text,audit,sidebearing_factor,x_height_mm):
    # Penpad's Text/Row and page layout, with measured personal-font metrics.
    # Avoid its markup parser and generic em-based spacing/ascender estimates.
    from penpad.layout import Text,Row
    bounds=audit['bounds'];body=[bounds[c] for c in 'acemnorsuvwxz' if c in bounds]
    if not body:body=list(bounds.values())
    base=statistics.median(b[1] for b in body)
    height=statistics.median(b[3]-b[1] for b in body)
    scale=(x_height_mm*72/25.4*nb.paper.px_per_pt)/max(1,height)
    size=scale*audit['units_per_em'];space=1.8*72/25.4*nb.paper.px_per_pt
    original_write=nb.hand.write
    def compact_write(x,y,s,color,size=18,anchor='start'):
        svg, width, _ = shape_word(original_write, s, size, audit, sidebearing_factor,
                                   height * size / audit['units_per_em'], x=x, y=y)
        return svg,width
    nb.hand.write=compact_write
    audit['render_metrics']={'x_height_mm':x_height_mm,'word_space_mm':1.8,'sidebearing_factor':sidebearing_factor,'estimated_baseline_units':base}
    room=nb.W-2*nb.M
    for paragraph in text.splitlines():
        if not paragraph.strip():nb.space();continue
        items=[];width=0
        for word in paragraph.split():
            item=Text(nb.hand,word,size,INK_COLOR)
            bb=[bounds[c] for c in word if c in bounds] or [(0,base,0,base+height)]
            item.asc=max(1,(max(b[3] for b in bb)-base)*scale+size*.04)
            item.desc=max(0,(base-min(b[1] for b in bb))*scale+size*.04)
            item.parts=[(c,f'<g transform="translate(0,{base*scale:.4f})">{svg}</g>') for c,svg in item.parts]
            if item.w>room:raise ValueError('单词过宽：'+word)
            if items and width+space+item.w>room:
                nb._line(Row(items,space),nb.M);items=[];width=0
            width+=item.w+(space if items else 0);items.append(item)
        if items:nb._line(Row(items,space),nb.M)


def render(font_path,text,dest,seed=1,sidebearing_factor=.10,*,allow_missing=False,x_height_mm=3):
    nb,audit=make_notebook(font_path,text,seed,sidebearing_factor,allow_missing=allow_missing,x_height_mm=x_height_mm);dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
    # Both modes reuse the exact same strokes; no second layout or random draw.
    layout_hash=hashlib.sha256(json.dumps(nb.pages,sort_keys=True).encode()).hexdigest()
    nb.save(str(dest/'personal-font-template.pdf'),dpi=225)
    nb.save(str(dest/'personal-font-template.png'),dpi=150)
    nb.paper=replace(nb.paper,ruling='blank',margin_line='')
    nb.save(str(dest/'personal-font-text.pdf'),dpi=225)
    nb.save(str(dest/'personal-font-text.png'),dpi=150)
    assert hashlib.sha256(json.dumps(nb.pages,sort_keys=True).encode()).hexdigest()==layout_hash
    audit.update(seed=seed,pages=len(nb.pages),layout_sha256=layout_hash,text=text,backend='Penpad 1.0.0',fallback=False)
    (dest/'font-render.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
    return audit

def main():
    p=argparse.ArgumentParser();p.add_argument('font',type=Path);p.add_argument('--text',type=Path);p.add_argument('--out',type=Path,default=Path('output/pdf/personal-font'));p.add_argument('--seed',type=int,default=1);p.add_argument('--sidebearing-factor',type=float,default=.10);p.add_argument('--serve',action='store_true');p.add_argument('--port',type=int,default=8766);a=p.parse_args()
    if a.serve:
        from .font_ui import serve
        return serve(a.font,a.port)
    if a.text:print(json.dumps(render(a.font,a.text.read_text(encoding='utf-8'),a.out,a.seed,a.sidebearing_factor),ensure_ascii=False,indent=2))
    else:print(json.dumps(inspect_font(a.font),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
