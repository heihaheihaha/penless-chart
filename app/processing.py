"""Non-destructive ruling removal, transparent ink, baseline estimates and coverage."""
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

VERSION=3

def detect_rules(image):
    """Small-angle projection over the writing area; no handwriting pixels are edited here."""
    a=np.asarray(image.convert('L'))[::2,::2]
    h,w=a.shape
    left=int(w*.08);right=int(w*.92)
    xs=np.arange(left,right);center=(left+right)//2
    mask=a<150
    best=np.zeros(h);slopes=np.zeros(h)
    ys=np.arange(h)[:,None]
    for slope in np.linspace(-.025,.025,51):
        shifts=np.round((xs-center)*slope).astype(int)
        rows=ys+shifts
        valid=(rows>=0)&(rows<h)
        scores=(mask[np.clip(rows,0,h-1),xs[None,:]]&valid).mean(axis=1)
        improve=scores>best;best[improve]=scores[improve];slopes[improve]=slope
    candidates=np.flatnonzero(best>.65)
    groups=[]
    for y in candidates:
        if not groups or y-groups[-1][-1]>4:groups.append([int(y)])
        else:groups[-1].append(int(y))
    lines=[]
    for group in groups:
        y=max(group,key=lambda v:best[v])
        lines.append({'y':y*2,'slope':float(slopes[y]),'cx':center*2,'strength':round(float(best[y]),3)})
    return lines


def ink_alpha(image):
    a=np.asarray(image.convert('L')).astype(float)
    background=max(180,float(np.percentile(a,85)))
    alpha=np.clip((background-a-24)/(background-65-24),0,1)
    alpha[alpha<.12]=0
    return (alpha*255).astype(np.uint8)


def rule_bands(page, region, lines):
    """Measure rulings in page context, never infer a rule from a glyph's bar.

    The page-wide detector supplies coarse proposals. Pixels outside the crop
    validate/refine them and can recover a missed rule near the baseline.
    """
    x0,y0,x1,y1=map(int,region['box'])
    margin=max(90,x1-x0)
    left=max(0,x0-margin);right=min(page.width,x1+margin)
    xs=np.arange(left,right)
    outside=(xs<x0)|(xs>=x1)
    # A full-page crop has no outside context: require long support across it.
    if outside.sum()<20:
        if len(xs)<80:return []
        outside=np.ones(len(xs),bool)
    sample_xs=xs[outside]
    candidates=[dict(line) for line in lines if
                y0-8<=line['y']+line['slope']*((x0+x1)/2-line['cx'])<=y1+8]
    candidates.append({'y':region['baseline'],'slope':0.,'cx':(x0+x1)/2,'local':True})
    bands=[]
    for line in candidates:
        radius=min(18,max(6,round((y1-y0)*.35))) if line.get('local') else 6
        offsets=np.arange(-radius,radius+1)
        center=line['y']+line['slope']*(sample_xs-line['cx'])
        rows=np.floor(center[None,:]+offsets[:,None]+.5).astype(int)
        # Read just the small context stripe, not a fresh full page array per glyph.
        top=max(0,int(rows.min())-1);bottom=min(page.height,int(rows.max())+2)
        if top>=bottom:continue
        stripe=ink_alpha(page.crop((left,top,right,bottom)))
        valid=(rows>=top)&(rows<bottom)
        values=stripe[np.clip(rows-top,0,bottom-top-1),(sample_xs-left)[None,:]]
        dark=(values>45)&valid
        support=dark.mean(axis=1)
        peak=int(np.argmax(support))
        sides=[sample_xs<x0,sample_xs>=x1]
        narrow_support=dark[max(0,peak-1):peak+2].any(axis=0)
        strong_side=any(side.sum()>=60 and narrow_support[side].mean()>.85 for side in sides)
        if support[peak]<.6 and not strong_side:continue
        lo=hi=peak
        edge_threshold=max(.35,support[peak]*.5)
        while lo>0 and support[lo-1]>edge_threshold:lo-=1
        while hi+1<len(offsets) and support[hi+1]>edge_threshold:hi+=1
        if hi-lo+1>6:continue  # not a thin paper rule
        corrected=dict(line)
        corrected['y']=line['y']+float((offsets[lo]+offsets[hi])/2)
        # Include the antialiased edge; continuation below preserves actual ink
        # rather than cutting every pixel in this expanded band.
        corrected['half_width']=(hi-lo)/2+1
        corrected['strength']=float(support[peak])
        # Follow local scan curvature/one-pixel drift. The rule is already
        # validated outside the glyph, so this cannot promote a letter bar.
        trace_x=np.arange(left,right)
        trace_center=corrected['y']+corrected['slope']*(trace_x-corrected['cx'])
        trace_offsets=np.arange(-2,3)
        trace_rows=np.floor(trace_center[None,:]+trace_offsets[:,None]+.5).astype(int)
        trace_valid=(trace_rows>=top)&(trace_rows<bottom)
        trace_values=stripe[np.clip(trace_rows-top,0,bottom-top-1),np.arange(right-left)[None,:]].astype(float)
        trace_values[~trace_valid]=-1000
        trace_scores=trace_values-np.abs(trace_offsets[:,None])*12
        shifts=trace_offsets[trace_scores.argmax(axis=0)].astype(float)
        smoothed=np.array([np.median(shifts[max(0,i-12):min(len(shifts),i+13)]) for i in range(len(shifts))])
        corrected['trace']=smoothed[x0-left:x1-left]
        at_crop=corrected['y']+corrected['slope']*((x0+x1)/2-corrected['cx'])
        if any(abs(b['y']+b['slope']*((x0+x1)/2-b['cx'])-at_crop)<5 for b in bands):continue
        bands.append(corrected)
    return bands


