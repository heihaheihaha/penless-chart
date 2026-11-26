"""Persistent local TrueType edits; original font and drawing strokes stay intact."""
import hashlib
import json
import math
import os
from pathlib import Path
import threading

from fontTools.ttLib import TTFont, newTable
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen

from .font_render import ADDED_SPACING_TABLE, inspect_font


LOCAL_MANUFACTURER = 'Handwriting Workbench'
MAX_BATCH_ADJUSTMENTS = 4096
SPACING_KEYS = ('left_space', 'right_space')


def character(value):
    if not isinstance(value, str) or len(value) != 1 or not value.isprintable() or value.isspace():
        raise ValueError('请输入一个可见字符')
    return value


def number(value, low, high):
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'数值须在 {low}–{high} 之间')
    return value


def draw_glyph(strokes, width, upem, baseline, body_height):
    if not isinstance(strokes, list) or not 1 <= len(strokes) <= 200:
        raise ValueError('请先在画板写字（最多 200 笔）')
    if sum(len(s) for s in strokes) > 2000:
        raise ValueError('笔画点数过多')
    points = []
    for stroke in strokes:
        if not isinstance(stroke, list) or not 1 <= len(stroke) <= 4000:
            raise ValueError('笔画无效')
        points.append([(number(p[0],0,400),number(p[1],0,400)) for p in stroke if len(p)==2])
    if any(not s for s in points):
        raise ValueError('笔画无效')
    width = number(width, 2, 32)
    # Canvas x-height guide=120, baseline=300; do not auto-stretch the user's ink.
    k = body_height / 180
    left = min(x for s in points for x,y in s)-width/2
    pen = TTGlyphPen(None)
    def polygon(vertices):
        vertices = [((x-left)*k+upem*.025, (300-y)*k+baseline) for x,y in vertices]
        area=sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(vertices,vertices[1:]+vertices[:1]))
        if area>0: vertices.reverse()
        pen.moveTo(vertices[0])
        for pt in vertices[1:]:pen.lineTo(pt)
        pen.closePath()
    r=width/2
    for stroke in points:
        for x,y in stroke:
            polygon([(x+r*math.cos(i*math.tau/12),y+r*math.sin(i*math.tau/12)) for i in range(12)])
        for (x,y),(u,v) in zip(stroke,stroke[1:]):
            d=math.hypot(u-x,v-y)
            if not d:continue
            dx=-(v-y)/d*r;dy=(u-x)/d*r
            polygon([(x+dx,y+dy),(u+dx,v+dy),(u-dx,v-dy),(x-dx,y-dy)])
    advance=(max(x for s in points for x,y in s)+r-left)*k+upem*.05
    return pen.glyph(),round(advance)


