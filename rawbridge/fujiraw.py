from pathlib import Path
from . import ASSETS
import io
import math
from fractions import Fraction
import os
import queue
import re
import stat
import struct
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import uuid
import zlib

import numpy as np
import rawpy
from PIL import Image
from .filedrop17 import FileDrop
from . import classic20
from . import gfoptics
from . import x2dii
from . import sony_input

APP_NAME = "RAW Bridge"


def preference_file():
    # Keep the existing settings path across the rename.
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "FUJIRaw Bridge" / "lens.txt"


def lens_enabled():
    try:
        return preference_file().read_bytes() == b"1"
    except OSError:
        return False


def save_lens(enabled):
    p = preference_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_suffix("." + uuid.uuid4().hex)
    try:
        temp.write_bytes(b"1" if enabled else b"0")
        temp.replace(p)
    finally:
        temp.unlink(missing_ok=True)

LAYOUT = ASSETS / "layout.bin"
BACKGROUND = "#f3f5f7"
INK = "#162635"
ACCENT = "#00786d"

# Focal length and maximum aperture for XCD primes.
PRIMES = [(21, 4, "21"), (25, 2.5, "25V"), (28, 4, "28P"),
          (30, 3.5, "30"), (38, 2.5, "38V"), (45, 3.5, "45"),
          (45, 4, "45P"), (55, 2.5, "55V"), (65, 2.8, "65"),
          (75, 3.4, "75P"), (80, 1.9, "80"), (90, 3.2, "90"),
          (90, 2.5, "90V"), (120, 3.5, "120 Macro"), (135, 2.8, "135")]


def source_exif(source):
    with source.open("rb") as file:
        file.seek(84)
        offset, length = struct.unpack(">II", file.read(8))
        if not length or offset + length > source.stat().st_size:
            return {}
        file.seek(offset)
        preview = file.read(min(length, 16*1024*1024))
        try:
            with Image.open(io.BytesIO(preview)) as jpeg:
                return jpeg.getexif().get_ifd(34665) or {}
        except (OSError, ValueError, TypeError, SyntaxError, ArithmeticError, struct.error):
            # The embedded JPEG is optional. LibRaw checks the sensor data separately.
            return {}


def finite_number(value):
    # Manual lenses may encode unavailable aperture and focal length as 0/0.
    try:
        n = float(value)
    except (ValueError, TypeError, ArithmeticError):
        return None
    return n if math.isfinite(n) else None


def number(value):
    n = finite_number(value)
    return n if n is not None and 0 < n < 10000 else 0


def match_lens(exif):
    name = exif.get(42036)
    if isinstance(name, bytes):
        name = name.decode("ascii", errors="ignore")
    name = str(name or "").split("\0")[0].strip().upper()
    if name in ("UNKNOWN", "NONE", "NO LENS", "N/A", "0", "-", "MANUAL", "MANUAL LENS"):
        return None
    spec = exif.get(42034)
    low = high = aperture = 0
    if isinstance(spec, (list, tuple)) and len(spec) == 4:
        low, high, aperture, _ = map(number, spec)
    model = re.search(r"(\d+(?:\.\d+)?)(?:-(\d+(?:\.\d+)?))?MM(?:F/?(\d+(?:\.\d+)?))?", name.replace(" ", ""))
    if model:
        low = number(model[1])
        high = number(model[2]) or low
        aperture = number(model[3]) or aperture
    if not low and name and not model:
        low = high = number(exif.get(37386))
    if not low:
        return None
    if low == high == 50 and abs(aperture - 3.5) < 0.1:
        return "XCD 45P", 45, 45, 45, 4
    focal = number(exif.get(37386)) if high > low else low
    if not focal:
        return None
    if high > low:
        for start, end, speed in [(20, 35, 3.2), (35, 75, 3.5)]:
            if start <= focal <= end:
                label = "20-35E" if start == 20 else "35-75"
                return "XCD " + label, focal, start, end, speed
    mm, speed, label = min(PRIMES, key=lambda p: (abs(p[0]-focal), abs(p[1]-aperture) if aperture else 0))
    return "XCD " + label, mm, mm, mm, speed


