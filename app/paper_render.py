"""Fixed millimetre layout with Penpad outlines and independent print layers."""
import hashlib
import io
import json
import re
import statistics
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
from pypdf.generic import NameObject
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from .font_render import inspect_font, shape_word, registered_font
from .paper_geometry import finite, apply


class MissingCharacters(ValueError):
    def __init__(self,chars):
        self.missing=sorted(set(chars));super().__init__('个人字体缺字：'+''.join(self.missing))


def layout(font_path,text,template,values=None,factor=.1,seed=1,x_height_mm=3,*,allow_missing=False):
    from penpad import Notebook
    if not isinstance(text,str) or not text.strip() or len(text)>12000:raise ValueError('请输入 1–12000 个正文字符')
    if any(ord(c)<32 and c not in '\r\n\t' for c in text):raise ValueError('正文包含控制字符')
    factor=finite(factor,0,1);xh=finite(x_height_mm,1,10,'小写字高');values=values or {}
    if not isinstance(values,dict) or any(not isinstance(v,str) or len(v)>500 for v in values.values()):raise ValueError('字段内容须为不超过 500 字符的文本')
    audit=inspect_font(font_path);bounds=audit['bounds'];missing=set(c for c in text+''.join(values.values()) if not c.isspace() and c not in audit['characters'])
    if missing and not allow_missing:raise MissingCharacters(missing)
    if not bounds:raise ValueError('请先给字体添加可用字符')
    boxes=[bounds[c] for c in 'acemnorsuvwxz' if c in bounds] or list(bounds.values())
    base=statistics.median(b[1] for b in boxes);bodyheight=statistics.median(b[3]-b[1] for b in boxes)
    scale=xh/max(1,bodyheight);unit=10;size=audit['units_per_em']*scale*unit
    pages=[]
    with registered_font(font_path,audit['sha256']) as name:
        nb=Notebook(seed=seed,font=name,pinned={},isolated_font=None,isolated={},greek_font=name,alternates=[],alternate_rate=0,jitter=.1,looseness=.05,slant=0,glyph_noise=.001,digit_noise=1,pressure=0,ink_gain=1,ink_softness=0,retrace=0,tone_variation=0)
        def word_shape(word):
            absent=set(word)-bounds.keys()
            if absent and not allow_missing:raise MissingCharacters(absent)
            svg,advance,blanks=shape_word(nb.hand.write,word,size,audit,factor,xh*unit)
            asc=max(((bounds[c][3]-base)*scale for c in word if c in bounds),default=0)+.35
            desc=max(((base-bounds[c][1])*scale for c in word if c in bounds),default=0)+.35
            shape={'text':word,'svg':svg,'width':advance/unit,'asc':max(0,asc),'desc':max(0,desc)}
            if blanks:shape['blanks']=[(ch,x/unit,w/unit) for ch,x,w in blanks]
            return shape
        def page_config(index):return template['pages']['first' if index==0 or 'continuation' not in template['pages'] else 'continuation']
        def new_page():
            if len(pages)>=50:raise ValueError('输出超过 50 页')
            role='first' if not pages or 'continuation' not in template['pages'] else 'continuation'
            p={'role':role,'placements':[]};pages.append(p);return p
        page=new_page();line=0;b=page_config(0)['body'];x=b['x']
        def next_line():
            nonlocal page,line,b,x
            line+=1
            if line>=b['lines']:page=new_page();line=0;b=page_config(len(pages)-1)['body']
            x=b['x']
        def place(shape,x,baseline,box,kind):
            if x+shape['width']>box['x']+box['width']+.01 or baseline-shape['asc']<box['y'] or baseline+shape['desc']>box['y']+box['height']:raise ValueError(f'{kind}超出填写区域：{shape["text"]}，请调整区域或字高')
            page['placements'].append({**shape,'x':x,'baseline':baseline,'kind':kind})
        # Preserve explicit newlines and blank lines; wrap only at word boundaries.
        paragraphs=text.replace('\r\n','\n').replace('\r','\n').split('\n')
        for pi,paragraph in enumerate(paragraphs):
            if pi:next_line()
            for word in paragraph.split():
                shape=word_shape(word)
                if x>b['x'] and x+shape['width']>b['x']+b['width']:next_line()
                gap=(b['last']-b['first'])/(b['lines']-1) if b['lines']>1 else b['height']
                if shape['asc']+shape['desc']>gap:raise ValueError(f'字符高度超过模板行距：{word}')
                baseline=b['first']+line*gap;place(shape,x,baseline,b,'正文');x+=shape['width']+1.8
        for i,page in enumerate(pages):
            for f in page_config(i)['fields']:
                value=str(i+1) if f.get('auto_page') else values.get(f['name'],'')
                if not value:continue
                if '\n' in value or '\r' in value:raise ValueError('动态字段仅支持单行')
                x=f['x']
                for word in value.split():
                    shape=word_shape(word);place(shape,x,f['baseline'],f,'字段 '+f['name']);x+=shape['width']+1.8
    return {'pages':pages,'width_mm':template['width_mm'],'height_mm':template['height_mm'],'baseline_units':base,'scale':scale,'seed':seed,'font_sha256':audit['sha256']}