def stroke_projection(stripe, edge, direction, distance):
    """Continue short stroke tangents into the rule, constrained later by source ink.

    Unlike an AND of the ink above/below, one-sided support retains letters
    ending on the baseline. Slanted crossings need a lateral shift as well.
    """
    h,w=stripe.shape
    result=np.zeros(w,float)
    if not 0<=edge<h:return result
    near=stripe[edge].astype(float)
    far_y=edge+direction*2
    far=stripe[far_y] if 0<=far_y<h else np.zeros(w)
    active=np.flatnonzero(near>35)
    runs=np.split(active,np.flatnonzero(np.diff(active)>1)+1)
    for run in runs:
        if not len(run):continue
        # Match to the same stroke two rows away; a detached rule fragment has
        # no such support and must not be extended through the erased band.
        start=max(0,run[0]-4);end=min(w,run[-1]+5)
        evidence=np.flatnonzero(far[start:end]>35)+start
        if not len(evidence):
            # A small terminal curl may have only one row beyond the rule.
            # Let it join a nearby continuation without propagating long flat
            # remnants. This also handles a crop ending just after the rule.
            if len(run)<=6 and distance<=3:
                result[run]=np.maximum(result[run],near[run])
            continue
        near_center=np.average(run,weights=near[run])
        far_runs=np.split(evidence,np.flatnonzero(np.diff(evidence)>1)+1)
        match=min(far_runs,key=lambda r:abs(np.average(r,weights=far[r])-near_center))
        far_center=np.average(match,weights=far[match])
        slope=float(np.clip((near_center-far_center)/2,-1.5,1.5))
        profile=np.zeros(w);profile[run]=near[run]
        projected=np.interp(np.arange(w)-slope*distance,np.arange(w),profile,left=0,right=0)
        result=np.maximum(result,projected)
    return result


def close_supported_tips(clean, source, rule_mask):
    """Join a tiny converging loop/turn, never bridge independent letters.

    Both ends must already belong to the same stroke outside the missing tip;
    the gap must narrow toward this row and source ink must cover the gap.
    """
    mask=clean>35;h,w=mask.shape;labels=np.zeros((h,w),int);label=0
    for yy,xx in zip(*np.where(mask)):
        if labels[yy,xx]:continue
        label+=1;stack=[(yy,xx)];labels[yy,xx]=label
        while stack:
            y,x=stack.pop()
            for dy,dx in ((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1)):
                ny,nx=y+dy,x+dx
                if 0<=ny<h and 0<=nx<w and mask[ny,nx] and not labels[ny,nx]:
                    labels[ny,nx]=label;stack.append((ny,nx))
    for y in np.flatnonzero(rule_mask.any(axis=1)):
        xs=np.flatnonzero(mask[y])
        for left,right in zip(xs[:-1],xs[1:]):
            gap=right-left-1
            if not 1<=gap<=4 or labels[y,left]!=labels[y,right]:continue
            if not np.all(rule_mask[y,left+1:right]):continue
            if not np.all(source[y,left+1:right]>35):continue
            center=(left+right)//2;converges=False
            for other in (y-2,y+2):
                if not 0<=other<h or mask[other,center]:continue
                before=np.flatnonzero(mask[other,:center]);after=np.flatnonzero(mask[other,center+1:])+center+1
                if not len(before) or not len(after):continue
                l,r=before[-1],after[0]
                if r-l-1>=gap+2 and abs(l-left)<=4 and abs(r-right)<=4:converges=True
            if converges:
                strength=min(clean[y,max(0,left-1):left+1].max(),clean[y,right:min(w,right+2)].max())
                clean[y,left:right+1]=np.minimum(source[y,left:right+1],strength)


