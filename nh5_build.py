"""NASCAR Heat 5 -> Assetto Corsa, step 2: scene.pkl -> a track folder.  Runs in its own process: nh5_build.py KEY
Unity (left-handed) -> AC (right-handed): x mirrored, triangle winding turned round. DXT textures are passed on untouched: Unity hands row 0
to Direct3D as v = 0, so the raw blocks with the raw UVs sample the same texel in AC. Unity normal maps (x in alpha, y in green) are written
again as RGB with green turned round (image up = +v here, AC's own files have v down).
"""
import sys, os, re, json, pickle, collections, shutil
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dds_tex, ac_check, ac_pit, nh5_tracks                          # noqa: E402
import kn5w                                                      # noqa: E402

key = sys.argv[1]; title, city, lat_, lon_ = nh5_tracks.STOCK[key]; CACHE = nh5_tracks.cache(key); NAME = "nh5_" + key; OUT = nh5_tracks.folder(key)
PIT = 21.5                                                       # m/s for AI cars in pit road: AC's own limit is 80 km/h
S = pickle.load(open(CACHE + "/scene.pkl", "rb")); mats, tex = S["mats"], S["tex"]; log = print
flip = lambda P: np.asarray(P, float) * [-1, 1, 1]
unit = lambda v: v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)

Q = ac_check.Scene(nh5_tracks.scene(key)); WAY = flip(np.concatenate([g[1] for g in Q.ghosts]))              # where cars drive

# ---------------------------------------------------------------------------------------------------------------- textures
FMT = {10: b"DXT1", 12: b"DXT5"}; textures = {}; _dec = {}


def pixels(tid):
    """RGBA, row 0 = v 0"""
    if tid not in _dec:
        n, w, h, f, mips, b = tex[tid]
        if f in FMT: a = dds_tex.decode(kn5w.dds(w, h, FMT[f], 1, b[:max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * (8 if f == 10 else 16)]))
        elif f == 4: a = np.frombuffer(b, np.uint8, w * h * 4).reshape(h, w, 4)
        elif f == 5: a = np.frombuffer(b, np.uint8, w * h * 4).reshape(h, w, 4)[:, :, [1, 2, 3, 0]]
        elif f == 3: a = np.dstack([np.frombuffer(b, np.uint8, w * h * 3).reshape(h, w, 3), np.full((h, w), 255, np.uint8)])
        elif f in (24, 25, 26, 27, 28, 29):                      # BC6H, BC7, BC4, BC5, crunched DXT1 / DXT5
            import texture2ddecoder as td
            if f in (28, 29): b = td.unpack_unity_crunch(b)
            size = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * (8 if f in (26, 28) else 16); fn = {24: "bc6", 25: "bc7", 26: "bc4", 27: "bc5", 28: "bc1", 29: "bc3"}[f]
            a = np.frombuffer(getattr(td, "decode_" + fn)(bytes(b[:size]), w, h), np.uint8).reshape(h, w, 4)[:, :, [2, 1, 0, 3]]
        elif f in (1, 63): a = np.dstack([np.full((h, w, 3), 255, np.uint8), np.frombuffer(b, np.uint8, w * h).reshape(h, w, 1)]) if f == 1 else np.dstack([np.repeat(np.frombuffer(b, np.uint8, w * h).reshape(h, w, 1), 3, 2), np.full((h, w), 255, np.uint8)])
        else:
            print(f"WARNING texture {n}: format {f} is not known, drawn grey"); a = np.full((h, w, 4), (128, 128, 128, 255), np.uint8)
        _dec[tid] = np.array(a)
    return _dec[tid]


def encode(name, a, force=None):
    f, m, b, w, h = dds_tex.encode(np.ascontiguousarray(a.astype(np.uint8)), "albedo", 2048, force=force or (dds_tex.DXT5 if (a[..., 3] < 250).any() else dds_tex.DXT1))
    textures[name] = kn5w.dds(w, h, FMT[f], m, b); return name


def colour(tid, tint=None, alpha=1.0):
    """a colour texture; tint = rgb multipliers to bake in"""
    n, w, h, f, mips, b = tex[tid]; name = f"{n}_{tid & 0xffff:x}" + ("" if tint is None else "_t" + "".join(f"{int(c * 99):02d}" for c in tint)) + ("" if alpha == 1 else f"_a{int(alpha * 99)}") + ".dds"
    if name not in textures:
        if f in FMT and tint is None and alpha == 1: textures[name] = kn5w.dds(w, h, FMT[f], mips, b)
        else: a = pixels(tid).astype(float); a[..., :3] *= tint if tint is not None else 1; a[..., 3] *= alpha; encode(name, a.clip(0, 255))
    return name


def normal(tid, scale=1.0):
    n, w, h, f, mips, b = tex[tid]; name = f"{n}_{tid & 0xffff:x}_{int(np.clip(scale, -2, 2) * 10)}_nm.dds"
    if name not in textures:
        a = pixels(tid).astype(float); xy = np.stack([a[..., 3] if f == 12 else a[..., 0], a[..., 1]], -1) / 127.5 - 1; xy *= np.clip(scale, -2, 2); xy /= np.maximum(np.linalg.norm(xy, axis=-1, keepdims=True), 1) + 1e-9
        z = np.sqrt(np.clip(1 - (xy ** 2).sum(-1), 0.02, 1)); encode(name, np.dstack([(xy[..., 0] + 1) * 127.5, (1 - xy[..., 1]) * 127.5, (z + 1) * 127.5, np.full(z.shape, 255.0)]).clip(0, 255), dds_tex.DXT1)
    return name


for n, c in (("nh5_red.dds", (255, 0, 0, 0)), ("nh5_grey.dds", (128, 128, 128, 40)), ("nh5_flat_nm.dds", (128, 128, 255, 255))): encode(n, dds_tex.solid(c, 16), dds_tex.DXT5)

# ---------------------------------------------------------------------------------------------------------------- materials
DECAL = re.compile(r"decal|Broske|Shaders/Transparent", re.I); area = collections.Counter(); dens = collections.defaultdict(float); up = collections.Counter(); where = collections.defaultdict(set)
for p in S["parts"]:                                             # area, texture repeats per metre and "is it ground" per material
    V, U, T = p["V"].astype(float), p["U"].astype(float), p["T"]; e1, e2 = V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]; c = np.cross(e1, e2); A = np.linalg.norm(c, axis=1) / 2
    d1, d2 = U[T[:, 1]] - U[T[:, 0]], U[T[:, 2]] - U[T[:, 0]]; m = p["mat"]; area[m] += A.sum(); dens[m] += (np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / 2).sum(); up[m] += (A * (c[:, 1] > 0.8 * 2 * A)).sum(); where[m].add(p["path"])
materials, mindex = [], {}


def slot(d, *names):
    return next((d["tex"][n] for n in names if n in d["tex"]), None)


def add(name, shader, props, tx, uv=((1, 1), (0, 0)), **kw):
    materials.append(dict(name=name, shader=shader, props=props, tex=tx, **{k: v for k, v in kw.items() if k in ("blend", "at", "depth")})); mindex[name] = len(materials) - 1
    return dict(i=len(materials) - 1, uv=uv, transp=kw.get("transp", 0), cast=kw.get("cast", 1), decal=kw.get("decal", 0), far=kw.get("far", 0))


