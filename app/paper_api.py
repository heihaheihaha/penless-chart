"""Small dispatch layer; caller holds the project lock and applies local-origin checks."""
import base64
import json
from . import paper_templates as templates, paper_calibration as calibration
from . import starter_template


def get(root,query):
    action=query.get('action',['list'])[0]
    if action=='list':
        available = templates.list_templates(root)
        default = next((item for item in available if item['id'] == starter_template.TEMPLATE_ID), None)
        if default is None:
            default = starter_template.create(root)
            available.append(default)
        starter_template.install_scan3(root, available)
        return {'templates':available,'default_template':{'id':default['id'],'revision':default['revision']},
                'calibrations':calibration.listing(root)},'application/json'
    if action=='scan':return templates.scan_path(root,query['id'][0]).read_bytes(),'image/png'
    if action in ('background','package'):
        ref={'id':query['id'][0],'revision':int(query['revision'][0])}
        if action=='package':return templates.export_package(root,ref),'application/zip'
        data,folder=templates.load(root,ref);role=query.get('role',['first'])[0]
        if role not in data['pages']:raise ValueError('模板页不存在')
        return (folder/f'{role}.png').read_bytes(),'image/png'
    if action=='sheet':return calibration.sheet(root,query['id'][0],query.get('stage',['initial'])[0]),'application/pdf'
    if action=='alignment':
        ref={'id':query['id'][0],'revision':int(query['revision'][0])}
        template,_=templates.load(root,ref)
        offset={axis:query.get(axis,['0'])[0] for axis in ('x','y')}
        return calibration.alignment_sheet(template,offset), 'application/pdf'
    raise ValueError('未知模板资源')


def post(root,body):
    action=body.get('action')
    if action=='upload':return templates.upload(root,base64.b64decode(body['content'],validate=True))
    if action=='rectify':
        from PIL import Image
        from .paper_geometry import rectify,finite,validate_corners
        import io
        with Image.open(templates.scan_path(root,body['scan_id'])) as im:
            width=finite(body['width_mm'],80,500);height=finite(body['height_mm'],80,700)
            result=rectify(im,body['corners'],width,height);stream=io.BytesIO();result.save(stream,format='PNG')
        return {'image':'data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode()}
    if action=='save':return templates.save(root,body)
    if action=='import':return templates.import_package(root,base64.b64decode(body['content'],validate=True))
    if action=='cal-create':return calibration.create(root,body)
    if action=='cal-analyze':return calibration.analyze(root,body)
    raise ValueError('未知模板操作')
