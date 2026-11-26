"""Independent scanner rectification and printer affine compensation."""
import io
import json
import uuid
import numpy as np
from pathlib import Path
from PIL import Image, ImageFilter
from reportlab.pdfgen import canvas
from .paper_geometry import finite, validate_corners, paper_map, apply, affine_fit, rectify
from .paper_templates import load, ident, write_json, scan_path


DEFAULT_PRINTER = '默认打印机'


def get(root,cid):
    folder=Path(root)/'paper-calibrations'/ident(cid)
    return json.loads((folder/'profile.json').read_text(encoding='utf-8')),folder


def listing(root):
    parent=Path(root)/'paper-calibrations'
    return [json.loads(p.read_text(encoding='utf-8')) for p in parent.glob('*/profile.json')] if parent.exists() else []


def create(root,body):
    template,_=load(root,body['template'])
    settings = {'printer': str(body.get('printer') or DEFAULT_PRINTER).strip()}
    for key in ('paper','tray','feed'):
        value=str(body.get(key,'')).strip()
        if not value or len(value)>150:raise ValueError('请填写纸张、纸盒和进纸方向')
        settings[key]=value
    if not settings['printer'] or len(settings['printer']) > 150:
        raise ValueError('打印机名称无效')
    mode=body.get('mode')
    if mode not in ('text','template'):raise ValueError('打印模式无效')
    margin=finite(body.get('margin_mm',12),5,min(template['width_mm'],template['height_mm'])/4,'安全边距')
    w=template['width_mm'];h=template['height_mm']
    targets=[[x,y] for y in (margin,h/2,h-margin) for x in (margin,w/2,w-margin)]
    cid=uuid.uuid4().hex
    data={'id':cid,'revision':1,'template':{'id':template['id'],'revision':template['revision']},'width_mm':w,'height_mm':h,'mode':mode,**settings,'margin_mm':margin,'targets':targets,'status':'unmeasured','threshold_mm':.5,'history':[]}
    write_json(Path(root)/'paper-calibrations'/cid/'profile.json',data);return data


def sheet(root,cid,stage):
    p,_=get(root,cid)
    if stage not in ('initial','verify'):raise ValueError('校准页阶段无效')
    if p.get('source') == 'scan3':
        if stage != 'initial':
            raise ValueError('请新建校准配置，生成九点校准页')
        template, _ = load(root, p['template'])
        return alignment_sheet(template)
    if stage=='verify' and 'compensation' not in p:raise ValueError('请先完成首次测量')
    matrix=np.asarray(p['compensation']) if stage=='verify' else np.eye(3)
    positions=apply(matrix,p['targets']);s=72/25.4;buf=io.BytesIO()
    c=canvas.Canvas(buf,pagesize=(p['width_mm']*s,p['height_mm']*s),pdfVersion=(1,7));c.setTitle('Printer calibration - '+stage)
    c.setViewerPreference('PrintScaling', 'None')
    for i,(x,y) in enumerate(positions,1):
        x*=s;y=(p['height_mm']-y)*s;c.setLineWidth(.25*s)
        c.line(x-2*s,y,x+2*s,y);c.line(x,y-2*s,x,y+2*s)
        c.setFont('Helvetica',7);c.drawString(x+3*s,y+3*s,str(i))
    c.setFont('Helvetica',7)
    c.drawCentredString(p['width_mm']*s/2,7*s,f"{cid[:8]} rev {p['revision']} {stage} | Actual size 100% | {p['width_mm']:g} x {p['height_mm']:g} mm")
    c.showPage();c.save();return buf.getvalue()