def write_metadata(data, exif, first_gen):
    lens = match_lens(exif)
    # These offsets belong to the two bundled, fixed camera layouts.
    start, end = (898, 1018) if first_gen else (1180,1360)
    entries = {tag: (kind, count, offset) for tag, kind, count, offset
               in struct.iter_unpack("<HHII", data[start:end])}
    directory = 2304 if first_gen else 7954
    payload = 2600 if first_gen else 1180
    data[start-2:end+4] = bytes(end+6-start)
    for tag in (33434,33437,34850,34855,37380,37383,37386,41989,42034,42035,42036):
        entries.pop(tag, None)
    def rational(tag, value, offset, signed=False):
        n = finite_number(value)
        if n is None or (not signed and n <= 0):
            return
        ratio = Fraction(n).limit_denominator(1000000)
        if signed and not -(2**31) <= ratio.numerator < 2**31:
            return
        if not signed and not 0 < ratio.numerator < 2**32:
            return
        struct.pack_into("<ii" if signed else "<II",data,offset,ratio.numerator,ratio.denominator)
        entries[tag] = (10 if signed else 5,1,offset)
    rational(33434,exif.get(33434),payload+32)
    rational(33437,exif.get(33437),payload+40)
    rational(37380,exif.get(37380),payload+48,True)
    for tag in (34855,34850,37383):
        value = finite_number(exif.get(tag))
        if value is not None and value.is_integer() and 0 <= value <= 65535:
            if tag != 34855 or value > 0:
                entries[tag] = (3,1,int(value))
    date = str(exif.get(36867,"")).strip(chr(0)).encode("ascii","ignore")
    if len(date)==19:
        offset = entries[36867][2]
        data[offset:offset+19] = date
    else:
        entries.pop(36867, None)
    if not first_gen:
        data[1450:1470] = bytes(20)
    if lens:
        label, focal, low, high, speed = lens
        for i, value in enumerate((low, high, speed, speed)):
            struct.pack_into("<II", data, payload+8*i, round(value*100), 100)
        entries[42034] = (5,4,payload)
        for tag, offset, value in ((42035,payload+64,"Hasselblad"),(42036,payload+80,label)):
            text = value.encode("ascii")+bytes(1)
            data[offset:offset+len(text)] = text
            entries[tag] = (2,len(text),offset)
        rational(37386,focal,payload+56)
        entries[41989] = (3,1,round(focal*0.79))
    if directory+6+12*len(entries) > (2600 if first_gen else 8192):
        raise ValueError("EXIF 目录空间不足")
    struct.pack_into("<H", data, directory, len(entries))
    for index, tag in enumerate(sorted(entries)):
        struct.pack_into("<HHII", data, directory+2+12*index, tag, *entries[tag])
    struct.pack_into("<I", data, directory+2+12*len(entries), 0)
    root_count = struct.unpack_from("<H", data, 8)[0]
    for pos in range(10, 10+12*root_count, 12):
        tag = struct.unpack_from("<H", data, pos)[0]
        if tag == 306 and len(date)==19:
            offset = struct.unpack_from("<I", data, pos+8)[0]
            data[offset:offset+19] = date
        if tag == 34665:
            struct.pack_into("<I", data, pos+8, directory)
            break
    return lens[0] if lens else "无镜头信息"


def embed_previews(data, rgb):
    image = Image.fromarray(rgb).resize((4136, 3100), Image.Resampling.LANCZOS)
    for offset, end, count in [(8192, 1928192, 162), (1928192, 2436608, 1152)]:
        if offset == 1928192:
            image = image.resize((2048, 1536), Image.Resampling.LANCZOS)
        for quality in [88, 76, 58, 40, 23, 10, 3]:
            stream = io.BytesIO()
            image.save(stream, "JPEG", quality=quality, subsampling=2)
            jpeg = stream.getvalue()
            if len(jpeg) <= end - offset:
                data[offset:offset+len(jpeg)] = jpeg
                struct.pack_into("<I", data, count, len(jpeg))
                break
        else:
            raise ValueError("预览图超出容器容量")


# Linear camera-space fit from the paired GFX 50R / X1D chart.
MATRIX = np.array([[0.56859868, 0.05277659, -0.00273891],
                   [0.00466102, 0.95822021, 0.05386099],
                   [0.04490798, -0.06835521, 1.11382914]])


def directional_colors(sample, y, x):
    native = sample(0, 0)
    # Compare like-colour sites two pixels apart. In low contrast regions
    # the soft threshold keeps the weights close to uniform.
    floor = 32 + 3*np.sqrt(np.maximum(native, 0))

    def pair(dy, dx):
        left, right = sample(-dy, -dx), sample(dy, dx)
        dl = np.abs(native - sample(-2*dy, -2*dx))
        dr = np.abs(native - sample(2*dy, 2*dx))
        contrast = np.abs(left-right)
        # When both adjacent samples agree, avoid steering on distant
        # detail alone. Otherwise favour the side continuous with this site.
        certainty = contrast/(contrast+floor)
        bias = certainty*(dr-dl)/(dl+dr+2*floor)
        value = (left+right + bias*(left-right))*0.5
        cost = floor + contrast + (dl+dr)*0.5
        return value, cost

    def blend(first, second):
        a, cost_a = first
        b, cost_b = second
        weight = cost_b**2/(cost_a**2 + cost_b**2)
        return b + weight*(a-b)

    horizontal = pair(0, 1)
    vertical = pair(1, 0)
    if y != x:
        red, blue = (horizontal[0], vertical[0]) if y == 0 else (vertical[0], horizontal[0])
        return red, native, blue
    green = blend(horizontal, vertical)
    opposite = blend(pair(1, 1), pair(1, -1))
    return (native, green, opposite) if y == 0 else (opposite, green, native)


# Paired GFX / X1D chart fit. Rows are R, G, B, sqrt(RG), sqrt(GB), sqrt(BR).
# The coefficients include conversion from Fuji counts to X1D counts.
ROOT_FIT = np.array([
    [1.84457966, -0.42913257, -0.16795996],
    [-0.00877098, 4.95065492, -0.11626133],
    [-0.07200813, 0.01536677, 5.23873465],
    [1.02324347, -0.09826243, 0.17580563],
    [0.14719485, 0.10196513, -0.09114978],
    [-0.22231076, 0.02252035, 0.00105607]], dtype=np.float32)
def anchor_weights(gains):
    # Map the camera's own neutral to exactly the direct 14-to-16 bit
    # conversion, in both branches of the shadow / chroma blend.
    white = 1/gains
    terms = np.r_[white, np.sqrt(white*white[[1,2,0]])]
    fitted = terms @ ROOT_FIT
    fallback = MATRIX @ white
    if min(fitted) <= 0 or min(fallback) <= 0:
        raise ValueError("白平衡超出校准范围，请使用第一版直转")
    return ((ROOT_FIT*(4*white/fitted)).astype(np.float32),
            (MATRIX*(4*white/fallback)[:,None]).astype(np.float32))


