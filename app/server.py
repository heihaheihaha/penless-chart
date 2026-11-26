"""Local handwriting typesetting workbench."""
import argparse
import base64
import copy
import io
import json
import math
import os
import re
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote, parse_qs
from PIL import Image
try:
    from .automation import build_plan
    from .projects import ProjectManager
    from .processing import process_library, VERSION as PROCESSING_VERSION
except ImportError:
    from automation import build_plan
    from projects import ProjectManager
    from processing import process_library, VERSION as PROCESSING_VERSION

ROOT = Path(__file__).resolve().parents[1]
KINDS = {'character', 'ligature', 'word'}

class Conflict(ValueError): pass

class Store:
    def __init__(self, data):
        self.data = Path(data)
        self.path = self.data / 'workspace.json'
        self.lock = threading.RLock()

    def reference_text(self):
        for name in ('reference.md','admission-reference-unverified.md'):
            path=self.data/'reference'/name
            if path.exists():return path.read_text(encoding='utf-8')
        return ''

    def processed(self):
        path=self.data/'processed/index.json'
        if not path.exists():return {'glyphs':[],'stale':True}
        index=json.loads(path.read_text(encoding='utf-8'))
        index['stale']=index['source_revision']!=self.read()['revision'] or index.get('version')!=PROCESSING_VERSION
        return index

    def clean_export(self):
        with self.lock:
            index=self.processed()
            if index['stale']:index=process_library(self.read(),self.data)
            result=io.BytesIO()
            with zipfile.ZipFile(result,'w',zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('index.json',json.dumps(index,ensure_ascii=False,indent=2))
                for glyph in index['glyphs']:archive.write(self.data/'processed'/glyph['image'],glyph['image'])
            return result.getvalue()

    def read(self):
        return json.loads(self.path.read_text(encoding='utf-8'))

    def validate_region(self, region, state):
        page = next((p for p in state['pages'] if p['id']==region['page']), None)
        if page is None: raise ValueError('页面不存在')
        box = region['box']
        if len(box)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in box): raise ValueError('选框坐标无效')
        x,y,r,b = box
        if not (0 <= x < r <= page['width'] and 0 <= y < b <= page['height'] and r-x>=2 and b-y>=2): raise ValueError('选框超出页面或太小')
        if region['kind'] not in KINDS: raise ValueError('字形类型无效')
        label = region['label']
        if not isinstance(label,str) or len(label)>200 or any(ord(c)<32 for c in label): raise ValueError('标签过长或包含控制字符')
        if not isinstance(region.get('note',''),str) or len(region.get('note',''))>2000: raise ValueError('备注过长')
        base = region['baseline']
        if type(base) not in (int,float) or not math.isfinite(base) or not y<=base<=b: raise ValueError('基线必须位于选框内')

    def save(self, state):
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(temp,self.path)

    def mutate(self, payload):
        with self.lock:
            state = self.read()
            if payload.get('revision') != state['revision']: raise Conflict('工作区已变化，请刷新后重试，避免覆盖其他窗口的修改')
            before = copy.deepcopy(state['regions'])
            op = payload['op']
            by_id = {r['id']:r for r in state['regions']}
            def get():
                if payload.get('id') not in by_id: raise ValueError('选框不存在')
                return by_id[payload['id']]
            if op=='auto_prepare':
                plan=build_plan(state,self.data)
                for group in plan['groups']:
                    if group['approved']>=3: continue
                    for candidate in group['candidates']:
                        if candidate['id'] not in by_id:
                            self.validate_region(candidate,state)
                            state['regions'].append(candidate)
            elif op=='batch_approve':
                ids=payload.get('ids',[])
                if not ids or len(ids)>200 or len(set(ids))!=len(ids): raise ValueError('请选择 1–200 个不同样本')
                if payload.get('reviewed') is not True: raise ValueError('请先预览本组裁片')
                for rid in ids:
                    if rid not in by_id or by_id[rid]['status']!='pending': raise ValueError('样本状态已变化，请刷新')
                    r=by_id[rid]
                    self.validate_region(r,state)
                    if not r['label'].strip() or (r['kind']=='character' and len(r['label'])!=1): raise ValueError('标签无效')
                    r['status']='approved'
                    r['approved_at']=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
                    r['review_method']='group-preview'
            elif op in ('update','approve'):
                region = get()
                for key in ('label','kind','box','baseline','note','needs_cleanup'):
                    if key in payload: region[key] = payload[key]
                region['label'] = region['label'].strip()
                self.validate_region(region,state)
                region['status']='pending'
                if op=='approve':
                    if not region['label']: raise ValueError('入库标签不能为空')
                    if region['kind']=='character' and len(region['label'])!=1: raise ValueError('单字符类型必须只有一个字符')
                    region['status']='approved'
                    region['approved_at']=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
            elif op=='create':
                box=payload['box']
                region={'id':uuid.uuid4().hex,'page':payload['page'],'box':box,'label':'','original_label':'','kind':'character','baseline':round(box[1]+.75*(box[3]-box[1]),2),'status':'pending','origin':'manual','note':'','needs_cleanup':True}
                self.validate_region(region,state)
                state['regions'].append(region)
            elif op=='split':
                region=get()
                cut=payload['x']; x,y,r,b=region['box']
                if type(cut) not in (int,float) or not math.isfinite(cut) or not x+2<=cut<=r-2: raise ValueError('拆分点太靠近边缘')
                region['status']='superseded'
                for box in ([x,y,cut,b],[cut,y,r,b]):
                    child=copy.deepcopy(region)
                    child.update(id=uuid.uuid4().hex,box=box,label='',original_label='',kind='ligature',status='pending',origin='split',parents=[region['id']])
                    state['regions'].append(child)
            elif op=='merge':
                ids=payload['ids']
                if len(set(ids))<2 or any(i not in by_id for i in ids): raise ValueError('请选择至少两个不同的选框')
                regions=[by_id[i] for i in set(ids)]
                if len({r['page'] for r in regions})!=1 or any(r['status'] in ('rejected','superseded') for r in regions): raise ValueError('只能合并同页的有效选框')
                regions.sort(key=lambda r:(r['box'][1]//30,r['box'][0]))
                box=[min(r['box'][0] for r in regions),min(r['box'][1] for r in regions),max(r['box'][2] for r in regions),max(r['box'][3] for r in regions)]
                child=copy.deepcopy(regions[0]); child.update(id=uuid.uuid4().hex,box=box,label=' '.join(r['label'] for r in regions),kind='ligature',status='pending',origin='merge',parents=[r['id'] for r in regions])
                for r in regions: r['status']='superseded'
                state['regions'].append(child)
            elif op=='reject': get()['status']='rejected'
            elif op=='undo':
                if not state['history']: raise ValueError('没有可以撤销的操作')
                state['regions']=state['history'].pop()
            else: raise ValueError('未知操作')
            if op!='undo':
                state['history'].append(before)
                state['history']=state['history'][-30:]
            state['revision']+=1
            # Library is a derived view: stable UUID filenames, atomic index, no label paths.
            self.materialize(state)
            self.save(state)
            return self.public(state)

    def public(self,state=None):
        state = state or self.read()
        return {k:v for k,v in state.items() if k!='history'}

    def crop(self, region):
        with Image.open(self.data/'pages'/f'page-{region["page"]}.png') as image:
            x,y,r,b=region['box']
            return image.crop((math.floor(x),math.floor(y),math.ceil(r),math.ceil(b))).convert('RGB')

    def materialize(self,state):
        library=self.data/'library'; library.mkdir(exist_ok=True)
        entries=[]
        for region in state['regions']:
            if region['status']!='approved': continue
            image=self.crop(region)
            name=region['id']+'.png'
            image.save(library/name)
            entry=copy.deepcopy(region)
            entry.update(image=name,baseline_in_crop=region['baseline']-math.floor(region['box'][1]),source=state['source'],width=image.width,height=image.height)
            entries.append(entry)
        temp=library/'index.tmp'
        temp.write_text(json.dumps({'version':1,'revision':state['revision'],'glyphs':entries},ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(temp,library/'index.json')
        # Old crops retained for undo but excluded from index and exports.

    def export(self):
        with self.lock:
            state=self.read(); self.materialize(state)
            data=io.BytesIO()
            index=json.loads((self.data/'library/index.json').read_text(encoding='utf-8'))
            with zipfile.ZipFile(data,'w',zipfile.ZIP_DEFLATED) as z:
                z.writestr('index.json',json.dumps(index,ensure_ascii=False,indent=2))
                z.writestr('README.txt','Reviewed source crops with labels and baselines. needs_cleanup=true means paper/ruling may remain. Original image coordinates are preserved.\n')
                for r in index['glyphs']: z.write(self.data/'library'/r['image'],r['image'])
            return data.getvalue()

class Handler(BaseHTTPRequestHandler):
    def selected_store(self):
        project_id=self.headers.get('X-Workspace-ID') or parse_qs(urlparse(self.path).query).get('workspace',['default'])[0]
        path=self.server.projects.resolve(project_id)
        with self.server.stores_lock:
            if project_id not in self.server.stores:self.server.stores[project_id]=Store(path)
            return self.server.stores[project_id]

    def send(self,status,body,content_type='application/json; charset=utf-8'):
        if not isinstance(body,bytes): body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers(); self.wfile.write(body)
    def local(self):
        host=self.headers.get('Host','')
        if host not in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'):
            self.send(403,{'error':'仅允许本地访问'}); return False
        origin=self.headers.get('Origin')
        if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'):
            self.send(403,{'error':'跨站请求已拒绝'}); return False
        return True
    def font_service(self):
        try:
            from app import font_projects
            return font_projects
        except ImportError as e:
            raise ValueError("字体功能需要安装基础依赖：pip install -e .") from e

    def do_GET(self):
        if not self.local(): return
        path=unquote(urlparse(self.path).path)
        try:
            desktop=getattr(self.server,'desktop_instance',None)
            if path=='/api/projects': return self.send(200,{'projects':self.server.projects.list(),'desktop':bool(desktop)})
            if path=='/api/desktop-info' and desktop:return self.send(200,{'instance':desktop})
            store=self.selected_store()
            if path=='/api/paper':
                from app import paper_api
                with store.lock:result,mime=paper_api.get(store.data,parse_qs(urlparse(self.path).query))
                return self.send(200,result,mime)
            if path=='/api/font-workshop':
                from app import font_workshop
                with store.lock:
                    result, mime = font_workshop.get(store.data, parse_qs(urlparse(self.path).query))
                return self.send(200, result, mime)
            if path.startswith('/api/font-'):
                service=self.font_service()
                with store.lock:
                    if path=='/api/font-info':return self.send(200,service.info(store.data))
                    if path=='/api/font-presets':return self.send(200,service.font_presets.listing())
                    if path=='/api/font-file':return self.send(200,service.editor_for(store.data).current.read_bytes(),'font/ttf')
                    if path=='/api/font-draft':
                        draft=store.data/'font-draft.json'
                        default={'text':'I solemnly swear that I am up to no good.','factor':.1}
                        return self.send(200,json.loads(draft.read_text(encoding='utf-8')) if draft.exists() else default)
                    if path=='/api/font-artifact':
                        query=parse_qs(urlparse(self.path).query)
                        file=service.artifact(store.data,query.get('render',[''])[0],query.get('name',[''])[0])
                        return self.send(200,file.read_bytes(),'application/pdf' if file.suffix=='.pdf' else 'image/png')
                return self.send(404,{'error':'不存在'})
            if path in ('/', '/font-editor', '/fonts.js', '/font-workshop.js', '/paper.js', '/app.js', '/projects.js', '/style.css'):
                page = {'/':'index.html', '/font-editor':'font.html'}.get(path, path[1:])
                file = Path(__file__).parent / 'static' / page
                mime = {'.html':'text/html; charset=utf-8', '.js':'text/javascript; charset=utf-8',
                        '.css':'text/css; charset=utf-8'}
                return self.send(200, file.read_bytes(), mime[file.suffix])
            return self.send(404, {'error':'不存在'})
        except (FileNotFoundError,StopIteration): self.send(404,{'error':'项目、文件或字形不存在'})
        except (ValueError,KeyError,TypeError) as e:self.send(400,{'error':str(e)})
    def do_POST(self):
        if not self.local(): return
        route=urlparse(self.path).path
        if route=='/api/desktop-stop' and getattr(self.server,'desktop_instance',None):
            if self.headers.get('Origin') != f'http://127.0.0.1:{self.server.server_port}':
                return self.send(403,{'error':'请从工作台退出'})
            self.send(200,{'saved':True})
            threading.Thread(target=self.server.shutdown,daemon=True).start()
            return
        if route not in ('/api/projects','/api/font-attach','/api/font-edit','/api/font-preview','/api/font-check','/api/font-trial','/api/font-draft','/api/font-workshop','/api/paper'):return self.send(404,{'error':'不存在'})
        try:
            size=int(self.headers.get('Content-Length','0'))
            limit=45*1024*1024 if route in ('/api/font-attach','/api/font-workshop','/api/paper') else 600000
            if not 0<size<limit:raise ValueError('请求大小无效')
            body=json.loads(self.rfile.read(size))
            if not isinstance(body, dict):raise ValueError('请求格式无效')
            if route == '/api/projects':
                name = body.get('name')
                project_id = self.server.projects.create_empty(name)
                return self.send(201, {'project_id': project_id})
            store=self.selected_store()
            if route=='/api/paper':
                from app import paper_api
                with store.lock:return self.send(200,paper_api.post(store.data,body))
            if route=='/api/font-workshop':
                from app import font_workshop
                with store.lock:
                    return self.send(200, font_workshop.post(store.data, body))
            if route.startswith('/api/font-'):
                service=self.font_service()
                with store.lock:
                    if route=='/api/font-attach':return self.send(200,service.attach(store.data,base64.b64decode(body['content'],validate=True)))
                    if route=='/api/font-edit':return self.send(200,service.editor_for(store.data).update(body))
                    if route=='/api/font-preview':return self.send(200,service.preview_editor(store.data,body))
                    if route=='/api/font-check':return self.send(200,service.check(store.data,body.get('text',''),body.get('font'),body.get('fields')))
                    if route=='/api/font-trial':
                        result=service.trial(store.data,body)
                        return self.send(200,result)
                    if route=='/api/font-draft':
                        service.atomic_json(store.data/'font-draft.json',service.draft_data(body))
                        return self.send(200,{'saved':True})
        except Conflict as e:self.send(409,{'error':str(e)})
        except FileNotFoundError:self.send(404,{'error':'项目、文件或字形不存在'})
        except (ValueError,KeyError,TypeError) as e:self.send(400,{'error':str(e)})
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.send(500,{'error':'处理失败，项目原始数据已保留；请检查服务日志及依赖'})
    def log_message(self,*args): pass

def make_server(data_dir, port):
    projects=ProjectManager(data_dir)
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.projects=projects;server.stores={};server.stores_lock=threading.RLock()
    return server


def main():
    p=argparse.ArgumentParser(); p.add_argument('--port',type=int,default=8765); p.add_argument('--data-dir',type=Path,default=Path(os.environ.get('PENLESS_CHART_DATA_DIR',str(Path.cwd()/'data')))); a=p.parse_args()
    server=make_server(a.data_dir,a.port)
    print(f'Handwriting workbench: http://127.0.0.1:{a.port}',flush=True)
    server.serve_forever()
if __name__=='__main__': main()
