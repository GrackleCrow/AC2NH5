"""AC2NH5 step 2: build a Heat 5 track scene from ac_extract's pickles.
usage: python ac_build.py CONFIG.json   (normally through ac2nh5.py) -> <cache>/<key>.sab + build.json

The scene is Heat 5's own Road America, read from your installed game (sky, lighting, camera / audio rigs, road-course tables):
  - Road America's scenery off, the AC scenery in (one object per material, max 65000 vertices each, Heat 5 Standard materials)
  - collision: track <- AC's ROAD / ASPHALT / PITS meshes, berm <- KERB / CURB, grass, sand, walls (Skid) <- AC's WALL meshes
  - racing data built from AC's AI splines: Centerline = track edge pairs along fast_lane.ai (sideLeft / sideRight), PitLine1 =
    pit_lane.ai +- PIT_HALF m (widened towards the stalls), the start / finish line from AC_TIME_0_L/R (trimmed to the track edges),
    N_STALLS stalls from AC_PIT_n (more added along the lane when AC has fewer), ghost laps from AC's AI speeds scaled to the config's
    lap times; pit trigger boxes = Road America's own, moved to the same place relative to the new pit lane's ends
"""
import os, sys, re, copy, struct, pickle, json
import numpy as np, UnityPy
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                         # noqa: E402
import dds_tex as dds_tex                             # noqa: E402
from unity_write import Ctx, write_mesh, tangents    # noqa: E402

cfg = json.load(open(sys.argv[1], encoding="utf-8"))
CACHE = os.path.expanduser(cfg["cache"])
OUT = os.path.join(CACHE, cfg["key"] + ".sab")
SRC = os.path.join(paths.tracks(), "roadamerica.sab")
# ghost lap per league (0 Cup / 1 Xfinity / 2 Truck). Missing ones from Road America's own ratios (Xfinity 1.025, Truck 1.05 x Cup);
# none at all: AC's AI lap as the Cup lap
_lap = cfg.get("lap", {})
_cup = _lap.get("cup") or (_lap["xfinity"] / 1.025 if "xfinity" in _lap else _lap["truck"] / 1.05 if "truck" in _lap else None)
AI_PACE = float(cfg.get("ai_pace", 1.0))  # ghost lap x this (below 1 = faster AI)
TEX_MAX = 2048
PIT_HALF = 3.0                          # pit_lane.ai has no width: the lane +- this much
STALL_OUT = -2.52                       # Heat 5 parks a car 2.52 m from its stall point, towards the lane. AC_PIT_n is the car's own spot,
                                        # so the stall point goes 2.52 m further away from the lane
STALL_GAP = 6.2                         # the pit line's stall-side edge stops this far short of the stall points. With the stalls inside a wide line
                                        # the AI pulls out straight into the track-side pit wall
WALL_CLEAR = 1.0                        # the pit line's edges stay this far inside any wall
WAGON_OUT = float(cfg.get("wagon_out", 6.07))   # war wagon centre this far out from the parked car (Road America: 6.07)
WAGON_BACK = float(cfg.get("wagon_back", 4.0))   # war wagon this far behind its stall (Road America: 4.0; the pit stop camera is made for that)
ENTRY_LEAD = float(cfg.get("entry_lead", 20.0))   # AI takes over this far before pit road gets grass / a wall between it and the track
CAR_CLEAR = float(cfg.get("car_clear", 3.0))   # extra stalls: car centre at least this far from any wall
PIT_LEAD = 40.0                         # AC's pit_lane.ai runs along the racing surface at both ends: the pit line starts / ends this far before / after it
                                        # leaves / rejoins the track (stock pit lines join the track within 1-2 pairs)
ML_GAIN = 1.3                           # ksMultilayer (road / grass): AC multiplies txDiffuse by mask-weighted detail layers. The layers' mean colour x this
                                        # is baked into _Color (txDiffuse alone is a pale grey base)
N_STALLS = int(cfg.get("stalls", 40))
log = lambda s: print(s, flush=True)

env = UnityPy.load(SRC)
bundle = next(iter(env.files.values()))
scene = next(sf for k, sf in bundle.files.items() if not k.endswith("sharedAssets"))
shared = next(sf for k, sf in bundle.files.items() if k.endswith("sharedAssets"))
SHARED_FID = 1 + next(i for i, e in enumerate(scene.externals) if e.path.lower().endswith("sharedassets"))


def ctx_for(sf):
    c = Ctx.__new__(Ctx)
    c.env, c.sf, c.O = env, sf, sf.objects
    c.next_id = max(sf.objects) + 1
    c.new_ids, c.cache = [], {}
    return c


S, X = ctx_for(scene), ctx_for(shared)
XSH = X                                                           # (X is reused as a plain name further down)
pp = lambda fid, pid: dict(m_FileID=fid, m_PathID=pid)


def deref(owner_sf, pptr):
    if pptr["m_FileID"] not in (0, SHARED_FID):
        return None
    sf = shared if ((owner_sf is scene and pptr["m_FileID"] == SHARED_FID) or (owner_sf is shared and pptr["m_FileID"] == 0)) else scene
    return sf.objects.get(pptr["m_PathID"])


def go_name(pid):
    return scene.objects[pid].read_typetree()["m_Name"]


def mono(cls):
    out = []
    for o in scene.objects.values():
        if o.type.name == "MonoBehaviour":
            try:
                if o.read(check_read=False).m_Script.read().m_ClassName == cls:
                    out.append(o)
            except Exception:
                pass
    return out


def mono_header(b):
    p = 28
    n = struct.unpack_from("<i", b, p)[0]
    p += 4 + n
    return p + (-p) % 4