def reference_sample(red, green, blue, channel, anchor=None):
    r, g, b = [np.maximum(v, 0) for v in (red, green, blue)]
    terms = (red, green, blue, np.sqrt(r*g), np.sqrt(g*b), np.sqrt(b*r))
    # A convex fallback avoids unstable cross terms in deep shadows and
    # extreme chroma outside the reference chart.
    total = r+g+b
    trust = np.clip((total-24)/180, 0, 1)
    trust *= np.clip((np.minimum(np.minimum(r,g),b)/np.maximum(total,1)-0.015)/0.055,0,1)
    mapped = []
    root, matrix = anchor if anchor is not None else (ROOT_FIT, MATRIX)
    for weights, linear in zip(root.T, matrix):
        fit = sum(w*v for w,v in zip(weights, terms))
        base = sum(float(w)*v for w,v in zip(linear, terms[:3]))
        if anchor is None:
            base *= 4.78
        mapped.append(base + trust*(fit-base))
    # Shared, monotone shoulder, with unit slope at the knee.
    peak = np.maximum(np.maximum(mapped[0],mapped[1]),mapped[2])
    knee = 56000 if anchor is not None else 42000
    headroom = 65279-knee
    excess = np.maximum(peak-knee,0)
    gain = (knee-headroom*np.expm1(-excess/headroom))/np.maximum(peak,knee)
    return mapped[channel]*gain