def remove_rule(alpha, original, line, x0, y0):
    """Erase only the measured band, preserving supported stroke trajectories."""
    h,w=alpha.shape
    center=line['y']+line['slope']*(np.arange(x0,x0+w)-line['cx'])-y0
    center=center+line.get('trace',0)
    low=np.floor(center-line['half_width']+.5).astype(int)
    high=np.floor(center+line['half_width']+.5).astype(int)
    # Rectify the short stripe so tangent estimation also works on tilted paper.
    thickness=int(round(line['half_width']*2))+1
    offsets=np.arange(-4,thickness+4)
    rows=low[None,:]+offsets[:,None]
    valid=(rows>=0)&(rows<h)
    stripe=np.where(valid,original[np.clip(rows,0,h-1),np.arange(w)[None,:]],0)
    # A projection may not jump across an actual blank row and reappear on the
    # rule (which would leave detached little underlines below closed letters).
    continuations=[]
    for edge,direction,order in ((3,-1,range(thickness)),
                                 (4+thickness,1,range(thickness-1,-1,-1))):
        previous=stripe[edge]>25
        kept=np.zeros((thickness,w),float)
        for i in order:
            distance=i+1 if direction==-1 else thickness-i
            projected=stroke_projection(stripe,edge,direction,distance)
            reachable=np.convolve(previous.astype(int),np.ones(5,dtype=int),mode='full')[2:2+w]>0
            kept[i]=np.minimum(projected,stripe[4+i])*reachable
            previous=kept[i]>25
        continuations.append(kept)
    cleaned=stripe.copy()
    cleaned[4:4+thickness]=np.maximum(*continuations).astype(np.uint8)
    rule_mask=np.zeros((h,w),bool)
    for i in range(thickness):
        keep=cleaned[4+i]
        ys=low+i
        inside=(ys>=0)&(ys<h)&(ys<=high)
        xx=np.flatnonzero(inside)
        alpha[ys[xx],xx]=np.minimum(original[ys[xx],xx],keep[xx]).astype(np.uint8)
        rule_mask[ys[xx],xx]=True
    close_supported_tips(alpha,original,rule_mask)


def clean_region(page,region,lines):
    x0,y0,x1,y1=map(int,region['box'])
    raw=page.crop((x0,y0,x1,y1)).convert('RGB')
    alpha=ink_alpha(raw)
    original=alpha.copy();h,w=alpha.shape
    # Use vertical page context for stroke continuity even when an annotation
    # ends exactly on a rule. Output remains confined to the original crop.
    context_top=max(0,y0-12);context_bottom=min(page.height,y1+12)
    context_source=ink_alpha(page.crop((x0,context_top,x1,context_bottom)))
    context_alpha=context_source.copy()
    relevant=[]
    local_lines=rule_bands(page,region,lines)
    for line in local_lines:
        coords=line['y']+line['slope']*(np.arange(x0,x1)-line['cx'])-y0
        if coords.max()<-4 or coords.min()>h+4:continue
        relevant.append(line)
        remove_rule(context_alpha,context_source,line,x0,context_top)
    alpha=context_alpha[y0-context_top:y1-context_top].copy()
    # Keep only nontrivial components; isolated dust should not enlarge the advance width.
    mask=alpha>35
    visited=np.zeros(mask.shape,bool)
    for yy,xx in zip(*np.where(mask)):
        if visited[yy,xx]:continue
        stack=[(yy,xx)];visited[yy,xx]=True;component=[]
        while stack:
            y,x=stack.pop();component.append((y,x))
            for dy,dx in ((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1)):
                ny,nx=y+dy,x+dx
                if 0<=ny<h and 0<=nx<w and mask[ny,nx] and not visited[ny,nx]:visited[ny,nx]=True;stack.append((ny,nx))
        if len(component)<3:
            for y,x in component:alpha[y,x]=0
    coords=np.argwhere(alpha>25)
    if not len(coords):
        bbox=(0,0,w,h)
    else:
        top,left=coords.min(axis=0);bottom,right=coords.max(axis=0)
        bbox=(max(0,int(left)-1),max(0,int(top)-1),min(w,int(right)+2),min(h,int(bottom)+2))
    baseline=region['baseline']-y0
    # Original user edits remain source metadata; auto-derived output baseline is separate.
    anchors=[line['y']+line['slope']*((x0+x1)/2-line['cx'])-y0 for line in relevant]
    anchors=[v for v in anchors if -.1*h<=v<=1.1*h and abs(v-baseline)<h*.45]
    if anchors:baseline=min(anchors,key=lambda v:abs(v-baseline));method='nearest-ruling'
    else:
        baseline=min(h,baseline);method='source-baseline'
    rgba=np.zeros((h,w,4),np.uint8);rgba[:,:,:3]=[40,48,47];rgba[:,:,3]=alpha
    image=Image.fromarray(rgba).crop(bbox)
    removed=1-float(alpha.sum())/max(1,float(original.sum()))
    return image,{'trim_box':list(bbox),'baseline':round(baseline-bbox[1],2),'baseline_method':method,'rulings_crossed':len(relevant),'removed_ink_fraction':round(removed,3),'needs_visual_check':removed>.45 or image.width<3 or image.height<6,'width':image.width,'height':image.height}