vis = pickle.load(open(CACHE + "/visual.pkl", "rb"))
texbytes = pickle.load(open(CACHE + "/textures.pkl", "rb"))
coll = pickle.load(open(CACHE + "/coll.pkl", "rb"))
race = pickle.load(open(CACHE + "/race.pkl", "rb"))
# painted pit boxes behind a barrier: stall_shift_out moves the cars away from the lane into the boxes; pit_barrier_out /
# pit_barrier_along drop the wall collision in between (hide the barrier's own mesh with skip_meshes)
STALL_SHIFT_OUT = float(cfg.get("stall_shift_out", 0.0))
# stall 0 = the box nearest the pit exit, like every stock track (the player gets a front one; without a pace car stall the game puts the
# pace car 10 m ahead of stall 0, which is on top of another car when the numbers run the other way)
_pk = [int(np.argmin(np.linalg.norm((race["pit"]["mid"] - np.asarray(s_[0]))[:, [0, 2]], axis=1))) for s_ in race["stalls"]]
_ps = np.r_[0, np.cumsum(np.linalg.norm(np.diff(race["pit"]["mid"][:, [0, 2]], axis=0), axis=1))]; _fs = race["fast"]["mid"][:, [0, 2]]
_flap = float(np.linalg.norm(np.diff(_fs, axis=0), axis=1).sum())
if _pk and _ps[-1] > 0.7 * _flap:                                  # a pit file over a whole lap passes the stalls twice: match them all to the same pass
    _q = np.sort(_pk); _q = max(np.split(_q, np.where(np.diff(_ps[_q]) > 0.3 * _flap)[0] + 1), key=len); _in = np.where(np.abs(_ps - _ps[_q[len(_q) // 2]]) < 0.3 * _flap)[0]
    _pk = [int(_in[np.argmin(np.linalg.norm((race["pit"]["mid"][_in] - np.asarray(s_[0]))[:, [0, 2]], axis=1))]) for s_ in race["stalls"]]
if len(_pk) > 2 and _pk != sorted(_pk) and _pk != sorted(_pk, reverse=True):      # Sepang: boxes 22-25 stand before box 0; added stalls would land on them
    _o = sorted(range(len(_pk)), key=lambda i_: -_pk[i_]); race["stalls"] = [race["stalls"][i_] for i_ in _o]; _pk = [_pk[i_] for i_ in _o]
    log("stalls: the track's boxes are not numbered in a row -> sorted along pit road, stall 0 at the pit exit")
if len(_pk) > 1 and _pk[-1] > _pk[0]:
    race["stalls"] = list(race["stalls"])[::-1]; log("stalls: numbered from the pit entry -> turned round, stall 0 at the pit exit")
if cfg.get("pit_barrier_out") and "walls" in coll:
    _sp = np.array([s_[0] for s_ in race["stalls"]]); _pm0 = race["pit"]["mid"]
    _ra = _sp[-1] - _sp[0]; _ra[1] = 0; _ra /= np.linalg.norm(_ra)
    _ro = np.array([_ra[2], 0.0, -_ra[0]])
    if (_pm0[int(np.argmin(np.linalg.norm(_pm0 - _sp[len(_sp) // 2], axis=1)))] - _sp[len(_sp) // 2]) @ _ro > 0: _ro = -_ro   # away from the lane
    _Vw, _Tw = coll["walls"]; _C = _Vw[_Tw].mean(1).astype(float)
    _j = np.argmin(np.linalg.norm((_C[:, None, :] - _sp[None])[:, :, [0, 2]], axis=2), axis=1)
    _rel = _C - _sp[_j]; _out = _rel @ _ro; _al = (_C - _sp[0]) @ _ra; _L = (_sp[-1] - _sp[0]) @ _ra
    _o0, _o1 = cfg["pit_barrier_out"]; _a0, _a1 = cfg.get("pit_barrier_along", [-10, 10])
    _drop = (_out > _o0) & (_out < _o1) & (_al > _a0) & (_al < _L + _a1) & (_rel[:, 1] > -3.0) & (_rel[:, 1] < 25.0)   # (tall invisible wall: centres up to 11 m up)
    coll["walls"] = (_Vw, _Tw[~_drop])
    print(f"pit barrier: dropped {int(_drop.sum())} wall collision triangles {_o0}-{_o1} m beyond the car spots", flush=True)

# ---------------------------------------------------------------------------------------------------- 1. Road America's scenery off
SKY = re.compile(r"sky|cloud|dome|sun\b", re.I)
n_off = n_keep = 0
for pid, o in scene.objects.items():
    if o.type.name not in ("MeshRenderer", "BillboardRenderer", "SkinnedMeshRenderer"):
        continue
    d = o.read_typetree()
    if SKY.search(go_name(d["m_GameObject"]["m_PathID"])):
        n_keep += 1
        continue
    if d.get("m_Enabled"):
        d["m_Enabled"] = 0
        S.save(o, d); n_off += 1
log(f"Road America: {n_off} renderers switched off ({n_keep} sky pieces kept)")
n_aie = 0
for o in mono("AIException"):
    gpid = o.read_typetree()["m_GameObject"]["m_PathID"]; g = scene.objects[gpid].read_typetree()
    if g["m_IsActive"]:
        g["m_IsActive"] = False; S.save(scene.objects[gpid], g); n_aie += 1
log(f"Road America: {n_aie} AI zones (AIException) switched off")

# ---------------------------------------------------------------------------------------------------- 2. collision
for pid, o in scene.objects.items():                  # this parent is inactive in the donor: without it walls have no physics
    if o.type.name == "GameObject":
        g = o.read_typetree()
        if g["m_Name"] == "RoadAmerica_Trk_wallCollision" and not g["m_IsActive"]:
            g["m_IsActive"] = True
            S.save(o, g)
            log("collision: activated RoadAmerica_Trk_wallCollision")
            break
_boxes = 0
for pid, o in scene.objects.items():                  # Road America's solid boxes (Box_Collision_*) would stand on the new track as invisible walls
    if o.type.name == "BoxCollider":
        d = o.read_typetree()
        if d["m_Enabled"] and not d["m_IsTrigger"]:
            d["m_Enabled"] = False if isinstance(d["m_Enabled"], bool) else 0
            S.save(o, d); _boxes += 1
log(f"collision: {_boxes} solid boxes of the donor track turned off")
FAR = (np.array([[0, -500, 0], [1, -500, 0], [0, -500, 1]], np.float32), np.array([[0, 2, 1]]))
ROLE = {"polySurface683": "asphalt", "Curbs": "curbs", "Grass": "grass", "Sand": "sand"}
_skid_done = False
for pid, o in scene.objects.items():
    if o.type.name != "MeshCollider":
        continue
    d = o.read_typetree(); go = scene.objects[d["m_GameObject"]["m_PathID"]].read_typetree(); name = go["m_Name"]
    if name.startswith("CONE_"):
        continue
    tr = scene.objects[go["m_Component"][0]["component"]["m_PathID"]].read_typetree()
    fgo = scene.objects[scene.objects[tr["m_Father"]["m_PathID"]].read_typetree()["m_GameObject"]["m_PathID"]].read_typetree() if tr["m_Father"]["m_PathID"] else {}
    under_trk_wall = fgo.get("m_Name") == "RoadAmerica_Trk_wallCollision"
    if name in ROLE and ROLE[name] in coll:
        V, T = coll[ROLE[name]]
    elif name == "RoadAmerica_Trk_wallCollision_Skid" and under_trk_wall and not _skid_done:
        _skid_done = True
        V, T = coll["walls"]
    else:
        V, T = FAR
    mo = deref(scene, d["m_Mesh"]); cx = X if mo.assets_file is shared else S
    V = V.astype(np.float32); T = np.asarray(T)
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    N = np.zeros_like(V); np.add.at(N, T[:, 0], fn); np.add.at(N, T[:, 1], fn); np.add.at(N, T[:, 2], fn)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    U = np.zeros((len(V), 2), np.float32)
    write_mesh(cx, mo, mo.read_typetree()["m_Name"], V, N, np.c_[np.zeros((len(V), 3)), np.ones(len(V))], U, U, [T])
    log(f"collision {name}: {len(T)} triangles" + ("" if len(T) > 1 else " (unused)"))

# ---------------------------------------------------------------------------------------------------- 3. the AC track's scenery
smats = [o for o in shared.objects.values() if o.type.name == "Material"]
_md = {o.path_id: o.read_typetree() for o in smats}
_shn = {}
for o in shared.objects.values():
    if o.type.name == "Shader":
        try:
            _shn[o.path_id] = o.read().m_ParsedForm.m_Name
        except Exception:
            pass
_kw = lambda o: _md[o.path_id].get("m_ShaderKeywords") or ""
_std = [o for o in smats if _shn.get(_md[o.path_id]["m_Shader"]["m_PathID"]) == "Standard"]
_spc = [o for o in smats if _shn.get(_md[o.path_id]["m_Shader"]["m_PathID"]) == "Standard (Specular setup)"]
_simple = lambda o: not re.search(r"ALPHA|_EMISSION|PARALLAX|DETAIL|_METALLICGLOSSMAP", _kw(o))
tpl_opaque = next((o for o in sorted(_std, key=lambda o: len(_kw(o))) if _simple(o)), None) or min(_std, key=lambda o: len(_kw(o)))
tpl_opaque_norm = next((o for o in _std if _kw(o) == "_EMISSION _NORMALMAP"), tpl_opaque)
tpl_spec = next((o for o in _spc if _kw(o) == "_EMISSION"), None) or min(_spc, key=lambda o: len(_kw(o))) if _spc else tpl_opaque
tpl_spec_norm = next((o for o in _spc if _kw(o) == "_EMISSION _NORMALMAP _SPECGLOSSMAP"), tpl_spec)
tpl_cut = (next((o for o in _std if "_ALPHATEST_ON" in _kw(o) and "_GLOSSYREFLECTIONS_OFF" in _kw(o)), None)
           or next((o for o in _std if "_ALPHATEST_ON" in _kw(o) and not re.search(r"PARALLAX|DETAIL", _kw(o))), None))
tpl_cut_norm = next((o for o in _std if _kw(o) == "_ALPHATEST_ON _EMISSION _NORMALMAP"), tpl_cut)
if tpl_cut is None:
    tpl_cut, tpl_cut_norm = tpl_opaque, tpl_opaque_norm
tex_proto = next(o for o in shared.objects.values() if o.type.name == "Texture2D" and o.read_typetree()["m_TextureFormat"] == 10)
mesh_proto = next(o for o in shared.objects.values() if o.type.name == "Mesh")
tpl_go = None
for pid, o in scene.objects.items():
    if o.type.name != "GameObject":
        continue
    g = o.read_typetree()
    kinds = [scene.objects[c["component"]["m_PathID"]].type.name for c in g["m_Component"]]
    if kinds == ["Transform", "MeshFilter", "MeshRenderer"]:
        mr = scene.objects[g["m_Component"][2]["component"]["m_PathID"]].read_typetree()
        if not mr["m_StaticBatchInfo"]["subMeshCount"]:
            tpl_go = o
            break
tg = tpl_go.read_typetree()
tpl_tr, tpl_mf, tpl_mr = (scene.objects[c["component"]["m_PathID"]] for c in tg["m_Component"])
coll_go = next(o for o in scene.objects.values() if o.type.name == "GameObject" and o.read_typetree()["m_Name"] == "polySurface683")
ctr = scene.objects[coll_go.read_typetree()["m_Component"][0]["component"]["m_PathID"]].read_typetree()
parent = scene.objects[ctr["m_Father"]["m_PathID"]]
while scene.objects[parent.path_id].read_typetree()["m_Father"]["m_PathID"]:
    parent = scene.objects[scene.objects[parent.path_id].read_typetree()["m_Father"]["m_PathID"]]
parent_d = S.tree(parent)
assert abs(parent_d["m_LocalPosition"]["x"]) + abs(parent_d["m_LocalPosition"]["y"]) + abs(parent_d["m_LocalPosition"]["z"]) < 1e-3 and \
    abs(parent_d["m_LocalRotation"]["w"]) > 0.9999, "the scenery parent is not at the origin"
METAL = re.compile(r"Metal|Steel|Guardrail|Galv|Chrome|Armco", re.I)
ROAD = re.compile(r"ROAD|asphalt|track|rumble|kerb|curb|pit_?lane|rdline|roadlines", re.I)
CONCRETE = re.compile(r"Concrete|Jersey|Cement|Brick|Wall", re.I)
GLOSSY = re.compile(r"Vehicle|glass|window|TV_Stuff", re.I)
# soft shade decals (tree_shade, ao_ground, ...): as cut-outs they would be hard black patches
SKIP_MAT = re.compile(r"shadow|invisible|groove|skid|tree_?shade|ao_ground|weather_wall", re.I)
# big tracks (a material spread over more than TILE_FROM m): cut into tiles so the game can skip what is off screen, with a LODGroup
# (cloned from Road America's) that hides small things far away. (pattern, tile m, hidden beyond ~m at a 60 deg view)
TILE_FROM = 1500.0
BIG = float(np.linalg.norm(np.diff(race["fast"]["mid"], axis=0), axis=1).sum()) > 7000.0   # (tested shorter tracks stay as they were)
TILE_LOD = [(re.compile(r"plant|verge|flower|bush|grass_?bb", re.I), 125.0, 260.0), (re.compile(r"trim|kerb|curb|gutter|drain|footpath|sidewalk|window|"
            r"door|shutter|sign|lamp|metal|bark|post|street_names", re.I), 250.0, 650.0), (re.compile(r""), 250.0, 0.0)]
tpl_lod = next((o for o in scene.objects.values() if o.type.name == "LODGroup"), None)
_img = {}
_tex_done, _norm_done, _spec_done = {}, {}, {}


def image(name):
    if name not in _img:
        try:
            a = dds_tex.decode(texbytes[name])
        except Exception as e:
            log(f"  texture {name}: cannot decode ({e})"); _img[name] = None; return None
        im = Image.fromarray(a, "RGBA")
        if max(im.size) > TEX_MAX:
            f = TEX_MAX / max(im.size); im = im.resize((max(4, int(im.size[0] * f)), max(4, int(im.size[1] * f))), Image.LANCZOS)
        _img[name] = im
    return _img[name]


def ml_tint(layers, mat, gain=ML_GAIN):
    """ksMultilayer: mask-weighted mean colour of the detail layers (sRGB 0..1) x ML_GAIN, as the _Color multiplier"""
    m = image(layers.get("mask")) if layers.get("mask") else None
    w = (np.asarray(m.convert("RGBA")).reshape(-1, 4).mean(0) / 255.0) if m is not None else np.array([1.0, 0, 0, 0])
    acc, tot = np.zeros(3), 0.0
    for wi, ch in zip(w, "RGBA"):
        im = image(layers.get("detail" + ch)) if layers.get("detail" + ch) else None
        if im is None or wi < 0.02:
            continue
        acc += wi * np.asarray(im.convert("RGB")).reshape(-1, 3).mean(0) / 255.0; tot += wi
    if not tot:
        return None
    c = np.clip(acc / tot * gain, 0.05, 1.0)
    log(f"  multilayer {mat}: colour x {c.round(2).tolist()}")
    return tuple(float(x) for x in c)


def get_norm_tex(nname):
    if nname in _norm_done:
        return _norm_done[nname]
    im = image(nname)
    if im is None:
        _norm_done[nname] = None; return None
    a = np.ascontiguousarray(np.asarray(im.convert("RGBA"))[::-1]).copy()
    a[:, :, 1] = 255 - a[:, :, 1]               # AC (D3D) normal maps: green down -> Unity's green up
    a[:, :, 2] = 255; a[:, :, 3] = 255
    enc = dds_tex.encode(a, "normal", TEX_MAX)
    _norm_done[nname] = X.texture(tex_proto, f"AC_{nname}", (enc[0], enc[1], enc[2], enc[3], enc[4]), 0)
    return _norm_done[nname]


def get_spec_tex(spec_rgb, smooth_alpha):
    key = (spec_rgb, smooth_alpha)
    if key not in _spec_done:
        enc = dds_tex.encode(dds_tex.solid((spec_rgb, spec_rgb, spec_rgb, smooth_alpha), 8), "albedo", 8, force=dds_tex.DXT5)
        _spec_done[key] = X.texture(tex_proto, f"AC_spec_{spec_rgb}_{smooth_alpha}", (enc[0], enc[1], enc[2], enc[3], enc[4]), 1)
    return _spec_done[key]


n_obj = n_tri = n_lod = 0
for mat, g in sorted(vis.items()):
    V, N, U, T = g["V"].astype(np.float64), g["N"].astype(np.float64), g["U"].astype(np.float64), g["T"]
    if not len(T) or SKIP_MAT.search(mat) or g.get("blend") == 2:
        continue
    alpha = bool(g["alpha"])
    is_metal = bool(METAL.search(mat))
    is_road = bool(ROAD.search(mat))
    albedo_scale = 0.85 if is_road else 0.9
    img = image(g["tex_name"]) if g["tex_name"] else None
    ntex = get_norm_tex(g["norm_name"]) if g.get("norm_name") and not alpha else None
    if img is not None:
        key = (g["tex_name"], alpha)
        if key not in _tex_done:
            a = np.ascontiguousarray(np.asarray(img.convert("RGBA"))[::-1])
            if not alpha:
                a = a.copy(); a[:, :, 3] = 255
            enc = dds_tex.encode(a, "albedo", TEX_MAX, force=dds_tex.DXT5 if alpha else dds_tex.DXT1)
            _tex_done[key] = X.texture(tex_proto, f"AC_{g['tex_name']}", (enc[0], enc[1], enc[2], enc[3], enc[4]), 1)
        tex = _tex_done[key]
        colour = (albedo_scale,) * 3
        if g.get("layers"):
            is_ml = str(g.get("shader", "")).startswith("ksMultilayer")
            c_ = ml_tint(g["layers"], mat, ML_GAIN if is_ml else 1.0)
            if c_ and not is_ml:
                # *Detail shaders: AC draws lerp(diffuse, diffuse * detail, 1 - diffuse.a), a plain multiply without gain: the detail shows
                # where the diffuse alpha is low (alpha 1 = the diffuse alone); x albedo_scale like a plain material
                a_ = float(np.asarray(img.convert("RGBA"))[:, :, 3].mean()) / 255.0
                c_ = tuple(float(x) * albedo_scale for x in (np.array(c_) * (1 - a_) + a_))
                log(f"  detail {mat}: diffuse alpha {a_:.2f} -> colour x {np.round(c_, 2).tolist()}")
            colour = c_ or colour
        if g.get("variation") and image(g["variation"][0]) is not None:
            _pa = np.asarray(img.convert("RGBA"), float).reshape(-1, 4); _pa = _pa[_pa[:, 3] > 25] if alpha and (_pa[:, 3] > 25).any() else _pa; _dm = _pa[:, :3].mean(0)
            if _dm.max() - _dm.min() < 0.1 * _dm.max():              # only a colourless picture: elsewhere the picture has its own colour and looks right as it is
                c_ = np.asarray(image(g["variation"][0]).convert("RGB"), float).reshape(-1, 3).mean(0) / 255.0 * g["variation"][1]
                c_ = c_ / max(1.0, c_.max()) * albedo_scale; colour = tuple(float(x) for x in c_)
                log(f"  grass {mat}: grey picture, colour from its variation picture x {g['variation'][1]:.1f} -> {c_.round(2).tolist()}")
    else:
        enc = dds_tex.encode(dds_tex.solid((int(200 * albedo_scale),) * 3 + (255,), 8), "albedo", 8, force=dds_tex.DXT1)
        tex = X.texture(tex_proto, f"AC_{mat}_solid", (enc[0], enc[1], enc[2], enc[3], enc[4]), 1)
        colour = (1.0, 1.0, 1.0)
    if alpha:
        tpl_mat = tpl_cut
    elif is_metal:
        tpl_mat = tpl_opaque_norm if ntex is not None else tpl_opaque
    else:
        tpl_mat = tpl_spec_norm if ntex is not None else tpl_spec
    if is_road:
        spec_rgb, smooth_b, spec_f, gloss_f, bump_s = 48, 48, 0.18, 0.19, 0.9
    elif CONCRETE.search(mat):
        spec_rgb, smooth_b, spec_f, gloss_f, bump_s = 45, 36, 0.175, 0.14, 1.0
    elif GLOSSY.search(mat):
        spec_rgb, smooth_b, spec_f, gloss_f, bump_s = 60, 130, 0.24, 0.51, 0.85
    else:
        spec_rgb, smooth_b, spec_f, gloss_f, bump_s = 36, 28, 0.14, 0.11, 0.9
    spec_tex = get_spec_tex(spec_rgb, smooth_b) if (not alpha and not is_metal and ntex is not None) else None
    md = X.tree(tpl_mat)
    md["m_Name"] = f"AC_{mat}"
    envs = []
    for kk, v in md["m_SavedProperties"]["m_TexEnvs"]:
        v = copy.deepcopy(v)
        if kk == "_MainTex":
            v["m_Texture"] = pp(0, tex.path_id)
        elif kk == "_BumpMap" and ntex is not None:
            v["m_Texture"] = pp(0, ntex.path_id)
        elif kk == "_SpecGlossMap" and spec_tex is not None:
            v["m_Texture"] = pp(0, spec_tex.path_id)
        else:
            v["m_Texture"] = pp(0, 0)
        v["m_Scale"] = dict(x=1.0, y=1.0); v["m_Offset"] = dict(x=0.0, y=0.0)
        envs.append((kk, v))
    md["m_SavedProperties"]["m_TexEnvs"] = envs
    fl = dict(md["m_SavedProperties"]["m_Floats"])
    if alpha:
        g_val, sh_val, gr_val = 0.0, 0.0, 0.0
    elif is_metal:
        g_val, sh_val, gr_val = 0.45, 1.0, 1.0
    else:
        g_val, sh_val, gr_val = gloss_f, 1.0, 1.0
    fl.update({"_Glossiness": g_val, "_Metallic": 0.55 if is_metal else 0.0, "_Cutoff": 0.5, "_GlossMapScale": 1.0,
               "_OcclusionStrength": 0.0, "_BumpScale": bump_s, "_SpecularHighlights": sh_val, "_GlossyReflections": gr_val})
    md["m_SavedProperties"]["m_Floats"] = list(fl.items())
    md["m_SavedProperties"]["m_Colors"] = [(kk, dict(r=colour[0], g=colour[1], b=colour[2], a=1.0) if kk == "_Color" else
                                           dict(r=0.0, g=0.0, b=0.0, a=1.0) if kk == "_EmissionColor" else
                                           dict(r=spec_f, g=spec_f, b=spec_f, a=1.0) if (kk == "_SpecColor" and not is_metal) else v)
                                          for kk, v in md["m_SavedProperties"]["m_Colors"]]
    if alpha:
        md["m_ShaderKeywords"] = _kw(tpl_mat) if "_ALPHATEST_ON" in _kw(tpl_mat) else "_ALPHATEST_ON"
        fl2 = dict(md["m_SavedProperties"]["m_Floats"]); fl2.update({"_Mode": 1.0, "_ZWrite": 1.0, "_SrcBlend": 1.0, "_DstBlend": 0.0})
        md["m_SavedProperties"]["m_Floats"] = list(fl2.items())
        md["m_CustomRenderQueue"] = 2450
        if "stringTagMap" in md:
            md["stringTagMap"] = [("RenderType", "TransparentCutout")]
    else:
        md["m_ShaderKeywords"] = _kw(tpl_mat)
    md["m_LightmapFlags"] = 4
    mat_o = X.clone(tpl_mat, md)
    # one mesh holds at most 65535 vertices (16-bit indices in Unity 2017): split big groups by triangles
    chunks = []; cuts = [len(T)]; hide = 0.0
    if BIG and max(np.ptp(V[:, 0]), np.ptp(V[:, 2])) > TILE_FROM:
        _, tile_, hide = next(x for x in TILE_LOD if x[0].search(mat.split(":", 1)[-1]))
        ce_ = V[T].mean(1); id_ = np.floor(ce_[:, 0] / tile_).astype(np.int64) * 100003 + np.floor(ce_[:, 2] / tile_).astype(np.int64)
        od_ = np.argsort(id_, kind="stable"); T = T[od_]; id_ = id_[od_]; cuts = [int(x) for x in np.where(np.diff(id_))[0] + 1] + [len(T)]
    start = 0
    while start < len(T):
        end = min(next(c_ for c_ in cuts if c_ > start), start + 20000)
        while True:
            used = np.unique(T[start:end])
            if len(used) <= 65000 or end - start <= 1000:
                break
            end = start + (end - start) // 2
        chunks.append((start, end)); start = end
    for ci, (a0, a1) in enumerate(chunks):
        Tc = T[a0:a1]; used = np.unique(Tc); remap = np.full(len(V), -1); remap[used] = np.arange(len(used)); Tc = remap[Tc]
        Vc, Nc, Uc = V[used], N[used], U[used]
        mesh_o = X.clone(mesh_proto)
        tan = tangents(Vc, Nc, Uc, [Tc]).astype(np.float32)
        write_mesh(X, mesh_o, f"AC_{mat}_{ci}_Mesh", Vc.astype(np.float32), Nc.astype(np.float32), tan, Uc.astype(np.float32), Uc.astype(np.float32), [Tc])
        god = copy.deepcopy(tg)
        go_o = S.clone(tpl_go, god)
        trd = S.tree(tpl_tr); mfd = S.tree(tpl_mf); mrd = S.tree(tpl_mr)
        tr_o = S.clone(tpl_tr, trd); mf_o = S.clone(tpl_mf, mfd); mr_o = S.clone(tpl_mr, mrd)
        god.update(m_Name=f"AC_{mat}_{ci}", m_Layer=0, m_IsActive=True,
                   m_Component=[dict(component=pp(0, tr_o.path_id)), dict(component=pp(0, mf_o.path_id)), dict(component=pp(0, mr_o.path_id))])
        S.save(go_o, god)
        trd.update(m_GameObject=pp(0, go_o.path_id), m_Father=pp(0, parent.path_id), m_Children=[],
                   m_LocalPosition=dict(x=0.0, y=0.0, z=0.0), m_LocalRotation=dict(x=0.0, y=0.0, z=0.0, w=1.0), m_LocalScale=dict(x=1.0, y=1.0, z=1.0))
        S.save(tr_o, trd)
        mfd.update(m_GameObject=pp(0, go_o.path_id), m_Mesh=pp(SHARED_FID, mesh_o.path_id))
        S.save(mf_o, mfd)
        if hide and tpl_lod is not None:
            c0_, c1_ = Vc.min(0), Vc.max(0); sz_ = float((c1_ - c0_).max()); mid_ = (c0_ + c1_) / 2
            ld_ = S.tree(tpl_lod); ld_o = S.clone(tpl_lod, ld_); lod_ = copy.deepcopy(ld_["m_LODs"][0])
            lod_["screenRelativeHeight"] = float(min(0.9, sz_ / (2 * (hide + sz_ / 2) * 0.577))); lod_["fadeTransitionWidth"] = 0.0
            lod_["renderers"] = [dict(renderer=pp(0, mr_o.path_id))]
            ld_.update(m_GameObject=pp(0, go_o.path_id), m_LocalReferencePoint=dict(x=float(mid_[0]), y=float(mid_[1]), z=float(mid_[2])), m_Size=sz_,
                       m_FadeMode=0, m_AnimateCrossFading=False, m_LODs=[lod_], m_Enabled=True)
            S.save(ld_o, ld_); god["m_Component"].append(dict(component=pp(0, ld_o.path_id))); S.save(go_o, god); n_lod += 1
        mrd.update(m_GameObject=pp(0, go_o.path_id), m_Materials=[pp(SHARED_FID, mat_o.path_id)], m_Enabled=1,
                   m_CastShadows=0 if alpha and re.search(r"grass|edge", mat, re.I) else 1,
                   m_ReceiveShadows=1, m_LightmapIndex=65535, m_LightmapIndexDynamic=65535,
                   m_LightmapTilingOffset=dict(x=1.0, y=1.0, z=0.0, w=0.0), m_LightmapTilingOffsetDynamic=dict(x=1.0, y=1.0, z=0.0, w=0.0),
                   m_StaticBatchInfo=dict(firstSubMesh=0, subMeshCount=0), m_StaticBatchRoot=pp(0, 0), m_ProbeAnchor=pp(0, 0), m_LightProbeUsage=1)
        if "m_LightProbeVolumeOverride" in mrd:
            mrd["m_LightProbeVolumeOverride"] = pp(0, 0)
        S.save(mr_o, mrd)
        parent_d["m_Children"].append(pp(0, tr_o.path_id))
        n_obj += 1
    n_tri += len(T)
S.save(parent, parent_d)
_img.clear()
log(f"AC scenery: {n_obj} objects ({n_lod} hidden far away), {n_tri} triangles, {len(_tex_done)} albedo + {len([x for x in _norm_done.values() if x])} normal textures")


# ---------------------------------------------------------------------------------------------------- 4. racing data
def world_of(tpid):
    M = np.eye(4)
    while tpid:
        t = scene.objects[tpid].read_typetree()
        q = t["m_LocalRotation"]; x, y, z, w = q["x"], q["y"], q["z"], q["w"]
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        L_ = np.eye(4); L_[:3, :3] = R * np.array([t["m_LocalScale"][k] for k in "xyz"]); L_[:3, 3] = [t["m_LocalPosition"][k] for k in "xyz"]
        M = L_ @ M; tpid = t["m_Father"]["m_PathID"]
    return M


def obj_matrix(o):
    g = scene.objects[o.read_typetree()["m_GameObject"]["m_PathID"]].read_typetree()
    return world_of(g["m_Component"][0]["component"]["m_PathID"])


def put(o, data):
    b = o.get_raw_data()
    o.set_raw_data(b[:mono_header(b)] + data)


def to_local(P, Md, vec=False):
    A = np.linalg.inv(Md)
    return P @ A[:3, :3].T + (0 if vec else A[:3, 3])


def pair_side(P):
    L, R = P[0::2], P[1::2]; M = (L + R) / 2; d = np.gradient(M, axis=0)
    return np.sign(d[:, 0] * (R - L)[:, 2] - d[:, 2] * (R - L)[:, 0])


def side_of(d, rel):
    return np.sign(d[0] * rel[2] - d[2] * rel[0])


def resample(P, step, closed):
    """indices along polyline P at ~step m"""
    seg = np.linalg.norm(np.diff(np.r_[P, P[:1]] if closed else P, axis=0), axis=1)
    s = np.r_[0, np.cumsum(seg)]
    tot = s[-1]; n = max(2, int(round(tot / step)))
    want = np.linspace(0, tot, n, endpoint=not closed)
    return want, s


def interp_line(A, s_src, want, closed):
    A2 = np.r_[A, A[:1]] if closed else A
    return np.stack([np.interp(want, s_src, A2[:, j]) for j in range(A.shape[1])], 1)


cls_go = lambda c, go: next(o for o in mono(c) if go_name(o.read_typetree()["m_GameObject"]["m_PathID"]) == go)


def read_line(o):
    Md = obj_matrix(o); b = o.get_raw_data(); p = mono_header(b); n = struct.unpack_from("<i", b, p)[0]
    return np.frombuffer(b, "<f4", n * 3, p + 4).reshape(-1, 3).astype(np.float64) @ Md[:3, :3].T + Md[:3, 3], Md


# Road America's own data (conventions), read before anything is overwritten
o_cl, o_pl = cls_go("MGICenterline", "Centerline"), cls_go("MGICenterline", "PitLine1")
RA_cl, Md_cl = read_line(o_cl)
RA_pl, Md_pl = read_line(o_pl)
o_sf = mono("MGISFLine")[0]; Md_sf = obj_matrix(o_sf); b = o_sf.get_raw_data(); p = mono_header(b)
RA_sf = np.frombuffer(b, "<f4", 6, p).reshape(2, 3).astype(np.float64) @ Md_sf[:3, :3].T + Md_sf[:3, 3]
o_st = mono("MGIPitStalls")[0]; Md_st = obj_matrix(o_st); b = o_st.get_raw_data(); p = mono_header(b); n_ra = struct.unpack_from("<i", b, p)[0]
RA_st = np.array([struct.unpack_from("<3f3fiiq", b, p + 4 + i * 40)[:3] for i in range(n_ra)]) @ Md_st[:3, :3].T + Md_st[:3, 3]
# each stall's pitwall_banner (PPtr, last 12 bytes): MGIPitboxController draws a stall's war wagon only when it has one,
# beside it. With null pointers no pit boxes are drawn
RA_banner = [b_ for b_ in (struct.unpack_from("<3f3fiiq", b, p + 4 + i * 40)[8] for i in range(n_ra)) if b_]
cl_step = np.median(np.linalg.norm(np.diff(RA_cl[0::2], axis=0), axis=1)); pl_step = np.median(np.linalg.norm(np.diff(RA_pl[0::2], axis=0), axis=1))
want_cl = np.sign(np.median(pair_side(RA_cl))); want_pl = np.sign(np.median(pair_side(RA_pl)))
RA_mid = (RA_cl[0::2] + RA_cl[1::2]) / 2
i_sf = np.argmin(np.linalg.norm(RA_mid - RA_sf.mean(0), axis=1)); d_sf = RA_mid[(i_sf + 1) % len(RA_mid)] - RA_mid[i_sf]
want_sf = side_of(d_sf, RA_sf[1] - RA_sf[0])
RA_plm = (RA_pl[0::2] + RA_pl[1::2]) / 2; RA_pld = np.gradient(RA_plm, axis=0)
k_ = [np.argmin(np.linalg.norm(RA_plm - s, axis=1)) for s in RA_st]
ra_stall_side = np.sign(np.median([side_of(RA_pld[k], s - RA_plm[k]) for k, s in zip(k_, RA_st)]))
log(f"Road America: Centerline {len(RA_cl) // 2} pairs every {cl_step:.1f} m, PitLine1 {len(RA_pl) // 2} pairs every {pl_step:.1f} m, "
    f"{n_ra} stalls (side {ra_stall_side:+.0f}), start/finish order {want_sf:+.0f}")

def _nearest_track(P, q, dy_max=3.5):
    """Index in P nearest to q in (x, z), preferring points within dy_max vertically (bridges/underpasses)."""
    d_xz = np.linalg.norm((P - q)[:, [0, 2]], axis=1)
    ok = np.abs(P[:, 1] - q[1]) <= dy_max
    if ok.any():
        idx = np.where(ok)[0]
        return int(idx[int(np.argmin(d_xz[idx]))])
    return int(np.argmin(d_xz))

def _cross_2d(m, a, b, closed=True):
    """Fractional indices where segment a->b crosses polyline m in (x, z) (endpoint-safe & deduplicated)."""
    raw = []
    a2, e = a[[0, 2]], (b - a)[[0, 2]]
    nm_ = len(m)
    for i in range(nm_ if closed else nm_ - 1):
        p0 = m[i][[0, 2]]; d0 = m[(i + 1) % nm_][[0, 2]] - p0
        den = d0[0] * e[1] - d0[1] * e[0]
        if abs(den) > 1e-9:
            w0 = a2 - p0; t = (w0[0] * e[1] - w0[1] * e[0]) / den; u = (w0[0] * d0[1] - w0[1] * d0[0]) / den
            if -1e-3 <= t <= 1 + 1e-3 and -1e-3 <= u <= 1 + 1e-3:
                raw.append(((i + np.clip(t, 0.0, 1.0)) % (nm_ if closed else 1e18), float(np.clip(u, 0.0, 1.0))))
    out = []
    for fi, fu in sorted(raw, key=lambda x: x[0]):
        if not out or (min((fi - out[-1][0]) % nm_, (out[-1][0] - fi) % nm_) if closed else abs(fi - out[-1][0])) > 0.5:
            out.append((fi, fu))
    return out

import ac_pit as _ac_pit
_coll_g = {k_: _ac_pit.Grid2D(coll[k_][0], coll[k_][1], cell=20.0) for k_ in coll if len(coll[k_][1])}
_gnd_g = [(k_ in ("asphalt", "curbs"), _coll_g[k_]) for k_ in coll if k_ != "walls" and k_ in _coll_g]
_surf_g = [_coll_g[k_] for k_ in ("asphalt", "curbs") if k_ in _coll_g]
_asph_g = _coll_g.get("asphalt")

# racing line edges from AC's fast lane, starting at the start / finish line
fa = race["fast"]
sfa, sfb = race["sf"]
i0 = int(np.argmin(np.linalg.norm(fa["mid"][:, [0, 2]] - ((sfa + sfb) / 2)[[0, 2]], axis=1)))
roll = lambda A: np.roll(A, -i0, axis=0)
mid, Le, Re = roll(fa["mid"]), roll(fa["left"]), roll(fa["right"])
want, s_src = resample(mid, cl_step, True)
# long laps: no more pairs than the longest stock lines (Road America, Mid-Ohio: 1249), packed where
# the road bends (stock lines are uneven too, 1.2-54 m); LAP_PAIRS_MAX is a tested value, no engine limit was found for the Centerline
LAP_PAIRS_MAX = int(cfg.get("lap_pairs_max", 1249))
if len(want) > LAP_PAIRS_MAX:
    _q = np.arange(0, s_src[-1], 1.0); _xz = interp_line(mid, s_src, _q, True)[:, [0, 2]]
    _dq = np.roll(_xz, -6, 0) - np.roll(_xz, 6, 0); _hq = np.unwrap(np.arctan2(_dq[:, 0], _dq[:, 1]))
    _kq = np.abs(np.gradient(_hq)); _kq = np.convolve(np.r_[_kq[-20:], _kq, _kq[:20]], np.ones(41) / 41, "valid")
    _w = 1.0 + np.minimum(_kq * 60.0, 3.0)                        # up to 4 x denser from ~20 m radius
    _cw = np.r_[0, np.cumsum(_w)]
    want = np.interp(np.arange(LAP_PAIRS_MAX) * _cw[-1] / LAP_PAIRS_MAX, _cw, np.r_[_q, s_src[-1]])
    _dw = np.diff(np.r_[want, s_src[-1]])
    log(f"Centerline: long lap -> {len(want)} pairs, {_dw.min():.1f} m apart in corners .. {_dw.max():.1f} m on straights")
Lr, Rr = interp_line(Le, s_src, want, True), interp_line(Re, s_src, want, True)
if _asph_g is not None:
    _ym = interp_line(mid, s_src, want, True)[:, 1]
    _n_bh = 0
    for _arr in (Lr, Rr):
        for _k in range(len(_arr)):
            _yh, _ = _asph_g.ray_down_near(_arr[_k, 0], _arr[_k, 2], _ym[_k], half_span=4.5)
            if _yh is not None and abs(_yh - _arr[_k, 1]) > 0.05:
                _arr[_k, 1] = _yh; _n_bh += 1
    if _n_bh:
        log(f"Centerline: {_n_bh} edge points projected onto banked asphalt surface")
P = np.empty((2 * len(Lr), 3)); P[0::2], P[1::2] = Lr, Rr
if np.sign(np.median(pair_side(P))) != want_cl:
    P = P.reshape(-1, 2, 3)[:, ::-1].reshape(-1, 3)
log(f"Centerline: {len(P) // 2} edge pairs (every {s_src[-1] / len(Lr):.1f} m, lap {s_src[-1]:.0f} m), "
    f"{np.mean(pair_side(P) == want_cl) * 100:.0f} % in Road America's order")
CL = P                                                            # written after the stalls (index 0 placement)

# start / finish: AC's timing gate, trimmed to the track edges where it crosses the racing line
a_, b_ = CL[0], CL[1]
SF = np.array([a_, b_]) if side_of(mid[1] - mid[0], b_ - a_) == want_sf else np.array([b_, a_])
# the game walks the pit lane's points and lets their lap position drop back to 0 at one place only: where the pit lane crosses
# the start / finish line. Any other drop of more than 5 track points is its "pitlane lonidx seems to go in reverse...?" error
# (no cars, black screen). Stock lines cross the pit lane too, so a line that was trimmed to the track edges is stretched along
# itself across the pit lane (+ SF_MARGIN m) when the pit lane passes it
SF_MARGIN = 3.0
_u = (SF[1] - SF[0]); _u[1] = 0; _len = np.linalg.norm(_u); _u /= _len
_pmid = race["pit"]["mid"]
for i in range(len(_pmid) - 1):
    c0, c1 = _pmid[i], _pmid[i + 1]
    r_, s_ = _u[[0, 2]], (c1 - c0)[[0, 2]]; den = r_[0] * s_[1] - r_[1] * s_[0]
    if abs(den) < 1e-9:
        continue
    q = (c0 - SF[0])[[0, 2]]
    t = (q[0] * s_[1] - q[1] * s_[0]) / den; w = (q[0] * r_[1] - q[1] * r_[0]) / den
    if 0 <= w <= 1 and -80 < t < _len + 80:                  # the pit lane crosses the line (extended) within 80 m
        if t > _len:
            SF[1] = SF[0] + _u * (t + PIT_HALF + SF_MARGIN); SF[1][1] = SF[0][1]
        elif t < 0:
            SF[0] = SF[1] - _u * (_len - t + PIT_HALF + SF_MARGIN); SF[0][1] = SF[1][1]
        _t_pit = t; _p_cross = c0 + (c1 - c0) * w
        log(f"start / finish: crosses the pit lane at point {i} ({t:.1f} m along it) - line now {np.linalg.norm(SF[1] - SF[0]):.1f} m")
        _sf_hits = _cross_2d((CL[0::2] + CL[1::2]) / 2, SF[0], SF[1], True)
        if len(_sf_hits) > 1:
            _clm = (CL[0::2] + CL[1::2]) / 2
            _cands = []
            for _fi, _fu in _sf_hits:
                _ii = int(_fi) % len(_clm); _fr = _fi - int(_fi)
                _hp = _clm[_ii] * (1 - _fr) + _clm[(_ii + 1) % len(_clm)] * _fr
                _ht = float((_hp - SF[0])[[0, 2]] @ _u[[0, 2]])
                _cands.append((abs(_ht - _t_pit), _ht, _hp, _ii))
            _cands.sort(key=lambda x: x[0])
            _t_ov, _hp_ov = _cands[0][1], _cands[0][2]
            _t_others = [x[1] for x in _cands[1:]]
            _i0_ov = _nearest_track(fa["mid"], _hp_ov, dy_max=4.0)
            _le_ov, _re_ov = fa["left"][_i0_ov], fa["right"][_i0_ov]
            _t_e = sorted([float((_le_ov - SF[0])[[0, 2]] @ _u[[0, 2]]), float((_re_ov - SF[0])[[0, 2]] @ _u[[0, 2]])])
            _t_lo = min(_t_e[0], _t_pit - PIT_HALF - SF_MARGIN)
            _t_hi = max(_t_e[1], _t_pit + PIT_HALF + SF_MARGIN)
            for _to in _t_others:
                _io = _nearest_track(fa["mid"], SF[0] + _u * _to, dy_max=4.0)
                _oe = sorted([float((fa["left"][_io] - SF[0])[[0, 2]] @ _u[[0, 2]]), float((fa["right"][_io] - SF[0])[[0, 2]] @ _u[[0, 2]])])
                if _to < _t_ov:
                    _t_lo = max(_t_lo, _oe[1] + 0.5)
                else:
                    _t_hi = min(_t_hi, _oe[0] - 0.5)
            _sf_orig = SF[0].copy(); _sf_y = float(_hp_ov[1])
            _pa = _sf_orig + _u * _t_lo; _pb = _sf_orig + _u * _t_hi; _pa[1] = _pb[1] = _sf_y
            _d_ov = fa["mid"][(_i0_ov + 1) % len(fa["mid"])] - fa["mid"][_i0_ov]
            SF = np.array([_pa, _pb]) if side_of(_d_ov, _pb - _pa) == want_sf else np.array([_pb, _pa])
            log(f"start / finish: twin straights detected ({len(_sf_hits)} Centerline crossings) -> moved SF to pit-side straight (fa[{_i0_ov}], span {_t_lo:.1f}..{_t_hi:.1f} m, len {np.linalg.norm(SF[1]-SF[0]):.1f} m)")
            i0 = _i0_ov; mid, Le, Re = roll(fa["mid"]), roll(fa["left"]), roll(fa["right"])
            _i_cl_ov = _nearest_track(_clm, _hp_ov, dy_max=4.0)
            CL = np.roll(CL.reshape(-1, 2, 3), -_i_cl_ov, axis=0).reshape(-1, 3)
        break
else:
    log("start / finish: the pit lane does not pass it (pit lane does not cross the lap start)")
put(o_sf, to_local(SF, Md_sf).astype("<f4").tobytes())
log(f"start / finish: {SF.round(1).tolist()} (AC gate centre {((sfa + sfb) / 2).round(1).tolist()})")

# stalls: AC_PIT_0..34 (+ more along the lane up to N_STALLS), each moved STALL_OUT m (negative: away from the lane)
def _ray(o, d, V, T):
    A = V[T[:, 0]]; e1 = V[T[:, 1]] - A; e2 = V[T[:, 2]] - A
    p_ = np.cross(d, e2); det = np.einsum("ij,ij->i", e1, p_); ok = np.abs(det) > 1e-9
    inv = np.where(ok, 1 / np.where(ok, det, 1), 0); s_ = o - A
    u = np.einsum("ij,ij->i", s_, p_) * inv; q_ = np.cross(s_, e1); v_ = (q_ @ d) * inv; t_ = np.einsum("ij,ij->i", e2, q_) * inv
    # a ray through a shared edge must hit one of the two triangles
    h_ = ok & (u >= -1e-6) & (v_ >= -1e-6) & (u + v_ <= 1 + 1e-6) & (t_ > 0)
    return float(t_[h_].min()) if h_.any() else None


_gnd = [tuple(np.asarray(x) for x in coll[k_]) for k_ in coll if k_ != "walls"]
_wal = tuple(np.asarray(x) for x in coll["walls"]) if "walls" in coll else None
def ground_y(x):
    best = None
    for _, G_ in _gnd_g:
        for yh_, _ in G_.ray_down_all(x[0], x[2], x[1] + 4.0, tmax=12.0):
            if best is None or yh_ > best:
                best = yh_
    return best



pi = race["pit"]; pm = pi["mid"]
_fl, _fr = fa["left"], fa["right"]; _fm = (_fl + _fr) / 2; _fhw = np.linalg.norm((_fl - _fr)[:, [0, 2]], axis=1) / 2
_out = np.array([np.linalg.norm((x - _fm[j])[[0, 2]]) - _fhw[j]          # nearest in x/z with height check (bridges)
                 for x in pm for j in [_nearest_track(_fm, x)]])
_sl = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pm, axis=0), axis=1))]
_off = np.where(_out > 1.0)[0]
# some authors recorded pit_lane.ai over a whole lap (Sepang: pits, then the lap, past the pits again: 6.7 km). Only the stretch off the track around the
# stalls is pit road: it ends where the line has been back on the track for PIT_BACK m
_pit_lap = float(np.linalg.norm(np.diff(np.asarray(fa["mid"], float)[:, [0, 2]], axis=0), axis=1).sum()); PIT_BACK = 60.0
if len(_off) and race["stalls"] and _sl[-1] > 0.7 * _pit_lap:
    _k = [int(np.argmin(np.linalg.norm((pm - s_[0])[:, [0, 2]], axis=1))) for s_ in race["stalls"]]
    def _edge(i, step):
        last = i
        while 0 <= i < len(pm) and abs(_sl[i] - _sl[last]) <= PIT_BACK:
            if _out[i] > 1.0: last = i
            i += step
        return last
    _k = np.sort(_k); _grp = np.split(_k, np.where(np.diff(_sl[_k]) > 0.3 * _pit_lap)[0] + 1); _k = max(_grp, key=len)   # stalls matched to both passes: the pass with more
    _e0, _e1 = _edge(int(_k[len(_k) // 2]), -1), _edge(int(_k[len(_k) // 2]), 1); _keep = _off[(_off >= _e0) & (_off <= _e1)]
    if len(_keep) > 2 and _e0 <= _k[0] and _e1 >= _k[-1]:          # never cut stalls off
        log(f"pit lane: the file covers {_sl[-1]:.0f} m of a {_pit_lap:.0f} m lap -> only the part around the stalls is used, {_sl[_e0]:.0f}..{_sl[_e1]:.0f} m"); _off = _keep
if len(_off):
    _a = int(np.searchsorted(_sl, _sl[_off[0]] - PIT_LEAD)); _b = int(np.searchsorted(_sl, _sl[_off[-1]] + PIT_LEAD))
    _a = max(_a, 0); _b = min(_b, len(pm) - 1)
    # entry: where pit road gets grass or a wall between it and the track (before that it can be one wide apron with the track, and
    # the AI would take over far too early). The exit keeps the simpler rule: lanes often merge on shared tarmac
    _surf = [tuple(np.asarray(x) for x in coll[k_]) for k_ in ("asphalt", "curbs") if k_ in coll]
    def _on_surf(q):
        return any(bool(G_.ray_down_all(q[0], q[2], q[1] + 5.0, tmax=12.0)) for G_ in _surf_g)
    if _surf:
        for i_ in range(_off[0], len(pm) // 2):
            x_ = pm[i_]; j_ = _nearest_track(_fm, x_); q_ = _fm[j_]
            v_ = q_ - x_; v_[1] = 0; d_ = np.linalg.norm(v_)
            gap_ = sum(not _on_surf(x_ + (q_ - x_) * t) for t in np.linspace(0.05, 0.95, 19)) >= 3
            wal_ = _wal is not None and d_ > 0.1 and (lambda t: t is not None and t < d_)(_ray(x_ + [0, 0.5, 0], v_ / d_, *_wal))
            if gap_ or wal_:
                _a2 = max(int(np.searchsorted(_sl, _sl[i_] - ENTRY_LEAD)), _a)
                log(f"pit lane: grass / wall between it and the track from {_sl[i_]:.0f} m -> AI takes over at {_sl[_a2]:.0f} m "
                    f"(was {_sl[_a]:.0f} m)")
                _a = _a2; break
    # the AI drives the pit lane from PitLine1's start. Started close to the first stall (41 m), it arrives at ~135 mph and overshoots;
    # stock pit lines start 124-330 m before it, on the track. AC's pit_lane.ai leaves the racing line at the corner exit and holds
    # the pit side of the straight, so the pit line starts where it splits from the racing line (PIT_SPLIT m apart, staying apart up to
    # the lane). The entry trigger / speed warning boxes still slide off the track
    PIT_SPLIT = float(cfg.get("pit_split", 2.0))
    PIT_SPLIT_MAX = float(cfg.get("pit_split_max", 300.0))     # never more than this much earlier than before
    if PIT_SPLIT > 0:
        _rl = np.asarray(fa["mid"], float)[:, [0, 2]]
        def _seg_d(x):                                          # distance to the line, not to its nearest vertex
            k = _nearest_track(fa["mid"], np.asarray(x, float)); x = np.asarray(x, float)[[0, 2]]; best = np.linalg.norm(_rl[k] - x)
            for k2 in ((k - 1) % len(_rl), (k + 1) % len(_rl)):
                a_, b_ = _rl[k], _rl[k2]; ab = b_ - a_; t = np.clip((x - a_) @ ab / max(ab @ ab, 1e-9), 0, 1)
                best = min(best, np.linalg.norm(a_ + t * ab - x))
            return best
        _sep = np.array([_seg_d(x) for x in pm[:_a + 1]])
        _i = _a
        # walk back while apart; one close point alone does not stop it, two in a row do
        while _i > 0 and _sl[_a] - _sl[_i - 1] <= PIT_SPLIT_MAX and (_sep[_i - 1] > PIT_SPLIT or (_i > 1 and _sep[_i - 2] > PIT_SPLIT)):
            _i -= 1
        if _i > 0 and _sl[_a] - _sl[_i - 1] > PIT_SPLIT_MAX:   # never met the racing line: keep the old start
            log(f"pit lane: does not meet the racing line within {PIT_SPLIT_MAX:.0f} m before {_sl[_a]:.0f} m -> start kept")
            _i = _a
        elif _i == 0 and _sep[0] > PIT_SPLIT:
            log("pit lane: apart from the racing line all the way back to its first point -> start kept"); _i = _a
        if _i < _a:
            log(f"pit lane: splits from the racing line ({PIT_SPLIT} m) at {_sl[_i]:.0f} m (corner exit) -> AI pit lane starts there "
                f"(was {_sl[_a]:.0f} m)")
            _a = _i
    if _b - _a < 3:                                             # never cut it to a point
        _a, _b = 0, len(pm) - 1
    log(f"pit lane: leaves the track at {_sl[_off[0]]:.0f} m, rejoins at {_sl[_off[-1]]:.0f} m of {_sl[-1]:.0f} m -> kept "
        f"{_sl[_a]:.0f}..{_sl[_b]:.0f} m (lead {PIT_LEAD:.0f} m)")
    pm = pm[_a:_b + 1]
pd = np.gradient(pm, axis=0); pd /= np.linalg.norm(pd, axis=1, keepdims=True)
spos = [s[0] for s in race["stalls"]]
if cfg.get("stalls_spread") and len(spos) > N_STALLS > 1:         # AC's boxes are too close together for stock cars: fewer, spread over the whole row
    _P = np.array(spos, float); _a = np.r_[0, np.cumsum(np.linalg.norm(np.diff(_P, axis=0), axis=1))]
    spos = [np.array([np.interp(w_, _a, _P[:, c_]) for c_ in range(3)]) for w_ in np.linspace(0, _a[-1], N_STALLS)]
    log(f"stalls: {len(_P)} AC spots {_a[-1] / (len(_P) - 1):.2f} m apart -> {N_STALLS} stalls {_a[-1] / (N_STALLS - 1):.2f} m apart over the same row")
if STALL_SHIFT_OUT:
    _sh = []
    for x in spos:
        k = int(np.argmin(np.linalg.norm((pm - x)[:, [0, 2]], axis=1))); dl = pm[k] - x; dl[1] = 0; dl /= max(np.linalg.norm(dl), 1e-9)
        x = np.array(x) - dl * STALL_SHIFT_OUT; g_ = ground_y(x)
        if g_ is not None: x[1] = g_
        _sh.append(x)
    spos = _sh
    log(f"stalls: AC car spots moved {STALL_SHIFT_OUT} m away from the lane (into the painted boxes)")
sk = [int(np.argmin(np.linalg.norm(pm - s, axis=1))) for s in spos]
lr_side = np.sign(np.median([side_of(pd[k], s - pm[k]) for k, s in zip(sk, spos)]))
spacing = np.median(np.linalg.norm(np.diff(np.array(spos), axis=0), axis=1))
lat_off = np.median([np.linalg.norm((s - pm[k])[[0, 2]]) for k, s in zip(sk, spos)])
s_lane = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pm, axis=0), axis=1))]
step_dir = np.sign(sk[-1] - sk[0])                                # the stall numbers run this way along the lane
# fewer AC spots than Heat 5 stalls: the AC spots stay (their boxes are painted on the ground) and the extra stalls continue the row
# past its ends, one spacing at a time, alternately at the exit / entry end, only where there is ground under the car
if len(spos) < N_STALLS:
    _ends = [(np.array(spos[0]), np.array(spos[0]) - np.array(spos[1])), (np.array(spos[-1]), np.array(spos[-1]) - np.array(spos[-2]))]
    def _clear(q):                                                   # nearest wall from the car, any horizontal direction
        if _wal is None: return 99.0
        h_ = [_ray(q + [0, 0.5, 0], np.array([np.cos(a), 0.0, np.sin(a)]), *_wal) for a in np.linspace(0, 2 * np.pi, 24, endpoint=False)]
        return min([t for t in h_ if t is not None] or [99.0])
    _n = [0, 0]; _dead = [False, False]; _side = 0; _prev = [_ends[0][0].copy(), _ends[1][0].copy()]
    while len(spos) < N_STALLS and not all(_dead):
        if _dead[_side]:
            _side ^= 1; continue
        e0, dv = _ends[_side]; dv = dv.copy(); dv[1] = 0; dv /= np.linalg.norm(dv)
        _n[_side] += 1
        x = _prev[_side] + dv * spacing                               # one AC spacing on from the last stall at this end
        why = ""
        for _it in range(5):                                          # wall closer than CAR_CLEAR (the paddock wall angles in at the
            k = int(np.argmin(np.linalg.norm((pm - x)[:, [0, 2]], axis=1)))   #  exit end): move
            lane_dir = (pm[k] - x); lane_dir[1] = 0; lane_dir /= max(np.linalg.norm(lane_dir), 1e-9)   # toward the lane
            _gy = ground_y(x)
            if _gy is not None: x[1] = _gy                            # clearance at the car's own height
            c_ = _clear(x)
            if c_ >= CAR_CLEAR or _it == 4: break                     # k / lane_dir always match the final x
            x = x + lane_dir * (CAR_CLEAR - c_ + 0.1)
        g0, gc = ground_y(e0), ground_y(x)
        d_lane = float(np.min(np.linalg.norm((pm - x)[:, [0, 2]], axis=1)))
        if g0 is None or gc is None or abs(gc - g0) > 0.8: why = "no ground"
        elif _clear(x) < CAR_CLEAR - 0.3: why = "too close to a wall"
        elif d_lane < PIT_HALF + 1.5: why = "would sit in the lane"
        elif np.linalg.norm((x - (e0 + dv * spacing * _n[_side]))[[0, 2]]) > 3.0: why = "a wall pushes it out of the row"
        elif d_lane - STALL_OUT > 17.5: why = "too far from the lane (game limit 20 m to a pit line node)"
        if why or _n[_side] > 8:
            log(f"  {('stall 0', 'last AC stall')[_side]} end: no more stalls ({why or 'max 8'})")
            _dead[_side] = True; _side ^= 1; continue
        x[1] = e0[1] + (gc - g0); _prev[_side] = x.copy()
        spos.append(x); sk.append(k)
        log(f"  extra stall {len(spos) - 1}: {('stall 0', 'last AC stall')[_side]} end + {spacing * _n[_side]:.0f} m, "
            f"{float(np.linalg.norm((x - e0 - dv * spacing * _n[_side])[[0, 2]])):.1f} m toward the lane, wall {_clear(x):.1f} m")
        _side ^= 1
    if len(spos) < N_STALLS:
        # still short: N_STALLS evenly along the extended row (AC spots + the extras found), slightly closer than AC's spacing
        _P = np.array(spos); _pr = (_P - _P[0])[:, [0, 2]] @ ((_P[len(race["stalls"]) - 1] - _P[0])[[0, 2]])
        _P = _P[np.argsort(_pr)]; _a = np.r_[0, np.cumsum(np.linalg.norm(np.diff(_P, axis=0), axis=1))]
        spos = [np.array([np.interp(w_, _a, _P[:, c_]) for c_ in range(3)]) for w_ in np.linspace(0, _a[-1], N_STALLS)]
        sk = [int(np.argmin(np.linalg.norm(pm - x, axis=1))) for x in spos]
        spacing = _a[-1] / (N_STALLS - 1)
        log(f"  {len(_P)} spots with ground -> {N_STALLS} stalls evenly along them, {spacing:.2f} m apart")
spos = np.array(spos)
# every car spot on the ground (AC_PIT markers can float 1-2.5 m up)
_ns = 0
for i in range(len(spos)):
    g_ = ground_y(spos[i])
    if g_ is not None and abs(spos[i][1] - g_) > 0.05:
        spos[i][1] = g_; _ns += 1
if _ns:
    log(f"stalls: {_ns} car spots set down onto the ground")
_ra_ = spos[-1] if len(spos) == len(race["stalls"]) else np.array(race["stalls"][-1][0]); _a0 = np.array(race["stalls"][0][0])
_ord = np.argsort((spos - _a0)[:, [0, 2]] @ (_ra_ - _a0)[[0, 2]], kind="stable")     # AC's own order along the row
spos = spos[_ord]; sk = [sk[i] for i in _ord]
_latd = [float(np.linalg.norm((x - pm[k])[[0, 2]])) for x, k in zip(spos, sk)]
log(f"  stall distance from the pit lane: {min(_latd):.1f}..{max(_latd):.1f} m; lane index {min(sk)}..{max(sk)} of {len(pm)}")
# the whole car clear of walls, not just its middle (barriers can angle in at the exit end): rays away from the lane from 5 points
# along the car (5.2 m), the car's side (1.05 m out) at least CAR_GAP from any wall, else the car moves toward the lane
CAR_GAP = float(cfg.get("car_gap", 0.6))
CAR_HALF = 1.1                                                    # half a car's width incl. mirrors
# cars point along their own row (parallel to the wall beside them), not along the lane, which may bend
_rowf = []
for i in range(len(spos)):
    k = sk[i]; nb_ = spos[min(i + 1, len(spos) - 1)] - spos[max(i - 1, 0)]; nb_[1] = 0
    nb_ = nb_ / max(np.linalg.norm(nb_), 1e-9) if np.linalg.norm(nb_) > 1e-6 else pd[k].copy()
    if nb_ @ pd[k] < 0: nb_ = -nb_
    _rowf.append(nb_)
_n_cg = 0; _gl = []
# what is drawn counts too: jersey blocks can be staggered while their collision is one straight wall. Drawn vertices 0.1-1.3 m
# above the car's ground, beside the car, away from the lane
_rb0, _rb1 = np.min(spos, 0) - 10, np.max(spos, 0) + 10
_VR = np.vstack([g_["V"][np.all((g_["V"] >= _rb0) & (g_["V"] <= _rb1), axis=1)] for g_ in vis.values() if len(g_["V"])]).astype(float)
if _wal is not None or len(_VR):
    for i in range(len(spos)):
        k = sk[i]; fw_ = _rowf[i].copy(); fw_[1] = 0; fw_ /= np.linalg.norm(fw_)
        dl_ = np.array([-fw_[2], 0.0, fw_[0]]); dl_ = dl_ if (pm[k] - spos[i]) @ dl_ > 0 else -dl_   # toward the lane, square to the car
        g_ = ground_y(spos[i]); y_ = (g_ if g_ is not None else spos[i][1]) + 0.4
        gaps = []
        for a_ in ((-2.6, -1.3, 0.0, 1.3, 2.6) if _wal is not None else ()):
            o_ = spos[i] + fw_ * a_; t_ = _ray(np.r_[o_[0], y_, o_[2]], -dl_, *_wal)
            if t_ is not None: gaps.append(t_ - CAR_HALF)
        _rl = _VR - spos[i]; _al = _rl @ fw_; _ll = _rl @ -dl_; _gy = y_ - 0.4
        _m = (np.abs(_al) < 2.6) & (_ll > 0) & (_ll < 4) & (_VR[:, 1] > _gy + 0.1) & (_VR[:, 1] < _gy + 1.3)
        if _m.any(): gaps.append(float(_ll[_m].min()) - CAR_HALF)
        _gl.append(round(min(gaps), 2) if gaps else None)
        if gaps and min(gaps) < CAR_GAP:
            spos[i] = spos[i] + dl_ * (CAR_GAP - min(gaps)); _n_cg += 1
log(f"stalls: {_n_cg} cars moved toward the lane so their whole length is {CAR_GAP} m clear of walls (smallest gap before: {min((g_ for g_ in _gl if g_ is not None), default=99.0):.2f} m)")
fwd = np.array([np.r_[f_[0], pd[k][1], f_[2]] / np.linalg.norm(np.r_[f_[0], pd[k][1], f_[2]]) for f_, k in zip(_rowf, sk)])
stw = spos.copy()
for i, (s, k) in enumerate(zip(spos, sk)):
    lat = np.array([-fwd[i, 2], 0.0, fwd[i, 0]]); lat /= np.linalg.norm(lat)
    stw[i] = s + lat * STALL_OUT * np.sign((pm[k] - s) @ lat)
pit_side = -1 if lr_side == ra_stall_side else 1
log(f"stalls: {len(race['stalls'])} AC spots -> {len(spos)} stalls in that row ({spacing:.1f} m apart, {lat_off:.1f} m off the lane), "
    f"side {lr_side:+.0f} vs Road America {ra_stall_side:+.0f} -> slot ai.pit_side = {pit_side}")
# lap position 0 must come before the stalls: with start / finish among them the stalls' lap index wraps and the game stops with
# "pitlane lonidx seems to go in reverse...?" (no cars, black screen at 1-3 FPS). Stock tracks put index 0 between pit entry and
# the stalls; start / finish need not be at 0 (Watkins Glen: 849 of 891). So Centerline index 0 goes CL_LEAD pairs before the first
# stall in driving order (the pit lane itself may still wrap, as Road America's does)
CL_LEAD = 10
_cm = (CL[0::2] + CL[1::2]) / 2; _n = len(_cm)
_si = np.sort(np.unique([_nearest_track(_cm, x) for x in stw]))
_gap = np.diff(np.r_[_si, _si[0] + _n])                      # circular gaps; the largest one has no stalls
_first = int(_si[(int(np.argmax(_gap)) + 1) % len(_si)])     # first stall after the empty stretch = first in driving order
_start = (_first - CL_LEAD) % _n
CL = np.roll(CL.reshape(-1, 2, 3), -_start, axis=0).reshape(-1, 3)
_cm = (CL[0::2] + CL[1::2]) / 2
_li = [_nearest_track(_cm, x) for x in stw]
log(f"Centerline index 0 moved to {_start} (start / finish now at {(-_start) % _n}); stalls at lap index {min(_li)}..{max(_li)} "
    f"(span {max(_li) - min(_li)} of {_n}: {'OK' if max(_li) - min(_li) < _n / 2 else 'STILL WRAPS'})")
put(o_cl, struct.pack("<i", len(CL)) + to_local(CL, Md_cl).astype("<f4").tobytes())
PACE_AHEAD = 12.2                                                 # Road America's pace car stall: this far ahead of stall 0, same row
_pace = bool(race.get("new_pit")) and len(stw) > 0                                 # (our own pit road has room there; AC's pit roads: the game's own rule)
st = bytearray(struct.pack("<i", len(stw) + _pace))
for i, (pw, fw) in enumerate(zip(stw, fwd)):
    st += struct.pack("<3f3fiiq", *to_local(pw[None], Md_st)[0], *to_local(fw[None], Md_st, vec=True)[0], i, 0,
                      RA_banner[i] if i < len(RA_banner) else 0)
if _pace:
    st += struct.pack("<3f3fiiq", *to_local((stw[0] + fwd[0] * PACE_AHEAD)[None], Md_st)[0], *to_local(fwd[0][None], Md_st, vec=True)[0], 1000000, 0, 0)
    log(f"pace car stall: {PACE_AHEAD} m ahead of stall 0")
put(o_st, bytes(st))

# PitLine1: AC's pit lane +- PIT_HALF, the stall-side edge out to STALL_GAP m short of the stall points, both edges WALL_CLEAR inside walls
want_p, s_p = resample(pm, min(pl_step, 8.0), False)        # (Road America's 35 m is too coarse for a curvy pit entry)
Mid = interp_line(pm, s_p, want_p, False)
d = np.gradient(Mid, axis=0)[:, [0, 2]]; d /= np.linalg.norm(d, axis=1, keepdims=True)
latv = np.c_[-d[:, 1], d[:, 0]]                                   # (x, z) perpendicular
stall_is_plus_ = side_of(np.r_[d[0, 0], 0, d[0, 1]], np.r_[latv[0, 0], 0, latv[0, 1]]) == lr_side
wst = np.full(len(Mid), PIT_HALF)
for i in range(len(Mid)):
    rel = stw[:, [0, 2]] - Mid[i, [0, 2]]
    lat_i = rel @ latv[i] * (1 if stall_is_plus_ else -1)            # > 0: on the stall side (far-side stalls ignored)
    near = (np.abs(rel @ d[i]) < 12.0) & (lat_i > 0) & (lat_i < 25.0)   # 25 m limit: no far-off stalls
    if near.any():
        wst[i] = min(max(PIT_HALF, np.median(lat_i[near]) - STALL_GAP),   # (capped at the AC row's own value: an extra stall
                     max(PIT_HALF, lat_off - STALL_OUT - STALL_GAP) + 0.5)  #  far off the lane must not widen it)
_ds = np.r_[np.linalg.norm(np.diff(Mid[:, [0, 2]], axis=0), axis=1), 0]
for _ in range(len(wst)):                                         # taper 0.15 m per m until settled
    w0 = wst.copy()
    wst = np.maximum(wst, np.maximum(np.r_[wst[1:] - 0.15 * _ds[:-1], PIT_HALF], np.r_[PIT_HALF, wst[:-1] - 0.15 * _ds[:-1]]))
    if np.array_equal(w0, wst):
        break
sgn = side_of(np.r_[d[0, 0], 0, d[0, 1]], np.r_[latv[0, 0], 0, latv[0, 1]])     # which side +latv is
# both edges WALL_CLEAR inside the nearest wall on their side (never under 1.5 m from the lane)
_wl = np.zeros(len(Mid)); _wr = np.zeros(len(Mid))
for i in range(len(Mid)):
    g_ = ground_y(Mid[i]); y_ = (g_ if g_ is not None else Mid[i][1]) + 0.5
    lv = np.array([latv[i, 0], 0.0, latv[i, 1]])
    for sgn_, arr in ((1, _wl), (-1, _wr)):
        w_ = _ray(np.r_[Mid[i][0], y_, Mid[i][2]], sgn_ * lv, *_wal) if _wal is not None else None
        arr[i] = (w_ - WALL_CLEAR) if w_ is not None else 1e9
_plus = np.maximum(np.minimum(wst if stall_is_plus_ else np.full(len(Mid), PIT_HALF), _wl), 1.5)
_minus = np.maximum(np.minimum(np.full(len(Mid), PIT_HALF) if stall_is_plus_ else wst, _wr), 1.5)
log(f"PitLine1 walls: + side cut on {(_plus < (wst if stall_is_plus_ else PIT_HALF) - 1e-6).sum()} pairs, - side on "
    f"{(_minus < (PIT_HALF if stall_is_plus_ else wst) - 1e-6).sum()} pairs")
E1, E2 = Mid.copy(), Mid.copy()
stall_is_plus = sgn == lr_side
half = np.full(len(Mid), PIT_HALF)
E1[:, [0, 2]] += latv * _plus[:, None]
E2[:, [0, 2]] -= latv * _minus[:, None]
# no pit line edge on the racing surface while the lane itself is still off it: cars on the track would get the pit speed warning.
# Where the lane middle is on the track (the merge) it stays
def _on_track(q, m=0.0):
    j_ = _nearest_track(_fm, q)
    return np.linalg.norm((q - _fm[j_])[[0, 2]]) < _fhw[j_] + m
_n_tc = 0
for i in range(len(Mid)):
    if _on_track(Mid[i], 0.3):
        continue
    for E in (E1, E2):
        moved_ = False
        while _on_track(E[i], 0.3) and np.linalg.norm((E[i] - Mid[i])[[0, 2]]) > 1.2:
            E[i] = E[i] + (Mid[i] - E[i]) * min(1.0, 0.25 / max(np.linalg.norm((Mid[i] - E[i])[[0, 2]]), 1e-6)); moved_ = True
        _n_tc += moved_
log(f"PitLine1: {_n_tc} pit line edges pulled off the racing surface")
# no pit line pair within SF_KEEP m of where it crosses the start / finish line: that close, the engine's lap position (projection on
# the Centerline) and the line itself disagree when the line is slanted -> "pitlane lonidx seems to go in reverse...?"
SF_KEEP = 3.0
_sd = (SF[1] - SF[0])[[0, 2]]; _sd = _sd / np.linalg.norm(_sd)
_fs = np.array([_sd[0] * (m[2] - SF[0][2]) - _sd[1] * (m[0] - SF[0][0]) for m in Mid])
for i in range(len(Mid) - 1):
    if np.sign(_fs[i]) == np.sign(_fs[i + 1]) or _fs[i] == _fs[i + 1] or _fs[i] == 0:   # a pair on the line counts once
        continue
    t = _fs[i] / (_fs[i] - _fs[i + 1]); X = Mid[i] + (Mid[i + 1] - Mid[i]) * t
    _pj = (X - SF[0])[[0, 2]] @ _sd                                   # both ends of the segment
    if _pj < -1.0 or _pj > np.linalg.norm((SF[1] - SF[0])[[0, 2]]) + 1.0:
        continue                                                      # crosses the infinite line, not the start / finish itself
    seg = np.linalg.norm((Mid[i + 1] - Mid[i])[[0, 2]]); u = (Mid[i + 1] - Mid[i]) / max(seg, 1e-9)
    for j, d_, sgn_ in ((i, t * seg, -1), (i + 1, (1 - t) * seg, 1)):
        if d_ < SF_KEEP and 0 < j < len(Mid) - 1:
            sh = u * sgn_ * (SF_KEEP - d_); Mid[j] += sh; E1[j] += sh; E2[j] += sh
            log(f"PitLine1 pair {j} was {d_:.1f} m from the start / finish line -> moved {SF_KEEP - d_:.1f} m away")
# grass / sand beside the pit line: the AI drives the middle of the two edges and AC's lane can run 1 m from the grass. Away from the
# stalls the pair moves sideways until PIT_EDGE m of tarmac without walls lies on both sides (centred where there is less), at most
# 0.08 m per m along the lane
PIT_EDGE = float(cfg.get("pit_edge", 3.8))
_tk = [(k_ in ("asphalt", "curbs"), np.asarray(coll[k_][0]), np.asarray(coll[k_][1])) for k_ in coll if k_ != "walls"]
def _tarmac(q):
    h_ = [(yh_, ok_) for ok_, G_ in _gnd_g for yh_, _ in G_.ray_down_all(q[0], q[2], q[1] + 3.0, tmax=8.0)]
    return bool(h_) and max(h_, key=lambda x: x[0])[1]
_em = (E1 + E2) / 2; _ed = np.gradient(_em, axis=0); _ed[:, 1] = 0; _ed /= np.maximum(np.linalg.norm(_ed, axis=1, keepdims=True), 1e-9)
_er = np.c_[_ed[:, 2], np.zeros(len(_em)), -_ed[:, 0]]                 # right of travel
_bay = np.array([np.min(np.linalg.norm((stw - m_)[:, [0, 2]], axis=1)) < 16.0 for m_ in _em])
_want = np.zeros(len(_em)); _rm0 = []
for i in range(len(_em)):
    if _bay[i]:
        continue
    rm_ = []
    for sg_ in (1, -1):
        r_ = next((x_ - 0.25 for x_ in np.arange(0.25, 6.01, 0.25) if not _tarmac(_em[i] + _er[i] * sg_ * x_)), 6.0)
        g_ = ground_y(_em[i]); y_ = g_ if g_ is not None else _em[i][1]
        # also a few metres ahead and behind: a guardrail may start between two pairs (Monza 1966's pit entry)
        w_ = min((t_ for f_ in (-8, -5, -2.5, 0, 2.5, 5, 8) for t_ in [_ray(np.r_[_em[i][0], y_ + 0.5, _em[i][2]] + _ed[i] * f_, _er[i] * sg_, *_wal)] if t_ is not None),
                 default=None) if _wal is not None else None
        rm_.append(min(r_, w_ if w_ is not None else 99.0))
    rr_, rl_ = rm_; _rm0.append(min(rm_))
    if min(rm_) < PIT_EDGE and rr_ != rl_:
        _want[i] = np.sign(rr_ - rl_) * min(PIT_EDGE - min(rm_), abs(rr_ - rl_) / 2)
_el = np.r_[0, np.cumsum(np.linalg.norm(np.diff(_em[:, [0, 2]], axis=0), axis=1))]
_pos = np.array([max(0.0, np.max(_want - 0.08 * np.abs(_el - x_))) for x_ in _el])       # tapered: right / left moves apart
_neg = np.array([max(0.0, np.max(-_want - 0.08 * np.abs(_el - x_))) for x_ in _el])
_lim = np.array([0.08 * np.min(np.abs(_el[_bay] - x_)) if _bay.any() else 99.0 for x_ in _el])   # no jump beside the stalls
_sh = np.clip(_pos - _neg, -_lim, _lim)
for A_ in (E1, E2, Mid):
    A_ += _er * _sh[:, None]
log(f"PitLine1: {int((np.abs(_sh) > 0.05).sum())} pairs moved up to {np.abs(_sh).max():.1f} m away from grass / walls "
    f"(least tarmac beside the AI's line was {min(_rm0) if _rm0 else 99:.1f} m, wanted {PIT_EDGE} m)")
P = np.empty((2 * len(Mid), 3)); P[0::2], P[1::2] = E1, E2
if np.sign(np.median(pair_side(P))) != want_pl:
    P = P.reshape(-1, 2, 3)[:, ::-1].reshape(-1, 3)
put(o_pl, struct.pack("<i", len(P)) + to_local(P, Md_pl).astype("<f4").tobytes())
# each stall must lie within 20 m of a pit-line point, else the game stops with "mapping longitude to pit stall N fails"
# (no cars, black screen)
_pm_ = (P[0::2] + P[1::2]) / 2
_sd = np.array([np.min(np.linalg.norm((_pm_ - x)[:, [0, 2]], axis=1)) for x in stw])
log(f"stall -> pit line: max {_sd.max():.1f} m (game limit 20 m)" + ("" if _sd.max() < 18.0 else
    f"  ERROR: stalls {np.where(_sd >= 18.0)[0].tolist()} too far - the race will not load"))
log(f"PitLine1: {len(P) // 2} pairs, {s_p[-1]:.0f} m, widened to {wst.max():.1f} m on the stall side along {(wst > PIT_HALF + 0.01).sum()} pairs")

# the AI's own lane on pit road: ONE lateral for the whole pit lane, measured from the FIRST stall (metres from the middle of
# PitLine1, positive toward the stalls): lane 0 = stall0 - 3.826 (pull-in), lane 1 (where they drive) = lane 0 - 3.216 - pit_offset1.
# pit_offset1 = 2 fits stalls ~9.5 m out; with a stall 0 only 7 m out the AI drives into the track-side pit wall. 2 stays while the
# lane is LANE_OK m clear; otherwise the offset with the most room to walls and parked cars
LANE_OK = 2.5
def _lat_pl(x):                                                   # lateral of x from the PitLine1 middle, + toward the stalls
    best = (1e9, 0.0)
    for a_, b_ in zip(_pm_[:-1], _pm_[1:]):
        a2, u2 = a_[[0, 2]], (b_ - a_)[[0, 2]]; q2 = x[[0, 2]]
        t = np.clip((q2 - a2) @ u2 / max(u2 @ u2, 1e-9), 0, 1); r2 = q2 - a2 - t * u2; dd = np.linalg.norm(r2)
        if dd < best[0]:
            best = (dd, dd * np.sign(u2[1] * r2[0] - u2[0] * r2[1]))   # + = right of travel
    return best[1]
_sr = np.array([_lat_pl(x) for x in stw]); _ss = np.sign(np.median(_sr)); _l0 = float(_sr[0] * _ss)
_room = []                                                        # per pair: (free toward the track side, free toward the stalls)
for i in range(len(_pm_)):
    u_ = _pm_[min(i + 1, len(_pm_) - 1)] - _pm_[max(i - 1, 0)]; u_[1] = 0; u_ /= np.linalg.norm(u_)
    rt = np.array([u_[2], 0.0, -u_[0]]) * _ss; g_ = ground_y(_pm_[i]); y_ = g_ if g_ is not None else _pm_[i][1]
    hit = lambda dr: min([t for h in (0.4, 0.8) for t in [_ray(np.r_[_pm_[i][0], y_ + h, _pm_[i][2]], dr, *_wal)] if t is not None]
                         or [99.0]) if _wal is not None else 99.0
    # cars park 2.52 m from their stall point toward the lane; 1 m = half a parked car
    park = [_sr[j] * _ss - 2.52 - 1.0 for j in range(len(stw)) if np.linalg.norm((stw[j] - _pm_[i])[[0, 2]]) < abs(_sr[j]) + 6.0]
    _room.append((hit(-rt), min([hit(rt)] + park)))
_room = np.array(_room)
_lane1 = lambda o: _l0 - 3.826 - 3.216 - o
_free = lambda o: float(min((_room[:, 0] + _lane1(o)).min(), (_room[:, 1] - _lane1(o)).min()))
pit_offset1 = 2.0
if "pit_offset1" in cfg:
    pit_offset1 = float(cfg["pit_offset1"])
elif _free(2.0) < LANE_OK:
    pit_offset1 = max((round(float(o), 1) for o in np.arange(-2.0, 4.01, 0.1)), key=lambda o: (min(round(_free(o), 2), 3.0), -abs(o - 2.0)))   # 3 m is enough: no wall found must not run it to the limit
log(f"AI pit lane: stall 0 is {_l0:.1f} m from the pit line -> with pit_offset1 2 the AI drives {_lane1(2.0):+.1f} m (+ = stall side), "
    f"{_free(2.0):.1f} m from the nearest wall / parked car; pit_offset1 {pit_offset1:g} -> {_lane1(pit_offset1):+.1f} m, "
    f"{_free(pit_offset1):.1f} m free" + ("" if _free(pit_offset1) >= 1.6 else "  WARNING: tight, the AI may touch it"))

GHOST_MAX = 1400
# ghost laps: AC's AI speed profile (racing line), time-sampled like Road America's own, lap time per league
v = roll(fa["speed"]); seg = np.linalg.norm(np.diff(np.r_[mid, mid[:1]], axis=0), axis=1)
dt = seg / np.maximum((v + np.roll(v, -1)) / 2, 1.0); t_ac = np.r_[0, np.cumsum(dt)]; lap_ac = t_ac[-1]
mid2 = np.r_[mid, mid[:1]]
for o in mono("MGIGhostData"):
    b = o.get_raw_data(); p = mono_header(b); n_ = struct.unpack_from("<i", b, p)[0]
    lap_ra, league = struct.unpack_from("<fi", b, p + 4 + n_ * 24)
    Md = obj_matrix(o)
    lap = (_cup or lap_ac) * {0: 1.0, 1: 1.025, 2: 1.05}.get(league, 1.0)
    if league == 2 and "truck" in _lap:
        lap = _lap["truck"]
    if league == 1 and "xfinity" in _lap:
        lap = _lap["xfinity"]
    lap *= AI_PACE
    k = lap / lap_ac
    n_new = max(2, int(round(lap / (lap_ra / n_))))
    # the game holds 2400 frames, then a table of 1500 (frames over 2.5 m apart), and checks neither: a longer ghost lap overwrites its memory
    n_new = min(n_new, GHOST_MAX); step = lap / n_new        # even spacing round the lap, periodic speeds
    tt = np.linspace(0.0, lap, n_new, endpoint=False)
    Pg = np.stack([np.interp(tt / k, t_ac, mid2[:, j]) for j in range(3)], 1)
    Vg = (np.roll(Pg, -1, 0) - np.roll(Pg, 1, 0)) / (2 * step)
    G = np.c_[to_local(Pg, Md), to_local(Vg, Md, vec=True)]
    o.set_raw_data(b[:p] + struct.pack("<i", len(G)) + G.astype("<f4").tobytes() + struct.pack("<fi", float(lap), league))
    log(f"ghost league {league}: {len(G)} samples every {step:.3f} s, lap {lap:.2f} s (AC AI lap {lap_ac:.2f} s; Road America's {lap_ra:.2f} s)")


# pit trigger boxes: Road America's own, placed at the same distance / offset / yaw from the new pit lane's start / end
def to_quat(R):
    w = np.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    x = np.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2; x = np.copysign(x, R[2, 1] - R[1, 2])
    y = np.sqrt(max(0.0, 1 - R[0, 0] + R[1, 1] - R[2, 2])) / 2; y = np.copysign(y, R[0, 2] - R[2, 0])
    z = np.sqrt(max(0.0, 1 - R[0, 0] - R[1, 1] + R[2, 2])) / 2; z = np.copysign(z, R[1, 0] - R[0, 1])
    q = np.array([x, y, z, w]); return q / np.linalg.norm(q)


def lane_frame(Mids, i):
    dd = Mids[min(i + 1, len(Mids) - 1)] - Mids[max(i - 1, 0)]; dd[1] = 0; dd /= np.linalg.norm(dd)
    return dd, np.array([dd[2], 0.0, -dd[0]])                    # forward, right (Unity: right = (fz, 0, -fx))


RA_s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(RA_plm, axis=0), axis=1))]
LR_s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Mid, axis=0), axis=1))]
_ra = [RA_s[np.argmin(np.linalg.norm(RA_plm - x, axis=1))] for x in RA_st]; ra_s0, ra_s1 = min(_ra), max(_ra)
_lr = [LR_s[np.argmin(np.linalg.norm(Mid - x, axis=1))] for x in stw]; lr_s0, lr_s1 = min(_lr), max(_lr)
log(f"stalls along the pit lane: Road America {ra_s0:.0f}..{ra_s1:.0f} of {RA_s[-1]:.0f} m, new {lr_s0:.0f}..{lr_s1:.0f} of {LR_s[-1]:.0f} m")
yaw = lambda f: np.arctan2(f[0], f[2])
for pid, o in scene.objects.items():
    if o.type.name != "BoxCollider":
        continue
    d_ = o.read_typetree(); gpid = d_["m_GameObject"]["m_PathID"]; name = go_name(gpid)
    if not re.match(r"WallEntry|WallExit|PitEntryWarn", name):
        continue
    g = scene.objects[gpid].read_typetree(); tpid = g["m_Component"][0]["component"]["m_PathID"]; trd = S.tree(scene.objects[tpid])
    W = world_of(tpid); c = W[:3, :3] @ np.array([d_["m_Center"][k] for k in "xyz"]) + W[:3, 3]
    i = int(np.argmin(np.linalg.norm(RA_plm - c, axis=1)))
    from_end = RA_s[i] > RA_s[-1] / 2
    f, r = lane_frame(RA_plm, i)
    along = (c - RA_plm[i]) @ f; lat = (c - RA_plm[i]) @ r; up = c[1] - RA_plm[i][1]
    # same place relative to the stalls: lane start .. first stall .. last stall .. lane end mapped piecewise
    s_lr = float(np.interp(RA_s[i], [0, ra_s0, ra_s1, RA_s[-1]], [0, lr_s0, lr_s1, LR_s[-1]]))
    _sz = np.array([d_["m_Size"][k] for k in "xyz"]); _ctr = np.array([d_["m_Center"][k] for k in "xyz"])
    def _place(j, zs=1.0):
        f2, r2 = lane_frame(Mid, j)
        c2 = Mid[j] + f2 * along + r2 * lat; c2[1] = Mid[j][1] + up
        a = yaw(f2) - yaw(f)                                    # turn the box by the lane's change of heading
        Ry = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
        Wn = np.eye(4); Wn[:3, :3] = Ry @ W[:3, :3] @ np.diag([1.0, 1.0, zs]); Wn[:3, 3] = c2 - Wn[:3, :3] @ _ctr
        on = 0
        for u_ in np.linspace(-0.5, 0.5, 9):
            for w_ in np.linspace(-0.5, 0.5, 9):
                q_ = (Wn @ np.r_[_ctr + _sz * [u_, 0, w_], 1])[:3]
                j_ = _nearest_track(_fm, np.array([q_[0], Mid[j][1], q_[2]]))
                on += np.linalg.norm((q_ - _fm[j_])[[0, 2]]) < _fhw[j_] + 1.0
        return c2, Wn, on
    j = int(np.argmin(np.abs(LR_s - s_lr))); c2, Wn, _on = _place(j); _moved = 0.0
    # WallEntry (touch it = pitting, the AI drives): none of it within 1 m of the racing surface, else a car on the right side of the
    # straight is taken over. It slides on along pit road. PitEntryWarn (the pit speed warning): same rule. Too long to fit: shortened
    _zs = 1.0
    if name.startswith(("WallEntry", "PitEntryWarn")) and _on:
        _found = False
        for zs_ in (1.0, 0.75, 0.5, 0.35, 0.25):
            # never as far as the boxes (an entry trigger past the last box: nobody can pit): shorten instead
            for j2 in range(j, max(j + 1, int(np.searchsorted(LR_s, lr_s0 - 15.0)))):
                c3, W3, o3 = _place(j2, zs_)
                if not o3:
                    _moved = LR_s[j2] - LR_s[j]; j, c2, Wn, _on, _zs = j2, c3, W3, 0, zs_; _found = True; break
            if _found: break
    Pw = world_of(trd["m_Father"]["m_PathID"]); Lm = np.linalg.inv(Pw) @ Wn
    sc = np.linalg.norm(Lm[:3, :3], axis=0); q = to_quat(Lm[:3, :3] / sc)
    trd.update(m_LocalPosition=dict(x=float(Lm[0, 3]), y=float(Lm[1, 3]), z=float(Lm[2, 3])),
               m_LocalRotation=dict(x=float(q[0]), y=float(q[1]), z=float(q[2]), w=float(q[3])),
               m_LocalScale=dict(x=float(sc[0]), y=float(sc[1]), z=float(sc[2])))
    S.save(scene.objects[tpid], trd)
    log(f"pit box {name}: {('end' if from_end else 'start')} of the pit lane {RA_s[i] if not from_end else RA_s[-1] - RA_s[i]:.0f} m, "
        f"lateral {lat:+.1f} m -> {c2.round(1).tolist()}, size {(_sz * sc).round(1).tolist()}, within 1 m of the racing surface {_on}/81"
        + (f", slid {_moved:.0f} m along pit road" if _moved else "") + (f", length x{_zs}" if _zs != 1.0 else "")
        + ("  WARNING: still on the racing surface" if name.startswith(("WallEntry", "PitEntryWarn")) and _on else ""))

