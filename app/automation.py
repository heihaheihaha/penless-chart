"""Conservative local candidate triage. Scores rank review effort, not OCR probability."""
import re
import string
from collections import Counter, defaultdict
import numpy as np
from PIL import Image


def split_clear_letters(gray, label):
    """Only propose characters when clean vertical gaps match the known letter count."""
    if not re.fullmatch(r'[A-Za-z]{2,14}',label): return []
    a=np.asarray(gray.convert('L'))
    mask=a<min(165, float(np.percentile(a,90))-45)
    if mask.size==0:return []
    # Ruling suppression is for detection only; exported crops retain original pixels.
    rules=np.mean(mask,axis=1)>.65
    for y in np.flatnonzero(rules): mask[max(0,y-1):min(len(mask),y+2),:]=False
    projection=mask.sum(axis=0)
    occupied=projection>=2
    ranges=[];start=None
    for i,on in enumerate(np.r_[occupied,False]):
        if on and start is None:start=i
        if not on and start is not None:
            if i-start>=2:ranges.append([start,i])
            start=None
    # Join tiny holes within a stroke; do not force connected letters apart.
    merged=[]
    for seg in ranges:
        if merged and seg[0]-merged[-1][1]<2:merged[-1][1]=seg[1]
        else:merged.append(seg)
    if len(merged)!=len(label):return []
    result=[]
    for char,(x0,x1) in zip(label,merged):
        ys=np.flatnonzero(mask[:,x0:x1].any(axis=1))
        if len(ys)<8:return []
        y0,y1=int(ys[0]),int(ys[-1])+1
        if y0<1 or y1>=mask.shape[0]-1:return []
        if x1-x0<2 or (x1-x0)>(y1-y0)*1.7:return []
        if char.lower() not in 'iltj' and (x1-x0<5 or (x1-x0)/(y1-y0)<.19):return []
        result.append({'label':char,'box':[max(0,x0-1),max(0,y0-2),min(mask.shape[1],x1+1),min(mask.shape[0],y1+2)]})
    return result


def build_plan(state, data):
    ref_path=data/'reference/reference.md'
    if not ref_path.exists():ref_path=data/'reference/admission-reference-unverified.md'
    reference=ref_path.read_text(encoding='utf-8') if ref_path.exists() else ''
    words=set(re.findall(r'[A-Za-z]+',reference.lower()))
    active=[r for r in state['regions'] if r['status'] not in ('rejected','superseded') and r.get('origin')!='auto-gap']
    counts=Counter(r['label'].strip('.,:;!?()"').lower() for r in active)
    pages={p['id']:Image.open(data/'pages'/f'page-{p["id"]}.png').convert('L') for p in state['pages']}
    candidates=defaultdict(list); issues=Counter(); word_groups=defaultdict(list)
    settings=state.get('settings',{})
    limit=settings.get('max_variants',3)
    page_metadata={p['id']:p for p in state['pages']}
    for r in active:
        label=r['label']
        normalized=label.strip('.,:;!?()"').lower()
        reasons=[]
        if normalized in words:reasons.append('参考稿中出现同词')
        elif words:issues['参考稿未找到同词']+=1
        if counts[normalized]>1:reasons.append('扫描中有重复样本')
        page_meta=page_metadata[r['page']]
        low_resolution=min(page_meta.get('source_width',page_meta['width']),page_meta.get('source_height',page_meta['height']))<settings.get('min_source_width',1200) or '低分辨率' in page_meta.get('quality','')
        if low_resolution:issues['低分辨率页面']+=1
        if r['status']=='pending':word_groups[(r['kind'],label)].append(r['id'])
        if low_resolution or (words and normalized not in words):continue
        # Punctuation alters segment count: leave those words for grouped review.
        x,y,right,bottom=r['box']
        crop=pages[r['page']].crop((int(x),int(y),int(right),int(bottom)))
        pieces=split_clear_letters(crop,label)
        if not pieces:
            issues['连写或切分不明确']+=1;continue
        for i,piece in enumerate(pieces):
            a,b,c,d=piece['box'];box=[int(x)+a,int(y)+b,int(x)+c,int(y)+d]
            height=d-b
            score=(30 if counts[normalized]>1 else 0)+min(height,65)-abs((c-a)/max(height,1)-.45)*12
            candidates[piece['label']].append({'id':f'auto-{r["id"]}-{i}','page':r['page'],'box':box,'label':piece['label'],'original_label':piece['label'],'kind':'character','baseline':min(box[3],max(box[1],r['baseline'])),'status':'pending','origin':'auto-gap','parents':[r['id']],'note':f'自动候选，来自 {label}；依据间隙切分，未经独立字符识别。','needs_cleanup':True,'priority':round(score,1),'reasons':reasons+['独立笔画段数量与词长一致'],'source_word':label})
    groups=[]
    existing_ids={r['id'] for r in state['regions']}
    approved=Counter(r['label'] for r in state['regions'] if r['status']=='approved' and r['kind']=='character')
    for char,items in sorted(candidates.items()):
        # Prefer different parent words to reduce repeated OCR alignment errors.
        items.sort(key=lambda r:r['priority'],reverse=True)
        selected=[];parents=set()
        for r in items:
            if r['source_word'] not in parents:
                selected.append(r);parents.add(r['source_word'])
            if len(selected)==limit:break
        for r in items:
            if len(selected)>=limit:break
            if r['id'] not in {v['id'] for v in selected}:selected.append(r)
        groups.append({'label':char,'available':len(items),'approved':approved[char],'candidates':selected})
    return {'revision':state['revision'],'groups':groups,'candidate_count':sum(len(g['candidates']) for g in groups),'character_count':len(groups),'missing_lowercase':''.join(c for c in string.ascii_lowercase if c not in candidates and not approved[c]),'issues':dict(issues),'word_groups':[{'label':label,'kind':kind,'ids':ids[:limit],'available':len(ids)} for (kind,label),ids in sorted(word_groups.items(),key=lambda v:(-len(v[1]),v[0][1])) if len(ids)>1], 'notice':'自动建议依据参考词匹配、重复次数与笔画间隙；不是识别准确率。原始裁片仍保留横线。'}