def transform_image(im,matrix,dpi):
    pixels=np.diag([dpi/25.4,dpi/25.4,1]);m=np.linalg.inv(pixels@np.asarray(matrix)@np.linalg.inv(pixels))
    return im.transform(im.size,Image.Transform.AFFINE,tuple(m[:2,:].flat),Image.Resampling.BICUBIC,fillcolor=(255,255,255,0) if im.mode=='RGBA' else 'white')


def make_layers(plan,folder,dpi=225):
    from penpad.raster import rasterize
    width=plan['width_mm'];height=plan['height_mm'];size=(round(width*dpi/25.4),round(height*dpi/25.4))
    for page in plan['pages']:
        parts=[]
        for item in page['placements']:
            parts.append(f'<g transform="translate({item["x"]*10:.6f} {(item["baseline"]+plan["baseline_units"]*plan["scale"])*10:.6f})">{item["svg"]}</g>')
        ink=rasterize(round(width*10),round(height*10),''.join(parts),size[0]).resize(size)
        with Image.open(Path(folder)/f'{page["role"]}.png') as bg:background=bg.convert('RGB').resize(size,Image.Resampling.LANCZOS)
        yield background,ink


def pdf_images(images, target, width, height, *, transparent=False):
    width_pt, height_pt = width * 72 / 25.4, height * 72 / 25.4
    if isinstance(target, Path):
        target = str(target)
    c = canvas.Canvas(target, pagesize=(width_pt, height_pt), pdfVersion=(1, 7))
    c.setViewerPreference('PrintScaling', 'None')
    for im in images:
        c.drawImage(ImageReader(im), 0, 0, width=width_pt, height=height_pt,
                    mask='auto' if transparent else None)
        c.showPage()
    c.save()


def _pdf_transform(matrix, height):
    points_per_mm = 72 / 25.4
    to_mm = np.array([[1 / points_per_mm, 0, 0],
                      [0, -1 / points_per_mm, height],
                      [0, 0, 1]])
    pdf_matrix = np.linalg.inv(to_mm) @ matrix @ to_mm
    return tuple(float(value) for value in pdf_matrix[:2].T.flat)


def _template_pdf(layers, path, width, height, matrix):
    """Keep vector backdrops as PDF paths, with a transparent ink overlay."""
    if not any(vector is not None for _, vector in layers):
        pdf_images([image for image, _ in layers], path, width, height)
        return

    from pypdf import PdfReader, PdfWriter
    from .paper_templates import vector_page

    overlays = io.BytesIO()
    pdf_images([image for image, _ in layers], overlays, width, height, transparent=True)
    reader = PdfReader(overlays)
    writer = PdfWriter()
    writer.pdf_header = '%PDF-1.7'
    writer.create_viewer_preferences()[NameObject('/PrintScaling')] = NameObject('/None')
    dimensions = [0, 0, width * 72 / 25.4, height * 72 / 25.4]
    sources = {}
    ctm = _pdf_transform(matrix, height)
    for (_, vector), overlay in zip(layers, reader.pages):
        if vector is None:
            writer.add_page(overlay)
            continue
        if vector not in sources:
            sources[vector] = vector_page(vector, width, height)
        output_page = writer.add_blank_page(width=dimensions[2], height=dimensions[3])
        output_page.merge_transformed_page(sources[vector], ctm)
        output_page.merge_transformed_page(overlay, ctm)
    writer.write(path)


