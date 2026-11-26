"""Millimetre/pixel geometry shared by scanned templates and calibration."""
import io
import math
import numpy as np
from PIL import Image, ImageOps


def finite(value, low, high, label='数值'):
    value=float(value)
    if not math.isfinite(value) or not low<=value<=high:raise ValueError(f'{label}须在 {low}–{high} 之间')
    return value


def read_scan(content):
    if not content or len(content)>20*1024*1024:raise ValueError('扫描图须小于 20 MB')
    with Image.open(io.BytesIO(content)) as im:
        if im.width*im.height>40_000_000:raise ValueError('扫描图不能超过 4000 万像素')
        im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((3000,3000))
        return im.copy()


def propose_corners(im):
    small=im.copy();small.thumbnail((600,600));a=np.asarray(small.convert('L'))
    ys,xs=np.where(a>max(160,float(np.percentile(a,85))*.85))
    if len(xs)<100:return None
    points=np.column_stack((xs,ys)).astype(float)
    scores=[points.sum(1),points[:,0]-points[:,1]]
    corners=points[[np.argmin(scores[0]),np.argmax(scores[1]),np.argmax(scores[0]),np.argmin(scores[1])]]
    corners[:,0]*=im.width/small.width;corners[:,1]*=im.height/small.height
    return corners.tolist()


def validate_corners(corners,size,require_edges=False):
    a=np.asarray(corners,dtype=float)
    if a.shape!=(4,2) or not np.isfinite(a).all():raise ValueError('需要左上、右上、右下、左下四个纸角')
    w,h=size
    if np.any(a<0) or np.any(a[:,0]>=w) or np.any(a[:,1]>=h):raise ValueError('纸角超出扫描图')
    cross=[]
    for i in range(4):
        u=a[(i+1)%4]-a[i];v=a[(i+2)%4]-a[(i+1)%4];cross.append(u[0]*v[1]-u[1]*v[0])
    area=abs(sum(a[i,0]*a[(i+1)%4,1]-a[(i+1)%4,0]*a[i,1] for i in range(4)))/2
    if min(cross)<=0 or area<w*h*.1:raise ValueError('四角须按左上→右上→右下→左下排列，且覆盖完整纸张')
    if require_edges and (np.any(a<2) or np.any(a[:,0]>w-3) or np.any(a[:,1]>h-3)):
        raise ValueError('校准扫描的纸边贴近或超出图像边缘，请保留四边和少量对比背景后重扫')
    return a


def homography(source,target):
    a=[];b=[]
    for (x,y),(u,v) in zip(source,target):
        a.extend([[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]]);b.extend([u,v])
    try:h=np.linalg.solve(np.asarray(a),np.asarray(b))
    except np.linalg.LinAlgError as e:raise ValueError('定位点退化，无法校正') from e
    return np.append(h,1).reshape(3,3)


def apply(matrix,points):
    p=np.column_stack((np.asarray(points,dtype=float),np.ones(len(points))))@np.asarray(matrix).T
    if np.any(abs(p[:,2])<1e-9):raise ValueError('变换无效')
    return p[:,:2]/p[:,2,None]


def paper_map(corners,width,height):
    return homography(corners,[[0,0],[width,0],[width,height],[0,height]])


def rectify(im,corners,width,height,dpi=200):
    validate_corners(corners,im.size)
    m=np.linalg.inv(paper_map(corners,width,height))@np.diag([25.4/dpi,25.4/dpi,1]);m/=m[2,2]
    return im.transform((round(width*dpi/25.4),round(height*dpi/25.4)),Image.Transform.PERSPECTIVE,tuple(m.flat)[:8],Image.Resampling.BICUBIC,fillcolor='white')


def affine_fit(target,observed):
    target=np.asarray(target,dtype=float);observed=np.asarray(observed,dtype=float)
    if target.shape!=(9,2) or observed.shape!=(9,2) or not np.isfinite(observed).all():raise ValueError('必须确认全部九个标记，按编号顺序标记')
    design=np.column_stack((target,np.ones(9)));coef,_,rank,_=np.linalg.lstsq(design,observed,rcond=None)
    if rank<3:raise ValueError('定位点不足以计算校准')
    matrix=np.vstack((coef.T,[0,0,1]));linear=matrix[:2,:2]
    if np.linalg.det(linear)<=0 or min(np.linalg.svd(linear)[1])<.8 or max(np.linalg.svd(linear)[1])>1.2:raise ValueError('标记顺序或纸张尺寸可能错误，缩放超出合理范围')
    predicted=apply(matrix,target);residual=np.linalg.norm(predicted-observed,axis=1)
    if residual.max()>.5:raise ValueError(f'局部残差 {residual.max():.2f} mm 超过 0.5 mm，检查标点或重扫；不能以整体补偿修复局部形变')
    return matrix,np.linalg.inv(matrix),residual
