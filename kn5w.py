"""Write Assetto Corsa .kn5 (version 5, unencrypted) and .ai files. Layout: see kn5x.py (reader)."""
import struct
import numpy as np

# shader -> (texture slots, property names) exactly as Kunos' own tracks list them (Monza / Red Bull Ring)
KS = ["ksAmbient", "ksDiffuse", "ksSpecular", "ksSpecularEXP", "ksEmissive", "ksAlphaRef"]
SHADERS = {
    "ksPerPixel": ([("txDiffuse", 0)], KS),
    "ksPerPixelAT": ([("txDiffuse", 0)], KS),
    "ksTree": ([("txDiffuse", 0)], KS),
    "ksPerPixelAlpha": ([("txDiffuse", 0)], KS + ["alpha"]),
    "ksPerPixelNM": ([("txDiffuse", 0), ("txNormal", 1)], KS + ["fresnelC", "fresnelEXP", "nmObjectSpace", "isAdditive", "fresnelMaxLevel", "boh"]),
    "ksMultilayer": ([("txDiffuse", 0), ("txMask", 1), ("txDetailR", 2), ("txDetailG", 3), ("txDetailB", 4), ("txDetailA", 5)], KS + ["multR", "multG", "multB", "multA", "magicMult", "boh"]),
    "ksMultilayer_fresnel_nm": ([("txDiffuse", 0), ("txMask", 1), ("txDetailR", 2), ("txDetailG", 3), ("txDetailB", 4), ("txDetailA", 5), ("txDetailNM", 21)],
                                KS + ["multR", "multG", "multB", "multA", "magicMult", "fresnelC", "fresnelEXP", "fresnelMaxLevel", "tarmacSpecularMultiplier", "detailNMMult"]),
}
VERTEX = np.dtype([("pos", "<f4", 3), ("nrm", "<f4", 3), ("uv", "<f4", 2), ("tan", "<f4", 3)])


def dds(w, h, fourcc, mips, data):
    """a DDS file around raw DXT1 / DXT5 blocks"""
    size = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * (8 if fourcc == b"DXT1" else 16)
    head = struct.pack("<4s7I44x", b"DDS ", 124, 0x1007 | 0x80000 | (0x20000 if mips > 1 else 0), h, w, size, 0, mips)
    return head + struct.pack("<2I4s5I", 32, 4, fourcc, 0, 0, 0, 0, 0) + struct.pack("<4I4x", 0x1000 | (0x400008 if mips > 1 else 0), 0, 0, 0) + data


def _s(s):
    b = s.encode("utf-8"); return struct.pack("<i", len(b)) + b


