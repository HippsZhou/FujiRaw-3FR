"""Linear response matching for RAW Bridge 2.0. No rendered colour look or hue masks."""
import numpy as np

# Rows are target camera channels, columns are GFX R,G,B. This is a
# camera-to-camera fit, NOT a display or XYZ matrix. See calibration20.py.
RESPONSE = np.array([
    [ 0.489830369519, 0.106215417346,-0.020694194202],
    [-0.104002162451, 1.044248205983, 0.012264070824],
    [-0.015430199623,-0.014045916545, 1.081789870581]
], dtype=np.float64)
PATTERN = np.array([[0,1],[3,2]])
CHANNEL = np.array([[0,1],[1,2]])
UNIT = 16320.0
RANGE = 65535.0 - 256.0
KNEE = 0.88

def plan(black, white, wb, response=RESPONSE):
    """Calibrate a shot once. Compute as-shot metadata from the mapped neutral.
    A single scalar normalises the response on G, independently of the scene.
    """
    span = float(white) - np.asarray(black,dtype=np.float64)[PATTERN]
    if np.min(span) <= 0:
        raise ValueError("白电平必须高于四通道的黑电平")
    ref = (span[0,1]+span[1,0])*0.5
    wb = np.asarray(wb,dtype=np.float64)
    wb = wb/wb[1]
    # Use the neutral of the NORMALISED raw, accounting for both green offsets.
    gains = wb * [span[0,0]/ref,1,span[1,1]/ref]
    mapped = response @ (1.0/gains)
    if not np.isfinite(mapped).all() or mapped.min() <= 0:
        raise ValueError("原片白平衡超出响应标定的有效范围")
    target_wb = mapped[1]/mapped
    # The working gains cancel in the matrix; they give comparable noise
    # scales during chroma reconstruction and are not baked in a second time.
    scale = (UNIT/span * gains[CHANNEL]).astype(np.float32)
    mix = (response / gains[None,:] / mapped[1]).astype(np.float32)
    return target_wb,scale,mix

def blur5(z):
    a=(z[:,:-4]+4*z[:,1:-3]+6*z[:,2:-2]+4*z[:,3:-1]+z[:,4:])*(1/16)
    return (a[:-4]+4*a[1:-3]+6*a[2:-2]+4*a[3:-1]+a[4:])*(1/16)

def chroma(rr,gg,bb):
    # Reduce subpixel colour jitter around locally consistent chromaticity.
    # Retain the original luminance guide, and relax at chromatic boundaries.
    r,g,b = [v[2:-2,2:-2] for v in (rr,gg,bb)]
    ratio = (np.maximum(g,0)+100)/(np.maximum(blur5(gg),0)+100)
    dr = ratio * blur5(rr-gg) - (r-g)
    db = ratio * blur5(bb-gg) - (b-g)
    noise = (40 + 6*np.sqrt(np.maximum(g,0)))**2
    weight = 0.85*noise/(dr*dr+db*db+noise)
    return r+weight*dr, g, b+weight*db

def encode(red, green, blue, mix, index, pedestal=256, span=RANGE, footroom=None):
    # Maintain channel proportions throughout the upper shoulder. Do not
    # clip readings above the GFX nominal white before the matrix transform.
    out = [row[0]*red + row[1]*green + row[2]*blue for row in mix]
    peak = np.maximum(np.maximum(out[0],out[1]),out[2])
    knee,space = UNIT*KNEE, UNIT*(1-KNEE)
    shoulder = knee-space*np.expm1(-np.maximum(peak-knee,0)/space)
    value = out[index]*(shoulder/np.maximum(peak,knee))*(span/UNIT)
    # Keep small negative noise around black. Limit out-of-gamut negative
    # components to the available footroom, with slope one at black.
    value /= 1-np.minimum(value,0)*(1/(footroom or (pedestal-1)))
    return np.rint(pedestal+value)

def render(pixels, black, dest, scale, mix, reconstruct, stripe=192, *, pedestal=256, span=RANGE, footroom=None):
    if stripe < 8 or stripe%2 or pixels.shape!=(dest.shape[0],dest.shape[1]+4):
        raise ValueError("RAW 分块边界无效")
    offsets = np.asarray(black,dtype=np.float32)[PATTERN]
    clipped = 0
    # Directional interpolation reaches 2 sensor pixels. The 5-tap
    # chroma filter reaches a further 4. Crop only after both operations.
    for top in range(0, len(pixels), stripe):
        end = min(top+stripe,len(pixels))
        lo,hi = max(0,top-6),min(len(pixels),end+6)
        rows = pixels[lo:hi].astype(np.float32)
        tiles = rows.reshape(len(rows)//2,2,-1,2)
        tiles -= offsets[None,:,None,:]
        tiles *= scale[None,:,None,:]
        rows = np.pad(rows,((6+lo-top,6+end-hi),(4,4)),mode='reflect')
        for y,x in np.ndindex(2,2):
            def sample(dy,dx):
                i,j = 2+y+dy,2+x+dx
                return rows[i:i+end-top+8:2,j:j+dest.shape[1]+8:2]
            rgb = chroma(*reconstruct(sample,y,x))
            values = encode(*rgb,mix,y+x,pedestal,span,footroom)
            clipped += np.count_nonzero((values < 0) | (values > 65535))
            dest[top+y:end:2,x::2] = values.clip(0,65535)
    return clipped
