"""Recognition adapters return the same candidate schema, independently of UI/storage."""
import csv
import io
import shutil
import subprocess


def embedded_words(page, width, height):
    regions=[]
    pw,ph=float(page.mediabox.width),float(page.mediabox.height)
    def visit(text,cm,tm,font,size):
        label=text.strip()
        if not label or not any(c.isascii() and c.isalpha() for c in label) or font is None:return
        def point(x,y):
            tx=tm[0]*x+tm[2]*y+tm[4];ty=tm[1]*x+tm[3]*y+tm[5]
            return ((cm[0]*tx+cm[2]*ty+cm[4])*width/pw,(ph-(cm[1]*tx+cm[3]*ty+cm[5]))*height/ph)
        widths=font.get('/Widths',[]);first=int(font.get('/FirstChar',0));advance=0
        for c in label:
            try:code=c.encode('mac_roman')[0]
            except UnicodeEncodeError:code=ord('m')
            j=code-first
            advance+=float(widths[j])/1000 if 0<=j<len(widths) and widths[j] else .55
        points=[point(x*size,y*size) for x in (0,advance) for y in (-.25,1.3)]
        box=[max(0,int(min(p[0] for p in points))-3),max(0,int(min(p[1] for p in points))-3),min(width,int(max(p[0] for p in points))+3),min(height,int(max(p[1] for p in points))+3)]
        if box[2]-box[0]<3 or box[3]-box[1]<3:return
        regions.append({'label':label,'box':box,'baseline':round(min(box[3],max(box[1],point(0,0)[1])),2),'origin':'embedded-ocr'})
    page.extract_text(visitor_text=visit)
    return regions


def tesseract_words(path):
    if not shutil.which('tesseract'):raise ValueError('未安装 Tesseract；可选择不识别导入，或安装后重试')
    result=subprocess.run(['tesseract',str(path),'stdout','-l','eng','--psm','6','tsv'],capture_output=True,text=True,timeout=90,check=True)
    regions=[]
    for row in csv.DictReader(io.StringIO(result.stdout),delimiter='\t'):
        text=row.get('text','').strip()
        if not text or float(row['conf'])<40:continue
        x,y,w,h=(int(row[k]) for k in ('left','top','width','height'))
        if w<2 or h<2:continue
        regions.append({'label':text,'box':[x,y,x+w,y+h],'baseline':y+h*.85,'origin':'tesseract','engine_score':float(row['conf'])})
    return regions


IMAGE_ENGINES={'tesseract':tesseract_words}


def available_engines():
    return {'embedded':True,'tesseract':bool(shutil.which('tesseract')),'none':True}


def recognize_image(path,engine='auto'):
    if engine=='none':return [],'none'
    if engine=='auto':
        if not shutil.which('tesseract'):return [],'none'
        engine='tesseract'
    if engine not in IMAGE_ENGINES:raise ValueError('不支持的图像识别引擎')
    return IMAGE_ENGINES[engine](path),engine