class FontEditor:
    def __init__(self, source, root=None):
        self.source=Path(source).resolve()
        digest=hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.root=Path(root) if root else Path.cwd()/'data/font-projects'/digest[:24]
        self.root.mkdir(parents=True,exist_ok=True)
        self.original=self.root/'original.ttf'
        if not self.original.exists():self.original.write_bytes(self.source.read_bytes())
        if hashlib.sha256(self.original.read_bytes()).hexdigest()!=digest:
            raise ValueError('项目原字体与所选字体不一致')
        self.audit=inspect_font(self.original)
        with TTFont(self.original) as font:
            if 'glyf' not in font:raise ValueError('本地编辑目前支持 TrueType 轮廓字体（TTF）')
        import statistics
        boxes=[self.audit['bounds'][c] for c in 'acemnorsuvwxz' if c in self.audit['bounds']]
        self.baseline=statistics.median(b[1] for b in boxes) if boxes else 0
        self.body_height=statistics.median(b[3]-b[1] for b in boxes) if boxes else self.audit['units_per_em']*.5
        self.lock=threading.RLock()
        self.manifest=self.root/'edits.json'
        self.state=json.loads(self.manifest.read_text(encoding='utf-8')) if self.manifest.exists() else {'revision':0,'edits':{}}
        self.current=self.original if not self.state['revision'] else self.root/f"revision-{self.state['revision']}.ttf"

    def info(self):
        with self.lock:
            audit=inspect_font(self.current)
            edits = {ch: {key: value for key, value in edit.items() if key != 'contours'}
                     for ch, edit in self.state['edits'].items()}
            return {'family':audit['family'],'id':self.audit['sha256'],'revision':self.state['revision'],
                    'characters':audit['characters'],'edits':edits,
                    'upem':self.audit['units_per_em'],'baseline':self.baseline,'body_height':self.body_height,
                    'added_spacing':audit['added_spacing']}

    def update(self, data):
        with self.lock:
            if data.get('revision')!=self.state['revision']:raise ValueError('字体已在其他窗口修改，请刷新后再试')
            state=json.loads(json.dumps(self.state));edits=state['edits']
            action=data.get('action')
            if action == 'scale_batch':
                adjustments = data.get('adjustments')
                if not isinstance(adjustments, list) or not 1 <= len(adjustments) <= MAX_BATCH_ADJUSTMENTS:
                    raise ValueError(f'每次可保存 1–{MAX_BATCH_ADJUSTMENTS} 个字符的调整')
                self._apply_adjustments(edits, adjustments, require_baseline=True)
                return self._commit(state)

            ch=character(data.get('character'))
            if action=='restore':
                edits.pop(ch,None)
            elif action=='scale':
                self._apply_adjustments(edits, [data])
            elif action=='draw':
                if ch in self.info()['characters'] and not data.get('replace'):
                    raise ValueError('该字符已存在；请勾选替换已有字形')
                edits[ch]={'scale':1,'strokes':data.get('strokes'),'width':number(data.get('width'),2,32)}
            else:raise ValueError('未知编辑动作')
            return self._commit(state)

    def _apply_adjustments(self, edits, adjustments, require_baseline=False):
        available = set(self.info()['characters'])
        changes = {}
        for adjustment in adjustments:
            if not isinstance(adjustment, dict):
                raise ValueError('字符调整格式无效')
            ch = character(adjustment.get('character'))
            if ch in changes:
                raise ValueError(f'字符「{ch}」在本批调整中重复')
            if ch not in available:
                raise ValueError(f'字符「{ch}」不存在，请先添加')
            spacing_keys = [key for key in SPACING_KEYS if key in adjustment]
            change = {}
            try:
                if 'scale' in adjustment or not spacing_keys:
                    change['scale'] = number(adjustment.get('scale'), .25, 3)
                if 'baseline' in adjustment or (require_baseline and not spacing_keys):
                    change['baseline'] = number(adjustment.get('baseline'), -100, 100)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(f'字符「{ch}」的大小须在 25%–300%，基线须在 −100%–100%') from error
            try:
                change.update({key: number(adjustment[key], 0, 1) for key in spacing_keys})
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(f'字符「{ch}」的左、右留白须在 0%–100%') from error
            changes[ch] = change
        for ch, change in changes.items():
            edits.setdefault(ch, {}).update(change)

    def add_outlines(self, glyphs):
        """Commit a set of server-generated outlines in a single revision."""
        with self.lock:
            state = {'revision': self.state['revision'], 'edits': self.state['edits'].copy()}
            state['edits'].update(glyphs)
            return self._commit(state)

    def _commit(self, state):
        state['revision'] += 1
        dest = self.root / f"revision-{state['revision']}.ttf"
        self.build(state['edits'], dest)
        temp = self.manifest.with_suffix('.tmp')
        temp.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        os.replace(temp, self.manifest)
        self.state = state
        self.current = dest
        return self.info()

    def build(self, edits, dest):
        with TTFont(self.original) as font:
            cmap=font.getBestCmap();upem=font['head'].unitsPerEm
            added_spacing = self.audit['added_spacing'].copy()
            for ch,edit in edits.items():
                name=f'local.u{ord(ch):06X}'
                source_left, source_right = added_spacing.pop(ch, (0, 0))
                if 'strokes' in edit:
                    glyph,advance=draw_glyph(edit['strokes'],edit['width'],upem,self.baseline,self.body_height)
                    source_left = source_right = 0
                elif 'contours' in edit:
                    pen = TTGlyphPen(None)
                    for contour in edit['contours']:
                        pen.moveTo(tuple(contour[0]))
                        for point in contour[1:]:
                            pen.lineTo(tuple(point))
                        pen.closePath()
                    glyph, advance = pen.glyph(), edit['advance']
                    source_left = source_right = 0
                else:
                    old=cmap.get(ord(ch))
                    if not old:raise ValueError('原字体缺少该字符')
                    pen=TTGlyphPen(font.getGlyphSet());font.getGlyphSet()[old].draw(pen)
                    glyph=pen.glyph();advance=font['hmtx'][old][0]
                font['glyf'][name]=glyph
                if name not in font.getGlyphOrder():font.setGlyphOrder(font.getGlyphOrder()+[name])
                font['hmtx'][name]=(advance,0)
                glyph.recalcBounds(font['glyf'])
                font['hmtx'][name]=(advance,glyph.xMin)
                left=glyph.xMin;factor=edit.get('scale',1)
                pad_left, pad_right = (
                    math.floor(self.body_height * edit.get(key, 0) + .5) for key in SPACING_KEYS
                )
                pen=TTGlyphPen(font.getGlyphSet())
                transform=(factor,0,0,factor,left*(1-factor)+pad_left,self.baseline*(1-factor)+self.body_height*edit.get('baseline',0)/100)
                font.getGlyphSet()[name].draw(TransformPen(pen,transform))
                edited_glyph = font['glyf'][name] = pen.glyph()
                edited_glyph.recalcBounds(font['glyf'])
                # Pass through any allowances already present when this TTF was imported.
                # Size adjustments apply to the original spacing and ink.
                scaled_advance = round(max(1, left + (advance - source_right - left) * factor))
                edited_advance = scaled_advance + source_right + pad_left + pad_right
                if edited_advance > 65535 or not -32768 <= edited_glyph.xMin <= edited_glyph.xMax <= 32767:
                    raise ValueError(f'字符「{ch}」的宽度超出 TrueType 支持范围')
                font['hmtx'][name] = (edited_advance, edited_glyph.xMin)
                total_left, total_right = source_left + pad_left, source_right + pad_right
                if total_left or total_right:
                    added_spacing[ch] = [total_left, total_right]
                for table in font['cmap'].tables:
                    if table.isUnicode() and hasattr(table,'cmap') and (table.format in (12,13) or ord(ch)<=65535):table.cmap[ord(ch)]=name
                if ord(ch)>65535 and not any(t.isUnicode() and t.format==12 for t in font['cmap'].tables):
                    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
                    table=CmapSubtable.newSubtable(12);table.platformID=3;table.platEncID=10;table.language=0
                    table.cmap=dict(font.getBestCmap());table.cmap[ord(ch)]=name;font['cmap'].tables.append(table)
            if added_spacing:
                spacing_table = newTable(ADDED_SPACING_TABLE)
                spacing_table.data = json.dumps(added_spacing, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                font[ADDED_SPACING_TABLE] = spacing_table
            elif ADDED_SPACING_TABLE in font:
                del font[ADDED_SPACING_TABLE]
            if 'DSIG' in font:del font['DSIG']
            if edits and font['name'].getDebugName(8) != LOCAL_MANUFACTURER:
                family=(font['name'].getDebugName(1) or 'Handwriting')+' Local'
                for platform,encoding,language in ((3,1,0x409),(1,0,0)):
                    for name_id,value in ((1,family),(4,family+' Regular'),(6,'HandwritingLocal-Regular'),(3,family+';local')):
                        font['name'].setName(value,name_id,platform,encoding,language)
            # Expand clipping metrics for taller user edits.
            ys=[(g.yMin,g.yMax) for g in font['glyf'].glyphs.values() if hasattr(g,'yMin')]
            if ys:
                low=min(a for a,b in ys);high=max(b for a,b in ys)
                font['hhea'].ascent=max(font['hhea'].ascent,high);font['hhea'].descent=min(font['hhea'].descent,low)
                if 'OS/2' in font:
                    font['OS/2'].usWinAscent=max(font['OS/2'].usWinAscent,max(0,high))
                    font['OS/2'].usWinDescent=max(font['OS/2'].usWinDescent,max(0,-low))
            temp=Path(dest).with_suffix('.tmp');font.save(temp);os.replace(temp,dest)