_made = {}
def material(m, level=1.0):
    """level: vertex alpha of a decal"""
    if (m, level) in _made: return _made[m, level]
    d = mats[m]; sh, kw = d["shader"], d["kw"]; main = slot(d, "_MainTex", "_Albedo", "_MainTex0"); col = d["col"].get("_Color", (1, 1, 1, 1)); r = None
    if sh.startswith(("Custom/GPUAnim", "Custom/TV")): col = (1, 1, 1, 1)
    g = float(np.mean(col[:3])); tint = None if np.ptp(col[:3]) < 0.05 else tuple(c / max(g, 1e-3) for c in col[:3]); det = slot(d, "_DetailAlbedoMap")
    if m == "Junk": col, tint = (.3, .3, .3, 1), None       # the game artists' pink "nobody sees this" colour, on hidden faces
    if main is None:
        n = f"nh5_c{int(col[0] * 99)}_{int(col[1] * 99)}_{int(col[2] * 99)}.dds"
        if n not in textures: encode(n, dds_tex.solid(tuple(int(min(1, c) * 255) for c in col[:3]) + (255,), 16), dds_tex.DXT1)
        r = add(m, "ksPerPixel", dict(ksAmbient=.3, ksDiffuse=.25, ksSpecular=.05, ksSpecularEXP=10), dict(txDiffuse=n)); _made[m, level] = r; return r
    tid, sc, of = main; uv = (sc, of); flt = d["flt"]; bump = d["tex"].get("_BumpMap"); P = lambda a, b, s=.05, e=10, **k: dict(ksAmbient=a * g, ksDiffuse=b * g, ksSpecular=s, ksSpecularEXP=e, **k)
    if DECAL.search(sh):
        al = level * (col[3] if "MGI" in sh or "Broske" in sh or "Transparent" in sh else 1.0)
        r = add(m if level == 1 else f"{m}_v{int(level * 100)}", "ksPerPixelAlpha", P(.27, .23, .05, 15, alpha=al), dict(txDiffuse=colour(tid, tint)), uv, blend=1, depth=1, cast=0, decal=max(1, (d["queue"] if d["queue"] > 0 else 2453) - 2440))
    elif sh == "Custom/ObliqueCutout": r = add(m, "ksPerPixelAT", P(.35, .3, .05, 10, ksAlphaRef=.1), dict(txDiffuse=colour(tid, tint)), uv, blend=1, transp=1)
    elif re.search("treewall|leaves|frond|maple|elder|vista|_tree", m + tex[tid][0], re.I) and ("ALPHATEST" in kw or "SpeedTree" in sh) and not re.search("branch|bark", m + tex[tid][0], re.I):
        far = bool(re.search("vista|treewall", m, re.I)); r = add(m, "ksTree", P(.42, .2, 0, 10, ksAlphaRef=min(.45, max(.2, flt.get("_Cutoff", .3)))), dict(txDiffuse=colour(tid, tint)), uv, at=1, cast=0 if far else 1, far=far)
    elif "ALPHATEST" in kw or "Hair" in sh: r = add(m, "ksPerPixelAT", P(.33, .27, .05, 10, ksAlphaRef=min(.6, flt.get("_Cutoff", .5))), dict(txDiffuse=colour(tid, tint)), uv, at=1)
    elif "BLEND_ON" in kw or "PREMUL" in kw: r = add(m if level == 1 else f"{m}_v{int(level * 100)}", "ksPerPixel", P(.25, .2, .8 if "Weighted" not in sh else .1, 200 if "Weighted" not in sh else 15), dict(txDiffuse=colour(tid, tint, round(col[3] * level, 2))), uv, blend=1, transp=1, cast=0)
    elif det is not None and "DETAIL_MULX2" in kw and area[m] > 1500 and up[m] > .6 * area[m] and max(sc[0] * sc[1], 1e-6) / max(det[1][0] * det[1][1], 1e-6) not in (1.0,):
        fine, base = ((tid, sc), det) if sc[0] * sc[1] > det[1][0] * det[1][1] else (det, main); q = np.sqrt(dens[m] / area[m]) * np.sqrt(abs(fine[1][0] * fine[1][1])); grassy = bool(re.search("grass", m, re.I))
        nm = d["tex"].get("_DetailNormalMap") if fine is det else bump; b0, f0 = colour(base[0], tint), pixels(fine[0]); fa = f0[..., 3].mean(); fn = f"{tex[fine[0]][0]}_{fine[0] & 0xffff:x}_ml.dds"
        if fn not in textures: a = f0.copy(); a[..., 3] = (a[..., 3] * min(1, 45 / max(fa, 1))).astype(np.uint8); encode(fn, a, dds_tex.DXT5)
        eff = (pixels(base[0])[..., :3].mean() / 255) * (f0[..., :3].mean() / 255) * 2 * g
        log(f"ground {m}: {area[m]:.0f} m2, fine layer {tex[fine[0]][0]} every {1 / q:.2f} m, mean colour {eff:.2f}")
        r = add(m, "ksMultilayer_fresnel_nm", dict(ksAmbient=.3, ksDiffuse=.27, ksSpecular=0 if grassy else .4, ksSpecularEXP=12, multR=float(q), magicMult=2 * g, fresnelC=0 if grassy else .05, fresnelEXP=5, fresnelMaxLevel=0 if grassy else .25,
                tarmacSpecularMultiplier=0 if grassy else .4, detailNMMult=(0.0, (float(fine[1][0] / base[1][0]), float(fine[1][1] / base[1][1])))),
                dict(txDiffuse=b0, txMask="nh5_red.dds", txDetailR=fn, txDetailG="nh5_grey.dds", txDetailB="nh5_grey.dds", txDetailA="nh5_grey.dds", txDetailNM=normal(nm[0]) if nm else "nh5_flat_nm.dds"), (base[1], base[2]), cast=0)
    else:
        k = 1.0
        if det is not None and "DETAIL_MULX2" in kw: k = float(np.clip(pixels(det[0])[..., :3].mean() / 127.5, .5, 1.6))
        shiny = bool(re.search("glass|window|car_|truck|suv|bus|rv", m, re.I)); g *= k; em = {"ksEmissive": .4} if sh.startswith("Custom/TV") else {}
        if bump is not None and bump[1] == sc and tex[bump[0]][1] >= 256 and tex[tid][1] >= 128 and area[m] > 60:
            r = add(m, "ksPerPixelNM", P(.32, .26, .2 if shiny else .08, 60 if shiny else 15, **em), dict(txDiffuse=colour(tid, tint), txNormal=normal(bump[0], flt.get("_BumpScale", 1.0))), uv)
        else: r = add(m, "ksPerPixel", P(.32, .26, .2 if shiny else .06, 60 if shiny else 15, **em), dict(txDiffuse=colour(tid, tint)), uv)
    _made[m, level] = r; return r