def alignment_sheet(template, offset=None):
    """Check the first and last writing baselines on a preprinted form."""
    from .paper_render import print_offset

    offset = print_offset(offset, 'text')
    w,h = template['width_mm'],template['height_mm']
    s = 72/25.4
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=(w*s,h*s), pdfVersion=(1,7))
    pdf.setTitle('Preprinted paper alignment')
    pdf.setViewerPreference('PrintScaling','None')
    for role, page in template['pages'].items():
        body = page['body']
        # A one-line field uses its top edge as the second row for a scale check.
        first, last = body['first'],body['last']
        if first == last:
            first, last = body['y'],body['y']+body['height']
        pdf.setFont('Helvetica',8)
        pdf.setLineWidth(.23*s)
        for i, (x,y) in enumerate(((x,y) for y in (first,last)
                                    for x in (body['x'],body['x']+body['width'])),1):
            u,v = x+offset['x'],y+offset['y']
            if not (3 <= u <= w-3 and 3 <= v <= h-3):
                raise ValueError('有定位点超出可打印范围，请减小偏移或调整模板边距')
            u,v = u*s,(h-v)*s
            pdf.line(u-2*s,v,u+2*s,v)
            pdf.line(u,v-2*s,u,v+2*s)
            pdf.drawRightString(u-3*s,v+1*s,str(i)) if i%2==0 else pdf.drawString(u+3*s,v+1*s,str(i))
        pdf.drawCentredString(w*s/2,9*s,f'{role} | {w:g} x {h:g} mm | Actual size 100%')
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def propose_marks(im,corners,profile):
    """Cross correlation in nine independent windows. Ambiguous windows stay empty."""
    dpi=100;w=profile['width_mm'];h=profile['height_mm'];paper=rectify(im,corners,w,h,dpi)
    dark=(np.asarray(paper.convert('L').filter(ImageFilter.MinFilter(3)))<110).astype(float)
    radius=max(3,round(1.5*dpi/25.4));score=np.zeros_like(dark)
    for offset in range(-radius,radius+1):
        score+=np.roll(dark,offset,0)+np.roll(dark,offset,1)
    score/=2*(radius*2+1)
    result=[];inv=np.linalg.inv(paper_map(corners,w,h))
    for tx,ty in profile['targets']:
        cx=int(tx*dpi/25.4);cy=int(ty*dpi/25.4);r=round(12*dpi/25.4)
        x0=max(radius,cx-r);y0=max(radius,cy-r);x1=min(paper.width-radius,cx+r);y1=min(paper.height-radius,cy+r)
        region=score[y0:y1,x0:x1]
        if region.size==0 or region.max()<.85:result.append(None);continue
        yy,xx=np.unravel_index(region.argmax(),region.shape);x=xx+x0;y=yy+y0
        # Multiple separated strong peaks need human identification.
        strong=np.argwhere(region>.9)
        if any(np.hypot(px-xx,py-yy)>radius*3 for py,px in strong):result.append(None);continue
        peak=np.argwhere(region>=region.max()-.001)
        local=peak[np.hypot(peak[:,1]-xx,peak[:,0]-yy)<=radius*2]
        if len(local):y,x=local.mean(axis=0)+[y0,x0]
        result.append(apply(inv,[[x*25.4/dpi,y*25.4/dpi]])[0].tolist())
    return result


def analyze(root,body):
    p,folder=get(root,body['id'])
    if p.get('source') == 'scan3':
        raise ValueError('请新建校准配置后回传九点扫描')
    if int(body['revision'])!=p['revision']:raise ValueError('校准配置已更新，请重新载入后回传')
    if body.get('stage') not in ('initial','verify'):raise ValueError('请选择首次测量或补偿后复打')
    if not body.get('corners_confirmed'):raise ValueError('先确认完整纸张四角，避免将扫描误差算作打印偏差')
    with Image.open(scan_path(root,body['scan_id'])) as im:
        corners=validate_corners(body['corners'],im.size,require_edges=True)
        if body.get('propose_only'):
            return {'marks':propose_marks(im,corners,p)}
        marks=np.asarray(body['marks'],dtype=float)
        if marks.shape!=(9,2) or not np.isfinite(marks).all():raise ValueError('九个标记都需要定位；可直接拖动修正，不需逐个勾选')
        if np.any(marks<0) or np.any(marks[:,0]>=im.width) or np.any(marks[:,1]>=im.height):raise ValueError('标记超出扫描图')
        observed=apply(paper_map(corners,p['width_mm'],p['height_mm']),marks)
    before=np.linalg.norm(observed-np.asarray(p['targets']),axis=1)
    record={'scan_id':ident(body['scan_id']),'corners':corners.tolist(),'marks':marks.tolist(),'observed_mm':observed.tolist(),'stage':body['stage'],'source_revision':p['revision']}
    if body['stage']=='initial':
        fitted,compensation,residual=affine_fit(p['targets'],observed)
        corrected=apply(compensation,observed);after=np.linalg.norm(corrected-np.asarray(p['targets']),axis=1)
        p.update(fitted=fitted.tolist(),compensation=compensation.tolist(),status='pending_verification')
        record.update(before_mm=before.tolist(),after_mm=after.tolist(),residual_mm=residual.tolist(),note='补偿后为预测值，尚未复打')
    else:
        if 'compensation' not in p:raise ValueError('尚未完成初次测量')
        # Verification measures actual printed targets; do not fit away its error.
        p['status']='verified' if float(before.max())<=p['threshold_mm'] else 'verification_failed'
        record.update(before_mm=before.tolist(),after_mm=before.tolist(),note='补偿后复打实测')
    p['history'].append(record);p['revision']+=1;p['last_measurement']=record
    write_json(folder/f"revision-{p['revision']}.json",p);write_json(folder/'profile.json',p);return p


def compatible(profile,template,mode,settings=None):
    if profile['template']!={'id':template['id'],'revision':template['revision']} or profile['mode']!=mode:raise ValueError('校准配置与模板版本或打印模式不一致，请重新选择或校准')
    if 'compensation' not in profile:raise ValueError('校准配置尚未完成测量')
    if settings and any(settings.get(k)!=profile[k] for k in ('printer','paper','tray','feed')):raise ValueError('打印机、纸张或进纸条件已改变，请重新校准')
