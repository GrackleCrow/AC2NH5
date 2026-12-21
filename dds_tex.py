"""DDS / PNG textures -> Unity 2017 Texture2D image data for Heat 5.

decode(dds_bytes) -> HxWx4 uint8 RGBA, row 0 = top of the DDS (= Unity data order on D3D: AC UVs are used unchanged,
the image is never flipped; sampling uv (u, v) reads data row v*H in both engines).
encode(rgba, kind) -> (unity_format, mip_count, bytes, w, h)
  kind "albedo" -> DXT1 (opaque) or DXT5 (has alpha), "normal" -> DXT5nm (R=1, G=y, A=x; Unity UnpackNormalmapRGorAG),
  "maos" -> DXT1 (R metal, G AO, B smoothness = Heat 5's MAOS), "rgba" -> RGBA32 (tiny textures).
Sizes are forced to powers of two (max MAX_SIZE); full mip chains; blocks for mips < 4 px are padded 4x4 (Unity's DXT size rule).
"""
import io, struct
import numpy as np
from PIL import Image
import etcpak
import texture2ddecoder as t2d

DXT1, DXT5, RGBA32 = 10, 12, 4
MAX_SIZE = 2048


def _dxgi(d):
    return struct.unpack_from("<I", d, 128)[0]


def decode(d):
    if d[:4] != b"DDS ":
        return np.array(Image.open(io.BytesIO(d)).convert("RGBA"))
    h, w = struct.unpack_from("<2I", d, 12)
    pf_flags, fourcc, bits, rm, gm, bm, am = struct.unpack_from("<I4s5I", d, 80)
    off = 128
    fmt = None
    if fourcc == b"DX10":
        off = 148
        g = _dxgi(d)
        fmt = {71: "bc1", 72: "bc1", 74: "bc2", 75: "bc2", 77: "bc3", 78: "bc3", 80: "bc4", 83: "bc5", 98: "bc7", 99: "bc7",
               28: "rgba8", 29: "rgba8", 87: "bgra8", 91: "bgra8", 88: "bgrx8"}.get(g)
        if fmt is None:
            raise ValueError(f"DXGI format {g}")
    elif fourcc in (b"DXT1",):
        fmt = "bc1"
    elif fourcc in (b"DXT3",):
        fmt = "bc2"
    elif fourcc in (b"DXT5",):
        fmt = "bc3"
    elif fourcc in (b"ATI2", b"BC5U"):
        fmt = "bc5"
    elif fourcc in (b"ATI1", b"BC4U"):
        fmt = "bc4"
    elif pf_flags & 0x40:           # uncompressed RGB(A) with masks
        fmt = "masks"
    elif pf_flags & 0x20000:        # luminance (+ alpha)
        fmt = "lum"
    else:
        raise ValueError(f"DDS fourcc {fourcc} flags {pf_flags:x}")
    data = d[off:]
    if fmt == "lum":
        bpp = bits // 8
        a = np.frombuffer(data[:w * h * bpp], np.uint8).reshape(h, w, bpp)
        out = np.empty((h, w, 4), np.uint8)
        out[:, :, 0] = out[:, :, 1] = out[:, :, 2] = a[:, :, 0]
        out[:, :, 3] = a[:, :, 1] if (bpp > 1 and pf_flags & 0x1) else 255
        return out
    if fmt == "bc2":
        return np.array(Image.open(io.BytesIO(d)).convert("RGBA"))
    if fmt == "masks":
        bpp = bits // 8
        a = np.frombuffer(data[:w * h * bpp], np.uint8).reshape(h, w, bpp)
        px = np.zeros((h, w), np.uint32)
        for i in range(bpp):
            px |= a[:, :, i].astype(np.uint32) << (8 * i)
        out = np.zeros((h, w, 4), np.uint8)
        for c, m in enumerate((rm, gm, bm, am)):
            if m == 0:
                out[:, :, c] = 255
                continue
            sh = (m & -m).bit_length() - 1
            mx = m >> sh
            out[:, :, c] = ((px & m) >> sh) * 255 // mx
        if am == 0 or not (pf_flags & 0x1):
            out[:, :, 3] = 255
        return out
    if fmt in ("rgba8", "bgra8", "bgrx8"):
        a = np.frombuffer(data[:w * h * 4], np.uint8).reshape(h, w, 4).copy()
        if fmt != "rgba8":
            a = a[:, :, [2, 1, 0, 3]]
        if fmt == "bgrx8":
            a[:, :, 3] = 255
        return a
    fn = getattr(t2d, "decode_" + fmt)
    bw, bh = max(4, (w + 3) // 4 * 4), max(4, (h + 3) // 4 * 4)
    raw = fn(data, bw, bh)        # BGRA
    a = np.frombuffer(raw, np.uint8).reshape(bh, bw, 4)[:h, :w]
    return a[:, :, [2, 1, 0, 3]].copy()


def _pot(n):
    p = 1
    while p < n:
        p *= 2
    if p > n and p // 2 >= 4 and (p - n) > n - p // 2:
        p //= 2
    return min(p, MAX_SIZE)


def _mips(img):
    out = [img]
    while img.shape[0] > 1 or img.shape[1] > 1:
        h, w = img.shape[:2]
        nh, nw = max(1, h // 2), max(1, w // 2)
        f = img.astype(np.float32)
        if h > 1 and w > 1:
            f = (f[0::2, 0::2] + f[1::2, 0::2] + f[0::2, 1::2] + f[1::2, 1::2]) / 4
        elif h > 1:
            f = (f[0::2] + f[1::2]) / 2
        else:
            f = (f[:, 0::2] + f[:, 1::2]) / 2
        img = np.clip(f + 0.5, 0, 255).astype(np.uint8).reshape(nh, nw, 4)
        out.append(img)
    return out


def _block(img, fn):
    h, w = img.shape[:2]
    if h < 4 or w < 4:
        p = np.zeros((max(4, h), max(4, w), 4), np.uint8)
        p[:h, :w] = img
        p[h:, :w] = img[-1:, :]
        p[:, w:] = p[:, w - 1:w]
        img = p
    # etcpak's compress_bc1 / bc3 take RGBA (tested: red in -> red out); texture2ddecoder decodes to BGRA
    return fn(np.ascontiguousarray(img).tobytes(), img.shape[1], img.shape[0])


def prepare(rgba, kind="albedo", max_size=MAX_SIZE):
    h, w = rgba.shape[:2]
    nw, nh = min(_pot(w), max_size), min(_pot(h), max_size)
    if (nw, nh) != (w, h):
        rgba = np.array(Image.fromarray(rgba, "RGBA").resize((nw, nh), Image.LANCZOS))
    if kind == "normal":
        n = rgba.astype(np.float32)
        x, y = n[:, :, 0], n[:, :, 1]
        rgba = np.stack([np.full_like(x, 255), y, np.full_like(x, 255), x], -1).clip(0, 255).astype(np.uint8)
    return rgba


def encode(rgba, kind="albedo", max_size=MAX_SIZE, force=None, mips=True):
    rgba = prepare(rgba, kind, max_size)
    h, w = rgba.shape[:2]
    if force is not None:
        fmt = force
    elif kind == "rgba" or (w < 8 or h < 8):
        fmt = RGBA32
    elif kind == "normal":
        fmt = DXT5
    elif kind == "maos":
        fmt = DXT1
    else:
        fmt = DXT5 if (rgba[:, :, 3] < 250).any() else DXT1
    chain = _mips(rgba) if mips else [rgba]
    out = bytearray()
    for m in chain:
        if fmt == RGBA32:
            out += m.tobytes()
        elif fmt == DXT1:
            out += _block(m, etcpak.compress_bc1)
        else:
            out += _block(m, etcpak.compress_bc3)
    return fmt, len(chain), bytes(out), w, h


def solid(rgba_tuple, size=4):
    a = np.zeros((size, size, 4), np.uint8)
    a[:] = rgba_tuple
    return a
