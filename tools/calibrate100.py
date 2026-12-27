"""Reproduce the 24-patch fit on the supplied DPReview daylight pair only."""
import json,sys,struct
from pathlib import Path
import numpy as np
import rawpy
from rawbridge.calibration20 import fit,prepare,validate
from rawbridge import classic20
def chroma_fit(fp,hp,idx):
    # Remove one scalar per patch to keep illumination falloff out of the
    # color fit. Neutral response and exposure normalization stay separate.
    x,y,f,h,_=prepare(fp,hp)
    x,y=x[idx],y[idx]
    basis=np.array([[1.,0.],[0.,1.],[-1.,-1.]])
    # Linearized log-channel residuals projected off the brightness axis.
    mat=np.eye(3)
    for _ in range(8):
        pred=x@mat.T
        assert pred.min()>0
        diff=np.log(y/pred)
        diff-=diff.mean(1,keepdims=True)
        jac=(x@basis)[:,None,None,:]*np.eye(3)[None,:,:,None]/pred[:,:,None,None]
        jac-=jac.mean(1,keepdims=True)
        w=1/np.sqrt(1+(np.linalg.norm(diff,axis=1)/.04)**2)
        jac=jac.reshape(-1,6)*np.repeat(w,3)[:,None]
        d=(diff*w[:,None]).reshape(-1)
        reg=.15
        update=np.linalg.solve(jac.T@jac+reg*np.eye(6),jac.T@d-reg*(mat-np.eye(3))[:,:2].ravel())
        mat+=update.reshape(3,2)@basis.T
    return (np.diag(f)@mat.T@np.diag(1/h)).T

def samples(arr,black,target=False,shift=(0,0)):
    # Centers in the uncropped LibRaw visible CFA. Sample two green phases separately.
    x,y,dx,dy=(2458,714,203,201) if target else (2386,623,210.6,205.5)
    patches=[]
    for row in range(4):
        for col in range(6):
            u=round(x+col*dx)+shift[0]
            v=round(y+row*dy)+shift[1]
            tile=arr[2*v-60:2*v+60,2*u-60:2*u+60]
            a=np.median(tile.reshape(60,2,60,2),axis=(0,2)).ravel()
            r,g1,g2,b=a-np.array(black)[[0,1,3,2]]
            patches.append([r,(g1+g2)/2,b])
    q=np.array(patches)
    assert np.all(q>0) and np.all(np.diff(q[18:,1])<0)
    return q

def measure(path,target):
    with path.open('rb') as f,rawpy.imread(f) as raw:
        assert raw.raw_pattern.tolist()==[[0,1],[3,2]]
        p=samples(raw.raw_image_visible,raw.black_level_per_channel,target)
        assert p.max()<.97*raw.white_level
        return p,raw.camera_whitebalance[:3],raw.black_level_per_channel,raw.white_level

if __name__=='__main__':
    a,b=map(Path,sys.argv[1:3])
    with a.open('rb') as f:assert f.read(60)[28:60].rstrip(b'\0 ')==b'GFX100RF'
    with b.open('rb') as f:
        h=bytearray(f.read(28672))
    assert h[404:416]==b'X2D II 100C\0' and struct.unpack_from('<I',h,1026)[0]==28672
    fp,fw,fb,fl=measure(a,False)
    hp,hw,hb,hl=measure(b,True)
    response=chroma_fit(fp,hp,np.arange(18))
    neutral,loo,target=validate(fp,hp)
    mape=lambda a:round(100*np.mean(abs(a/target-1)),4)
    x,y,fwb,hwb,ratio=prepare(fp,hp)
    pred,_,_=classic20.plan(fb,fl,np.array(fw),response)
    print('WB chart',fwb,hwb,'file',np.array(fw)/fw[1],np.array(hw)/hw[1],'predicted',pred)
    print('linear MAPE neutral, LOO',mape(neutral),mape(loo),'exposure difference',np.log2(ratio*(fl-fb[1])/(hl-hb[1])))
    idx=np.arange(18)
    held=np.stack([chroma_fit(fp,hp,idx[idx!=i])@fp[i] for i in idx])*hwb
    def ratio_error(v):
        ratio=(v/target)
        return round(float(100*np.abs(ratio[:,[0,2]]/ratio[:,1:2]-1).mean()),4)
    print('R/G B/G errors neutral, old LOO, new LOO',ratio_error(neutral),ratio_error(loo),ratio_error(held))
    print(response)
    print('grey patches',fp[18:],hp[18:])
    cfg=dict(source='GFX100RF',target='X2D II 100C',response=response.tolist(),neutral_ratio_mape=ratio_error(neutral),loo_ratio_mape=ratio_error(held))
    out = Path('build') / 'calibration'
    out.mkdir(exist_ok=True, parents=True)
    (out / 'gfx100.json').write_text(json.dumps(cfg,indent=2),encoding='utf8')
    np.savetxt(out / 'paired100.csv',np.column_stack([np.arange(1,25),fp,hp]),fmt='%.9g',delimiter=',',comments='',header='patch,GFX100RF_R,GFX100RF_G,GFX100RF_B,X2DII_R,X2DII_G,X2DII_B')
    # Keep native IFDs and calibration. Remove sample identifiers and unused padding.
    h[24694:]=bytes(len(h)-24694)
    for off,n in [(908,10),(4888,14),(4904,9)]: h[off:off+n]=b'0'*n
    h[440:460]=bytes(20)
    h[920:936]=bytes(16)
    h[1460:1590]=bytes(130)
    (out / 'x2dii.bin').write_bytes(h)
