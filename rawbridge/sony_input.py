"""A7CR / A7R V input, ported from Sony RAW Bridge Beta 4."""
import json, os, struct
from pathlib import Path
from fractions import Fraction
import numpy as np
import rawpy
import tifffile as tf
from . import gfoptics as optical
from . import classic20
from .calibration20 import fit

from . import ASSETS as BASE
CAL=Path(os.environ.get('LOCALAPPDATA',Path.home()))/'Sony RAW Bridge'/'chart-v1.json'
MODELS={'ILCE-7RM5':'A7R V','ILCE-7CR':'A7CR'}
H,W=6336,9504
Y,X=1250,1204
pair=np.loadtxt(BASE/'paired_sony.csv',delimiter=',',skiprows=1)
sx,hy=pair[:,:3],pair[:,3:]
BUILTIN=fit(sx,hy,np.arange(18))
FACTOR=2.0**0.75

def read_matrix():
    mat=BUILTIN
    custom=CAL.exists()
    if custom:
        mat=np.array(json.loads(CAL.read_text(encoding='utf8'))['response'],float)
    if mat.shape!=(3,3) or not np.isfinite(mat).all() or np.linalg.cond(mat)>10:
        raise ValueError('响应矩阵异常')
    return mat,custom

def daylight_wb(wb, gains):
    """Metadata only. Taper the measured daylight tint residual in log-WB space.
    Never alter the fitted studio anchor or extrapolate to tungsten/extreme WB.
    """
    q=np.asarray(gains,dtype=float)
    p=np.log2(q[[0,2]]/q[1])
    studio=np.log2(np.array([2964.,1542.])/1024.)
    day=np.log2(np.array([2606.,1766.])/1024.)
    axis=day-studio
    t=np.dot(p-studio,axis)/np.dot(axis,axis)
    perp=p-studio-t*axis
    weight=np.clip(t,0.,1.)
    weight=weight*weight*(3.-2.*weight)
    weight*=np.exp(-np.dot(perp,perp)/.18**2-(max(0.,t-1.)/.95)**2)
    return wb*np.exp2(weight*np.array([-.062,0.,-.018]))

def info(p):
    with tf.TiffFile(p) as tif:
        root=tif.pages[0]
        model=root.tags[272].value.strip()
        if root.tags[271].value.strip().upper()!='SONY':raise ValueError('请选择索尼 ARW 原片')
        if model not in MODELS:raise ValueError(f'未支持的索尼机型「{model}」，仅支持 A7R V 和 A7CR')
        tags=root.pages[0].tags
        if tuple(tags[50720].value)!=(W,H) or tuple(tags[50719].value)!=(32,20):
            raise ValueError('仅支持 9504×6336 全尺寸 3:2 ARW')
        curves=[tags[k].value if k in tags else () for k in (0x7032,0x7035,0x7037)]
        return model,root.tags[34665].value if 34665 in root.tags else {},curves

def check_arw(p):
    try:return MODELS[info(p)[0]]
    except (KeyError,IndexError,TypeError,AttributeError,struct.error,tf.TiffFileError,OverflowError) as e:raise ValueError('异常的 ARW') from e

def lens_maps(curves):
    v,c,d=curves
    if not all(isinstance(a,(tuple,list,np.ndarray)) and len(a)==n+1 and a[0]==n for a,n in zip(curves,[16,32,16])):return None
    knots=(np.arange(16)+.5)/15
    r=np.linspace(0,1,optical.N+1)
    red,blue=np.split(np.array(c[1:],float),2)
    m=1+np.array(d[1:])/16384
    factors=np.array([m*(1+red/2097152),m,m*(1+blue/2097152)])
    # Sony radial correction in stops. The previous version squared this
    # gain, adding up to an extra 0.258 EV on the 37 mm sample.
    gain=np.exp2(.5*np.expm1(np.log(2.)*np.array(v[1:])/8192))
    if factors.min()<.75 or factors.max()>1.25 or gain.min()<.75 or gain.max()>6:return None
    if not np.all(np.diff(factors*knots)>0):return None
    if np.all(factors==1) and np.all(gain==1):return None
    zoom=max(1.,factors.max())
    rows=[np.interp(r/zoom,knots,a)/zoom for a in factors]
    return np.array([*rows,np.interp(r,np.r_[0.,knots],np.r_[1.,gain])],np.float32)


def photo_info(p,correct):
    _,src,curves=info(p)
    lens=str(src.get('LensModel') or '').strip(' '+chr(0))
    if lens.upper() in ('----','UNKNOWN','NONE','MANUAL'):lens=''
    tags={tag:src.get(key) for tag,key in (
          (34855,'ISOSpeedRatings'),(34850,'ExposureProgram'),(37383,'MeteringMode'),
          (37385,'Flash'),(36867,'DateTimeOriginal'),(41989,'FocalLengthIn35mmFilm'))}
    for tag,key in ((33434,'ExposureTime'),(33437,'FNumber'),(37380,'ExposureBiasValue'),(37386,'FocalLength')):
        value=src.get(key)
        try:
            tags[tag]=Fraction(*value) if isinstance(value,tuple) else Fraction(value)
        except (TypeError,ValueError,ArithmeticError):
            continue
    maps=lens_maps(curves) if correct and lens else None
    return tags,lens,maps

def render(source,plane,maps,reconstruct,black_out,white_out):
    matrix,custom=read_matrix()
    with source.open('rb') as f,rawpy.imread(f) as raw:
        pixels=raw.raw_image_visible
        if (pixels.shape not in ((6376,9568),(6656,9728),(6376,9600)) or
            raw.raw_pattern is None or raw.raw_pattern.tolist()!=[[0,1],[3,2]]):
            raise ValueError('尚未验证的索尼 RAW 布局')
        black=raw.black_level_per_channel
        gains=np.array(raw.camera_whitebalance[:3],float)
        if not np.isfinite(gains).all() or min(gains)<=0:raise ValueError('白平衡无效')
        wb,scale,mix=classic20.plan(black,raw.white_level,gains,matrix)
        if not custom:
            wb=daylight_wb(wb,gains)
        scale*=FACTOR
        part=pixels[20:20+H,30:34+W]
        if maps is not None:part=optical.correct(part,black,maps)
        clipped=classic20.render(part,black,plane[Y:Y+H,X:X+W],scale,mix,reconstruct,
                                 pedestal=black_out,span=white_out-black_out,footroom=255)
        return wb,raw.sizes.flip,clipped