def calibrated_plane(pixels, black, dest, adaptive=True, reference=False, anchor=None):
    # Use the native sample for each photosite and interpolate only the
    # other two channels. Overlap stripes by two rows to avoid seams.
    offsets = np.asarray(black, dtype=np.float32)[[[0, 1], [3, 2]]]
    scale = (65535 - 256) / ((16383-min(black))*MATRIX.clip(min=0).sum(axis=1).max())
    clipped = 0
    for top in range(0, len(pixels), 256):
        end = min(top+256, len(pixels))
        start, stop = max(0, top-2), min(len(pixels), end+2)
        rows = pixels[start:stop].astype(np.float32)
        rows.reshape(len(rows)//2, 2, -1, 2)[:] -= offsets[None,:,None,:]
        if start == 0:
            rows = np.pad(rows, ((2,0),(0,0)), mode="reflect")
        if stop == len(pixels):
            rows = np.pad(rows, ((0,2),(0,0)), mode="reflect")
        for y,x in np.ndindex(2,2):
            def sample(dy, dx):
                return rows[2+y+dy:2+y+dy+end-top:2, 2+x+dx:pixels.shape[1]-2+x+dx:2]
            native = sample(0,0)
            if adaptive:
                red, green, blue = directional_colors(sample, y, x)
            else:
                horizontal = (sample(0,-1)+sample(0,1))*0.5
                vertical = (sample(-1,0)+sample(1,0))*0.5
                if y == x:
                    opposite = (sample(-1,-1)+sample(-1,1)+sample(1,-1)+sample(1,1))*0.25
                    red, blue = (native, opposite) if y == 0 else (opposite, native)
                    green = (horizontal+vertical)*0.5
                else:
                    red, blue = (horizontal, vertical) if y == 0 else (vertical, horizontal)
                    green = native
            if reference:
                signal = reference_sample(red, green, blue, y+x, anchor)
            else:
                r,g,b = MATRIX[y+x].astype(np.float32)
                signal = (r*red + g*green + b*blue)*float(scale)
            values = np.rint(signal + 256)
            clipped += np.count_nonzero((values < 0) | (values > 65535))
            dest[top+y:end:2, x::2] = values.clip(0,65535)
    return clipped


BLUE_HUE = 125
BLUE_EV = 0.23


def smooth(low, high, value):
    u = np.clip((value-low)/(high-low), 0, 1)
    return u*u*(3-2*u)


def tile_guide(rows, y, x):
    # Center all four CFA phases on the same half-pixel. Even/odd taps
    # of the order-9 binomial have equal sums and first moments.
    def taps(a, phase):
        if phase:
            a = a[::-1]
        v = (a[:-4] + 36*a[1:-3] + 126*a[2:-2] + 84*a[3:-1] + 9*a[4:]) / 256
        return v[::-1] if phase else v
    return taps(taps(rows[y::2, x::2].T, x).T, y)


def sky_amount(sat, slope, g, peak, contrast):
    # Concentrate extra chroma on pale to mid blues. The floor and upper
    # taper spare near-white clouds, violet, cyan and dense blue pigment.
    amount = smooth(0.08,0.20,sat)*(1-smooth(0.22,0.44,sat))
    amount *= smooth(0.11,0.44,slope)*(1-smooth(0.88,1.32,slope))
    amount *= smooth(150,850,g)*(1-smooth(6600,11700,peak))
    amount *= 1-smooth(0.18,0.55,contrast)
    return amount


def blue_plane(pixels, black, dest, wb, hue, ev, stripe=256, diamond=False):
    # Classify in the shot's WB space. Only the gain field is low-pass
    # filtered. Each output photosite still carries its own Fuji sample.
    offsets = np.asarray(black, dtype=np.float32)[[[0,1],[3,2]]]
    clipped = 0
    for top in range(0, len(pixels), stripe):
        end = min(len(pixels), top+stripe)
        lo, hi = max(0, top-4), min(len(pixels), end+4)
        rows = pixels[lo:hi].astype(np.float32)
        rows.reshape(len(rows)//2, 2, -1, 2)[:] -= offsets[None,:,None,:]
        rows = np.pad(rows, ((4+lo-top,4+end-hi),(2,2)), mode="reflect")
        native = [rows[4+y:-4:2,4+x:-4:2] for y,x in np.ndindex(2,2)]
        r = tile_guide(rows,0,0)*wb[0]
        g = (tile_guide(rows,0,1)+tile_guide(rows,1,0))*0.5
        b = tile_guide(rows,1,1)*wb[2]
        excess = np.maximum(b-g, 0)
        sat = excess/np.maximum(b, 1)
        slope = (g-r)/np.maximum(excess, 1)
        # On the paired chart the sky / deep blue / cyan slopes were
        # 0.82 / 0.33 / 1.48. Fade towards cyan, violet and neutral.
        w = smooth(-0.16,0.27,slope)*(1-smooth(0.84,1.40,slope))
        w *= smooth(0.055,0.23,sat)*smooth(50,280,b)
        w *= smooth(10,55,excess)
        # Avoid coloring sharp transitions or clipped/near-white areas.
        contrast = np.abs(native[1]-native[2])/np.maximum(g, 120)
        w *= 1-smooth(0.22,0.70,contrast)
        peak = np.maximum(np.maximum(native[0],native[1]),np.maximum(native[2],native[3]))
        w *= 1-smooth(8200,15000,np.maximum(peak,b))
        deep = smooth(0.235,0.47,sat)
        strength = w*(hue/100)*np.minimum(1,sat/0.23)
        # A small rise in R/G moves sky away from cyan. A separate B/G
        # component keeps saturated blue responsive near the gamut edge.
        light = np.exp2(w*ev)
        rg = light*(1+strength*(0.039+0.048*deep))
        bg = light*(1+strength*(0.004+0.024*deep))
        if diamond:
            a = sky_amount(sat,slope,g,np.maximum(peak,b),contrast)
            # Separate B/G and R/G slightly. A common gain compensates for
            # the fall in rendered luminance from increasing B/G alone.
            # Both greens retain the same gain across each Bayer cell.
            compensate = 1+0.073*a
            rg *= compensate*(1-0.012*a)
            light *= compensate
            bg *= compensate*(1+0.066*a)
        for (y,x),signal,scale in zip(np.ndindex(2,2),native,(rg,light,light,bg)):
            value = np.rint(256+4*(signal+np.maximum(signal,0)*(scale-1)))
            clipped += np.count_nonzero((value < 0) | (value > 65535))
            dest[top+y:end:2,x::2] = value.clip(0,65535)
    return clipped


MODES = {
    "classic": "v2.0   经典色彩 · X1D 双机标定（默认）",
    "classicii": "v2.0   经典色彩 · X1D II 兼容输出",
    "direct": "第一版直转 · 保留原片白平衡与线性曝光",
    "diamond": f"v1.8   钻石蓝    ·    去青 {BLUE_HUE}%    提亮 +{BLUE_EV:.2f} EV",
    "blue": f"v1.7   蓝色校正    ·    去青 {BLUE_HUE}%    提亮 +{BLUE_EV:.2f} EV",
    "neutral": "v1.5   中性校准 · 按本张白平衡匹配第一版灰阶（实验）",
    "studio": "v1.4   X1D 一代 · 影棚色卡匹配",
    "ii": "v1.4   X1D II · 影棚色卡匹配",
    "edge": "v1.3   色卡校准 + 边缘自适应插值",
    "bilinear": "v1.2   色卡校准 + 双线性插值",
}


CAMERAS = {b"GFX50R":"GFX 50R", b"GFX50S":"GFX 50S", b"GFX50SII":"GFX 50S II"}

CAMERAS.update({b"GFX100":"GFX 100", b"GFX100S":"GFX 100S",
                b"GFX100II":"GFX 100 II", b"GFX100SII":"GFX 100S II", b"GFX100RF":"GFX 100RF"})
LARGE_MODELS = frozenset(name for name in CAMERAS.values() if name.startswith("GFX 100"))

SONY_MODELS = frozenset(sony_input.MODELS.values())
AUTO_MODELS = LARGE_MODELS | SONY_MODELS
RAW_TYPES = {".raf",".arw"}

def check_input(source):
    if source.suffix.casefold()==".arw":
        return sony_input.check_arw(source)
    return check_raf(source)

def check_raf(source):
    with source.open("rb") as file:
        header = file.read(60)
    if len(header)<60:
        raise ValueError("RAF 文件头不完整，请确认已下载完整原片")
    if not header.startswith(b"FUJIFILMCCD-RAW"):
        raise ValueError("文件头不是富士 RAF，请核对原片")
    name = header[28:60].partition(b"\0")[0].strip()
    model = re.sub(rb"[\s_-]+",b"",name.upper())
    if model not in CAMERAS:
        label = name.decode("ascii","replace") or "空白"
        raise ValueError(f"未支持的机型标识「{label}」")
    return CAMERAS[model]


def import_reason(error):
    if isinstance(error, FileNotFoundError):
        return "文件不存在，请检查路径或存储卡"
    if isinstance(error, PermissionError):
        return "无法读取，请检查访问权限或文件占用"
    if isinstance(error, OSError):
        return f"读取失败 · {error.strerror or str(error)}"
    return str(error)


def collect_import(paths):
    """Collect before changing UI state. Only inspect direct children of explicit folders."""
    if isinstance(paths,(str,os.PathLike)):
        paths=(paths,)
    batch, issues = {}, []
    def add(path):
        if path in batch:
            issues.append((path,"重复文件"))
            return
        try:
            suffix=path.suffix.casefold()
            if suffix==".3fr":
                raise ValueError("3FR 已是输出格式，请用 Phocus 打开")
            if suffix not in RAW_TYPES:
                raise ValueError(f"请选择 RAF 或 ARW 原片，当前为 {suffix.upper() or '无扩展名文件'}")
            info=path.stat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("请选择本地 RAF 或 ARW 文件")
            batch[path]=(check_input(path),info.st_size)
        except (ValueError,OSError) as e:
            issues.append((path,import_reason(e)))

    for name in paths:
        path=Path(name).absolute()
        try:
            if stat.S_ISDIR(path.stat().st_mode):
                raws=sorted((p for p in path.iterdir() if p.suffix.casefold() in RAW_TYPES),
                            key=lambda p:p.name.casefold())
                if not raws:
                    issues.append((path,"文件夹本层无 RAF 或 ARW，请拖入原片所在文件夹"))
                for p in raws:
                    add(p)
            else:
                add(path)
        except (ValueError,OSError) as e:
            issues.append((path,import_reason(e)))
    return batch,issues


def verify_lens(path, expected, head_size=8192):
    # Independently read the exported TIFF/Exif lens fields from disk.
    with path.open('rb') as stream:
        data = stream.read(head_size)
    def directory(offset):
        n = struct.unpack_from("<H",data,offset)[0]
        return {tag:(kind,count,ptr) for tag,kind,count,ptr in
                struct.iter_unpack("<HHII",data[offset+2:offset+2+12*n])}
    exif = directory(directory(8)[34665][2])
    if not expected:
        if any(key in exif for key in (37386,41989,42034,42035,42036)):
            raise ValueError("无镜头照片存在残留镜头信息")
        return
    label, focal, low, high, speed = expected
    def ascii_tag(key):
        _,length,pos=exif[key]
        return data[pos:pos+length].rstrip(b"\0").decode('ascii')
    def values(key):
        _,length,pos=exif[key]
        return tuple(n/d if d else None for n,d in struct.iter_unpack('<II',data[pos:pos+length*8]))
    if (ascii_tag(42036)!=label or ascii_tag(42035)!="Hasselblad"
            or values(42034)!=(low,high,speed,speed)
            or not math.isclose(values(37386)[0],focal,abs_tol=0.0001)):
        raise ValueError("镜头信息回读不一致")


def convert(source, folder, profile="classic", hue=BLUE_HUE, ev=BLUE_EV, optics=False):
    if profile not in MODES:
        raise ValueError("未知处理模式")
    blue_mode = profile in ("blue","diamond")
    classic = profile in ("classic","classicii")
    if blue_mode and not (0 <= hue <= 160 and 0 <= ev <= 0.35):
        raise ValueError("蓝色校正参数超出范围")
    calibrated = not (blue_mode or classic) and profile != "direct"
    adaptive = profile != "bilinear"
    reference = profile in ("studio","ii","neutral")
    first_gen = profile in ("studio","classic")
    if source.suffix.casefold()==".arw":
        return x2dii.convert(source, folder, optics, None, None, directional_colors,
                             verify_lens, sony=True)
    camera = check_raf(source)
    if camera in LARGE_MODELS:
        exif = source_exif(source)
        lens = match_lens(exif)
        if camera == "GFX 100RF":
            # Fixed 35 mm lens. The native EXIF often omits LensModel.
            lens = ("XCD 38V", 38, 38, 38, 2.5)
        return x2dii.convert(source, folder, optics, exif, lens,
                             directional_colors, verify_lens)
    layout = LAYOUT.with_name("x1d.bin") if first_gen else LAYOUT
    data = bytearray(zlib.decompress(layout.read_bytes()))
    exif = source_exif(source)
    lens_label = write_metadata(data, exif, first_gen)
    maps = None
    if optics and classic:
        if match_lens(exif):
            maps = gfoptics.read_curves(source)
            lens_label += " · 已矫正" if maps is not None else " · 未矫正（参数缺失或无效）"
        else:
            lens_label += " · 未矫正"
    if first_gen:
        # The X1D container's fixed copyright field belongs to the template.
        data[467:482] = bytes(15)
    raw_offset = 4673536 if first_gen else 2436608
    plane = np.ndarray((6304, 8384), "<u2", data, raw_offset)
    with source.open("rb") as file, rawpy.imread(file) as raw:
        pixels = raw.raw_image_visible
        if (pixels.shape != (6208, 8280) or raw.color_desc != b"RGBG"
                or raw.raw_pattern.tolist() != [[0, 1], [3, 2]]):
            raise ValueError("未验证的传感器尺寸或颜色排列")
        gains = np.array(raw.camera_whitebalance[:3])
        if gains.size != 3 or not np.all(np.isfinite(gains)) or np.any(gains <= 0):
            raise ValueError(f"相机白平衡无效，RGB 增益为 {gains.tolist()}")
        black_levels = raw.black_level_per_channel
        white_level = raw.white_level
        # GFX 50R offsets vary by shot. The nominal white level is lower
        # than the storage ceiling, so valid highlights can exceed it.
        if not 0 < white_level <= 16383:
            raise ValueError(f"14 位 RAW 白电平异常，读取值为 {white_level}")
        if len(black_levels) != 4 or not all(0 <= level < white_level for level in black_levels):
            raise ValueError(f"黑电平 {black_levels} 与白电平 {white_level} 不匹配")
        peak = int(pixels.max())
        if peak > 16383:
            raise ValueError(f"像素峰值 {peak} 超出 14 位上限 16383")
        gains /= gains[1]
        anchor = anchor_weights(gains) if profile == "neutral" else None
        if classic:
            gains,scale,mix = classic20.plan(black_levels, white_level, gains)
        elif calibrated and anchor is None:
            white = 1/gains
            neutral = MATRIX @ white
            if reference:
                cross = np.sqrt(white*white[[1,2,0]])
                neutral = np.r_[white,cross] @ ROOT_FIT
                neutral /= [0.97044960, 1, 0.95947724]
            if not np.all(np.isfinite(neutral)) or min(neutral) <= 0:
                raise ValueError("白平衡超出校准范围，请切换原始模式")
            gains = neutral[1]/neutral
        for index, gain in enumerate(gains):
            struct.pack_into("<II", data, (569 if first_gen else 780) + index*8, 65536, round(gain*65536))
        uid = uuid.uuid4().hex.upper().encode("ascii")
        short_id, full_id = (593,1066) if first_gen else (804,1416)
        data[short_id:short_id+16] = uid[16:]
        data[full_id:full_id+32] = uid
        orientation = {0:1, 3:3, 5:8, 6:6}.get(raw.sizes.flip, 1)
        struct.pack_into("<H", data, 126, orientation)
        clipped = 0
        if classic:
            if maps is not None:
                pixels = gfoptics.correct(pixels,black_levels,maps)
            clipped = classic20.render(pixels, black_levels, plane[96:,48:8324],
                                       scale, mix, directional_colors)
            del pixels
        elif blue_mode and (hue or ev):
            clipped = blue_plane(pixels, black_levels, plane[96:,48:8324], gains, hue, ev,
                                 diamond=profile == "diamond")
        elif calibrated:
            clipped = calibrated_plane(pixels, black_levels, plane[96:,48:8324], adaptive, reference, anchor)
        else:
            for y, x in np.ndindex(2, 2):
                black = black_levels[raw.raw_pattern[y, x]]
                values = (pixels[y::2, 2+x:8278:2].astype(np.int32) - black)*4 + 256
                clipped += np.count_nonzero((values < 0) | (values > 65535))
                plane[96+y::2, 48+x:8324:2] = values.clip(0, 65535)
        plane[96:, 8324:8326] = plane[96:, 8322:8324]
    folder.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        temp = Path(tmp) / "verify.3FR"
        temp.write_bytes(data)
        with temp.open("rb") as file, rawpy.imread(file) as check:
            if not np.array_equal(check.raw_image, plane):
                raise ValueError("RAW 像素回读失败")
            if not np.allclose(check.camera_whitebalance[:3], gains, atol=0.00002):
                raise ValueError("白平衡回读失败")
            preview = check.postprocess(half_size=True, use_camera_wb=True, user_flip=0,
                                        adjust_maximum_thr=0, no_auto_bright=True)
            crop = preview[2:3102, 1:4137]
            if first_gen:
                image = Image.fromarray(crop).resize((1440,1080), Image.Resampling.LANCZOS)
                data[7680:4673280] = image.tobytes()
            else:
                embed_previews(data, crop)
        with temp.open("r+b") as file:
            file.write(data[:raw_offset])
        verify_lens(temp, match_lens(exif))
        mode = "_X1D_CAL" if calibrated else "_X1D"
        if classic:
            mode = "_X1D_CLASSIC" if first_gen else "_X1DII_CLASSIC"
        elif profile == "diamond":
            mode = "_X1D_DIAMOND"
        elif profile == "blue":
            mode = "_X1D_BLUE"
        elif profile == "neutral":
            mode = "_X1D_NEUTRAL"
        elif reference:
            mode = "_X1D_REF14" if first_gen else "_X1DII_REF14"
        elif calibrated and adaptive:
            mode += "_EDGE"
        if maps is not None:
            mode += "_LC"
        for n in range(10000):
            suffix = f"_{n}" if n else ""
            target = folder / f"{source.stem}{mode}{suffix}.3FR"
            try:
                temp.rename(target)  # Windows refuses to replace existing files.
                return target, clipped, lens_label
            except FileExistsError:
                continue
        raise FileExistsError("同名文件过多")


UI_MODES = {"classic": "X1D（推荐）", "classicii": "X1DII"}


class Window:
    def __init__(self, root):
        self.root = root
        root.title(f"{APP_NAME} by HippsZ · BETA V3.2")
        root.iconbitmap(default=str(LAYOUT.with_name("FUJI-Uniform.ico")))
        scale = max(1.0,root.winfo_fpixels("1i")/96)
        root.geometry(f"{min(int(880*scale),root.winfo_screenwidth()-60)}x"
                      f"{min(int(555*scale),root.winfo_screenheight()-105)}")
        root.minsize(740, 475)
        root.configure(bg=BACKGROUND)
        root.option_add("*Font", "{Microsoft YaHei UI} 10")
        self.files = {}
        self.events = queue.Queue()
        self.busy = False
        self.stop = threading.Event()
        self.folder = tk.StringVar()
        self.custom_folder = False
        self.status = tk.StringVar(value="共 0 张")
        header = tk.Frame(root, bg=INK, padx=24, pady=18)
        header.pack(fill="x")
        tk.Label(header, text=APP_NAME, bg=INK, fg="white", font=("Segoe UI",19,"bold")).pack(side="left")
        tk.Label(header, text="by HippsZ", bg=INK, fg="#91ded1", font=("Segoe UI",10)).pack(side="left", padx=(8,0), pady=(10,0))
        self.sony_note = tk.Label(root,text="导入PHOCUS后先关闭“调整”中的“镜头校准”",
                                  anchor="w",bg=BACKGROUND,fg=ACCENT)
        body = tk.Frame(root, bg=BACKGROUND, padx=22, pady=12)
        self.body = body
        body.pack(fill="both", expand=True)

        def row():
            frame = tk.Frame(body, bg=BACKGROUND)
            frame.pack(fill="x", pady=5)
            return frame

        def button(parent, title, action, primary=False):
            return tk.Button(parent, text=title, command=action, bg=ACCENT if primary else "white",
                             fg="white" if primary else INK, relief="flat", padx=13, pady=5, cursor="hand2")

        tools = row()
        self.add = button(tools, "导入文件…", self.choose, True)
        self.add.pack(side="left")
        self.clear = button(tools, "清空列表", self.reset)
        self.clear.pack(side="left", padx=8)
        self.issues = []
        self.issue_button = tk.Button(tools,text="查看原因",command=self.show_issues,
                                      bg="white",fg=ACCENT,relief="flat",cursor="hand2")
        self.status_label = tk.Label(tools,textvariable=self.status,bg=BACKGROUND,fg=ACCENT,justify="right")
        self.status_label.pack(side="right",fill="x",expand=True)
        self.status_label.bind("<Configure>",lambda e:self.status_label.configure(wraplength=max(80,e.width-8)))
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", rowheight=int(30*scale), font=("Microsoft YaHei UI", 9), foreground=INK, borderwidth=0)
        style.configure("Treeview.Heading", background="#e3e9ed", relief="flat", font=("Microsoft YaHei UI",9))
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#e1e6eb", borderwidth=0)
        area = tk.Frame(body)
        area.pack(fill="both", expand=True, pady=8)
        self.table = ttk.Treeview(area, columns=("file","model","size","state"), show="headings", height=5)
        for key, title, width in [("file","源文件",180),("model","机型",125),("size","大小",95),("state","处理结果",360)]:
            self.table.heading(key,text=title,anchor="w")
            self.table.column(key,width=width,minwidth=60,stretch=key not in ("size","model"))
        bar = ttk.Scrollbar(area,command=self.table.yview)
        bar.pack(side="right",fill="y")
        self.table.configure(yscrollcommand=bar.set)
        self.table.pack(fill="both",expand=True)
        self.table.bind("<Double-1>", self.details)
        modes = row()
        self.mode_title = tk.Label(modes,bg=BACKGROUND,fg=INK)
        self.mode_title.pack(side="left")
        self.small_mode = 0
        self.large_only = False
        self.mode_pending = True
        self.mode = ttk.Combobox(modes)
        self.update_modes(())
        self.mode.pack(side="left",fill="x",expand=True,ipady=3)
        self.optics = tk.BooleanVar(value=lens_enabled())
        self.optics_button = tk.Checkbutton(modes,text="镜头矫正（需内嵌镜头信息）",
            variable=self.optics,command=self.remember_optics,bg=BACKGROUND,fg=INK,
            activebackground=BACKGROUND,activeforeground=ACCENT,cursor="hand2")
        self.optics_button.pack(side="right",padx=(12,0))
        path = row()
        tk.Label(path,text="保存到  ",bg=BACKGROUND,fg=INK).pack(side="left")
        self.entry = ttk.Entry(path,textvariable=self.folder,state="readonly")
        self.entry.pack(side="left",fill="x",expand=True,ipady=4)
        self.browse = button(path,"选择目录",self.select_folder)
        self.browse.pack(side="left",padx=(8,0))
        self.progress = ttk.Progressbar(body)
        self.progress.pack(fill="x", pady=8)
        actions = row()
        self.start = button(actions,"开始转换",self.run,True)
        self.start.pack(side="right")
        self.cancel = button(actions,"处理完当前文件后停止",self.stop.set)
        self.cancel.pack(side="right",padx=8)
        self.cancel.config(state="disabled")
        button(actions,"打开输出目录",self.open_folder).pack(side="left")
        try:
            self.drop = FileDrop(root,self.import_files)
        except OSError:
            self.drop = None
            self.status.set("拖放不可用")
        root.protocol("WM_DELETE_WINDOW", self.close)

    def update_modes(self, models):
        if not self.mode_pending and not self.large_only:
            self.small_mode = max(0, self.mode.current())
        models = set(models)
        kinds = {model in AUTO_MODELS for model in models}
        if hasattr(self, 'sony_note'):
            if models & SONY_MODELS:
                self.sony_note.pack(side="bottom",before=self.body,fill="x",padx=22,pady=(0,8))
            else:
                self.sony_note.pack_forget()
        self.mode_pending = not kinds
        self.large_only = kinds == {True}
        if self.mode_pending:
            self.mode_title.config(text="处理模式  ")
            self.mode.config(values=("待定",), state="disabled")
            self.mode.current(0)
        elif self.large_only:
            title="Sony α" if models <= SONY_MODELS else ("GFX 100 系列" if models <= LARGE_MODELS else "处理模式")
            self.mode_title.config(text=title+"  ")
            self.mode.config(values=("X2D II（自动）",), state="disabled")
            self.mode.current(0)
        else:
            self.mode_title.config(text="GFX 50 系列  ")
            self.mode.config(values=tuple(UI_MODES.values()), state="readonly")
            self.mode.current(self.small_mode)

    def remember_optics(self):
        try:
            save_lens(self.optics.get())
        except OSError:
            self.status.set("设置仅本次生效，无法写入本机偏好")

    def close(self):
        if self.busy:
            self.stop.set()
            self.status.set("正在完成当前文件，完成后可关闭")
        else:
            if self.drop:
                self.drop.close()
            self.root.destroy()

    def details(self, event):
        key = self.table.identify_row(event.y)
        if key:
            messagebox.showinfo("文件详情",str(self.files[key])+"\n"+self.table.set(key,"state"))

    def choose(self):
        if not self.busy:
            self.import_files(filedialog.askopenfilenames(
                parent=self.root, title="导入 RAW 文件", filetypes=[("相机 RAW",("*.RAF","*.ARW")),("富士 RAF","*.RAF"),("索尼 ARW","*.ARW")]))

    def show_issues(self):
        if not self.issues:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title(f"导入详情 · {APP_NAME} BETA V3.2")
        dialog.transient(self.root)
        dialog.geometry("700x340")
        bar=ttk.Scrollbar(dialog)
        bar.pack(side="right",fill="y")
        text=tk.Text(dialog,wrap="word",padx=16,pady=12,relief="flat",yscrollcommand=bar.set)
        text.pack(fill="both",expand=True)
        bar.config(command=text.yview)
        for path,reason in self.issues:
            text.insert("end",f"{path}\n{reason}\n\n")
        text.config(state="disabled")

    def set_issues(self,issues):
        self.issues=issues
        self.issue_button.pack_forget()
        if issues:
            self.issue_button.pack(side="right",before=self.status_label,padx=(6,0))

    def import_files(self, paths):
        if self.busy or not paths:
            return
        batch,issues=collect_import(paths)
        if not batch:
            self.set_issues(issues)
            self.status.set(issues[0][1] if issues else "请选择 RAF 或 ARW 原片")
            return
        self.reset()
        self.set_issues(issues)
        if not self.custom_folder:
            self.folder.set(str(next(iter(batch)).parent / "3FR"))
        self.update_modes(model for model, size in batch.values())
        for path, (model, size) in batch.items():
            key = self.table.insert("", "end", values=(path.name,model,f"{size/1048576:.1f} MiB","X2D II · 等待转换" if model in AUTO_MODELS else "等待转换"))
            self.files[key] = path
        self.table.yview_moveto(0)
        skipped = len(issues)
        self.status.set(f"共 {len(batch)} 张" + (f"  ·  跳过 {skipped} 项" if skipped else ""))

    def reset(self):
        if self.busy:
            return
        self.table.delete(*self.table.get_children())
        self.files.clear()
        self.set_issues([])
        self.update_modes(())
        self.status.set("已清空")
        self.progress["value"] = 0

    def select_folder(self):
        folder = filedialog.askdirectory()
        if folder:
            self.custom_folder = True
            self.folder.set(folder)

    def open_folder(self):
        try:
            if self.folder.get() and Path(self.folder.get()).is_dir():
                os.startfile(self.folder.get())
            else:
                self.status.set("请先选择目录或完成转换")
        except OSError as error:
            messagebox.showerror("目录打开失败",str(error))

    def run(self):
        if not self.files:
            self.choose()
        if not self.files:
            return
        self.busy = True
        if self.drop:
            self.drop.enable(False)
        self.stop.clear()
        self.progress.configure(maximum=len(self.files),value=0)
        for widget in (self.start,self.clear,self.add,self.browse,self.mode,self.optics_button):
            widget.config(state="disabled")
        self.cancel.config(state="normal")
        for key in self.files:
            self.table.set(key,"state","等待转换")
        args = (list(self.files.items()), Path(self.folder.get()), tuple(UI_MODES)[self.mode.current()],self.optics.get())
        threading.Thread(target=self.worker,args=args,daemon=True).start()
        self.poll()

    def worker(self, items, folder, mode, optics):
        success = failed = 0
        for key, source in items:
            if self.stop.is_set():
                break
            self.events.put((key,"正在转换…",success+failed))
            try:
                output, clipped, label = convert(source, folder, mode, optics=optics)
                success += 1
                result = label + "  ·  已校验  " + output.name
                if clipped:
                    result += f"（{clipped} 个采样值超出范围）"
            except Exception as error:
                failed += 1
                result = "失败  " + (str(error) or type(error).__name__)
            self.events.put((key,result,success+failed))
        self.events.put((None,f"成功 {success}   失败 {failed}   未处理 {len(items)-success-failed}",success+failed))

    def poll(self):
        while not self.events.empty():
            key, state, done = self.events.get()
            self.progress["value"] = done
            if key is None:
                self.status.set(state)
                self.busy = False
                if self.drop:
                    self.drop.enable(True)
                self.cancel.config(state="disabled")
                self.mode.config(state="disabled" if self.large_only else "readonly")
                for widget in (self.start,self.clear,self.add,self.browse,self.optics_button):
                    widget.config(state="normal")
                return
            self.table.set(key,"state",state)
            self.table.see(key)
            self.status.set(f"已处理 {done} / {len(self.files)}")
        self.root.after(120,self.poll)


def main():
    import ctypes
    if sys.argv[1:2]==["--check-import"]:
        batch,issues=collect_import(sys.argv[2:])
        if sys.stdout:
            for path,(model,_) in batch.items():
                print(path,model)
            for path,why in issues:
                print(path,why)
        sys.exit(0 if batch and not issues else (1 if batch else 2))
    flags = {"--"+name:name for name in MODES}
    flags.update({"--auto":"classic","--auto-lc":"classic"})
    flags.update({"--classic-lc":"classic","--classicii-lc":"classicii"})
    flags.update({"--output":"studio", "--original":"direct"})
    if len(sys.argv) >= 4 and sys.argv[1] in flags:
        failures = 0
        for source in sys.argv[3:]:
            try:
                convert(Path(source), Path(sys.argv[2]), flags[sys.argv[1]], optics=sys.argv[1].endswith("-lc"))
            except Exception as error:
                if sys.stderr:
                    print(error, file=sys.stderr)
                failures += 1
        sys.exit(int(failures > 0))
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    app = Window(root)
    app.import_files(sys.argv[1:])
    root.mainloop()


if __name__ == "__main__":
    main()
