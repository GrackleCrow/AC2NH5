"""Assetto Corsa .kn5 and .ai reader: static meshes, skinned meshes (kept as static, bones ignored) and world matrices.
Encrypted files are not supported: they fail to parse and are reported, never decrypted.

Layout: "sc6969", int version (6 adds an int), textures (int active, name, int size, bytes = DDS/PNG), materials, one recursive
node tree. Node type 1 = transform (4x4 row-major, row vectors: v_world = v @ M_node @ M_parent ...), 2 = static mesh
(44-byte vertices pos/normal/uv/tangent, uint16 indices), 3 = skinned mesh (76-byte vertices: + 4 weights + 4 bone indices).
"""
import struct
import numpy as np

VERTEX = np.dtype([("pos", "<f4", 3), ("nrm", "<f4", 3), ("uv", "<f4", 2), ("tan", "<f4", 3)])
SKVERTEX = np.dtype([("pos", "<f4", 3), ("nrm", "<f4", 3), ("uv", "<f4", 2), ("tan", "<f4", 3), ("w", "<f4", 4), ("bi", "<f4", 4)])


class Reader:
    def __init__(self, data):
        self.d, self.o = data, 0

    def take(self, fmt):
        v = struct.unpack_from("<" + fmt, self.d, self.o)
        self.o += struct.calcsize("<" + fmt)
        return v if len(v) > 1 else v[0]

    def string(self):
        n = self.take("i")
        s = self.d[self.o:self.o + n].decode("utf-8", "replace")
        self.o += n
        return s

    def blob(self, n):
        b = self.d[self.o:self.o + n]
        self.o += n
        return b


def read(path, with_texture_data=True):
    with open(path, "rb") as f:
        r = Reader(f.read())
    assert r.blob(6) == b"sc6969", path
    version = r.take("i")
    if version > 5:
        r.take("i")
    textures = {}
    for _ in range(r.take("i")):
        active, name, size = r.take("i"), r.string(), r.take("i")
        data = r.blob(size)
        textures[name] = data if with_texture_data else size
    materials = []
    for _ in range(r.take("i")):
        m = {"name": r.string(), "shader": r.string(), "blend": r.take("B"), "alphaTested": r.take("B")}
        if version > 4:
            m["depthMode"] = r.take("i")
        m["props"] = {}
        for _ in range(r.take("i")):
            name = r.string()
            m["props"][name] = r.take("f")
            r.blob(36)
        m["textures"] = {}
        for _ in range(r.take("i")):
            sample, slot, tex = r.string(), r.take("i"), r.string()
            m["textures"][sample] = tex
        materials.append(m)
    meshes, dummies = [], []

    def node(W):
        kind, name, nchild, active = r.take("i"), r.string(), r.take("i"), r.take("B")
        if kind == 1:
            M = np.array(r.take("16f"), dtype=np.float64).reshape(4, 4)
            Wn = M @ W
            dummies.append(dict(name=name, W=Wn, active=active))
        elif kind == 2:
            cast, vis, transp = r.take("3B")
            nv = r.take("i")
            v = np.frombuffer(r.blob(nv * VERTEX.itemsize), VERTEX)
            ni = r.take("i")
            idx = np.frombuffer(r.blob(ni * 2), "<u2")
            mat, layer = r.take("2i")
            lod_in, lod_out = r.take("2f")
            r.take("4f")
            rend = r.take("B")
            meshes.append(dict(name=name, W=W, v=v, idx=idx, mat=mat, cast=cast, visible=vis, transparent=transp,
                               lodIn=lod_in, lodOut=lod_out, renderable=rend, active=active, skinned=False))
            Wn = W
        elif kind == 3:
            cast, vis, transp = r.take("3B")
            for _ in range(r.take("i")):
                r.string(); r.blob(64)
            nv = r.take("i")
            v = np.frombuffer(r.blob(nv * SKVERTEX.itemsize), SKVERTEX)
            ni = r.take("i")
            idx = np.frombuffer(r.blob(ni * 2), "<u2")
            mat = r.take("i")
            r.blob(12)
            meshes.append(dict(name=name, W=W, v=v, idx=idx, mat=mat, cast=cast, visible=vis, transparent=transp,
                               lodIn=0.0, lodOut=0.0, renderable=1, active=active, skinned=True))
            Wn = W
        else:
            raise ValueError(f"unsupported node type {kind} ({name}) at {r.o}")
        for _ in range(nchild):
            node(Wn)

    node(np.eye(4))
    assert r.o == len(r.d), f"{path}: {len(r.d) - r.o} bytes left over"
    return dict(version=version, textures=textures, materials=materials, meshes=meshes, dummies=dummies)


def to_unity(P, vec=False):
    """AC (right-handed, y up) -> Heat 5 / Unity (left-handed, y up): mirror x"""
    P = np.array(P, np.float64, copy=True)
    P[..., 0] *= -1
    return P


def read_ai(path):
    """AC ai spline (fast_lane.ai / pit_lane.ai, version 7): points + per-point extras.
    Returns pos (n,3, AC frame), length (n), extras dict of arrays (speed, gas, brake, radius, sideLeft, sideRight, camber,
    direction, normal (n,3), forward (n,3), grade)."""
    b = open(path, "rb").read()
    ver, n, lap_ms, samples = struct.unpack_from("<4i", b, 0)
    pts = np.frombuffer(b, np.dtype([("p", "<f4", 3), ("len", "<f4"), ("id", "<i4")]), n, 16)
    p = 16 + n * 20
    ne = struct.unpack_from("<i", b, p)[0]; p += 4
    ex = np.frombuffer(b, "<f4", ne * 18, p).reshape(ne, 18).astype(np.float64)
    keys = ["speed", "gas", "brake", "latg", "radius", "sideLeft", "sideRight", "camber", "direction"]
    out = {k: ex[:, i] for i, k in enumerate(keys)}
    out["normal"] = ex[:, 9:12]; out["exlen"] = ex[:, 12]; out["forward"] = ex[:, 13:16]; out["tag"] = ex[:, 16]; out["grade"] = ex[:, 17]
    return dict(version=ver, pos=pts["p"].astype(np.float64), length=pts["len"].astype(np.float64), lap_ms=lap_ms, extras=out)
