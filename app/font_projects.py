"""Project-scoped font binding, editing, coverage and immutable render snapshots."""
import base64
import hashlib
import io
import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from . import font_presets
from .font_editor import FontEditor
from .font_render import inspect_font, make_notebook, render


def atomic_json(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');tmp.replace(path)


def attach(root, content):
    root=Path(root)
    if not content or len(content)>5*1024*1024:raise ValueError('字体须小于 5 MB')
    digest=hashlib.sha256(content).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        source=Path(tmp)/'source.ttf';source.write_bytes(content)
        try:FontEditor(source,Path(tmp)/'check')
        except Exception as e:raise ValueError('无法读取字体，请使用有效的 TrueType 字体') from e
    folder=root/'fonts'/digest
    editor=FontEditor(_source(folder,content),folder)
    atomic_json(root/'font.json',{'id':digest})
    return editor.info()


def create_font(root, family, replace=False):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from .font_editor import LOCAL_MANUFACTURER

    if not isinstance(family, str) or not family.strip() or len(family.strip()) > 60:
        raise ValueError('请输入 1–60 个字符的字体名称')
    family = family.strip()
    if not family.isprintable():
        raise ValueError('字体名称不能包含控制字符')
    if (Path(root) / 'font.json').exists() and replace is not True:
        raise ValueError('当前项目已有字体，请先确认切换关联')
    postscript_name = f'Handwriting-{uuid.uuid4().hex[:16]}-Regular'
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(['.notdef', 'space'])
    builder.setupCharacterMap({32: 'space'})
    builder.setupGlyf({name: TTGlyphPen(None).glyph() for name in ('.notdef', 'space')})
    builder.setupHorizontalMetrics({'.notdef': (500, 0), 'space': (300, 0)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({
        'familyName': family,
        'styleName': 'Regular',
        'fullName': family + ' Regular',
        'psName': postscript_name,
        'uniqueFontIdentifier': postscript_name,
        'manufacturer': LOCAL_MANUFACTURER,
    })
    builder.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800,
                     usWinDescent=200, sxHeight=500, sCapHeight=700, version=2)
    builder.setupPost()
    output = io.BytesIO()
    builder.save(output)
    return attach(root, output.getvalue())


def _source(folder,content):
    folder.mkdir(parents=True,exist_ok=True)
    source=folder/'original.ttf'
    if not source.exists():source.write_bytes(content)
    return source


def editor_for(root):
    root=Path(root);binding=root/'font.json'
    if not binding.exists():raise ValueError('请先为当前项目导入个人字体')
    digest=json.loads(binding.read_text(encoding='utf-8'))['id']
    if not re.fullmatch(r'[0-9a-f]{64}',digest):raise ValueError('字体关联无效')
    folder=root/'fonts'/digest
    return FontEditor(folder/'original.ttf',folder)


def info(root):
    if not (Path(root)/'font.json').exists():return {'attached':False}
    return {**editor_for(root).info(),'attached':True}


def print_font(root, key=None):
    if key is None:
        key = 'personal' if (Path(root)/'font.json').exists() else font_presets.DEFAULT_PRESET
    if key == 'personal':
        editor = editor_for(root)
        return key, editor.current, editor.audit['sha256'], editor.state['revision']
    path = font_presets.path(key)
    return key, path, hashlib.sha256(path.read_bytes()).hexdigest(), 0


def check(root,text,font=None,fields=None):
    if not isinstance(text,str) or len(text)>12000:raise ValueError('文本最多 12000 字符')
    key,path,digest,revision=print_font(root,font)
    field_values = fields or {}
    if not isinstance(field_values,dict) or any(not isinstance(value,str) or len(value)>500 for value in field_values.values()):
        raise ValueError('字段内容须为不超过 500 字符的文本')
    return {'missing':inspect_font(path,text+''.join(field_values.values()))['missing'],
            'font_revision':revision,'font_id':digest,'font':key}


def preview_editor(root,body):
    if not isinstance(body['text'],str) or len(body['text'])>1000:raise ValueError('编辑页预览最多 1000 字符')
    nb,_=make_notebook(editor_for(root).current,body['text'],sidebearing_factor=float(body['factor']))
    pages=[]
    for im in nb.render(dpi=120):
        stream=io.BytesIO();im.save(stream,format='PNG');pages.append('data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode())
    return {'pages':pages}


def draft_data(body):
    from .paper_render import print_offset

    text = body.get('text')
    if not isinstance(text, str) or len(text) > 12000:
        raise ValueError('正文最多 12000 字符')
    factor = float(body.get('factor', .1))
    if not 0 <= factor <= 1:
        raise ValueError('字距比例无效')
    mode = body.get('mode', 'text') if body.get('template') else None
    draft = {key: body[key] for key in ('template', 'fields', 'mode', 'calibration',
                                       'print_settings', 'x_height_mm', 'font') if key in body}
    key = draft.get('font','personal')
    if not isinstance(key,str) or (key != 'personal' and key not in font_presets.PRESETS):
        raise ValueError('请选择有效的字体')
    if draft.get('calibration') and body.get('allow_unverified') is True:
        draft['allow_unverified'] = True
    return {**draft, 'text': text, 'factor': factor,
            'offset_mm': print_offset(body.get('offset_mm'), mode)}


def cached_trial(root, draft, current):
    try:
        saved = json.loads((root / 'font-draft.json').read_text(encoding='utf-8'))
        job = saved.pop('last_render', None)
        if saved != draft or not isinstance(job, str) or not re.fullmatch(r'[0-9a-f]{32}', job):
            return None
        folder = root / 'font-renders' / job
        snapshot = json.loads((folder / 'snapshot.json').read_text(encoding='utf-8'))
        result = snapshot.get('result')
        if (result and all(snapshot.get(key) == value for key, value in current.items())
                and (folder / 'personal-font-text.pdf').is_file()
                and (folder / 'personal-font-template.pdf').is_file()):
            first = '-01' if result['pages'] > 1 else ''
            if (folder / f'personal-font-template{first}.png').is_file():
                return result
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    return None


def trial(root,body):
    root = Path(root)
    draft = draft_data(body)
    text, factor, offset = draft['text'], draft['factor'], draft['offset_mm']
    key,path,digest,revision=print_font(root,draft.get('font'))
    if 'x_height_mm' not in draft and key in font_presets.PRESETS:
        draft['x_height_mm'] = font_presets.PRESETS[key][2]
    height=draft.get('x_height_mm',3)
    snapshot={'font':key,'font_id':digest,'font_revision':revision,'text':text,'factor':factor,
              'offset_mm':offset,'x_height_mm':height}
    template = profile = mode = None
    if body.get('template'):
        from . import paper_templates,paper_calibration,paper_render
        template,folder=paper_templates.load(root,body['template'])
        mode=body.get('mode','text')
        if mode not in ('text','template'):raise ValueError('打印模式无效')
        if body.get('calibration'):
            profile,_=paper_calibration.get(root,body['calibration']['id'])
            if profile['revision']!=int(body['calibration']['revision']):raise ValueError('校准配置已更新，请重新选择')
            paper_calibration.compatible(profile,template,mode,body.get('print_settings'))
            if profile['status']!='verified' and not draft.get('allow_unverified'):raise ValueError('该校准尚未通过复打验证；请先验证，或明确选择仅生成未验证试排')
        snapshot.update(template=template,fields=body.get('fields',{}),calibration=profile,mode=mode)
    if body.get('reuse') is True:
        cached = cached_trial(root, draft, snapshot)
        if cached is not None:
            return cached
    job=uuid.uuid4().hex;parent=root/'font-renders';parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.render-',dir=parent) as tmp:
        dest=Path(tmp);shutil.copyfile(path,dest/'font.ttf')
        if template:
            plan=paper_render.layout(dest/'font.ttf',text,template,body.get('fields'),factor,x_height_mm=height,allow_missing=True)
            missing=sorted({ch for page in plan['pages'] for item in page['placements'] for ch,_,_ in item.get('blanks',())})
            shutil.copytree(folder,dest/'template')
            audit=paper_render.output(plan,dest/'template',dest,profile,mode,offset)
            snapshot['layout_sha256']=audit['layout_sha256']
        else:
            audit=render(dest/'font.ttf',text,dest,sidebearing_factor=factor,allow_missing=True,x_height_mm=height)
            missing=audit.get('missing',[])
        result = {'render_id':job,'pages':audit['pages'],'font_revision':revision,'font':key,'missing':missing,
                  'mode':mode,'calibration_status':profile['status'] if profile else None,
                  'offset_mm':offset,'manual_alignment':bool(offset['x'] or offset['y'])}
        snapshot.update(missing=missing, result=result)
        atomic_json(dest/'snapshot.json',snapshot)
        dest.rename(parent/job)
    atomic_json(root/'font-draft.json',{**draft,'last_render':job})
    return result


def artifact(root,job,name):
    if not re.fullmatch(r'[0-9a-f]{32}',job):raise ValueError('试排编号无效')
    if not re.fullmatch(r'personal-font-(text|template)(-\d+)?\.(png|pdf)',name):raise ValueError('文件名无效')
    return Path(root)/'font-renders'/job/name
