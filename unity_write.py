"""Shared helpers for writing Heat 5 (Unity 2017.4) bundles with UnityPy 1.25.

- Ctx(env): object cloning (fresh path ids, tracked for preload lists), hierarchy cloning with PPtr remap, texture objects from
  dds_tex.encode output, bundle save with CAB rename.
- write_mesh(): Heat 5's native single-stream layout in CHANNEL-INDEX ORDER (pos, normal, colour, uv0, uv1, tangent last) - Unity 2017
  reads a stream in that order whatever offsets are stored. 32-bit indices when > 65535 vertices.
- tangents(): per-vertex tangents + handedness from the UVs (AC UVs are used unchanged, see dds_tex).
Rule kept: never re-read a clone after save_typetree (UnityPy returns the source object's data) - keep the dict you wrote.
"""
import copy
import numpy as np


class Ctx:
    def __init__(self, env):
        self.env = env
        self.sf = list(env.objects)[0].assets_file
        self.O = {o.path_id: o for o in env.objects}
        self.next_id = max(self.sf.objects) + 1
        self.new_ids = []
        self.cache = {}          # path_id -> typetree dict we last wrote (clones cannot be re-read)

    def tree(self, o):
        return copy.deepcopy(self.cache[o.path_id]) if o.path_id in self.cache else o.read_typetree()

    def save(self, o, d):
        o.save_typetree(d)
        self.cache[o.path_id] = copy.deepcopy(d)

    def clone(self, o, d=None):
        """new object of o's type; d = its typetree (default: o's)"""
        if d is None:
            d = self.tree(o)
        n = copy.copy(o)
        n.path_id = self.next_id
        self.next_id += 1
        self.sf.objects[n.path_id] = n
        self.O[n.path_id] = n
        self.new_ids.append(n.path_id)
        self.save(n, d)
        return n

    def by_name(self, tname, name):
        for o in self.env.objects:
            if o.type.name == tname and o.read_typetree().get("m_Name") == name:
                return o
        raise KeyError(name)

    # ---- hierarchy
    def comps(self, go_d):
        return [self.O[c["component"]["m_PathID"]] for c in go_d["m_Component"]]

    def comp(self, go_d, tname):
        for o in self.comps(go_d):
            if o.type.name == tname:
                return o

    def children(self, go_d):
        tr = self.tree(self.comp(go_d, "Transform"))
        return [self.O[self.tree(self.O[ch["m_PathID"]])["m_GameObject"]["m_PathID"]] for ch in tr["m_Children"]]

    def clone_graph(self, roots, types=("GameObject", "Transform", "MeshFilter", "MeshRenderer", "MonoBehaviour", "LODGroup", "Mesh", "Animator")):
        """deep-clone every object reachable from roots through local PPtrs whose type is in `types`; PPtrs remapped. -> {old: new}"""
        seen, order, todo = set(), [], [o.path_id for o in roots]
        while todo:
            p = todo.pop()
            if p in seen or p not in self.O or self.O[p].type.name not in types:
                continue
            seen.add(p)
            order.append(p)
            for q in _pptrs(self.tree(self.O[p])):
                if q not in seen:
                    todo.append(q)
        m = {}
        for p in order:
            n = self.clone(self.O[p])
            m[p] = n.path_id
        for p in order:
            d = self.tree(self.O[m[p]])
            _remap(d, m)
            self.save(self.O[m[p]], d)
        return m

    # ---- textures
    def texture(self, proto, name, enc, color_space=1, lightmap_format=0):
        fmt, mips, data, w, h = enc
        d = self.tree(proto)
        d.update(m_Name=name, m_Width=w, m_Height=h, m_CompleteImageSize=len(data), m_TextureFormat=fmt, m_MipCount=mips,
                 m_IsReadable=False, m_ImageCount=1, m_TextureDimension=2, m_ColorSpace=color_space)
        if "m_LightmapFormat" in d:
            d["m_LightmapFormat"] = lightmap_format
        d["image data"] = bytes(data)
        d["m_StreamData"] = dict(offset=0, size=0, path="")
        ts = d.get("m_TextureSettings")
        if ts:
            ts["m_FilterMode"] = 2
            ts["m_Aniso"] = 4
            ts["m_WrapU"] = ts["m_WrapV"] = 0
            if "m_WrapW" in ts:
                ts["m_WrapW"] = 0
            if "m_WrapMode" in ts:
                ts["m_WrapMode"] = 0
        return self.clone(proto, d)

    # ---- bundle
    def finish(self, out_path, bundle_name, new_cab, ab=None):
        """ab = the AssetBundle typetree you already edited (not re-read)"""
        ab_obj = [o for o in self.env.objects if o.type.name == "AssetBundle"][0]
        if ab is None:
            ab = ab_obj.read_typetree()
        ab["m_Name"] = ab["m_AssetBundleName"] = bundle_name
        ab_obj.save_typetree(ab)
        old_cab = self.sf.name
        for o in list(self.sf.objects.values()):
            if o.type.name in ("Texture2D", "Texture2DArray", "Cubemap") and o.path_id not in self.new_ids:
                d = o.read_typetree()
                sd = d.get("m_StreamData") or {}
                if sd.get("path") and old_cab in sd["path"]:
                    sd["path"] = sd["path"].replace(old_cab, new_cab)
                    o.save_typetree(d)
        self.sf.name = new_cab
        bundle = self.env.file
        for k in list(bundle.files):
            if k.startswith(old_cab):
                bundle.files[k.replace(old_cab, new_cab)] = bundle.files.pop(k)
        open(out_path, "wb").write(bundle.save(packer="lz4"))


