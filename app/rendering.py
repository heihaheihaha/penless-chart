"""Reusable physical-coordinate layout. Both print modes consume identical placements."""
import io
import math
import random
import re
from dataclasses import dataclass, asdict
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

class MissingGlyphs(ValueError):
    def __init__(self, tokens):
        self.tokens=sorted(set(tokens))
        super().__init__('缺少可用字形：'+'、'.join(self.tokens))

@dataclass
class Template:
    width_mm:float=210
    height_mm:float=297
    left_mm:float=25
    first_baseline_mm:float=35
    writing_width_mm:float=160
    line_spacing_mm:float=9
    lines:int=26
    x_height_mm:float=3

    @classmethod
    def parse(cls,values):
        if set(values)-set(cls.__dataclass_fields__):raise ValueError('未知模板参数')
        t=cls(**values)
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in asdict(t).values()):raise ValueError('模板参数必须为有限数字')
        if not 50<=t.width_mm<=500 or not 50<=t.height_mm<=500:raise ValueError('纸张尺寸超出范围')
        if type(t.lines) is not int or not 1<=t.lines<=100:raise ValueError('行数必须为 1–100 的整数')
        if not 1<=t.x_height_mm<=8 or not 4<=t.line_spacing_mm<=30:raise ValueError('字高或行距超出范围')
        if t.left_mm<0 or t.writing_width_mm<=0 or t.left_mm+t.writing_width_mm>t.width_mm:raise ValueError('书写区域超出纸张')
        if t.first_baseline_mm<t.x_height_mm*2 or t.first_baseline_mm+(t.lines-1)*t.line_spacing_mm+t.x_height_mm>t.height_mm:raise ValueError('书写基线超出纸张')
        return t


def layout(index,text,template=None,seed=1):
    t=Template.parse(template or {})
    if not isinstance(text,str) or not text.strip() or len(text)>12000:raise ValueError('请输入 1–12000 个字符')
    if index.get('stale'):raise ValueError('字库已变化，请重新清理后试排')
    variants={}
    for r in index['glyphs']:
        if not r.get('needs_visual_check') and r['label'] and not any(c.isspace() for c in r['label']):
            variants.setdefault(r['label'],[]).append(r)
    labels=sorted(variants,key=lambda s:(-len(s),s))
    rng=random.Random(seed);last={}
    def parts(token):
        dp={len(token):[]}
        for pos in range(len(token)-1,-1,-1):
            options=[([label]+dp[pos+len(label)]) for label in labels if token.startswith(label,pos) and pos+len(label) in dp]
            if options:dp[pos]=min(options,key=len)
        return dp.get(0)
    tokens=re.findall(r'\S+|\n|[^\S\n]+',text)
    missing=[];prepared=[]
    for token in tokens:
        if token.isspace():prepared.append((token,None));continue
        labels_for_word=parts(token)
        if labels_for_word is None:missing.append(token);continue
        glyphs=[]
        for label in labels_for_word:
            choices=variants[label]
            pool=[r for r in choices if r['id']!=last.get(label)] or choices
            r=rng.choice(pool);last[label]=r['id'];scale=t.x_height_mm/max(1,r['x_height'])
            glyphs.append({'id':r['id'],'label':label,'image':r['image'],'width_mm':r['width']*scale,'height_mm':r['height']*scale,'baseline_offset_mm':r['baseline']*scale})
        prepared.append((token,glyphs))
    if missing:raise MissingGlyphs(missing)
    placements=[];page=0;line=0;x=t.left_mm
    def newline():
        nonlocal page,line,x
        line+=1;x=t.left_mm
        if line>=t.lines:page+=1;line=0
        if page>=50:raise ValueError('输出超过 50 页，请缩短文本或调整模板')
    for token,glyphs in prepared:
        if token=='\n':newline();continue
        if glyphs is None:
            if x>t.left_mm:x+=len(token.expandtabs(4))*t.x_height_mm*.55
            continue
        width=sum(g['width_mm'] for g in glyphs)+max(0,len(glyphs)-1)*.18
        if width>t.writing_width_mm:raise ValueError(f'单词过宽，无法放入当前模板：{token}')
        if x+width>t.left_mm+t.writing_width_mm:newline()
        baseline=t.first_baseline_mm+line*t.line_spacing_mm
        for g in glyphs:
            y=baseline-g['baseline_offset_mm']
            if y<0 or y+g['height_mm']>t.height_mm:raise ValueError('字形超出页面，请调整模板')
            placements.append({**g,'page':page,'line':line,'x_mm':x,'y_mm':y,'baseline_mm':baseline})
            x+=g['width_mm']+.18
        x-=.18
    return {'text':text,'seed':seed,'source_revision':index.get('source_revision'),'processing_version':index.get('version'),'template':asdict(t),'pages':page+1,'placements':placements}


def preview(plan,processed_dir,mode='template',dpi=120):
    if mode not in ('template','text'):raise ValueError('打印模式无效')
    t=Template.parse(plan['template']);s=dpi/25.4
    page=Image.new('RGB',(round(t.width_mm*s),round(t.height_mm*s)),'white');draw=ImageDraw.Draw(page)
    if mode=='template':
        for i in range(t.lines):
            y=(t.first_baseline_mm+i*t.line_spacing_mm)*s
            draw.line((t.left_mm*s,y,(t.left_mm+t.writing_width_mm)*s,y),fill='#c8d4ca',width=1)
    for p in plan['placements']:
        if p['page']!=0:continue
        with Image.open(processed_dir/p['image']) as im:
            glyph=im.resize((max(1,round(p['width_mm']*s)),max(1,round(p['height_mm']*s))),Image.Resampling.LANCZOS)
            page.paste(glyph,(round(p['x_mm']*s),round(p['y_mm']*s)),glyph)
    out=io.BytesIO();page.save(out,format='PNG');return out.getvalue()


def pdf(plan,processed_dir,mode='template'):
    if mode not in ('template','text'):raise ValueError('打印模式无效')
    t=Template.parse(plan['template']);mm=72/25.4
    out=io.BytesIO();c=canvas.Canvas(out,pagesize=(t.width_mm*mm,t.height_mm*mm),pageCompression=1)
    c.setTitle('Handwriting layout proof')
    for page in range(plan['pages']):
        if mode=='template':
            c.setStrokeColorRGB(.77,.82,.78);c.setLineWidth(.35)
            for line in range(t.lines):
                y=(t.height_mm-t.first_baseline_mm-line*t.line_spacing_mm)*mm
                c.line(t.left_mm*mm,y,(t.left_mm+t.writing_width_mm)*mm,y)
        for p in plan['placements']:
            if p['page']!=page:continue
            c.drawImage(ImageReader(str(processed_dir/p['image'])),p['x_mm']*mm,(t.height_mm-p['y_mm']-p['height_mm'])*mm,p['width_mm']*mm,p['height_mm']*mm,mask='auto')
        c.showPage()
    c.save();return out.getvalue()