# track limits (ac_limits): Heat 5's course penalty = a trigger box of surface type 1001 among the children of PhysDLLData, like the pit boxes
if race.get("limits"):
    _mb = next(o_ for o_ in mono("MGISurfaceType") if go_name(o_.read(check_read=False).m_GameObject.path_id).startswith("WallExit"))
    _raw = _mb.get_raw_data(); _gx = scene.objects[_mb.read(check_read=False).m_GameObject.path_id]; _gt = S.tree(_gx)
    _kids = {scene.objects[c_["component"]["m_PathID"]].type.name: scene.objects[c_["component"]["m_PathID"]] for c_ in _gt["m_Component"]}
    _ftr = S.tree(_kids["Transform"])["m_Father"]["m_PathID"]; _Pinv = np.linalg.inv(world_of(_ftr)); _new = []
    for n_, (a_, b_, y0_, y1_) in enumerate(race["limits"]):
        dx_, dz_ = b_ - a_; L_ = float(np.hypot(dx_, dz_)); a2 = np.arctan2(dx_, dz_); Wn = np.eye(4)
        Wn[:3, :3] = np.array([[np.cos(a2), 0, np.sin(a2)], [0, 1, 0], [-np.sin(a2), 0, np.cos(a2)]]); Wn[:3, 3] = [(a_[0] + b_[0]) / 2, (y0_ + y1_) / 2, (a_[1] + b_[1]) / 2]
        Lm = _Pinv @ Wn; sc = np.linalg.norm(Lm[:3, :3], axis=0); q = to_quat(Lm[:3, :3] / sc)
        gt_ = copy.deepcopy(_gt); gt_["m_Name"] = f"TrackLimit_{n_}"; go_ = S.clone(_gx, gt_)
        t_ = S.tree(_kids["Transform"]); t_.update(m_GameObject=pp(0, go_.path_id), m_Children=[], m_LocalPosition=dict(zip("xyz", map(float, Lm[:3, 3]))),
                                                 m_LocalRotation=dict(zip("xyzw", map(float, q))), m_LocalScale=dict(zip("xyz", map(float, sc))))
        x_ = S.tree(_kids["BoxCollider"]); x_.update(m_GameObject=pp(0, go_.path_id), m_IsTrigger=True, m_Center=dict(x=0.0, y=0.0, z=0.0),
                                                   m_Size=dict(x=1.0, y=y1_ - y0_, z=L_ + 0.6))
        tr_ = S.clone(_kids["Transform"], t_); bx_ = S.clone(_kids["BoxCollider"], x_)
        mb_ = copy.copy(_mb); mb_.path_id = S.next_id; S.next_id += 1; scene.objects[mb_.path_id] = mb_; S.O[mb_.path_id] = mb_; S.new_ids.append(mb_.path_id)
        mb_.set_raw_data(_raw[:4] + struct.pack("<q", go_.path_id) + _raw[12:-4] + struct.pack("<i", 1001))
        _swap = {_kids["Transform"].path_id: tr_.path_id, _kids["BoxCollider"].path_id: bx_.path_id, _mb.path_id: mb_.path_id}
        gt_["m_Component"] = [dict(component=pp(0, _swap[c_["component"]["m_PathID"]])) for c_ in gt_["m_Component"] if c_["component"]["m_PathID"] in _swap]
        S.save(go_, gt_); _new.append(tr_.path_id)
    _fd_ = S.tree(scene.objects[_ftr]); _fd_["m_Children"] = _fd_["m_Children"] + [pp(0, p_) for p_ in _new]; S.save(scene.objects[_ftr], _fd_)
    log(f"track limits: {len(_new)} course penalty zones placed")

