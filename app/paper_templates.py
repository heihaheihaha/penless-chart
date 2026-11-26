"""Versioned project templates and lossless portable template packages."""
import io
import json
import re
import tempfile
import uuid
import zipfile
from pathlib import Path
from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from .paper_geometry import finite, read_scan, propose_corners, validate_corners, rectify


def ident(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-f0-9]{32}',value):raise ValueError('编号无效')
    return value


def write_json(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(path)


def upload(root,content):
    im=read_scan(content);sid=uuid.uuid4().hex;folder=Path(root)/'paper-scans'/sid;folder.mkdir(parents=True)
    (folder/'original.bin').write_bytes(content);im.save(folder/'scan.png')
    result={'id':sid,'width':im.width,'height':im.height,'corners':propose_corners(im)}
    write_json(folder/'scan.json',result);return result


def scan_path(root,sid):return Path(root)/'paper-scans'/ident(sid)/'scan.png'


def validate_page(page,width,height):
    body=page['body'];x=finite(body['x'],0,width,'正文左边');y=finite(body['y'],0,height,'正文上边')
    w=finite(body['width'],1,width,'正文宽度');h=finite(body['height'],1,height,'正文高度')
    first=finite(body['first'],y,y+h,'首行基线');last=finite(body['last'],first,y+h,'末行基线')
    lines=int(body['lines'])
    if x+w>width or y+h>height or not 1<=lines<=100 or (lines>1 and (last-first)/(lines-1)<2):raise ValueError('正文区域或基线设置无效')
    if lines==1:last=first
    clean={'body':{'x':x,'y':y,'width':w,'height':h,'first':first,'last':last,'lines':lines},'fields':[]}
    names=set()
    for f in page.get('fields',[]):
        name=str(f['name']).strip()
        if not name or len(name)>60 or name in names:raise ValueError('字段名称为空或重复')
        names.add(name);fx=finite(f['x'],0,width);fy=finite(f['y'],0,height);fw=finite(f['width'],1,width);fh=finite(f['height'],1,height)
        if fx+fw>width or fy+fh>height:raise ValueError('字段区域超出纸张')
        base=finite(f.get('baseline',fy+fh*.75),fy,fy+fh)
        clean['fields'].append({'name':name,'x':fx,'y':fy,'width':fw,'height':fh,'baseline':base,'auto_page':bool(f.get('auto_page',False))})
    if len(clean['fields'])>30:raise ValueError('最多 30 个字段')
    return clean


def load(root,ref):
    tid=ident(ref['id']);rev=int(ref['revision'])
    if rev<1:raise ValueError('模板版本无效')
    folder=Path(root)/'paper-templates'/tid/str(rev)
    data=json.loads((folder/'template.json').read_text(encoding='utf-8'));return data,folder


def list_templates(root):
    parent=Path(root)/'paper-templates';result=[]
    if parent.exists():
        for folder in parent.iterdir():
            if (folder/'latest.json').exists():
                for version in sorted(folder.glob('*/template.json'),key=lambda p:int(p.parent.name),reverse=True):
                    result.append(json.loads(version.read_text(encoding='utf-8')))
    return result


def vector_page(source, width_mm, height_mm):
    """Read the single PDF page that shares the template's page coordinates."""
    try:
        pdf = PdfReader(io.BytesIO(source) if isinstance(source, bytes) else source)
        if pdf.is_encrypted or len(pdf.pages) != 1:
            raise ValueError('矢量底图必须是一个未加密的单页 PDF')
        page = pdf.pages[0]
        size = (width_mm * 72 / 25.4, height_mm * 72 / 25.4)
        if (page.rotation or page.user_unit != 1 or page.get('/Annots')
                or any(abs(float(actual) - expected) > .02
                       for box in (page.mediabox, page.cropbox)
                       for actual, expected in zip(box, (0, 0, *size)))):
            raise ValueError('矢量底图的页面尺寸、方向或范围与模板不符')
        return page
    except (PdfReadError, TypeError, KeyError, NotImplementedError) as error:
        raise ValueError('无法读取矢量底图') from error


def save(root,body,vector_pages=None):
    width=finite(body['width_mm'],80,500,'纸宽');height=finite(body['height_mm'],80,700,'纸高')
    tid=ident(body['id']) if body.get('id') else uuid.uuid4().hex;parent=Path(root)/'paper-templates'/tid
    latest=json.loads((parent/'latest.json').read_text(encoding='utf-8'))['revision'] if (parent/'latest.json').exists() else 0
    if int(body.get('revision',0))!=latest:raise ValueError('模板已更新，请重新载入')
    previous = json.loads((parent / str(latest) / 'template.json').read_text(encoding='utf-8')) if latest else {}
    vector_pages = vector_pages or {}
    data={'id':tid,'revision':latest+1,'name':str(body.get('name','病案单'))[:100],'width_mm':width,'height_mm':height,'pages':{}}
    parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.build-',dir=parent) as tmp:
        dest=Path(tmp)
        for role in ('first','continuation'):
            p=body['pages'].get(role)
            if not p:
                if role=='first':raise ValueError('必须设置首页模板')
                continue
            config=validate_page(p,width,height)
            if not p.get('corners_confirmed'):raise ValueError('请确认完整纸张四角')
            with Image.open(scan_path(root,p['scan_id'])) as im:
                validate_corners(p['corners'],im.size)
                rectify(im,p['corners'],width,height).save(dest/f'{role}.png')
            config.update(scan_id=ident(p['scan_id']),corners=p['corners'],corners_confirmed=True)
            data['pages'][role]=config
            vector = vector_pages.get(role)
            if vector is not None:
                vector_page(vector, width, height)
                (dest / f'{role}.pdf').write_bytes(vector)
            elif previous.get('width_mm') == width and previous.get('height_mm') == height:
                old_page = previous['pages'].get(role, {})
                old_vector = parent / str(latest) / f'{role}.pdf'
                if (old_vector.exists() and old_page.get('scan_id') == config['scan_id']
                        and old_page.get('corners') == config['corners']):
                    (dest / f'{role}.pdf').write_bytes(old_vector.read_bytes())
        write_json(dest/'template.json',data);dest.rename(parent/str(latest+1))
    write_json(parent/'latest.json',{'id':tid,'revision':latest+1});return data


def export_package(root,ref):
    data,folder=load(root,ref);stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('template.json',json.dumps(data,ensure_ascii=False))
        for role in data['pages']:
            z.write(folder/f'{role}.png',f'{role}.png')
            z.write(scan_path(root,data['pages'][role]['scan_id']),f'{role}-scan.png')
            if (folder / f'{role}.pdf').is_file():
                z.write(folder / f'{role}.pdf', f'{role}.pdf')
    return stream.getvalue()


def import_package(root,content):
    if len(content)>30*1024*1024:raise ValueError('模板包过大')
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if sum(i.file_size for i in z.infolist())>80*1024*1024:raise ValueError('模板包解压后过大')
            data=json.loads(z.read('template.json'));data.pop('id',None);data['revision']=0
            vectors = {}
            for role,p in data['pages'].items():
                if role not in ('first','continuation'):raise ValueError('模板页类型无效')
                scan=upload(root,z.read(f'{role}-scan.png'));p['scan_id']=scan['id']
                name = f'{role}.pdf'
                if name in z.namelist():
                    vectors[role] = z.read(name)
            return save(root,data,vector_pages=vectors)
    except (KeyError,zipfile.BadZipFile) as e:raise ValueError('模板包内容不完整') from e
