"""NASCAR Heat 5 -> Assetto Corsa, step 1: read one of the game's own track scenes (.sab) -> scene.pkl.  usage: nh5_extract.run(key)
World space, Unity frame (left-handed, y up). The nearest level of detail only.
  parts : [dict(path, when ("" / "day" / "night"), mat, V, N, U, C, T)]    mats : {name: dict(shader, kw, queue, tex {slot: (id, scale, offset)}, col, flt)}
  tex   : {id: (name, w, h, format, mips, raw bytes)}   coll : {ROAD / APRON / KERB / SAND / GRASS / WALL: (V, T)}
"""
import os, re, struct, pickle, collections
import numpy as np
import UnityPy, nh5_tracks                                           # noqa: E402
from UnityPy.helpers.MeshHelper import MeshHandler               # noqa: E402

def run(key):
    OUT = nh5_tracks.cache(key); os.makedirs(OUT, exist_ok=True)
    env = UnityPy.load(nh5_tracks.scene(key)); bundle = next(iter(env.files.values()))
    sfs = {k: v for k, v in bundle.files.items() if hasattr(v, "objects")}
    scene = next(v for k, v in sfs.items() if not k.endswith("sharedAssets")); shared = next(v for k, v in sfs.items() if k.endswith("sharedAssets"))
    SFID = 1 + next(i for i, e in enumerate(scene.externals) if e.path.lower().endswith("sharedassets"))
    G = {}; TR = {}
    for pid, o in scene.objects.items():
        if o.type.name == "GameObject": G[pid] = o.read_typetree()
        elif o.type.name in ("Transform", "RectTransform"): TR[pid] = o.read_typetree()
    # a scene holds its day and its night version on top of each other and the game's TimeOfDayToggle picks one: two lists of objects, night first
    only = {}                                                        # game object -> "day" / "night": everything below it shows only then
    for o in scene.objects.values():
        if o.type.name != "MonoBehaviour": continue
        r = o.read(check_read=False)
        try: cls = r.m_Script.read().m_ClassName
        except Exception: continue
        if cls != "TimeOfDayToggle": continue
        raw = bytes(o.get_raw_data()); p = 36 + (len(r.m_Name) + 3) // 4 * 4; lists = []
        for _ in range(2):
            n = struct.unpack_from("<i", raw, p)[0]; lists.append([struct.unpack_from("<q", raw, p + 8 + 12 * i)[0] for i in range(n)]); p += 4 + 12 * n
        for when, ids in zip(("night", "day"), lists):
            for i in ids:
                if i in G: G[i]["m_IsActive"] = 1; only[i] = when; print(f"{when} only:", G[i]["m_Name"])


    def obj(pp, own=scene):
        if own is scene: sf = scene if pp["m_FileID"] == 0 else shared if pp["m_FileID"] == SFID else None
        else: sf = shared if pp["m_FileID"] == 0 else None
        return sf.objects.get(pp["m_PathID"]) if sf else None


    def rot(q):
        x, y, z, w = (q[k] for k in "xyzw")
        return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


    _w = {}
    def world(t):                                                    # transform id -> (matrix, active, path)
        if t not in _w:
            d = TR[t]; g = G[d["m_GameObject"]["m_PathID"]]; L = np.eye(4)
            L[:3, :3] = rot(d["m_LocalRotation"]) * np.array([d["m_LocalScale"][k] for k in "xyz"]); L[:3, 3] = [d["m_LocalPosition"][k] for k in "xyz"]
            f = d["m_Father"]["m_PathID"]; M, a, p = world(f) if f else (np.eye(4), True, "")
            _w[t] = (M @ L, a and bool(g["m_IsActive"]), p + "/" + g["m_Name"])
        return _w[t]


    def when(t):
        while t:
            d = TR[t]; g = d["m_GameObject"]["m_PathID"]
            if g in only: return only[g]
            t = d["m_Father"]["m_PathID"]
        return ""


    tid = lambda gid: G[gid]["m_Component"][0]["component"]["m_PathID"]
    _m = {}
    def mesh(o):
        if id(o) not in _m:
            h = MeshHandler(o.read()); h.process(); n = h.m_VertexCount; a = lambda x, k: np.array(x, np.float32).reshape(n, -1)[:, :k] if x is not None and len(x) else None
            _m[id(o)] = (a(h.m_Vertices, 3), a(h.m_Normals, 3), a(h.m_UV0, 2), a(h.m_Colors, 4), [np.array(t, np.int64).reshape(-1, 3) for t in h.get_triangles()])
        return _m[id(o)]


    mats, need = {}, set()
    def material(o):
        if o is None: return None
        d = o.read_typetree(); k = f"{d['m_Name']}"
        if k in mats and mats[k]["id"] != o.path_id: k += f"_{o.path_id & 0xffff:x}"
        if k not in mats:
            s = obj(d["m_Shader"], shared); p = d["m_SavedProperties"]; tx = {}
            for slot, v in p["m_TexEnvs"]:
                t = obj(v["m_Texture"], shared)
                if t is not None and t.type.name == "Texture2D":
                    tx[slot] = (t.path_id, (v["m_Scale"]["x"], v["m_Scale"]["y"]), (v["m_Offset"]["x"], v["m_Offset"]["y"])); need.add(t.path_id)
            mats[k] = dict(id=o.path_id, shader=s.read().m_ParsedForm.m_Name if s else "?", kw=d["m_ShaderKeywords"], queue=d["m_CustomRenderQueue"], tex=tx,
                           col={a: tuple(c[x] for x in "rgba") for a, c in p["m_Colors"]}, flt=dict(p["m_Floats"]))
        return k


    low = set()                                                      # renderers that only show further away
    for o in scene.objects.values():
        if o.type.name == "LODGroup":
            L = o.read_typetree()["m_LODs"]; ids = [{r["renderer"]["m_PathID"] for r in l["renderers"]} for l in L]
            for s in ids[1:]: low |= s - ids[0]
    parts, why = [], collections.Counter()
    for pid, o in scene.objects.items():
        if o.type.name != "MeshRenderer": continue
        d = o.read_typetree(); gid = d["m_GameObject"]["m_PathID"]; M, act, path = world(tid(gid))
        if not d["m_Enabled"] or not act: why["off"] += 1; continue
        if pid in low: why["lower detail"] += 1; continue
        if d["m_CastShadows"] == 3: why["only casts a shadow"] += 1; continue        # crude volumes in and around grandstands, never drawn by the game
        mf = next((scene.objects[c["component"]["m_PathID"]] for c in G[gid]["m_Component"] if scene.objects[c["component"]["m_PathID"]].type.name == "MeshFilter"), None)
        me = obj(mf.read_typetree()["m_Mesh"]) if mf else None
        if me is None: why["no mesh"] += 1; continue
        V, N, U, C, S = mesh(me); b = d["m_StaticBatchInfo"]
        if V is None or not len(V): why["empty mesh"] += 1; continue
        if b["subMeshCount"]:
            S = S[b["firstSubMesh"]:b["firstSubMesh"] + b["subMeshCount"]]; q_ = d["m_StaticBatchRoot"]["m_PathID"]; M = world(q_)[0] if q_ in TR else np.eye(4)
        ms = [material(obj(m)) for m in d["m_Materials"]]
        for i, t in enumerate(S):
            if not len(t) or not ms: continue
            m = ms[min(i, len(ms) - 1)]
            if m is None: why["no material"] += 1; continue
            u, inv = np.unique(t, return_inverse=True); T = inv.reshape(-1, 3); W = V[u] @ M[:3, :3].T + M[:3, 3]
            if np.linalg.det(M[:3, :3]) < 0: T = T[:, ::-1]
            if N is None: n = np.zeros_like(W)
            else:
                n = N[u] @ np.linalg.inv(M[:3, :3])
            n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
            corner = {}
            if mats[m]["shader"] == "Custom/LightBillboard":     # a light's glow: the mesh is a point, its second texture coordinates are the corners of the card that turns to the camera
                uv1 = MeshHandler(me.read()); uv1.process()
                if uv1.m_UV1: corner["B"] = np.array(uv1.m_UV1, np.float32).reshape(uv1.m_VertexCount, -1)[u, :2]
            parts.append(dict(**corner, path=path, when=when(tid(gid)), mat=m, V=W.astype(np.float32), N=n.astype(np.float32), U=U[u] if U is not None else np.zeros((len(u), 2), np.float32), C=C[u] if C is not None else None, T=T))
    tex = {}
    for p in need:
        o = shared.objects[p]; t = o.read(); tex[p] = (t.m_Name, t.m_Width, t.m_Height, int(t.m_TextureFormat), t.m_MipCount, bytes(t.get_image_data()) if hasattr(t, "get_image_data") else bytes(t.image_data))
    # what the car drives on: the game names each surface with its physics material; walls are on layer 11
    KIND = {"TrackPhysicMaterial": "ROAD", "ApronPhysicMaterial": "APRON", "BermPhysicMaterial": "KERB", "SandPhysicMaterial": "SAND", "GrassPhysicMaterial": "GRASS"}
    sets, moving = collections.defaultdict(list), {o.read_typetree()["m_GameObject"]["m_PathID"] for o in scene.objects.values() if o.type.name == "Rigidbody"}
    for o in scene.objects.values():
        if o.type.name != "MeshCollider": continue
        d = o.read_typetree(); gid = d["m_GameObject"]["m_PathID"]; M, act, path = world(tid(gid)); name = path.split("/")[-1]; me = obj(d["m_Mesh"])
        if not act or not d["m_Enabled"] or gid in moving or me is None: continue
        pm = obj(d["m_Material"]); pm = pm.read_typetree()["m_Name"] if pm else ""
        if G[gid]["m_Layer"] == 11 or re.search("wall|barrel|(?<!canadian)tire|armco", name, re.I): k = "WALL"
        else: k = KIND.get(pm) or next((v for w, v in (("apron", "APRON"), ("berm|burm|curb", "KERB"), ("sand", "SAND"), ("grass", "GRASS"), ("race|track|road", "ROAD")) if re.search(w, name, re.I)), None)
        if k is None: why["unknown collision " + name] += 1; continue
        V, _, _, _, S = mesh(me); T = np.concatenate(S)
        if np.linalg.det(M[:3, :3]) < 0: T = T[:, ::-1]
        sets[k].append((V @ M[:3, :3].T + M[:3, 3], T)); print(f"collision {k:5} {name}: {len(T)} triangles")
    coll = {}
    for k, L in sets.items():
        V, inv = np.unique(np.round(np.concatenate([v for v, _ in L]), 3), axis=0, return_inverse=True); T = inv.reshape(-1)[np.concatenate([t + o for (_, t), o in zip(L, np.cumsum([0] + [len(v) for v, _ in L[:-1]]))])]
        T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]; coll[k] = (V.astype(float), T[np.sort(np.unique(np.sort(T, axis=1), axis=0, return_index=True)[1])])     # each triangle once
    if "ROAD" not in coll or "WALL" not in coll: raise SystemExit(f"no road or no walls found in this track: {sorted(coll)}")
    cams = []
    for o in scene.objects.values():
        if o.type.name == "MonoBehaviour":
            try: r = o.read(check_read=False); c = r.m_Script.read().m_ClassName
            except Exception: continue
            if c == "MGITVCamera": M, act, path = world(tid(r.m_GameObject.path_id)); cams.append((path, act, M, o.get_raw_data()))
    lamps = []                                                       # Heat 5's own night lamps, on or off: (position, colour, range, spot angle or 0, direction, path)
    for o in scene.objects.values():
        if o.type.name == "Light":
            d = o.read_typetree(); M, act, path = world(tid(d["m_GameObject"]["m_PathID"]))
            if d["m_Type"] in (0, 2): lamps.append((M[:3, 3], [d["m_Color"][k] * d["m_Intensity"] for k in "rgb"], d["m_Range"], d["m_SpotAngle"] if d["m_Type"] == 0 else 0, M[:3, 2], path))
    pickle.dump(dict(lamps=lamps, parts=parts, mats=mats, tex=tex, coll=coll, cams=cams), open(OUT + "/scene.pkl", "wb"), 4)
    print(len(parts), "parts", sum(len(p["T"]) for p in parts), "triangles", len(mats), "materials", len(tex), "textures", sum(len(t[5]) for t in tex.values()) >> 20, "MB; left out:", dict(why))
