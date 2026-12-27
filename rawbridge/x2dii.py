"""X2D II 100C writer for GFX and Sony Bayer files."""
import io,json,os,struct,tempfile,uuid
from pathlib import Path
from fractions import Fraction
from PIL import Image
import numpy as np
import rawpy
from . import classic20, gfoptics, sony_input

from . import ASSETS as BASE
OFFSET=28672
PREVIEW=210542592
ROWS,COLS=8842,11904
X,Y,W,H=132,100,11648,8736
BLACK,WHITE=4096,64763
HEAD=(BASE/'x2dii.bin').read_bytes()
CONF=json.loads((BASE/'gfx100.json').read_text(encoding='utf8'))
RESPONSE=np.asarray(CONF['response'],float)
if (len(HEAD)!=OFFSET or HEAD[404:416]!=b'X2D II 100C\0' or
    CONF['source']!='GFX100RF' or CONF['target']!='X2D II 100C' or
    RESPONSE.shape!=(3,3) or not np.isfinite(RESPONSE).all() or np.linalg.cond(RESPONSE)>10):
    raise ValueError('X2D II 模板或色卡参数异常')

def metadata(exif,lens,wb,flip,*,sony=False):
    h=bytearray(HEAD)
    def put(o,fmt,*v):struct.pack_into('<'+fmt,h,o,*v)
    put(126,'H',{0:1,3:3,5:8,6:6}.get(flip,1))
    x,y,w,height=frame(sony)
    put(1110,'HH',x,y)
    put(1122,'HH',w,height)
    for i,val in enumerate(wb):put(868+8*i,'II',65536,round(val*65536))
    uid=uuid.uuid4().hex.upper().encode()
    h[920:936]=uid[:16]
    h[1528:1560]=uid
    entries={tag:(kind,n,pos) for tag,kind,n,pos in struct.iter_unpack('<HHII',h[1204:1456])
             if tag in (18246,18249,36864,37500,40961,42016)}
    def rational(tag,value,offset):
        try:
            frac=Fraction(float(value)).limit_denominator(1000000)
            if tag!=37380 and frac<=0:return
            put(offset,'ii' if tag==37380 else 'II',frac.numerator,frac.denominator)
            entries[tag]=(10 if tag==37380 else 5,1,offset)
        except (ArithmeticError,TypeError,ValueError,struct.error):pass
    for tag,offset in ((33434,1460),(33437,1468),(37380,1504)):
        rational(tag,exif.get(tag),offset)
    for tag in (34850,34855,37383,37385):
        v=exif.get(tag)
        if isinstance(v,int) and 0<=v<65536 and (v or tag!=34855):entries[tag]=(3,1,v)
    date=str(exif.get(36867,'')).strip(chr(0)).encode('ascii','ignore')
    if len(date)==19:
        h[440:459]=h[1476:1495]=date
        entries[36867]=(2,20,1476)
    if sony:
        rational(37386,exif.get(37386),1520)
        equivalent=exif.get(41989)
        if isinstance(equivalent,int) and 0<equivalent<65536:entries[41989]=(3,1,equivalent)
        if lens:
            name=lens.encode('ascii','replace')[:126]+bytes(1)
            h[24736:24736+len(name)]=name
            entries[42036]=(2,len(name),24736 if len(name)>4 else int.from_bytes(name,'little'))
    elif lens:
        label,focal,lo,hi,speed=lens
        rational(37386,focal,1520)
        entries[41989]=(3,1,round(focal*.79))
        for i,v in enumerate((lo,hi,speed,speed)):put(24704+8*i,'II',round(v*100),100)
        entries[42034]=(5,4,24704)
        for tag,off,text in ((42035,1562,'Hasselblad'),(42036,24736,label)):
            name=text.encode('ascii')+bytes(1)
            h[off:off+len(name)]=name
            entries[tag]=(2,len(name),off)
    if len(entries)>21:raise ValueError('X2D II EXIF 目录超出容量')
    h[1202:1460]=bytes(258)
    put(1202,'H',len(entries))
    for i,(tag,params) in enumerate(sorted(entries.items())):
        put(1204+12*i,'HHII',tag,*params)
    return h

def render(source,path,exif,lens,maps,reconstruct):
    with source.open('rb') as f,rawpy.imread(f) as raw:
        pixels=raw.raw_image_visible
        if (raw.color_desc!=b'RGBG' or raw.raw_pattern is None or
            raw.raw_pattern.tolist()!=[[0,1],[3,2]] or
            pixels.shape not in ((8752,11662),(8754,11666),(8754,11664),(8752,11664),(8736,11648))):
            raise ValueError('不支持此 GFX 100 系列 RAW 布局，请使用全尺寸单帧 RAF')
        black=raw.black_level_per_channel
        white=raw.white_level
        gains=np.asarray(raw.camera_whitebalance[:3],float)
        if not (8192<=white<=65535 and all(0<=v<white for v in black)):
            raise ValueError('无效的黑白电平')
        if not np.isfinite(gains).all() or gains.min()<=0:raise ValueError('无效的白平衡')
        wb,scale,mix=classic20.plan(black,white,gains,RESPONSE)
        h=metadata(exif,lens,wb,raw.sizes.flip)
        if maps is not None:pixels=gfoptics.correct(pixels,black,maps)
        # Keep the original RGGB phase. The tested 11662 x 8752 frames have
        # a 11648 x 8736 crop at (8, 6) after LibRaw removes two top rows.
        if pixels.shape==(8736,11648):
            part=np.pad(pixels,((4,4),(6,6)),mode='reflect')
        else:
            part=pixels[2:2+H+8,2:2+W+12]
        plane=np.memmap(path,mode='w+',dtype='<u2',offset=OFFSET,shape=(ROWS,COLS))
        try:
            plane[:]=BLACK
            clipped=classic20.render(part,black,plane[Y-4:Y+H+4,X-4:X+W+4],
                scale,mix,reconstruct,stripe=112,pedestal=BLACK,span=WHITE-BLACK)
            plane.flush()
        finally:
            del plane,part,pixels
    init_file(path,h)
    return h,wb,clipped