def glow(m):
    """what shines by itself at night, as a see-through layer of its own (AC has no emission maps): Heat 5's emission map x colour. None = nothing"""
    d = mats[m]; sh, kw = d["shader"], d["kw"]; col = np.array(d["col"].get("_EmissionColor", (0, 0, 0))[:3], float); peak = float(col.max()); main = slot(d, "_MainTex")
    if "_EMISSION" not in kw or peak < .1 or DECAL.search(sh) or re.search("tree", m, re.I): return None
    flare = sh == "Custom/LightBillboard" or ("BLEND_ON" in kw and peak > 2); e = main if flare else slot(d, "_EmissionMap", "_GreenEmission")
    if e is None or (not flare and main and e[0] == main[0] and peak < .6): return None
    n = f"{tex[e[0]][0]}_{e[0] & 0xffff:x}_glow{'f' if flare else ''}_" + "".join(f"{int(c / peak * 99):02d}" for c in col) + ".dds"
    if n not in textures:
        a = pixels(e[0]).astype(float) * [*(col / peak), 1]; top = a[..., :3].max(-1)
        if not flare: a[..., :3] *= 255 / np.maximum(top, 1)[..., None]; a[..., 3] = top         # as bright as the map says = as solid
        encode(n, a.clip(0, 255), dds_tex.DXT5)
    r = add(m + "_glow", "ksPerPixelAlpha", dict(ksAmbient=0, ksDiffuse=0, ksSpecular=0, ksSpecularEXP=10, ksEmissive=float(np.clip(4 * peak, 1.5, 40)), alpha=1.0), dict(txDiffuse=n), (e[1], e[2]), blend=1, depth=1, transp=1, cast=0, decal=6 if not flare else 0); r["flare"] = flare
    return r


def face_track(V, B, T, U):
    """Heat 5's light glows always turn to the camera; AC has nothing like it: turn each card to the nearest piece of track, seen from both sides (Unity frame in and out)"""
    V, U, N = V.copy(), U.astype(float), np.zeros((len(V), 3)); c, lab = np.unique(np.round(V, 2), axis=0, return_inverse=True); lab = lab.reshape(-1)
    for k, x in enumerate(c):
        z = flip(WAY[np.linalg.norm(WAY - flip(x), axis=1).argmin()]) - x; z[1] = 0; z = unit(z) if np.linalg.norm(z) > 1 else np.array([0, 0, 1.0]); i = lab == k
        big = 1.0 if np.ptp(U[i], axis=0).max() < .5 else 1.5     # a cut-out of the picture's white middle is the lamp's own face, else a glow
        V[i] = x + z * .15 + big * (B[i, :1] * np.cross([0, 1.0, 0], z) + B[i, 1:] * [0, 1.0, 0]); N[i] = z
    return V, N, U, np.concatenate([T, T[:, ::-1]])


# ---------------------------------------------------------------------------------------------------------------- scenery meshes
groups = collections.defaultdict(list); TILE = 350.0; _glow = {m: glow(m) for m in {p["mat"] for p in S["parts"]}}
for p in list(S["parts"]):                                       # the shining layer belongs to the night, whatever it sits on
    g_ = _glow[p["mat"]]
    if g_ is None or p["when"] == "day": continue
    if not g_["flare"]: S["parts"].append({**p, "when": "night", "glow": g_}); continue
    if p["when"] == "": S["parts"].append({**p, "when": "day"})
    v_, n_, u_, t_ = face_track(p["V"].astype(float), p["B"], p["T"], p["U"]) if "B" in p else (p["V"], p["N"], p["U"], p["T"]); p.update(when="night", glow=g_, V=v_, N=n_, U=u_, T=t_)
for p in S["parts"]:
    V, T, C = p["V"].astype(float), p["T"], p["C"]; size = float(np.linalg.norm(np.ptp(V, axis=0))); sh = mats[p["mat"]]["shader"]; jobs = [(1.0, T)]
    kw_ = mats[p["mat"]]["kw"]
    if C is not None and "glow" not in p and (re.search("MGIShader|Broske|Shaders/Transparent", sh) or ("Weighted Blend" in sh and ("BLEND_ON" in kw_ or "PREMUL" in kw_))):  # these decals fade out with the vertices' alpha, which AC does not have: five steps
        a = np.round(C[T][:, :, 3].mean(1) / 255 * 5) / 5; jobs = [(float(v), T[a == v]) for v in np.unique(a) if v > 0]
    for lv, t in jobs:
        r = p.get("glow") or material(p["mat"], lv); cls = 0 if r["far"] or r["decal"] or r.get("flare") or size > 12 or area[p["mat"]] > 20000 else 1 if size > 4 else 2; lod = (0.0, 1100.0, 550.0)[cls]
        c = V[t].mean(1); tile = np.floor(c[:, [0, 2]] / TILE).astype(int) if size > TILE else np.repeat(np.floor(V.mean(0)[[0, 2]] / TILE).astype(int)[None], len(t), 0)
        for k in np.unique(tile, axis=0): groups[p["when"], r["i"], lod, tuple(k)].append((p, t[(tile == k).all(1)], r))
nodes, tris, count = [], 0, collections.Counter()


def tangent(V, U, N, T):
    e1, e2 = V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]; d1, d2 = U[T[:, 1]] - U[T[:, 0]], U[T[:, 2]] - U[T[:, 0]]; det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    t = (e1 * d2[:, 1:] - e2 * d1[:, 1:]) * np.where(np.abs(det) > 1e-12, np.sign(det), 0)[:, None]; X = np.zeros_like(V)
    for k in range(3): np.add.at(X, T[:, k], t)
    X -= N * (X * N).sum(1, keepdims=True); bad = np.linalg.norm(X, axis=1) < 1e-9; X[bad] = np.cross(N[bad], [0.3, 0.1, 0.9]); return unit(X)


def emit(name, V, N, U, T, **kw):
    """split at 65535 vertices"""
    global tris
    lim = 21000                                                  # triangles: 3 x 21000 < 65535 even with nothing shared
    for j in range(0, len(T), lim):
        u, inv = np.unique(T[j:j + lim], return_inverse=True); t = inv.reshape(-1, 3); nodes.append(dict(name=name if len(T) <= lim else f"{name}_{j // lim}", pos=V[u], nrm=N[u], uv=U[u], tan=tangent(V[u], U[u], N[u], t), idx=t, **kw)); tris += len(t)


for (when, mi, lod, tile), L in sorted(groups.items()):
    Vs, Ns, Us, Ts, o = [], [], [], [], 0
    for p, t, r in L:
        u, inv = np.unique(t, return_inverse=True); V, N = flip(p["V"][u]), flip(p["N"][u]); N[np.linalg.norm(N, axis=1) < .5] = [0, 1, 0]
        if r["decal"]: V = V + N * (.010 + .0012 * float(np.clip(r["decal"], 0, 25)))
        Vs.append(V); Ns.append(N); Us.append(p["U"][u] * r["uv"][0] + r["uv"][1]); Ts.append(inv.reshape(-1, 3)[:, ::-1] + o); o += len(u)
    r = L[0][2]; U = np.concatenate(Us); U -= np.floor(U.min(0)) if np.ptp(U, axis=0).max() < 1e5 else 0; T = np.concatenate(Ts); V = np.concatenate(Vs)
    emit(f"sc_{when}{materials[mi]['name']}_{tile[0]}_{tile[1]}_{int(lod)}", V, unit(np.concatenate(Ns)), U, T, mat=mi, cast=r["cast"], transp=r["transp"], lod=lod, when=when); count[materials[mi]["shader"]] += len(T)
log(f"scenery: {len(nodes)} meshes, {tris} triangles, {len(materials)} materials, {len(textures)} textures, {sum(map(len, textures.values())) >> 20} MB; {dict(count)}")

