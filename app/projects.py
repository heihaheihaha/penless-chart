"""Project-scoped sample ingestion. No project selection is stored globally."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from PIL import Image, ImageOps
from pypdf import PdfReader
try:
    from .ocr import embedded_words, recognize_image
except ImportError:
    from ocr import embedded_words, recognize_image

MAX_BYTES=20*1024*1024
MAX_PAGES=20

def empty_state(name='默认项目'):
    return {'version':1,'revision':0,'name':name,'source':{'name':'未导入样本'},'pages':[],'regions':[],'history':[],'settings':{'max_variants':3,'min_source_width':1200}}


def ingest(content,filename,dest,name='',reference='',engine='auto'):
    if not content or len(content)>MAX_BYTES:raise ValueError('文件需小于 20 MB 且不能为空')
    if engine not in ('auto','embedded','tesseract','none'):raise ValueError('识别引擎无效')
    suffix=Path(filename).suffix.lower()
    if suffix not in ('.pdf','.png','.jpg','.jpeg'):raise ValueError('支持 PDF、PNG、JPEG')
    dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
    source_dir=dest/'source';source_dir.mkdir();pages_dir=dest/'pages';pages_dir.mkdir()
    source=source_dir/('sample'+suffix);source.write_bytes(content)
    state=empty_state(name.strip()[:100] or Path(filename).stem[:100]);state['source']={'name':Path(filename).name,'sha256':hashlib.sha256(content).hexdigest()}
    reader=None;native=[]
    if suffix=='.pdf':
        reader=PdfReader(source)
        if reader.is_encrypted:raise ValueError('请先解密 PDF')
        if not 1<=len(reader.pages)<=MAX_PAGES:raise ValueError(f'每个样本支持 1–{MAX_PAGES} 页')
        if not shutil.which('pdftoppm'):raise ValueError('PDF 导入需要 Poppler 的 pdftoppm')
        for p in reader.pages:
            sizes=[im.image.size for im in p.images]
            native.append(max(sizes,key=lambda v:v[0]*v[1]) if sizes else None)
        subprocess.run(['pdftoppm','-scale-to','2400','-png',str(source),str(pages_dir/'page')],check=True,timeout=120,capture_output=True)
        paths=sorted(pages_dir.glob('page-*.png'),key=lambda p:int(p.stem.split('-')[-1]))
        for i,path in enumerate(paths,1):
            target=pages_dir/f'page-{i}.png'
            if path!=target:path.rename(target)
    else:
        with Image.open(source) as original:
            if original.width*original.height>40_000_000:raise ValueError('图片不应超过 4000 万像素')
            image=ImageOps.exif_transpose(original).convert('RGB');native=[image.size]
            image.thumbnail((2400,2400));image.save(pages_dir/'page-1.png')
    warnings=[]
    page_count=len(reader.pages) if reader else 1
    for number in range(1,page_count+1):
        path=pages_dir/f'page-{number}.png'
        with Image.open(path) as im:w,h=im.size
        src=native[number-1] or (w,h)
        quality='清晰度较高' if min(src)>=1200 else '原始分辨率较低'
        regions=[];used='none'
        if reader and engine in ('auto','embedded'):
            if reader.pages[number-1].rotation:
                warnings.append(f'第 {number} 页有页面旋转，跳过内嵌文字坐标，改用图像识别')
            else:
                regions=embedded_words(reader.pages[number-1],w,h);used='embedded' if regions else 'none'
        if not regions and engine!='embedded':
            regions,used=recognize_image(path,engine)
        if not regions:warnings.append(f'第 {number} 页未得到文字候选，可手动框选；识别模块可替换')
        page={'id':number,'width':w,'height':h,'source_width':src[0],'source_height':src[1],'image':f'/data/pages/page-{number}.png','quality':quality,'ocr_engine':used}
        state['pages'].append(page)
        for i,r in enumerate(regions):
            state['regions'].append({**r,'id':f'p{number}-{i+1}','page':number,'original_label':r['label'],'kind':'character' if len(r['label'])==1 else 'word','status':'pending','note':'','needs_cleanup':True})
    state['warnings']=warnings
    (dest/'reference').mkdir();(dest/'reference/reference.md').write_text(reference,encoding='utf-8')
    (dest/'workspace.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
    return state


class ProjectManager:
    def __init__(self,root):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
        if not (self.root/'workspace.json').exists():
            (self.root/'workspace.json').write_text(json.dumps(empty_state(),ensure_ascii=False),encoding='utf-8')
        (self.root/'projects').mkdir(exist_ok=True)
    def resolve(self,project_id):
        if project_id=='default':return self.root
        if not re.fullmatch(r'[a-f0-9]{32}',project_id):raise ValueError('项目编号无效')
        path=self.root/'projects'/project_id
        if not (path/'workspace.json').is_file():raise ValueError('项目不存在')
        return path
    def list(self):
        paths=[('default',self.root)]+[(p.name,p) for p in (self.root/'projects').iterdir() if re.fullmatch(r'[a-f0-9]{32}',p.name)]
        result=[]
        for pid,path in paths:
            if not (path/'workspace.json').is_file():continue
            s=json.loads((path/'workspace.json').read_text(encoding='utf-8'))
            result.append({'id':pid,'name':s.get('name',s['source']['name']),'pages':len(s['pages']),'approved':sum(r['status']=='approved' for r in s['regions'])})
        return result

    def create_empty(self, name):
        if not isinstance(name, str) or not name.strip().isprintable() or len(name.strip()) > 100:
            raise ValueError('请输入 1–100 个字符的项目名称')
        name = name.strip()
        project_id = uuid.uuid4().hex
        parent = self.root / 'projects'
        with tempfile.TemporaryDirectory(prefix='.create-', dir=parent) as temp:
            project = Path(temp) / 'project'
            project.mkdir()
            workspace = project / 'workspace.json'
            workspace.write_text(json.dumps(empty_state(name), ensure_ascii=False), encoding='utf-8')
            project.rename(parent / project_id)
        return project_id

    def create(self,content,filename,name,reference,engine):
        pid=uuid.uuid4().hex
        with tempfile.TemporaryDirectory(prefix='.import-',dir=self.root/'projects') as tmp:
            # Ingest into a child so partial files never appear in the project list.
            path=Path(tmp)/'project'
            state=ingest(content,filename,path,name,reference,engine)
            path.rename(self.root/'projects'/pid)
        return pid,state