def frame(sony):
    if sony:return sony_input.X,sony_input.Y,sony_input.W,sony_input.H
    return X,Y,W,H

def render_arw(source,path,exif,lens,maps,reconstruct):
    plane=np.memmap(path,mode='w+',dtype='<u2',offset=OFFSET,shape=(ROWS,COLS))
    try:
        plane[:]=BLACK
        wb,flip,clipped=sony_input.render(source,plane,maps,reconstruct,BLACK,WHITE)
        plane.flush()
    finally:
        del plane
    h=metadata(exif,lens,wb,flip,sony=True)
    init_file(path,h)
    return h,wb,clipped

def init_file(path,h):
    with path.open('r+b') as f:
        f.write(h)
        f.seek(OFFSET+ROWS*COLS*2)
        f.write(b'\xff'*(PREVIEW-f.tell()))
        f.truncate(PREVIEW+1978368)


def finish(path,h,wb,sony=False):
    x,y,w,height=frame(sony)
    with path.open('rb') as f,rawpy.imread(f) as r:
        a=r.raw_image
        if a.shape!=(ROWS,COLS) or not np.allclose(r.camera_whitebalance[:3],wb,atol=.000025):
            raise ValueError('X2D II RAW 尺寸或白平衡回读失败')
        with path.open('rb') as src:
            src.seek(OFFSET)
            for row in range(0,ROWS,128):
                chunk=a[row:row+128]
                if chunk.tobytes()!=src.read(chunk.nbytes):raise ValueError('X2D II RAW 像素回读失败')
        del a,chunk
        rgb=r.postprocess(half_size=True,use_camera_wb=True,user_flip=0,
                          adjust_maximum_thr=0,no_auto_bright=True)
        crop=Image.fromarray(rgb[y//2:(y+height)//2,x//2:(x+w)//2])
        if sony:
            img=Image.new('RGB',(3888,2918))
            img.paste(crop.resize((3888,2592),Image.Resampling.LANCZOS),(0,163))
        else:
            img=crop.resize((3888,2918),Image.Resampling.LANCZOS)
        del crop
        del rgb
    buf=io.BytesIO()
    img.save(buf,'JPEG',quality=88,subsampling=2)
    n=buf.tell()
    struct.pack_into('<I',h,162,n)
    with path.open('r+b') as f:
        f.seek(PREVIEW)
        f.write(buf.getbuffer())
        f.truncate(PREVIEW+((n+511)//512)*512)
        f.seek(0)
        f.write(h)
        f.seek(0)
        if f.read(OFFSET)!=h or h[1590:24694]!=HEAD[1590:24694]:
            raise ValueError('X2D II 文件头回读失败')
        f.seek(PREVIEW)
        with Image.open(io.BytesIO(f.read(n))) as check:
            check.load()
            if check.size!=(3888,2918):raise ValueError('预览图尺寸错误')

def convert(source,folder,optics,exif,lens,reconstruct,verify_lens,*,sony=False):
    folder.mkdir(exist_ok=True,parents=True)
    if sony:
        exif,lens,maps=sony_input.photo_info(source,optics)
    else:
        maps=gfoptics.read_curves(source) if lens and optics else None
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path=Path(tmp)/'image.3FR'
        writer=render_arw if sony else render
        h,wb,clipped=writer(source,path,exif,lens,maps,reconstruct)
        finish(path,h,wb,sony)
        if sony:
            with sony_input.tf.TiffFile(path) as t:
                root=t.pages[0]
                raw=root.pages[0].tags
                d=root.tags[34665].value
                if (root.tags[272].value!='X2D II 100C' or
                    tuple(raw[50719].value)+tuple(raw[50720].value)!=frame(True) or
                    d.get('LensModel','')!=lens.encode('ascii','replace')[:126].decode('ascii')):
                    raise ValueError('X2D II 画幅或索尼镜头回读失败')
            name=lens
        else:
            verify_lens(path,lens,OFFSET)
            name=lens[0] if lens else ''
        label='X2D II · '+(name or '无镜头信息')
        if optics:label+=(' · 已矫正' if maps is not None else ' · 未矫正')
        stem=source.stem+'_X2DII'+('_LC' if maps is not None else '')
        for i in range(10000):
            dest=folder/(stem+('_'+str(i) if i else '')+'.3FR')
            try:
                if os.name=='nt':path.rename(dest)
                else:os.link(path,dest)
                return dest,clipped,label
            except FileExistsError:continue
        raise FileExistsError('同名文件过多')