# ---------------------------------------------------------------------------------------------------------------- racing data (AC frame from here on)
CL, CR = map(flip, Q.lines["Centerline"]); pit = flip(sum(Q.lines["PitLine1"]) / 2); sf = flip(Q.sf); sp, sd, pref, _ = Q.stalls; car = pref < 100000
order = np.argsort(pref[car]); sp, sd = flip(sp[car][order]), unit(flip(sd[car][order])); 
one = [i for i in range(len(sp)) if not i or np.linalg.norm(sp[:i] - sp[i], axis=1).min() > 5]; sp, sd = sp[one], sd[one]      # Iowa and Las Vegas have one stall twice
_, G, GV = min(Q.ghosts, key=lambda g: g[0][1]); G, GV = flip(G), flip(GV)
none = (np.zeros((0, 3)), np.zeros((0, 3), int)); C = {k: (flip(S["coll"][k][0]), S["coll"][k][1][:, ::-1]) if k in S["coll"] else none for k in ("ROAD", "APRON", "KERB", "SAND", "GRASS", "WALL")}


def tops(V, T):
    """kerbs are closed boxes on some tracks: undersides go, a top that faces down is turned round"""
    if not len(T): return V, T
    f = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); d = f[:, 1] < -.2 * np.linalg.norm(f, axis=1)
    if not d.any(): return V, T
    g_ = ac_pit.Grid2D(V, T[~d], 10.0) if (~d).any() else None; m = V[T[d]].mean(1); low = np.array([bool(g_ and g_.ray_down_all(x[0], x[2], x[1] + 1.5, 1.5)) for x in m]); return V, np.concatenate([T[~d], T[d][~low][:, ::-1]])


for k in ("KERB", "SAND", "GRASS"): C[k] = tops(*C[k])


def smooth_mesh(sets, n=4, crease=9.0):
    """Heat 5's 6 m triangles would be felt as edges at 190 mph: cut into n x n and bent along the smooth normals (half way to the tangent planes = the arc)"""
    V = np.concatenate([v for v, _ in sets]); off = np.cumsum([0] + [len(v) for v, _ in sets[:-1]]); T = np.concatenate([t + o for (_, t), o in zip(sets, off)]); P = V[T]; f = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]); A = np.linalg.norm(f, axis=1); fn = unit(f)
    w = np.unique(np.round(P.reshape(-1, 3), 3), axis=0, return_inverse=True)[1].reshape(-1, 3); at = collections.defaultdict(list)
    for i, r in enumerate(w):
        for x in r: at[x].append(i)
    N = np.zeros((len(T), 3, 3)); cc = np.cos(np.radians(crease))
    for i in range(len(T)):
        for k in range(3):
            j = np.array(at[w[i, k]]); j = j[fn[j] @ fn[i] > cc]; N[i, k] = (fn[j] * A[j, None]).sum(0) if len(j) else fn[i]
    N = unit(N); own = {}                                        # bend an edge only when exactly two triangles share it and agree on its normals; else a step would open there
    for i, q in enumerate(w):
        for k in range(3): own.setdefault((min(q[k], q[(k + 1) % 3]), max(q[k], q[(k + 1) % 3])), []).append((i, k))
    E = np.zeros((len(T), 3, 3))
    for L_ in own.values():
        if len(L_) == 2:
            (i, a), (j, b) = L_; na = {w[i, x]: N[i, x] for x in (a, (a + 1) % 3)}; nb = {w[j, x]: N[j, x] for x in (b, (b + 1) % 3)}
            if all(na[x] @ nb[x] > .999999 for x in na):
                for t_, a_ in L_: E[t_, a_, (a_ + 1) % 3] = E[t_, (a_ + 1) % 3, a_] = 1
    bc = np.array([(i, j, n - i - j) for i in range(n + 1) for j in range(n + 1 - i)]) / n; ix = {tuple(np.round(b * n).astype(int)): q for q, b in enumerate(bc)}; tt = []
    for i in range(n):
        for j in range(n - i):
            k = n - i - j; tt.append((ix[i + 1, j, k - 1], ix[i, j + 1, k - 1], ix[i, j, k]))
            if k > 1: tt.append((ix[i + 1, j, k - 1], ix[i + 1, j + 1, k - 2], ix[i, j + 1, k - 1]))
    p = np.einsum("bk,tkx->tbx", bc, P); h = np.einsum("tkjx,tkx->tkj", P[:, None] - P[:, :, None], N).clip(-.28, .28) * E;      # at most 7 cm away from the road you see (Iowa: long triangles)
    d = -np.einsum("bk,bj,tkj,tkx->tbx", bc, bc, h, N) * .5; p = p + d; t = (np.array(tt)[None] + np.arange(len(T))[:, None, None] * len(bc)).reshape(-1, 3)
    q, inv = np.unique(np.round(p.reshape(-1, 3), 4), axis=0, return_inverse=True); t = inv.reshape(-1)[t]; keep = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2]); src = np.repeat(np.arange(len(T)), n * n)
    c = np.cross(q[t[:, 1]] - q[t[:, 0]], q[t[:, 2]] - q[t[:, 0]]); t[c[:, 1] < 0] = t[c[:, 1] < 0][:, ::-1]; log(f"physics road: {len(T)} -> {keep.sum()} triangles, bent by up to {np.linalg.norm(d, axis=2).max() * 100:.1f} cm, {E.sum() / 2 / len(own) / 1:.0%} of edge sides bent")
    return q, [t[keep & (src >= a) & (src < b)] for a, b in zip(np.cumsum([0] + [len(x[1]) for x in sets[:-1]]), np.cumsum([len(x[1]) for x in sets]))]


def all_ground():
    """everything a car can stand on"""
    v, t, o = [RV], [RT, AT_], len(RV)
    for k in ("KERB", "SAND", "GRASS"): v.append(C[k][0]); t.append(C[k][1] + o); o += len(C[k][0])
    return ac_pit.Grid2D(np.concatenate(v), np.concatenate(t), 10.0)


RV, (RT, AT_) = smooth_mesh([C["ROAD"], C["APRON"]]); ground = all_ground()


def on(X, up_=6.0, n=False):
    """points put on the ground; n: also its normal"""
    Y, M = np.array(X, float), np.tile([0.0, 1.0, 0.0], (len(X), 1)); miss = 0
    for i, x in enumerate(Y):
        h = ground.ray_down_all(x[0], x[2], x[1] + up_, 3 * up_)
        if h: b = min(h, key=lambda q: abs(q[0] - x[1])); Y[i, 1] = b[0]; M[i] = b[1]
        else: miss += 1
    if miss: log(f"  {miss} of {len(Y)} points are not over any ground")
    return (Y, M) if n else Y


def resample(P, step, closed):
    P = np.r_[P, P[:1]] if closed else P; s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]; n = int(round(s[-1] / step)); g = np.arange(n) * s[-1] / n if closed else np.linspace(0, s[-1], n + 1)
    from scipy.interpolate import CubicSpline, PchipInterpolator
    k = np.r_[True, np.diff(s) > 1e-6]; return CubicSpline(s[k], P[k], bc_type="periodic")(g) if closed else PchipInterpolator(s[k], P[k])(g)