def _pptrs(d):
    if isinstance(d, dict):
        if "m_PathID" in d and "m_FileID" in d:
            if d["m_FileID"] == 0 and d["m_PathID"]:
                yield d["m_PathID"]
            return
        for v in d.values():
            yield from _pptrs(v)
    elif isinstance(d, (list, tuple)):
        for v in d:
            yield from _pptrs(v)


def _remap(d, m):
    if isinstance(d, dict):
        if "m_PathID" in d and "m_FileID" in d:
            if d["m_FileID"] == 0 and d["m_PathID"] in m:
                d["m_PathID"] = m[d["m_PathID"]]
            return
        for v in d.values():
            _remap(v, m)
    elif isinstance(d, list):
        for i, v in enumerate(d):
            if isinstance(v, tuple):
                v = list(v)
                _remap(v, m)
                d[i] = tuple(v)
            else:
                _remap(v, m)


def tangents(V, N, UV, subs):
    T = np.zeros((len(V), 3))
    B = np.zeros((len(V), 3))
    for t in subs:
        if not len(t):
            continue
        p0, p1, p2 = V[t[:, 0]], V[t[:, 1]], V[t[:, 2]]
        w0, w1, w2 = UV[t[:, 0]], UV[t[:, 1]], UV[t[:, 2]]
        e1, e2 = p1 - p0, p2 - p0
        d1, d2 = w1 - w0, w2 - w0
        r = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
        r = np.where(np.abs(r) < 1e-12, 1e-12, r)
        sdir = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / r[:, None]
        tdir = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / r[:, None]
        for k in range(3):
            np.add.at(T, t[:, k], sdir)
            np.add.at(B, t[:, k], tdir)
    T = T - N * (N * T).sum(1, keepdims=True)
    ln = np.linalg.norm(T, axis=1, keepdims=True)
    bad = ln[:, 0] < 1e-9
    alt = np.cross(N, np.where(np.abs(N[:, 1:2]) < 0.9, [[0, 1, 0]], [[1, 0, 0]]))
    T = np.where(bad[:, None], alt, T / np.maximum(ln, 1e-12))
    T /= np.linalg.norm(T, axis=1, keepdims=True) + 1e-12
    w = np.where((np.cross(N, T) * B).sum(1) < 0, -1.0, 1.0)
    return np.c_[T, w]


def write_mesh(ctx, o, name, V, N, T, U0, U1, subs, colour=(0, 0, 0, 255)):
    d = ctx.tree(o)
    n = len(V)
    s0 = np.zeros(n, dtype=[("p", "<f4", 3), ("n", "<f4", 3), ("c", "u1", 4), ("a", "<f4", 2), ("b", "<f4", 2), ("t", "<f4", 4)])
    s0["p"], s0["n"], s0["c"], s0["a"], s0["b"], s0["t"] = V, N, colour, U0, U1, T
    none = dict(stream=0, offset=0, format=0, dimension=0)
    ch = [dict(stream=0, offset=0, format=0, dimension=3), dict(stream=0, offset=12, format=0, dimension=3),
          dict(stream=0, offset=24, format=2, dimension=4), dict(stream=0, offset=28, format=0, dimension=2),
          dict(stream=0, offset=36, format=0, dimension=2), none, none, dict(stream=0, offset=44, format=0, dimension=4)]
    d["m_VertexData"] = dict(m_CurrentChannels=159, m_VertexCount=n, m_Channels=ch, m_DataSize=s0.tobytes())
    big = n > 65535
    isz = 4 if big else 2
    ib = bytearray()
    sm = []

    def aabb(P):
        lo, hi = P.min(0), P.max(0)
        c, e = (lo + hi) / 2, (hi - lo) / 2
        return dict(m_Center=dict(x=float(c[0]), y=float(c[1]), z=float(c[2])), m_Extent=dict(x=float(e[0]), y=float(e[1]), z=float(e[2])))
    for t in subs:
        used = np.unique(t)
        sm.append(dict(firstByte=len(ib), indexCount=int(t.size), topology=0, baseVertex=0, firstVertex=int(used.min()),
                       vertexCount=int(used.max() - used.min() + 1), localAABB=aabb(V[used])))
        ib += t.astype("<u4" if big else "<u2").tobytes()
    d["m_IndexBuffer"] = bytes(ib)
    d["m_IndexFormat"] = 1 if big else 0
    d["m_SubMeshes"] = sm
    d["m_LocalAABB"] = aabb(V)
    d["m_Name"] = name
    d["m_MeshCompression"] = 0
    d["m_IsReadable"] = False
    d["m_KeepVertices"] = False
    d["m_KeepIndices"] = False
    d["m_BakedConvexCollisionMesh"] = []
    d["m_BakedTriangleCollisionMesh"] = []
    d["m_BindPose"], d["m_BoneNameHashes"] = [], []
    if "m_Skin" in d:
        d["m_Skin"] = []
    d["m_RootBoneNameHash"] = 0
    if isinstance(d.get("m_Shapes"), dict):
        for k in d["m_Shapes"]:
            d["m_Shapes"][k] = []
    ctx.save(o, d)
    return n