def process_library(state,data):
    dest=data/'processed';dest.mkdir(exist_ok=True)
    approved=[r for r in state['regions'] if r['status']=='approved']
    pages={p['id']:Image.open(data/'pages'/f'page-{p["id"]}.png').convert('RGB') for p in state['pages']}
    rules={key:detect_rules(page) for key,page in pages.items()}
    entries=[]
    for r in approved:
        image,meta=clean_region(pages[r['page']],r,rules[r['page']])
        name=r['id']+'.png';image.save(dest/name)
        entries.append({**r,**meta,'image':name,'source_baseline':r['baseline'],'source_box':r['box'],'processing_version':VERSION})
    # Scale by page x-height, not by individual character height (keeps ascenders tall).
    page_heights={}
    for page in pages:
        heights=[r['height']-2 for r in entries if r['page']==page and r['kind']=='character' and r['label'] in 'acemnorsuvwxz' and not r['needs_visual_check']]
        page_heights[str(page)]=round(float(np.median(heights)),2) if heights else 26
    for r in entries:r['x_height']=page_heights[str(r['page'])]
    index={'version':VERSION,'source_revision':state['revision'],'glyphs':entries,'rules':rules,'page_x_heights':page_heights,'warning':'Automatic cleanup can alter strokes at ruling intersections; source crops are unchanged.'}
    temp=dest/'index.tmp';temp.write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(dest/'index.json')
    return index


def coverage(index,text):
    chars={r['label'] for r in index['glyphs'] if r['kind']=='character' and not r['needs_visual_check']}
    words={r['label'] for r in index['glyphs'] if r['kind']=='word' and not r['needs_visual_check']}
    missing=Counter()
    for token in re.findall(r'\S+',text):
        if token in words:continue
        missing.update(c for c in token if c not in chars)
    return {'missing':dict(sorted(missing.items())), 'characters':''.join(sorted(chars)), 'word_count':len(words), 'can_render':not missing}


def contact_sheet(index,data,dest):
    rows=index['glyphs'];cols=4;cw,ch=270,145
    sheet=Image.new('RGB',(cols*cw,max(1,math.ceil(len(rows)/cols))*ch),'#f7f7f2');draw=ImageDraw.Draw(sheet)
    for i,r in enumerate(rows):
        x=(i%cols)*cw;y=(i//cols)*ch
        raw=Image.open(data/'pages'/f'page-{r["page"]}.png').crop(r['source_box']).convert('RGBA')
        clean=Image.open(data/'processed'/r['image'])
        for im,offset in ((raw,8),(clean,140)):
            im.thumbnail((115,95));sheet.paste(im,(x+offset,y+28),im)
        draw.text((x+8,y+7),r['label']+'  | original -> cleaned',fill='#243c32')
        draw.text((x+8,y+125),r['baseline_method']+(' / CHECK' if r['needs_visual_check'] else ''),fill='#566657')
    sheet.save(dest)