GS = np.linalg.norm(GV, axis=1); gs = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.r_[G, G[:1]], axis=0), axis=1))]
line = resample(G, 1.5, True); speed = np.interp(np.arange(len(line)) / len(line), gs / gs[-1], np.r_[GS, GS[:1]]); mid = resample((CL + CR) / 2, 1.5, True)
a, b = sf[:, [0, 2]]; rel = (line[:, [0, 2]] - a) @ (np.array([[0, 1], [-1, 0]]) @ (b - a)); near = np.linalg.norm(line[:, [0, 2]] - (a + b) / 2, axis=1) < 200; cr = [i for i in range(len(line)) if near[i] and rel[i] * rel[i - 1] < 0]; 
if not cr: raise SystemExit("the racing line does not cross the start/finish line")
c0 = min(cr, key=lambda i: np.linalg.norm(line[i][[0, 2]] - (a + b) / 2)); line = np.roll(line, -c0, axis=0); speed = np.roll(speed, -c0); line, ln = on(line, n=True); L = len(line); fwd = unit(np.roll(line, -1, 0) - np.roll(line, 1, 0)); right = unit(np.cross(fwd, [0.0, 1.0, 0.0]))


def side(E):
    """distance from each line point to the edge polyline E, measured square to the line"""
    A, B = E[:, [0, 2]], np.roll(E, -1, 0)[:, [0, 2]]; out = []
    for x, r in zip(line[:, [0, 2]], right[:, [0, 2]]):
        ab = B - A; den = r[0] * ab[:, 1] - r[1] * ab[:, 0]; w = A - x; den = np.where(np.abs(den) < 1e-9, 1e-9, den); t = (w[:, 0] * ab[:, 1] - w[:, 1] * ab[:, 0]) / den; u = (w[:, 0] * r[1] - w[:, 1] * r[0]) / den
        ok = (u >= 0) & (u <= 1) & (np.abs(t) < 40); out.append(t[ok][np.abs(t[ok]).argmin()] if ok.any() else np.nan)
    o = np.array(out); return np.interp(np.arange(L), np.where(np.isfinite(o))[0], o[np.isfinite(o)])


ea, eb = side(CL), side(CR); sr, sl = np.maximum(ea, eb), -np.minimum(ea, eb); h = np.unwrap(np.arctan2(fwd[:, 0], fwd[:, 2])); dh = (np.roll(h, -12) - np.roll(h, 12) + np.pi) % (2 * np.pi) - np.pi; ker = np.hanning(41) / np.hanning(41).sum()
dh = np.convolve(np.r_[dh[-20:], dh, dh[:20]], ker, "valid"); step = float(np.linalg.norm(np.diff(line, axis=0), axis=1).mean()); kap = dh / (24 * step); turn = np.sign(kap); turn[turn == 0] = 1     # + = left, like Kunos' "direction"
ex = dict(sideLeft=np.maximum(sl, .5), sideRight=np.maximum(sr, .5), radius=np.minimum(1 / np.maximum(np.abs(kap), 1e-5), 1e5), direction=turn, camber=-(ln * right).sum(1) * turn, normal=ln, forward=fwd)
slow = -np.gradient(speed ** 2 / 2, step); gas, brake = np.where(slow > 1.5, 0.0, 1.0), np.clip((slow - 1.5) / 12, 0, 1); left = float(np.unwrap(h)[-1] - np.unwrap(h)[0]) > 0
log(f"line: {L} points, {step * L:.0f} m, {speed.min() * 2.237:.0f}-{speed.max() * 2.237:.0f} mph, tightest radius {ex['radius'].min():.0f} m, banking up to {np.degrees(np.arcsin(ex['camber'].max())):.0f} deg, room left {sl.min():.1f}-{sl.max():.1f} right {sr.min():.1f}-{sr.max():.1f} m")
# the last ripples (5-10 mm where Heat 5's road pieces meet): average the road's height over 3 m each way along the driving direction, banking untouched
from scipy.spatial import cKDTree                                # noqa: E402
vi = np.unique(RT); X = RV[vi]; F = fwd[cKDTree(line[:, [0, 2]]).query(X[:, [0, 2]])[1]] * [1, 0, 1]; F = unit(F); hs = [X[:, 1]]; ws = [1.0]
for o, wt in ((.75, .93), (1.5, .75), (2.25, .5), (3.0, .25)):
    pair = []
    for sg in (-1, 1):
        Z = X + F * o * sg; pair.append(np.array([min((q[0] for q in ground.ray_down_all(z[0], z[2], z[1] + 1.5, 3)), key=lambda v: abs(v - z[1]), default=np.nan) for z in Z]))
    m_ = (pair[0] + pair[1]) / 2; hs.append(np.where(np.isfinite(m_), m_, X[:, 1])); ws.append(2 * wt)
