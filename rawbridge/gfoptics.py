"""GFX RAF optical corrections. All coordinates below refer to visible sensor pixels."""
import struct
import numpy as np


def read_curves(path):
    """Read the RAF's raw TIFF, not the EXIF of the embedded JPEG."""
    try:
        with path.open('rb') as f:
            f.seek(100)
            base, length = struct.unpack('>II', f.read(8))
            f.seek(base)
            data = f.read(min(length, 1024*1024))
        if data[:4] != b'II*\x00':
            return None

        def directory(offset):
            count, = struct.unpack_from('<H', data, offset)
            if count > 1024:
                raise ValueError()
            return {tag:(kind,n,pos) for tag,kind,n,pos in
                    struct.iter_unpack('<HHII', data[offset+2:offset+2+12*count])}

        root = directory(struct.unpack_from('<I', data, 4)[0])
        tags = directory(root[0xf000][2])

        def rationals(tag):
            kind,n,pos = tags[tag]
            if kind not in (5,10) or n not in (17,19,25,28,29):
                raise ValueError()
            fmt = '<ii' if kind == 10 else '<II'
            return np.array([a/b for a,b in struct.iter_unpack(fmt,data[pos:pos+8*n])])

        d,c,v = map(rationals,(0xf00b,0xf00f,0xf010))
        if (len(d),len(c),len(v)) not in ((17,25,17),(19,28,19),(19,29,19)):
            return None
        n = len(d)//2
        # Some 9-point files repeat the header after the blue coefficients.
        if not (np.allclose(d[:n+1],c[:n+1]) and np.allclose(d[:n+1],v[:n+1])):
            return None
        r = d[1:n+1]
        if d[0]<=0 or r[0]<=0 or np.min(np.diff(r))<0.001 or not .99<=r[-1]<=1.25:
            return None
        distortion = d[n+1:]/100
        red,blue = c[n+1:2*n+1],c[2*n+1:3*n+1]
        light = v[n+1:]/100
        if (np.max(abs(distortion))>.25 or max(abs(red).max(),abs(blue).max())>.01
                or light.min()<.1 or light.max()>1.2):
            return None
        return make_maps(np.r_[0,r],np.r_[1,1+distortion],np.r_[1,1+red],
                         np.r_[1,1+blue],np.r_[1,light])
    except (ArithmeticError,KeyError,ValueError,struct.error,OSError):
        return None


N = 32768


def make_maps(knots, distortion, red, blue, light):
    # Fit in squared radius: smooth at the optical axis. Monotone cubic
    # interpolation avoids ringing near steep changes in corner shading.
    x = knots**2
    r = np.linspace(0,1,N+1)
    t = r*r
    idx = (np.searchsorted(x,t,side='right')-1).clip(0,len(x)-2)
    h = np.diff(x)[idx]
    u = np.clip((t-x[idx])/h,0,1)

    def curve(y):
        slopes = np.diff(y)/np.diff(x)
        a,b = slopes[:-1],slopes[1:]
        m = np.r_[slopes[0],np.divide(2*a*b,a+b,out=np.zeros_like(a),where=a*b>0),slopes[-1]]
        return (y[idx]+(y[idx+1]-y[idx])*u*u*(3-2*u)
                +h*u*(1-u)*((1-u)*m[idx]-u*m[idx+1]))

    # RAF coefficients describe input radius. Invert to sample the source
    # on a regular output grid, with a common scale to avoid empty corners.
    factor = curve(distortion)
    dest = r/factor
    factors = np.array([factor*curve(red),factor,factor*curve(blue)])
    if np.any(np.diff(dest)<=0) or np.any(np.diff(r*factors/factor)<=0):
        raise ValueError('镜头曲线折返')
    zoom = max(1.,factors.max())
    maps = [np.interp(r/zoom,dest,f)/zoom for f in factors]
    return np.array([*maps,1/curve(light)],np.float32)


def lookup(table, r):
    f = np.minimum(r*N,N)
    i = np.minimum(f.astype(np.int32),N-1)
    return table[i]+(table[i+1]-table[i])*(f-i.astype(np.float32))


def cubic(coord,size):
    coord = np.clip(coord,0,size-1)
    i = coord.astype(np.int32)
    t = coord-i.astype(np.float32)
    a = -.5*t*(1-t)**2
    b = -.5*t*t*(1-t)
    return i,(a,1-t-2*a+b,t+a-2*b,b)


def resample(src,x,y):
    # Catmull-Rom reconstruction on a single CFA phase. Source padded
    # symmetrically by 1 before and 2 after the last sample.
    ix,wx = cubic(x,src.shape[1]-3)
    iy,wy = cubic(y,src.shape[0]-3)
    pos = iy*src.shape[1]+ix
    flat = src.ravel()
    out = np.zeros_like(x)
    for j,w in enumerate(wy):
        offset = pos+j*src.shape[1]
        row = flat[offset]*wx[0]
        for k in (1,2,3):
            row += flat[offset+k]*wx[k]
        out += w*row
    return out


def correct(pixels,black,maps):
    """Return float CFA in the original black reference, without pre-clipping."""
    height,width = pixels.shape
    cy,cx = (height-1)/2,(width-1)/2
    radius = np.hypot(cx,cy).astype(np.float32)
    result = np.empty(pixels.shape,np.float32)
    for y,x,channel in ((0,0,0),(0,1,1),(1,0,3),(1,1,2)):
        offset = np.float32(black[channel])
        src = pixels[y::2,x::2].astype(np.float32)
        src -= offset
        dx = np.arange(x,width,2,dtype=np.float32)[None,:]-cx
        dy = np.arange(y,height,2,dtype=np.float32)[:,None]-cy
        dst = result[y::2,x::2]
        def strips():
            for i in range(0,len(dst),64):
                s = slice(i,i+64)
                yield s,np.sqrt(dx*dx+dy[s]*dy[s])/radius
        for s,r in strips():
            src[s] *= lookup(maps[3],r)
        if np.all(maps[y+x]==1):
            dst[:] = src+offset
            continue
        pad = np.pad(src,((1,2),(1,2)),mode='reflect')
        for s,r in strips():
            m = lookup(maps[y+x],r)
            sx = (dx*m+(cx-x))*.5
            sy = (dy[s]*m+(cy-y))*.5
            dst[s] = resample(pad,sx,sy)+offset
    return result