def write(path, textures, materials, nodes):
    """textures {name: bytes}; materials [dict(name, shader, blend, at, depth, props {name: value or (value, vec2)}, tex {sample: name})];
    nodes: dict(name, M 4x4 row vectors) = empty, or dict(name, pos, nrm, uv, tan, idx, mat, cast, transp, lod, rend)"""
    with open(path, "wb") as f:
        f.write(b"sc6969" + struct.pack("<2i", 5, len(textures)))
        for n, b in textures.items():
            f.write(struct.pack("<i", 1) + _s(n) + struct.pack("<i", len(b))); f.write(b)
        f.write(struct.pack("<i", len(materials)))
        for m in materials:
            slots, names = SHADERS[m["shader"]]; assert set(m["props"]) <= set(names), (m["name"], set(m["props"]) - set(names)); assert set(m["tex"]) == {s for s, _ in slots}, m["name"]
            f.write(_s(m["name"]) + _s(m["shader"]) + struct.pack("<2Bi", m.get("blend", 0), m.get("at", 0), m.get("depth", 0)) + struct.pack("<i", len(names)))
            for n in names:
                v = m["props"].get(n, 0.0); v, v2 = v if isinstance(v, tuple) else (v, (0.0, 0.0)); f.write(_s(n) + struct.pack("<10f", v, *v2, *([0.0] * 7)))
            f.write(struct.pack("<i", len(slots)))
            for s, i in slots:
                assert m["tex"][s] in textures, m["tex"][s]; f.write(_s(s) + struct.pack("<i", i) + _s(m["tex"][s]))
        eye = np.eye(4)
        f.write(struct.pack("<i", 1) + _s("BlenderFile") + struct.pack("<iB", len(nodes), 1) + eye.astype("<f4").tobytes())
        for n in nodes:
            if "M" in n:
                f.write(struct.pack("<i", 1) + _s(n["name"]) + struct.pack("<iB", 0, 1) + np.asarray(n["M"], "<f4").tobytes()); continue
            v = np.zeros(len(n["pos"]), VERTEX); v["pos"], v["nrm"], v["uv"], v["tan"] = n["pos"], n["nrm"], n["uv"], n["tan"]; idx = np.asarray(n["idx"]).reshape(-1)
            assert len(v) <= 65535 and idx.max() < len(v) and np.isfinite(v["pos"]).all(), n["name"]
            c = (v["pos"].min(0) + v["pos"].max(0)) / 2; r = float(np.linalg.norm(v["pos"] - c, axis=1).max())
            f.write(struct.pack("<i", 2) + _s(n["name"]) + struct.pack("<iB", 0, 1) + struct.pack("<3B", n.get("cast", 1), 1, n.get("transp", 0)) + struct.pack("<i", len(v)) + v.tobytes()
                    + struct.pack("<i", len(idx)) + idx.astype("<u2").tobytes() + struct.pack("<2i2f4fB", n["mat"], n.get("layer", 0), 0.0, n.get("lod", 0.0), *map(float, c), r, n.get("rend", 1)))


def write_ai(path, pos, speed, gas=1.0, extras=None, grid=True, brake=0.0):
    """pos (n, 3) AC frame, not closed twice. extras: sideLeft, sideRight, radius, camber, direction, normal, forward. grid: the 10 m lookup table fast_lane.ai has"""
    n = len(pos); seg = np.linalg.norm(np.diff(pos, axis=0), axis=1); s = np.r_[0, np.cumsum(seg)]; ex = np.zeros((n, 18), "<f4")
    ex[:, 0] = speed; ex[:, 1] = gas; ex[:, 2] = brake; ex[:, 8] = 1.0
    if extras:
        for i, k in ((4, "radius"), (5, "sideLeft"), (6, "sideRight"), (7, "camber"), (8, "direction")): ex[:, i] = extras[k]
        ex[:, 9:12] = extras["normal"]; ex[:, 12] = np.r_[seg, np.linalg.norm(pos[0] - pos[-1]) if grid else seg[-1]]; ex[:, 13:16] = extras["forward"]; ex[:, 17] = extras["forward"][:, 1]
    p = np.zeros(n, np.dtype([("p", "<f4", 3), ("len", "<f4"), ("id", "<i4")])); p["p"] = pos; p["len"] = s; p["id"] = np.arange(n)
    with open(path, "wb") as f:
        f.write(struct.pack("<4i", 7, n, 0, 0) + p.tobytes() + struct.pack("<i", n) + ex.tobytes())
        if not grid: f.write(struct.pack("<i", 0)); return
        from scipy.spatial import cKDTree
        mx, mn = pos.max(0) + 350, pos.min(0) - 350; mx[1] = mn[1] = 0; nx, nz = int((mx[0] - mn[0]) / 10), int((mx[2] - mn[2]) / 10)
        f.write(struct.pack("<i6fif i", 1, *mx, *mn, 10, 10.0, nx)); t = cKDTree(pos[:, [0, 2]]); z = mn[2] + 10 * np.arange(nz) + 5
        for i in range(nx):
            q = t.query(np.c_[np.full(nz, mn[0] + 10 * i + 5), z], 10)[1]; f.write(struct.pack("<i", nz) + np.c_[np.full(nz, 10), q].astype("<i4").tobytes())