# restart / green flag point: the game takes the distance from the object PhysDLLData/FlagOffset to the nearer end of the start /
# finish line; the leader goes green that far before it. Stock: Road America 105 m, Watkins Glen 51, Sonoma 93, Martinsville 77
# -> 70 % of the straight before the line, 40..105 m (config "restart_m" sets it)
_sfm = SF.mean(0)[[0, 2]]; _m2 = mid[:, [0, 2]]; _nm = len(_m2)
_k0 = _nearest_track(mid, SF.mean(0)); _back = [(_k0 - i) % _nm for i in range(_nm // 2)]
_sb = np.r_[0, np.cumsum(np.linalg.norm(np.diff(_m2[_back], axis=0), axis=1))]
_hd = lambda s_: (lambda a_, b_: np.arctan2(b_[1] - a_[1], b_[0] - a_[0]))(*[np.array([np.interp(x_, _sb, _m2[_back][:, c_]) for c_ in (0, 1)]) for x_ in (s_, s_ + 15.0)])
_str = min(400.0, _sb[-1])
for s_ in np.arange(10.0, min(400.0, _sb[-1] - 46.0), 5.0):                          # the corner = 30 m turning tighter than 250 m radius
    da_ = _hd(s_ + 30.0) - _hd(s_); da_ = abs((da_ + np.pi) % (2 * np.pi) - np.pi)
    if da_ > 30.0 / 250.0:
        _str = s_; break
RESTART_M = float(cfg.get("restart_m") or np.clip(0.7 * _str, 40.0, 105.0))
_fd = np.array([min(np.linalg.norm(_m2[j_] - SF[0][[0, 2]]), np.linalg.norm(_m2[j_] - SF[1][[0, 2]])) for j_ in _back])
_ok = np.where((_fd >= RESTART_M) & (_sb > 5.0))[0]
_jf = _back[int(_ok[0]) if len(_ok) else int(np.argmax(_fd))]              # never on the line itself
_nfo = 0
for pid, o in scene.objects.items():
    if o.type.name == "GameObject" and go_name(pid) == "FlagOffset":
        tpid = o.read_typetree()["m_Component"][0]["component"]["m_PathID"]; trd = S.tree(scene.objects[tpid])
        lp_ = np.linalg.inv(world_of(trd["m_Father"]["m_PathID"])) @ np.r_[mid[_jf], 1.0]
        trd["m_LocalPosition"] = dict(x=float(lp_[0]), y=float(lp_[1]), z=float(lp_[2])); S.save(scene.objects[tpid], trd); _nfo += 1
log(f"restart point: {_fd[_back.index(_jf)]:.0f} m before the start / finish line (straight before it: {_str:.0f} m); {_nfo} FlagOffset moved"
    + ("" if _nfo == 1 else "  WARNING: expected 1"))

# pit wall banners (invisible: Road America's renderers are off) = where the game draws each stall's war wagon: it rays down 20 m
# at banner - 0.5 m * right (from 1 m up) and puts the wagon 3.25-3.5 m further along banner.right at that height. Road America:
# banner 4.0 m behind the stall, 0.68 m out, +0.3 m up, same heading (wagon ~5.8 m out from the car). Here: the same lateral,
# WAGON_BACK m behind; ground checked under the ray point and the wagon, else Road America's 4 m
n_wag = n_ra_place = 0
# pit lane banners: MGIPitboxController.set_pitwall_texture paints each stall's banner (material PIT_WALL_BANNER_PRIMARY) with that
# car's sponsor. Road America's banners are pieces of one static-batched scene mesh, so a moved banner would still draw at Road
# America: the build cuts banner geometry out of it into its own mesh, gives every linked banner that mesh (batching off, renderer
# on) and stands it on the lane-side face of the nearest wall, fitted to the wall's height
PIT_BANNERS = bool(cfg.get("pit_banners", True))
_bn = None
if PIT_BANNERS and RA_banner:
    try:
        from UnityPy.helpers.MeshHelper import MeshHandler
        _g0 = scene.objects[RA_banner[0]].read_typetree(); _comp = {scene.objects[c["component"]["m_PathID"]].type.name: c["component"]["m_PathID"] for c in _g0["m_Component"]}
        _mr0 = scene.objects[_comp["MeshRenderer"]].read_typetree(); _mf0 = scene.objects[_comp["MeshFilter"]].read_typetree()
        _mo0 = deref(scene, _mf0["m_Mesh"]); _mh = MeshHandler(_mo0.read()); _mh.process()
        _sub = _mr0["m_StaticBatchInfo"]["firstSubMesh"] if _mr0["m_StaticBatchInfo"]["subMeshCount"] else 0
        _T0 = np.array(_mh.get_triangles()[_sub]).reshape(-1, 3); _used = np.unique(_T0); _rm = np.full(len(_mh.m_Vertices) // 3 if np.ndim(_mh.m_Vertices) == 1 else len(_mh.m_Vertices), -1)
        _Vall = np.array(_mh.m_Vertices, float).reshape(-1, 3); _Uall = np.array(_mh.m_UV0, float).reshape(-1, 2)
        _rm = np.full(len(_Vall), -1); _rm[_used] = np.arange(len(_used))
        _W0 = world_of(_comp["Transform"])
        _Vl = (np.linalg.inv(_W0) @ np.c_[_Vall[_used], np.ones(len(_used))].T).T[:, :3] if _mr0["m_StaticBatchInfo"]["subMeshCount"] else _Vall[_used]
        _bn = dict(V=_Vl, U=_Uall[_used], T=_rm[_T0], mf=_comp["MeshFilter"])
        _scl0 = np.linalg.norm(_W0[:3, :3], axis=0)                  # keep the banner's own scale; Road America's is 1
        _Nl = np.zeros_like(_Vl); _fn = np.cross(_Vl[_bn["T"][:, 1]] - _Vl[_bn["T"][:, 0]], _Vl[_bn["T"][:, 2]] - _Vl[_bn["T"][:, 0]])
        for c_ in range(3): np.add.at(_Nl, _bn["T"][:, c_], _fn)
        _Nl /= np.maximum(np.linalg.norm(_Nl, axis=1, keepdims=True), 1e-9)
        _bmesh = XSH.clone(mesh_proto)
        write_mesh(XSH, _bmesh, "LR_pitlaneBanner_Mesh", _Vl.astype(np.float32), _Nl.astype(np.float32),
                   tangents(_Vl, _Nl, _bn["U"], [_bn["T"]]).astype(np.float32), _bn["U"].astype(np.float32), _bn["U"].astype(np.float32), [_bn["T"]])
        _bn["mesh"] = _bmesh; _bn["N"] = _Nl
        _lo, _hi = _Vl.min(0) * _scl0, _Vl.max(0) * _scl0
        # wall tops: visual vertices near the stall row
        _box0, _box1 = np.min(stw, 0) - 15, np.max(stw, 0) + 15
        _VV = np.vstack([g_["V"] for g_ in vis.values() if len(g_["V"])]); _VV = _VV[np.all((_VV >= _box0) & (_VV <= _box1), axis=1)]
        log(f"pit lane banners: Road America's banner = {len(_used)} vertices {(_hi - _lo).round(2).tolist()} m (local), own mesh made")
    except Exception as ex_:
        log(f"pit lane banners: could not cut the banner mesh out ({ex_}) - banners stay off"); _bn = None
n_ban = 0
for i in range(min(len(stw), len(RA_banner))):
    g = scene.objects[RA_banner[i]].read_typetree(); tpid = g["m_Component"][0]["component"]["m_PathID"]; trd = S.tree(scene.objects[tpid])
    W = world_of(tpid); scl = np.linalg.norm(W[:3, :3], axis=0)
    f = fwd[i].copy(); f[1] = 0; f /= np.linalg.norm(f)
    out_ = np.array([f[2], 0.0, -f[0]])                               # Unity right of the stall heading
    k = sk[i]
    if (pm[k] - stw[i]) @ out_ > 0:                                    # the wagon goes away from the lane
        out_ = -out_
    base = stw[i] - WAGON_BACK * f
    off = WAGON_OUT + STALL_OUT - 2.87                                 # banner lateral: wagon = banner + 2.75..3.0 m right; stall point is
    ray_pt = base + out_ * (off - 0.5); wag_pt = base + out_ * (off + 2.87)   # -STALL_OUT beyond the car (Road America: off 0.68)
    gr, gw = ground_y(ray_pt), ground_y(wag_pt)
    if gr is None or gw is None or abs(gr - gw) > 0.6:
        base = stw[i] - 4.0 * f; ray_pt = base + out_ * (off - 0.5)
        gr = next((v for v in (ground_y(ray_pt), ground_y(stw[i])) if v is not None), stw[i][1] - 1.3); n_ra_place += 1
    else:
        n_wag += 1
    pos = base + out_ * off; pos[1] = gr + 0.3
    up_ = np.array([0.0, 1.0, 0.0])
    R_ = np.c_[out_, up_, np.cross(out_, up_)]                         # columns right, up, forward (Unity: forward = right x up)
    Wn = np.eye(4); Wn[:3, :3] = R_ * scl; Wn[:3, 3] = pos
    if _bn is not None and _wal is not None:
        _cp = base - out_ * (-STALL_OUT); _g = ground_y(_cp)
        _d = _ray(np.r_[_cp[0], (_g if _g is not None else _cp[1]) + 0.5, _cp[2]], out_, *_wal) if _g is not None else None
        # face = whichever is nearer the lane: the collision wall or the drawn blocks (jersey blocks can stand up to ~0.4 m in front of
        # their straight collision wall, so a banner on the collision face would be hidden inside them)
        if _d is not None and _d < 4.0:
            _fw0 = np.cross(out_, up_); _rv = _VV - _cp
            # upright part only: jersey blocks flare out over their bottom 0.3 m
            _mv = (np.abs(_rv @ _fw0) < (_hi[2] - _lo[2]) / 2) & (_rv @ out_ > 0.2) & (_rv @ out_ < _d + 0.5) & (_VV[:, 1] > _g + 0.32) & (_VV[:, 1] < _g + 1.3)
            _bins = np.unique(np.floor((_rv[_mv] @ _fw0 + (_hi[2] - _lo[2]) / 2) / ((_hi[2] - _lo[2]) / 5))) if _mv.any() else []
            if len(_bins) < 4:                                         # no wall drawn behind most of it (a cone, the barrier's end):
                _d = None                                              # no banner floating in the air
        if _d is not None and _d < 4.0:
            _d = float(np.percentile(_rv[_mv] @ out_, 2))
            _fl = _mv & (np.abs(_rv @ out_ - _d) < 0.15) & (_VV[:, 1] > _g + 0.55)   # a wall face at that depth, up to the banner's middle
            if len(np.unique(np.floor((_rv[_fl] @ _fw0 + (_hi[2] - _lo[2]) / 2) / ((_hi[2] - _lo[2]) / 5)))) < 4:
                _d = None                                              # cones after the last block
        if _d is not None and _d < 4.0:
            _face = _cp + out_ * _d; _face[1] = _g
            _top = float(_VV[_mv][:, 1].max()); _bot = _g + 0.3
            _hb = _hi[1] - _lo[1]; _sy = min(1.0, max(0.3, (_top - 0.04 - _bot) / _hb))
            _fw = np.cross(out_, up_)
            _bpos = _face - out_ * (_hi[0] + 0.03) - _fw * ((_lo[2] + _hi[2]) / 2)   # whole banner 3 cm on the lane side of the face
            _bpos[1] = _bot - _lo[1] * _sy
            _Wv = np.eye(4); _Wv[:3, :3] = R_ * (_scl0 * np.array([1.0, _sy, 1.0])); _Wv[:3, 3] = _bpos
            # the banner's TRANSFORM stays at Road America's spot (Wn): MGIPitboxController puts the war wagon ~2.9 m along banner.right from
            # banner.position, so moving it would put the wagon in the pit stop camera's view. Only the drawn mesh goes onto the barrier: one
            # mesh per stall, vertices in the transform's local space
            _A = np.linalg.inv(Wn) @ _Wv
            _Vs = (_A @ np.c_[_bn["V"], np.ones(len(_bn["V"]))].T).T[:, :3]
            _Ns = (np.linalg.inv(_A[:3, :3]).T @ _bn["N"].T).T; _Ns /= np.maximum(np.linalg.norm(_Ns, axis=1, keepdims=True), 1e-9)
            _bm = XSH.clone(mesh_proto)
            write_mesh(XSH, _bm, f"LR_pitlaneBanner_{i}_Mesh", _Vs.astype(np.float32), _Ns.astype(np.float32),
                       tangents(_Vs, _Ns, _bn["U"], [_bn["T"]]).astype(np.float32), _bn["U"].astype(np.float32), _bn["U"].astype(np.float32), [_bn["T"]])
            gd_ = g
            for c in gd_["m_Component"]:
                co = scene.objects[c["component"]["m_PathID"]]
                if co.type.name == "MeshFilter":
                    d2 = S.tree(co); d2["m_Mesh"] = pp(SHARED_FID, _bm.path_id); S.save(co, d2)
                elif co.type.name == "MeshRenderer":
                    d2 = S.tree(co)
                    d2.update(m_Enabled=1, m_StaticBatchInfo=dict(firstSubMesh=0, subMeshCount=0), m_StaticBatchRoot=pp(0, 0),
                              m_LightmapIndex=65535, m_LightmapIndexDynamic=65535, m_CastShadows=0)
                    S.save(co, d2)
            n_ban += 1
    Lm = np.linalg.inv(world_of(trd["m_Father"]["m_PathID"])) @ Wn
    sc_ = np.linalg.norm(Lm[:3, :3], axis=0); q = to_quat(Lm[:3, :3] / sc_)
    trd.update(m_LocalPosition=dict(x=float(Lm[0, 3]), y=float(Lm[1, 3]), z=float(Lm[2, 3])),
               m_LocalRotation=dict(x=float(q[0]), y=float(q[1]), z=float(q[2]), w=float(q[3])),
               m_LocalScale=dict(x=float(sc_[0]), y=float(sc_[1]), z=float(sc_[2])))
    S.save(scene.objects[tpid], trd)
log(f"pit wall banners: {min(len(stw), len(RA_banner))} stalls linked ({len(RA_banner)} in Road America); {n_wag} war wagons "
    f"{WAGON_BACK:.1f} m behind their stall on ground, {n_ra_place} at Road America's 4 m (no ground); {n_ban} banners shown on the wall")

# ---------------------------------------------------------------------------------------------------- save
json.dump(dict(pit_side=int(pit_side), pit_offset1=pit_offset1, stalls=len(stw), lap_ac=float(lap_ac), cup_lap=float(_cup or lap_ac),
               length_m=float(s_src[-1])), open(os.path.join(CACHE, "build.json"), "w"), indent=1)
data = bundle.save(packer="lz4")
open(OUT, "wb").write(data)
log(f"-> {OUT} ({len(data) / 1e6:.0f} MB)")