new = np.average(hs, axis=0, weights=ws); edge = np.abs(new - X[:, 1]) > .03; new[edge] = X[edge, 1]; RV[vi, 1] = new; log(f"road height smoothed: 99 % of the points moved {np.percentile(np.abs(new - X[:, 1]), 99) * 1000:.0f} mm or less, {edge.sum()} left alone")
ground = all_ground(); line = on(line)
# pit lane: from the racing line onto Heat 5's own pit line and back
dense = resample(pit, 1.0, False); gap = np.array([np.linalg.norm(dense[:, [0, 2]] - p[[0, 2]], axis=1).min() for p in sp]); far_ = gap > 18
if far_.sum() > 3 and not far_.all():                                               # Bristol: Heat 5's pit line passes only the front stretch stalls; lead it past the others first
    w = np.median(gap[~far_]); k_ = np.where(~far_)[0][0]; v = dense[np.linalg.norm(dense[:, [0, 2]] - sp[k_][[0, 2]], axis=1).argmin()] - sp[k_]; sg = np.sign(np.cross(sd[k_], [0.0, 1, 0]) @ v)
    row = sp[far_] + np.cross(sd[far_], [0.0, 1, 0]) * sg * w; row = row[np.argsort((row - row[0]) @ sd[far_][0])]; d_ = np.linalg.norm(dense - row[-1], axis=1); j = d_.argmin(); j += int(np.argmax(d_[j:] > 45)); q_ = (row[0] - dense) @ sd[far_][0]; way_in = dense[(np.arange(len(dense)) > len(dense) // 2) & (q_ > 38) & (q_ < 75)][::6]; pit = np.concatenate([way_in, row, dense[j::4]]); log(f"pit line led past {far_.sum()} more stalls")
def on_grass(x):
    """the top surface here is grass or sand"""
    h = [(q[0], k) for k, g_ in SURF.items() for q in g_.ray_down_all(x[0], x[2], x[1] + 3, 6)]; return bool(h) and max(h)[1] in ("GRASS", "SAND")


SURF = {k: ac_pit.Grid2D(v, t, 10.0) for k, v, t in (("ROAD", RV, RT), ("APRON", RV, AT_), ("GRASS", *C["GRASS"]), ("SAND", *C["SAND"])) if len(t)}
land = np.array([bool(ground.ray_down_all(x[0], x[2], x[1] + 3, 6)) and not on_grass(x) for x in pit]); use = [int(np.linalg.norm(pit - x, axis=1).argmin()) for x in sp]; lo_, hi_ = min(use), max(use)      # Sonoma: Heat 5's pit line ends out in a field; keep what is on the road
while lo_ > 0 and land[lo_ - 1]: lo_ -= 1
while hi_ < len(pit) - 1 and land[hi_ + 1]: hi_ += 1
if hi_ - lo_ + 1 < len(pit): log(f"pit line: {lo_} points at its start and {len(pit) - 1 - hi_} at its end are off the road, left out"); pit = pit[lo_:hi_ + 1]
idx = lambda x: int(np.linalg.norm(line[:, [0, 2]] - x[[0, 2]], axis=1).argmin()); i0, i1 = idx(pit[0]), idx(pit[-1]); g0, g1 = np.linalg.norm(line[i0] - pit[0]), np.linalg.norm(line[i1] - pit[-1]); per = lambda m: int(m * min(1.0, L * step / 2200) / step)

def lead(i, x, sg):
    """from the racing line to the pit line's end (sg = -1) or back (1): along the lap, moving over sideways, so it follows a corner instead of cutting it"""
    k = np.arange(per(10), per(260), 8); w = 1 - np.clip(k / per(110), 0, 1); w = w * w * (3 - 2 * w); j = (i + sg * k) % L; o = w * ((x - line[i]) @ right[i]); z = line[j] + right[j] * o[:, None]
    for q in range(len(z)):
        if on_grass(z[q]): z[q] = line[j[q]] + right[j[q]] * np.clip(o[q], 1.8 - sl[j[q]], sr[j[q]] - 1.8)          # Pocono: the road is narrower there
    return z[::sg]


path = np.concatenate([lead(i0, pit[0], -1), pit, lead(i1, pit[-1], 1)]); pl = resample(path, 1.5, False)
for i in np.where([on_grass(x) for x in pl])[0]:                 # Heat 5's own pit line touches the grass on the way in at Pocono
    j = idx(pl[i]); o = (pl[i] - line[j]) @ right[j]
    if abs(o) < max(sl[j], sr[j]) + 4: pl[i] = line[j] + right[j] * np.clip(o, 2.2 - sl[j], sr[j] - 2.2)
for k in (0, 2): pl[:, k] = np.convolve(np.pad(pl[:, k], 12, "edge"), np.hanning(27)[1:-1] / np.hanning(27).sum(), "valid")
pl = on(pl); stall_i = np.array([int(np.linalg.norm(pl[:, [0, 2]] - x[[0, 2]], axis=1).argmin()) for x in sp]); ends = [int(np.linalg.norm(pl[:, [0, 2]] - flip(B.mean(0))[[0, 2]], axis=1).argmin()) for n, B in Q.boxes if n.startswith(("WallEntry", "WallExit"))]; pa, pb = min(ends + [stall_i.min() - 8]), max(ends + [stall_i.max() + 8]); pa, pb = max(pa, 0), min(pb, len(pl))
ps = np.full(len(pl), 40.0); ps[pa:pb] = PIT; log(f"pit lane: {len(pl)} points, {g0:.0f} m / {g1:.0f} m from the racing line at Heat 5's own ends, limit from {pa * 1.5:.0f} to {pb * 1.5:.0f} m, {len(sp)} stalls")
pf = unit(np.gradient(pl, axis=0)); pr = unit(np.cross(pf, [0.0, 1.0, 0.0])); out = np.sign(np.median([(x - pl[i]) @ pr[i] for x, i in zip(sp, stall_i)]))      # + = stalls on the driver's right


def is_pit(T):
    """pit road: beside the pit lane line, never on the race track itself"""
    if not len(T): return np.zeros(0, bool)
    X = RV[T].mean(1); j = cKDTree(line[:, [0, 2]]).query(X[:, [0, 2]])[1]; u = ((X - line[j]) * right[j]).sum(1); track = (u > -sl[j] - .5) & (u < sr[j] + .5) & (np.abs(X[:, 1] - line[j, 1]) < 4)
    d, i = cKDTree(pl[:, [0, 2]]).query(X[:, [0, 2]]); lat = ((X - pl[i]) * pr[i]).sum(1) * out; return (i > pa) & (i < pb) & (lat > -7) & (lat < 17) & (np.abs(X[:, 1] - pl[i, 1]) < 2) & ~track


def under_layer(depth=.28, down=4.0):
    """hidden solid layer just under road + apron, and wall feet reaching below the ground.  Why: in the first test drive at Talladega a car crossed the infield at 155 mph, hit the foot of the banking,
    its wheels went through the road and it left the track UNDER the wall.  Body hits 1WALL meshes, so this layer throws it back; nothing normal reaches 28 cm deep"""
    V = np.concatenate([C["ROAD"][0], C["APRON"][0]]); T = np.concatenate([C["ROAD"][1], C["APRON"][1] + len(C["ROAD"][0])]).astype(int)
    V, inv = np.unique(np.round(V, 3), axis=0, return_inverse=True); T = inv.reshape(-1)[T]; f = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); T = np.where((f[:, 1] < 0)[:, None], T[:, ::-1], T); f[f[:, 1] < 0] *= -1; ok_ = f[:, 1] > .3 * np.linalg.norm(f, axis=1); T, f = T[ok_ & (f[:, 1] > .02)], f[ok_ & (f[:, 1] > .02)]      # without slivers
    N = np.zeros_like(V); [np.add.at(N, T[:, q], f) for q in range(3)]; V = V - unit(N) * depth
    W, inv = np.unique(np.round(C["WALL"][0], 3), axis=0, return_inverse=True); Q = inv.reshape(-1)[C["WALL"][1]]; cnt = {}
    for t in Q:
        for k in range(3): e = (t[k], t[(k + 1) % 3]); cnt.setdefault((min(e), max(e)), []).append(e)
    sv, st = [], []
    for L_ in cnt.values():
        if len(L_) != 1: continue
        a, b = W[L_[0][0]], W[L_[0][1]]; h = np.hypot(*(b - a)[[0, 2]]); g_ = [min((abs(q[0] - x[1]) for q in ground.ray_down_all(x[0], x[2], x[1] + 3, 8)), default=9) for x in (a, b)]
        if h < .05 or abs(b[1] - a[1]) > h or min(g_) > 1.5: continue                     # only edges along the ground
        o = len(sv); d = np.array([0, down, 0]); sv += [a, b, a - d, b - d]; st += [(o + 1, o, o + 2), (o + 1, o + 2, o + 3)]      # same facing as the wall above
    log(f"hidden layer: {len(T)} triangles, {len(st) // 2} wall feet"); return (V, T), (np.array(sv), np.array(st))


UNDER, FEET = under_layer()
mask, mroad = is_pit(AT_), is_pit(RT); phys = add("nh5_physics", "ksPerPixel", dict(ksAmbient=.3, ksDiffuse=.3), dict(txDiffuse="nh5_grey.dds"))["i"]
for nm, V, T in (("1ROAD", RV, RT[~mroad]), ("1APRON", RV, AT_[~mask]), ("1PITS", RV, np.concatenate([AT_[mask], RT[mroad]])), ("1KERB", *C["KERB"]), ("1SAND", *C["SAND"]), ("1GRASS", *C["GRASS"]), ("1WALL", *C["WALL"]), ("1WALL_under", *UNDER), ("1WALL_feet", *FEET)):
    if not len(T): continue
    cen = V[T].mean(1); cell = np.floor(cen[:, [0, 2]] / 250).astype(int); n0 = len(nodes)
    for j, k in enumerate(np.unique(cell, axis=0)):
        t = T[(cell == k).all(1)]; u, inv = np.unique(t, return_inverse=True); f = np.cross(V[t[:, 1]] - V[t[:, 0]], V[t[:, 2]] - V[t[:, 0]]); N = np.zeros((len(V), 3)); [np.add.at(N, t[:, q], f) for q in range(3)]
        emit(f"{nm}_{j}", V[u], unit(N[u]), np.zeros((len(u), 2)), inv.reshape(-1, 3), mat=phys, cast=0, rend=0)
    log(f"physics {nm}: {len(T)} triangles in {len(nodes) - n0} meshes")


def frame(x, f, n=(0, 1, 0), lift=.3):      # .3 = the lowest of Kunos' own grids (0.3-1.9 m); .6 felt like being dropped (first test drive)
    f = unit(np.asarray(f, float)); y = unit(np.asarray(n, float) - f * (f @ np.asarray(n, float))); M = np.eye(4); M[0, :3] = np.cross(y, f); M[1, :3] = y; M[2, :3] = f; M[3, :3] = x + np.array([0, lift, 0]); return M


empties = []; half = (sr - sl) / 2; cen = line + right * half[:, None]
for i in range(len(sp)):                                         # grid: two by two behind the line, 9 m a row, in the middle of the road
    k = -int((14 + 9 * (i // 2)) / step) % L; x, n = on((cen[k] + right[k] * (2.1 if i % 2 else -2.1))[None], n=True); empties.append((f"AC_START_{i}", frame(x[0], fwd[k], n[0])))
lane = [pl[i] - x for x, i in zip(sp, stall_i)]
# Heat 5's stall point lies on the FRONT painted line of its box: the middle of the box is half a box further back 
box = np.median([np.linalg.norm(np.delete(sp, i, 0) - x, axis=1).min() for i, x in enumerate(sp)])
back = [min((b for b in sp - sp[i] if b @ sd[i] < -1 and np.linalg.norm(b) < 1.7 * box and np.linalg.norm(b - sd[i] * (b @ sd[i])) < .35 * np.linalg.norm(b)), key=np.linalg.norm, default=None) for i in range(len(sp))]
half = [-sd[i] * box / 2 if b is None else b / 2 for i, b in enumerate(back)]; log(f"pit boxes: {box:.2f} m long, cars moved back {min(map(np.linalg.norm, half)):.2f} to {max(map(np.linalg.norm, half)):.2f} m into the middle of their box")
for i, x in enumerate(sp):                                       # Heat 5 parks the car 2.52 m from the stall point, towards the lane
    v = lane[i] * [1, 0, 1]; v -= sd[i] * (v @ sd[i]); x, n = on((x + unit(v) * 2.52 + half[i])[None], n=True); empties.append((f"AC_PIT_{i}", frame(x[0], sd[i], n[0])))
k = -int(900 / step) % L; x, n = on(cen[k][None], n=True); empties.append(("AC_HOTLAP_START_0", frame(x[0], fwd[k], n[0]))); empties.append(("AC_TIME_ATTACK_0", frame(x[0], fwd[k], n[0])))
s_ = (sf - line[0]) @ right[0]; l_, r_ = (sf if s_[0] < s_[1] else sf[::-1]); w_ = unit((r_ - l_) * [1, 0, 1]); l_, r_ = l_ - w_ * 1.5, r_ + w_ * 1.5
near_ = [x for x in pl if abs((x - line[0]) @ unit(fwd[0] * [1, 0, 1])) < 3 and np.linalg.norm(x - line[0]) < 90]             # a car on pit road crosses the line too
if near_: q_ = [(x - l_) @ w_ for x in near_]; e_ = (r_ - l_) @ w_; l_, r_ = l_ + w_ * min(0, min(q_) - 5), r_ + w_ * max(0, max(q_) + 5 - e_)
for j, (l, r) in enumerate([(l_, r_)] + [(line[i] - right[i] * (sl[i] + 6), line[i] + right[i] * (sr[i] + 2)) for i in (L // 3, 2 * L // 3)]):   # (points outside the walls stay at the line's height)
    f = fwd[(0, L // 3, 2 * L // 3)[j]]
    for t, x in (("L", l), ("R", r)): x = on(np.array([x]), 20.0)[0]; empties.append((f"AC_TIME_{j}_{t}", frame(x, f, lift=.3)))
nodes.sort(key=lambda n: materials[n["mat"]].get("blend", 0) and 1 + (materials[n["mat"]].get("depth", 0) == 0))   # decals after the ground, see-through things last
nodes += [dict(name=n, M=M) for n, M in empties]

# ---------------------------------------------------------------------------------------------------------------- write the folder
if os.path.isdir(OUT): shutil.rmtree(OUT)
LAYOUTS = ("day", "night")
for l_ in LAYOUTS: [os.makedirs(f"{OUT}/{d}") for d in (f"{l_}/ai", f"{l_}/data", f"ui/{l_}")]
UP = np.array([0, .288, 0])                                     # Kunos' lines lie 28.8 cm above the road (Monza, Mugello, Imola, Zandvoort); on the road itself the green driving arrows sink into it


def model(name, nn):
    """one .kn5 with only the materials and textures its meshes use"""
    ms = sorted({n["mat"] for n in nn if "mat" in n}); new = {m: i for i, m in enumerate(ms)}; mm = [materials[m] for m in ms]; need = {t for m in mm for t in m["tex"].values()}
    kn5w.write(f"{OUT}/{name}.kn5", {k: v for k, v in textures.items() if k in need}, mm, [{**n, "mat": new[n["mat"]]} if "mat" in n else n for n in nn]); log(f"{name}.kn5: {os.path.getsize(f'{OUT}/{name}.kn5') >> 20} MB, {len(nn)} nodes, {len(need)} textures")


model(NAME, [n for n in nodes if not n.get("when")])
for l_ in LAYOUTS:
    own = [n for n in nodes if n.get("when") == l_]; files = [NAME]
    if own: model(f"{NAME}_{l_}", own); files.append(f"{NAME}_{l_}")
    with open(f"{OUT}/models_{l_}.ini", "w", newline="\r\n", encoding="utf-8") as f: f.write("".join(f"[MODEL_{i}]\nFILE={n}.kn5\nPOSITION=0,0,0\nROTATION=0,0,0\n\n" for i, n in enumerate(files)))
    kn5w.write_ai(f"{OUT}/{l_}/ai/fast_lane.ai", line + UP, speed, gas, ex, brake=brake); kn5w.write_ai(f"{OUT}/{l_}/ai/pit_lane.ai", pl + UP, ps, .3, grid=False); shutil.copy(f"{OUT}/{l_}/ai/fast_lane.ai", f"{OUT}/{l_}/data/ideal_line.ai")
surf = lambda i, k, fr, pitlane: f"[SURFACE_{i}]\nKEY={k}\nFRICTION={fr}\nDAMPING=0\nWAV=\nWAV_PITCH=0\nFF_EFFECT=NULL\nDIRT_ADDITIVE=0\nIS_VALID_TRACK=1\nBLACK_FLAG_TIME=0\nSIN_HEIGHT=0\nSIN_LENGTH=0\nIS_PITLANE={pitlane}\nVIBRATION_GAIN=0\nVIBRATION_LENGTH=0\n\n"
def ini(n, t):
    for l_ in LAYOUTS:
        with open(f"{OUT}/{l_}/{n}", "w", newline="\r\n", encoding="utf-8") as f: f.write(t)

ini("data/surfaces.ini", surf(0, "APRON", 0.97, 0) + surf(1, "PITS", 0.96, 1)); 
for l_, a_ in (("day", 45), ("night", 70)):                      # at night the "sun" is the floodlights: high up, short shadows
    with open(f"{OUT}/{l_}/data/lighting.ini", "w", newline="\r\n", encoding="utf-8") as f: f.write(f"[LIGHTING]\nSUN_PITCH_ANGLE={a_}\nSUN_HEADING_ANGLE=30\n")
mn, mx = np.minimum(line.min(0), pl.min(0)) - 12, np.maximum(line.max(0), pl.max(0)) + 12; scale = round(max(np.ptp([mn, mx], axis=0)[[0, 2]].max() + 40, 1) / 1500, 3); W, H = [(mx - mn)[k] / scale + 40 / scale for k in (0, 2)]; ox, oz = 20 - mn[0], 20 - mn[2]
ini("data/map.ini", f"[PARAMETERS]\nWIDTH={W:.3f}\nHEIGHT={H:.3f}\nMARGIN=20\nSCALE_FACTOR={scale}\nMAX_SIZE=1600\nX_OFFSET={ox:.3f}\nZ_OFFSET={oz:.3f}\nDRAWING_SIZE=10\n")
from PIL import Image, ImageDraw                                 # noqa: E402
def drawing(w, h, f, width, col=(255, 255, 255, 255), k=4):
    im = Image.new("RGBA", (int(w) * k, int(h) * k), (0, 0, 0, 0)); d = ImageDraw.Draw(im); p = lambda P: [tuple(np.array(f(x, z)) * k) for x, _, z in P]
    d.line(p(pl), fill=col[:3] + (150,), width=max(1, int(width * k * .5)), joint="curve"); d.line(p(np.r_[line, line[:2]]), fill=col, width=int(width * k), joint="curve"); return im.resize((int(w), int(h)), Image.LANCZOS)
drawing(W, H, lambda x, z: ((x + ox) / scale, (z + oz) / scale), 11).save(f"{OUT}/day/map.png"); shutil.copy(f"{OUT}/day/map.png", f"{OUT}/night/map.png"); q = min(345 / np.ptp(line[:, 0]), 180 / np.ptp(line[:, 2])); mc = (line.max(0) + line.min(0)) / 2
drawing(365, 192, lambda x, z: (182 + (x - mc[0]) * q, 96 + (z - mc[2]) * q), 3).save(f"{OUT}/ui/day/outline.png"); shutil.copy(f"{OUT}/ui/day/outline.png", f"{OUT}/ui/night/outline.png")
cams = sorted([(idx(flip(M[:3, 3])) / L, p.split("/")[-1], flip(M[:3, 3])) for p, act, M, _ in S["cams"] if act and not re.search("blimp|heli|onboard|chase", p, re.I)]); ct = "[HEADER]\nVERSION=3\nCAMERA_COUNT=%d\nSET_NAME=TV 1\n\n" % len(cams)
for i, (t, n, x) in enumerate(cams):
    a_, b_ = [((t + cams[(i + s) % len(cams)][0] + (1 if (i + s) >= len(cams) else 0) - (1 if i + s < 0 else 0)) / 2) for s in (-1, 1)]; f = unit(line[int(t * L) % L] - x); r = unit(np.cross(f, [0.0, 1, 0])); v3 = lambda v: " ,".join(f"{c:.5g}" for c in v)
    ct += f"[CAMERA_{i}]\nNAME={n}\nPOSITION={v3(x)}\nFORWARD={v3(f)}\nUP={v3(np.cross(r, f))}\nMIN_FOV=4\nMAX_FOV=35\nIN_POINT={a_ % 1:.4f}\nOUT_POINT={b_ % 1:.4f}\nSHADOW_SPLIT0=35\nSHADOW_SPLIT1=90\nSHADOW_SPLIT2=250\nNEAR_PLANE=0.5\nFAR_PLANE=35000\nMIN_EXPOSURE=0.35\nMAX_EXPOSURE=0.55\nDOF_FACTOR=2\nDOF_RANGE=250\nDOF_FOCUS=20\nDOF_MANUAL=0\nSPLINE=\nSPLINE_ROTATION=0\nFOV_GAMMA=1\nSPLINE_ANIMATION_LENGTH=15\nIS_FIXED=0\n\n"
if cams: ini("data/cameras.ini", ct)
oval = float(speed.min()) > .55 * float(speed.max()) and "road" not in title.lower() and "roval" not in key
for l_ in LAYOUTS:
    text = "Converted from your own copy of NASCAR Heat 5. For personal use only, not for sharing." + (f" Pick the weather '{nh5_tracks.WEATHER_NAME}' for a night race." if l_ == "night" else "")
    with open(f"{OUT}/ui/{l_}/ui_track.json", "w", encoding="utf-8") as f:
        json.dump(dict(name=f"{title} - {l_.capitalize()} (Heat 5)", description=text, tags=["circuit", "oval" if oval else "road", "nascar", l_], geotags=[str(lat_), str(lon_)],
                       country="Canada" if "Ontario" in city else "USA", city=city, length=str(int(round(step * L))), width=str(int(round(np.median(sl + sr)))), pitboxes=str(len(sp)), run="counter-clockwise" if left else "clockwise"), f, indent=1)
    pv = Image.new("RGB", (355, 200), (70, 105, 140) if l_ == "day" else (10, 12, 24)); o_ = Image.open(f"{OUT}/ui/{l_}/outline.png").resize((311, 164), Image.LANCZOS); pv.paste(o_, (22, 18), o_); pv.save(f"{OUT}/ui/{l_}/preview.png")
# lamps for players with the Custom Shaders Patch: they light up by themselves when it gets dark there (original AC never reads this file)
os.makedirs(f"{OUT}/extension"); pts = []; sd_ = 1 if left else -1          # along the outside of the lap, and over the pit boxes
for i in range(0, L, max(1, int(40 / step))): e_ = (sr if left else sl)[i] + 8; x = line[i] + right[i] * sd_ * e_ + [0, 25, 0]; pts.append((x, unit(line[i] - right[i] * sd_ * (sl if left else sr)[i] * .3 - x)))
for i in range(pa, pb, max(1, int(40 / 1.5))): x = pl[i] + pr[i] * out * 14 + [0, 14, 0]; pts.append((x, unit(pl[i] - x)))
with open(f"{OUT}/extension/ext_config.ini", "w", newline="\r\n", encoding="utf-8") as f:
    f.write("[ABOUT]\nAUTHOR = AC2NH5\nNOTES = floodlights for night races\n\n[CONDITION_0]\nNAME = NH5_NIGHT\nINPUT = SUN\nLUT = (|0=0|86=0|90=1|180=1|)\nLAG = 0.9\n\n[LIGHT_SERIES_0]\nACTIVE = 1\nDESCRIPTION = Floodlights\nSPOT = 130\nSPOT_SHARPNESS = 0.3\nRANGE = 90\nRANGE_GRADIENT_OFFSET = 0.2\nCOLOR = 1, 0.97, 0.9, 15\nDIFFUSE_CONCENTRATION = 0.88\nFADE_AT = 700\nFADE_SMOOTH = 100\nCONDITION = NH5_NIGHT\n")
    f.write("".join(f"POSITION_{i} = {x[0]:.2f}, {x[1]:.2f}, {x[2]:.2f}\nDIRECTION_{i} = {d[0]:.3f}, {d[1]:.3f}, {d[2]:.3f}\n" for i, (x, d) in enumerate(pts)))
pickle.dump(dict(line=line, pl=pl, sl=sl, sr=sr, right=right, fwd=fwd, empties=empties, cams=cams), open(CACHE + "/race.pkl", "wb")); log(f"finished: {OUT}")