def print_offset(value, mode):
    """Return the effective manual translation in paper millimetres."""
    if mode != 'text' or value is None:
        return {'x': 0.0, 'y': 0.0}
    if not isinstance(value, dict):
        raise ValueError('套印偏移须包含横向和纵向毫米数')
    return {
        'x': finite(value.get('x', 0), -20, 20, '横向套印偏移'),
        'y': finite(value.get('y', 0), -20, 20, '纵向套印偏移'),
    }


def show_missing_positions(preview, placements, matrix, dpi):
    draw = ImageDraw.Draw(preview)
    for item in placements:
        for _, offset, width in item.get('blanks', ()):
            x = item['x'] + offset
            y = item['baseline']
            corners = apply(matrix, [(x,y-.9),(x+width,y-.9),(x+width,y),(x,y)]) * dpi/25.4
            draw.line([tuple(point) for point in corners] + [tuple(corners[0])],
                      fill='#a23f28', width=2)


def output(plan,template_folder,dest,calibration=None,mode='text',offset_mm=None):
    dest=Path(dest);dest.mkdir(parents=True,exist_ok=True);texts=[];templates=[];previews=[];dpi=225
    offset = print_offset(offset_mm, mode)
    manual_alignment = bool(offset['x'] or offset['y'])
    matrix=np.asarray(calibration['compensation']) if calibration else np.eye(3)
    if manual_alignment:
        # The measured compensation maps to paper coordinates before the manual nudge.
        translation = np.array([[1, 0, offset['x']], [0, 1, offset['y']], [0, 0, 1]])
        matrix = translation @ matrix
    has_transform = calibration is not None or manual_alignment
    w=plan['width_mm'];h=plan['height_mm']
    vector_matrix = matrix if mode == 'template' and calibration else np.eye(3)
    template_folder = Path(template_folder)
    for page,(bg,ink) in zip(plan['pages'],make_layers(plan,template_folder,dpi)):
        # Validate all ink extents after adjustment, rather than silently clipping.
        bb=ink.getbbox()
        if bb and has_transform:
            a,b,c,d=[v*25.4/dpi for v in bb];pts=apply(matrix,[[a,b],[c,b],[c,d],[a,d]])
            margin=calibration['margin_mm'] if calibration else 0
            if pts[:,0].min()<margin or pts[:,1].min()<margin or pts[:,0].max()>w-margin or pts[:,1].max()>h-margin:
                boundary = '校准安全边距' if calibration else '纸张范围'
                raise ValueError(f'定位后文字超出{boundary}，请调整偏移或模板区域')
        white=Image.new('RGB',bg.size,'white')
        if mode=='text':
            moved = transform_image(ink, matrix, dpi) if has_transform else ink
            white.paste(moved,(0,0),moved);combined=bg.copy();combined.paste(ink,(0,0),ink)
            preview=bg.copy();preview.paste(moved,(0,0),moved)
        else:
            white.paste(ink,(0,0),ink);combined=bg.copy();combined.paste(ink,(0,0),ink)
            if calibration:combined=transform_image(combined,matrix,dpi)
            preview=combined.copy()
        vector = template_folder / f'{page["role"]}.pdf'
        texts.append(white)
        templates.append((ink, vector) if vector.is_file() else (combined, None))
        show_missing_positions(preview,page['placements'],matrix,dpi)
        previews.append(preview)
    pdf_images(texts, dest / 'personal-font-text.pdf', w, h)
    _template_pdf(templates, dest / 'personal-font-template.pdf', w, h, vector_matrix)
    for i,im in enumerate(previews,1):
        im.thumbnail((1200,1700));suffix='' if len(previews)==1 else f'-{i:02d}'
        im.save(dest/f'personal-font-template{suffix}.png')
    serialized=json.dumps(plan,ensure_ascii=False,sort_keys=True)
    (dest/'layout.json').write_text(serialized,encoding='utf-8')
    return {'pages':len(plan['pages']),'layout_sha256':hashlib.sha256(serialized.encode()).hexdigest(),'mode':mode}
