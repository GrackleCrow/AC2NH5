"""AC2NH5 step 1: an Assetto Corsa track folder -> pickles for ac_build.py.
usage: python ac2nh5.py extract tracks/<key>.json

AC is right-handed y-up, Heat 5 (Unity) left-handed y-up: every point is mirrored in x (kn5x.to_unity), triangle
winding reversed (then checked against the normals). AC UVs are D3D (v down, DDS row 0 on top); ac_build flips image rows for Unity,
so v is stored as 1 - v. Outputs in the config's cache folder:
  visual.pkl  : {"<kn5>:<material>": dict(V, N, U, T, tex_name, norm_name, alpha, shader, n_obj, blend)} - world space
  textures.pkl: {texture name: DDS / PNG bytes} (decoded in ac_build as needed)
  coll.pkl    : {"asphalt"|"curbs"|"grass"|"sand"|"walls": (V, T)} - AC's physics meshes (name = digit + surface key)
  race.pkl    : racing line (+ edges, speeds), pit lane, stalls, grid, start / finish gate - Heat 5 frame
Never decrypts anything: a kn5 that does not parse is reported and skipped.
"""
import os, re, pickle, collections
import numpy as np
import ac_limits
import kn5x

SURF_WORDS = [(r"WALL|FENCE|BARRIER", "walls"), (r"KERB|KRB|CURB|CRB|RUMBLE", "curbs"), (r"SAND|GRAVEL|TRAP", "sand"),
              (r"GRASS|GRS|CARPET|CRP|DIRT|TURF|GROUND|EXTRA", "grass"), (r"ROAD|ASPHALT|PIT|TARMAC|CONCRETE|TRACK", "asphalt")]
PHYS = re.compile(r"^\d+([A-Z]+)")
PHYS_LOW = re.compile(r"^\d+([A-Za-z]+)")                 # "01road": some community tracks (Sepang) name their physics meshes in lower case
UNK_WORDS = [({"WALL", "WALLS", "BARRIER", "FENCE"}, "walls"), ({"KERB", "KERBS", "CURB", "CURBS"}, "curbs"),
             ({"SAND", "GRAVEL"}, "sand"), ({"GRASS", "TURF"}, "grass"),
             ({"ROAD", "ASPH", "ASPHALT", "PITS", "PITLANE", "TARMAC", "CONCRETE"}, "asphalt")]


def first(*paths):
    return next((p for p in paths if p and os.path.exists(p)), None)


def _own(Vs, Ts):
    """triangles of a merged group, each numbered from its own mesh's first vertex again"""
    at = np.cumsum([0] + [len(v) for v in Vs]); return [t - at[i] for i, t in enumerate(Ts)]


def surfaces_ini(src, layout):
    return first(os.path.join(src, layout, "data", "surfaces.ini") if layout else None, os.path.join(src, "data", "surfaces.ini"))


def surfaces(src, layout):
    """surfaces.ini KEY -> Heat 5 role: by its name first, else by its flags (valid track, or clean and grippy = asphalt; dirt = sand; else grass)"""
    p = surfaces_ini(src, layout)
    # AC's own defaults (assettocorsa/system/data/surfaces.ini: ROAD GRASS KERB SAND) - tracks use them without listing them
    roles = {"WALL": "walls", "ROAD": "asphalt", "GRASS": "grass", "KERB": "curbs", "SAND": "sand"}
    if not p:
        return roles
    for sec in re.split(r"\n(?=\[)", open(p, errors="replace").read()):
        # the whole key: Spa has "ASPH-SPA_BLACK" (the road) and "ASPH-CUT-B"; cut at the "-" both were "ASPH" and the last one made the whole road grass
        m = re.search(r"^\s*KEY\s*=\s*([^\s;]+)", sec, re.M | re.I)
        if not m:
            continue
        key = m.group(1).upper()
        role = next((r for pat, r in SURF_WORDS if re.search(pat, key)), None)
        if role is None:
            wav = re.search(r"^\s*WAV\s*=\s*(grass|sand)", sec, re.M | re.I)      # AC plays its grass / sand sound: "CUTGRA"
            role = wav.group(1).lower() if wav else None
        if role is None:
            num = lambda k, d: float((re.search(rf"^\s*{k}\s*=\s*(\d*\.?\d+)", sec, re.M | re.I) or [0, d])[1])
            dirt = num("DIRT_ADDITIVE", 0)
            # not valid track but clean and as grippy as road = tarmac run-off ("OUT", "ASPH-CUT-B")
            role = "asphalt" if num("IS_VALID_TRACK", 0) == 1 or (dirt == 0 and num("FRICTION", 0) >= 0.9) else "sand" if dirt > 0.5 else "grass"
        roles[key] = role
    return roles


def model_list(src, layout):
    p = first(os.path.join(src, f"models_{layout}.ini") if layout else None, os.path.join(src, "models.ini"))
    if p:
        ini = open(p, errors="replace").read()
        out = []
        for sec in re.split(r"\n(?=\[)", ini):
            if sec.startswith("[MODEL_"):
                f = re.search(r"FILE=(\S+)", sec).group(1)
                m = re.search(r"POSITION=([^\n]+)", sec)
                out.append((f, [float(x) for x in m.group(1).split(",")] if m else [0, 0, 0]))
        return out
    return [(f, [0, 0, 0]) for f in sorted(os.listdir(src)) if f.lower().endswith(".kn5")]     # single-kn5 track


def ai_edges(path):
    a = kn5x.read_ai(path); P = a["pos"]; e = a["extras"]
    f = (np.roll(P, -1, 0) - np.roll(P, 1, 0)) / 2                    # closed loop
    if not path.endswith("fast_lane.ai"):
        f = np.gradient(P, axis=0)
    rt = np.stack([-f[:, 2], np.zeros(len(f)), f[:, 0]], 1)              # AC (right-handed): right = fwd x up
    rt /= np.maximum(np.linalg.norm(rt, axis=1, keepdims=True), 1e-9)
    L = P - rt * e["sideLeft"][:, None]; R = P + rt * e["sideRight"][:, None]
    return dict(mid=kn5x.to_unity(P), left=kn5x.to_unity(L), right=kn5x.to_unity(R), speed=e["speed"], length=a["length"],
                sideL=e["sideLeft"], sideR=e["sideRight"])


def run(cfg, log=print):
    SRC, LAYOUT, OUT = cfg["src"], cfg.get("layout", ""), cfg["cache"]
    os.makedirs(OUT, exist_ok=True)
    skip_file = re.compile(cfg.get("skip_files") or r"^(heli_|blimp|airliner|crowds|groove)", re.I)
    skip_mesh = re.compile(cfg.get("skip_meshes") or r"^(AC_|SHADOWBOX|shadow)", re.I)
    roles = surfaces(SRC, LAYOUT)
    log(f"surfaces: {roles}")
    groups = collections.defaultdict(lambda: dict(V=[], N=[], U=[], T=[], n=0))
    mat_info, textures, coll, dummies = {}, {}, collections.defaultdict(lambda: ([], [])), {}
    n_mesh = n_skip = 0
    valid = {False: [], True: []}; vkeys = ac_limits.valid_keys(open(sp, errors="replace").read() if (sp := surfaces_ini(SRC, LAYOUT)) else "")
    unk = {}; low = collections.defaultdict(lambda: ([], []))
    agree = [0, 0]; seen = {}; n_same = 0
    for f, pos in model_list(SRC, LAYOUT):
        p = os.path.join(SRC, f)
        if not os.path.exists(p):
            log(f"  {f}: not in the pack (skipped)"); continue
        if skip_file.search(f):
            log(f"  {f}: skipped (config skip_files)"); continue
        try:
            k = kn5x.read(p)
        except Exception as e:
            log(f"  {f}: cannot read ({e}) - skipped (encrypted / unknown kn5 are never decrypted)"); continue
        off = np.array(pos)
        for d in k["dummies"]:
            if d["name"].startswith("AC_"):
                W = d["W"].copy(); W[3, :3] += off
                dummies[d["name"]] = W
        for m in k["meshes"]:
            W = m["W"]
            Vw = m["v"]["pos"].astype(np.float64) @ W[:3, :3] + W[3, :3] + off
            Nw = m["v"]["nrm"].astype(np.float64) @ np.linalg.inv(W[:3, :3]).T      # normals: inverse transpose
            Vw, Nw = kn5x.to_unity(Vw), kn5x.to_unity(Nw)
            Nw /= np.maximum(np.linalg.norm(Nw, axis=1, keepdims=True), 1e-9)
            T = m["idx"].astype(np.int64).reshape(-1, 3)[:, ::-1]
            if np.linalg.det(W[:3, :3]) < 0:
                T = T[:, ::-1]
            pm = PHYS.match(m["name"]); lower = not pm; pm = pm or PHYS_LOW.match(m["name"])
            # surface key = the LONGEST surfaces.ini key the name continues with (keys can have a "_": "01ASPH_BRANDS")
            rk = next((k_ for k_ in sorted(roles, key=len, reverse=True) if pm and m["name"][pm.end(1) - len(pm.group(1)):].upper().startswith(k_)), None)
            role = roles[rk] if rk else None
            if pm and not rk:                                  # unknown key ("15CNC_PITS"): by the words in it
                # whole words only: "1PIT_STAND" / "1SANDSTONE" must not become collision
                _tok = set(re.split(r"[_\d\W]+", m["name"][pm.start(1):].upper()))
                role = next((r_ for ws_, r_ in UNK_WORDS if _tok & ws_), None)
                if role:
                    unk[m["name"][pm.start(1):].upper()] = role
            if role and lower and (m["lodIn"] > 0 or skip_mesh.match(m["name"])):
                role = None
            if role:
                is_low = bool(lower and m["renderable"] and m["visible"])
                if vkeys.get(rk, False) if rk else role in ("asphalt", "curbs"):
                    valid[is_low].append((role, Vw[T]))
                # a lower-case name on a mesh that is drawn can be scenery: kept apart, used only when the track has no other road
                Vs, Ts = (low if is_low else coll)[role]
                Ts.append(T + sum(len(x) for x in Vs)); Vs.append(Vw)
            if not m["renderable"] or not m["visible"] or m["lodIn"] > 0 or skip_mesh.match(m["name"]) or not len(T):
                n_skip += 1; continue
            # the same mesh at the same place in another file of the track (San Diego: grandstands.kn5): drawn twice it flickers and costs frames
            hv = (len(T), hash(np.round(Vw, 2).tobytes()), hash(np.round(m["v"]["uv"], 3).tobytes()))
            if seen.setdefault(hv, f) != f:
                n_same += 1; n_skip += 1; continue
            fn = np.cross(Vw[T[:, 1]] - Vw[T[:, 0]], Vw[T[:, 2]] - Vw[T[:, 0]])
            s = np.einsum("ij,ij->i", fn, Nw[T[:, 0]])
            agree[0] += int((s > 0).sum()); agree[1] += int((s < 0).sum())
            mat = k["materials"][m["mat"]]
            key = f"{os.path.splitext(f)[0]}:{mat['name']}"
            if key not in mat_info:
                tx = mat["textures"]; dif = tx.get("txDiffuse"); nrm = tx.get("txNormal")
                # ksMultilayer (road / grass): the colour comes from the mask-weighted detail layers (ac_build bakes their mean)
                layers = ({"mask": tx.get("txMask"), **{"detail" + c: tx.get("txDetail" + c) for c in "RGBA"}}
                          if mat["shader"].startswith("ksMultilayer") else None)
                # ksPerPixelMultiMap_*Detail with useDetail: AC multiplies txDiffuse (for grass often almost white) by the tiled
                # txDetail (the green) where the diffuse alpha is
                # low -> the detail is kept as one layer and ac_build bakes its mean colour, weighted by (1 - diffuse alpha)
                if (layers is None and "Detail" in mat["shader"] and "_AT" not in mat["shader"] and tx.get("txDetail") and mat["props"].get("useDetail", 0) > 0
                        and mat["props"].get("detailUVMultiplier", 0) > 0):
                    layers = {"detailR": tx.get("txDetail")}
                # ksGrass draws txDiffuse x txVariation x gain. Some tracks (Sepang) keep a pale grey txDiffuse and all the green in txVariation
                var = tx.get("txVariation") if mat["shader"].startswith("ksGrass") else None
                for t in (dif, nrm, var, *((layers or {}).values())):
                    if t and t in k["textures"] and t not in textures:
                        textures[t] = k["textures"][t]
                pr = mat["props"]
                alpha = bool(re.search(r"AT\b|AT_|_AT|Tree|Grass|Alpha", mat["shader"])) or bool(mat["alphaTested"]) or mat["blend"] == 1
                uvm = pr.get("diffuseMult", 1.0) if "UVMult" in mat["shader"] else 1.0
                mat_info[key] = dict(shader=mat["shader"], tex=dif if dif in textures else None, norm=nrm if nrm in textures else None,
                                     alpha=alpha, blend=mat["blend"], uvmult=uvm,
                                     variation=(var, float(mat["props"].get("gain", 1.0) or 1.0)) if var in textures else None,
                                     layers={k_: v_ for k_, v_ in layers.items() if v_ in textures} if layers else None)
            mi = mat_info[key]
            U = m["v"]["uv"].astype(np.float64) * mi["uvmult"]
            U[:, 1] = 1.0 - U[:, 1]
            g = groups[key]; base = sum(len(x) for x in g["V"])
            g["V"].append(Vw); g["N"].append(Nw); g["U"].append(U); g["T"].append(T + base); g["n"] += 1
            n_mesh += 1
        log(f"  {f}: {len(k['meshes'])} meshes, {len(k['textures'])} textures")
    if n_same:
        log(f"  {n_same} meshes are in two files of the track at the same place: used once")
    log(f"winding check: {agree[0]} triangles agree with their normals, {agree[1]} disagree")
    FLIP = agree[1] > agree[0]
    vis = {}
    for name, g in groups.items():
        T = np.vstack(g["T"])
        mi = mat_info[name]
        vis[name] = dict(V=np.vstack(g["V"]).astype(np.float32), N=np.vstack(g["N"]).astype(np.float32), U=np.vstack(g["U"]).astype(np.float32),
                         T=(T[:, ::-1] if FLIP else T).astype(np.int32), tex_name=mi["tex"], norm_name=mi["norm"], alpha=mi["alpha"],
                         shader=mi["shader"], n_obj=g["n"], blend=mi["blend"], layers=mi["layers"], variation=mi["variation"])
    pickle.dump(vis, open(os.path.join(OUT, "visual.pkl"), "wb"), protocol=4)
    pickle.dump(textures, open(os.path.join(OUT, "textures.pkl"), "wb"), protocol=4)
    log(f"scenery: {n_mesh} meshes ({n_skip} skipped), {len(vis)} materials, {sum(len(v['T']) for v in vis.values())} triangles, "
        f"{len(textures)} textures ({sum(len(b) for b in textures.values()) / 1e6:.0f} MB)" + ("; winding flipped" if FLIP else ""))
    if "asphalt" not in coll and "asphalt" in low:
        log("collision: no road among the capital-letter or hidden physics meshes, taking the visible ones named in lower case")
        valid[False] += [x for x in valid[True] if x[0] not in coll]
        for kk, (Vs, Ts) in low.items():
            if kk in coll:
                continue
            for V_, T_ in zip(Vs, _own(Vs, Ts)):
                Va, Ta = coll[kk]; Ta.append(T_ + sum(len(x) for x in Va)); Va.append(V_)
    collo = {}
    for kk, (Vs, Ts) in coll.items():
        T = np.vstack(Ts)
        collo[kk] = (np.vstack(Vs).astype(np.float32), (T[:, ::-1] if FLIP else T).astype(np.int32))
    pickle.dump(collo, open(os.path.join(OUT, "coll.pkl"), "wb"), protocol=4)
    log("collision: " + ", ".join(f"{k} {len(t)} tris" for k, (v, t) in collo.items()))
    if unk:
        log(f"collision: surface keys not in surfaces.ini, taken by name: {unk}")
    for need in ("asphalt", "walls"):
        if need not in collo:
            log(f"WARNING: no '{need}' physics meshes found - check surfaces.ini keys / mesh names")
    if "asphalt" not in collo:
        raise SystemExit("this track has no road surface AC2NH5 can find: AC names those meshes with a number and a surface, like 1ROAD. Please report the track")

    ai_dir = first(os.path.join(SRC, LAYOUT, "ai") if LAYOUT else None, os.path.join(SRC, "ai"))
    fast = first(os.path.join(ai_dir, "fast_lane.ai")) if ai_dir else None
    pit = first(os.path.join(ai_dir, "pit_lane.ai")) if ai_dir else None
    if not fast:
        raise SystemExit("no ai/fast_lane.ai: the converter needs AC's AI line (racing line, track edges, speeds)")
    if not pit:                                                 # ac_pitline finds it, or (public roads) ac_pit builds one
        log("no ai/pit_lane.ai: looking for a pit road in the track itself")

    def dpos(n):
        W = dummies[n]
        return kn5x.to_unity(W[3, :3]), kn5x.to_unity(W[2, :3])

    race = dict(fast=ai_edges(fast), pit=ai_edges(pit) if pit else None)
    race["stalls"] = [dpos(f"AC_PIT_{i}") for i in range(200) if f"AC_PIT_{i}" in dummies]
    race["grid"] = [dpos(f"AC_START_{i}") for i in range(200) if f"AC_START_{i}" in dummies]
    if "AC_TIME_0_L" in dummies and "AC_TIME_0_R" in dummies:
        race["sf"] = (dpos("AC_TIME_0_L")[0], dpos("AC_TIME_0_R")[0])
    else:
        log("no AC_TIME_0_L/R: start / finish = the AI line's first point")
        race["sf"] = (race["fast"]["left"][0], race["fast"]["right"][0])
    # config "start_line": "grid" puts the game's start / finish line just ahead of AC's pole spot (AC_START_0) instead of AC's timing line,
    # or a number = that many metres along the racing line from the timing line. Some tracks (Monza) start the race further up the straight
    # than the finish line: the rolling start then goes green nearer the first corner, so a big field reaches it slower and less bunched.
    # Laps, the race start and the finish all move with it
    sl = cfg.get("start_line")
    if sl:
        fm = race["fast"]["mid"][:, [0, 2]].astype(float); nf = len(fm)
        seg_ = np.linalg.norm(np.roll(fm, -1, 0) - fm, axis=1)
        i0_ = int(np.argmin(np.linalg.norm(fm - ((race["sf"][0] + race["sf"][1]) / 2)[[0, 2]], axis=1)))
        if sl == "grid":
            if not race["grid"]:
                raise SystemExit('start_line "grid": no AC_START_0 marker in this track')
            j_ = int(np.argmin(np.linalg.norm(fm - race["grid"][0][0][[0, 2]], axis=1))); go_ = 4.0     # 4 m ahead of the pole car
        else:
            j_ = i0_; go_ = float(sl)
        while go_ > 0:
            go_ -= seg_[j_]; j_ = (j_ + 1) % nf
        moved_ = float(sum(seg_[(i0_ + k_) % nf] for k_ in range((j_ - i0_) % nf)))
        race["sf"] = (race["fast"]["left"][j_], race["fast"]["right"][j_])
        log(f"start / finish: moved {moved_:.0f} m up the track from AC's timing line (config start_line {sl!r})")
    if not pit:
        boxes, race["stalls"] = race["stalls"], []              # AC_PIT_n without a pit lane file: a real pit road (ac_pitline) or parking spots on the road
    elif not race["stalls"]:
        raise SystemExit("no AC_PIT_n markers: no pit stalls")
    found = False
    if not pit and boxes and "asphalt" in collo and not cfg.get("pit_site"):      # a real pit road that only lacks its AI file (San Diego street circuit)
        import copy, ac_line, ac_pit, ac_pitline
        r2 = copy.deepcopy(race); ac_pit.trim_width(r2, collo["asphalt"], log, walls=collo.get("walls"))
        if cfg.get("ai_line"):
            ac_line.apply(cfg, r2, collo["asphalt"], log); ac_line.widen_edges(cfg, r2, collo, log)
        found = ac_pitline.find(cfg, vis, collo, r2, boxes, log)
        if found:
            race = r2
    if found:
        pass
    elif not pit:
        import ac_pit
        log("no pit road found -> one is built beside the track (ac_pit)")
        ac_pit.build(cfg, vis, textures, collo, race, log)
        for n_, d_ in (("visual", vis), ("textures", textures), ("coll", collo)):
            pickle.dump(d_, open(os.path.join(OUT, n_ + ".pkl"), "wb"), protocol=4)
    elif cfg.get("ai_line") and "asphalt" in collo:
        import ac_line, ac_pit
        ac_pit.trim_width(race, collo["asphalt"], log, walls=collo.get("walls")); ac_line.apply(cfg, race, collo["asphalt"], log)
        ac_line.widen_edges(cfg, race, collo, log)
    if cfg.get("curb_ramps"):
        import ac_ramp
        if ac_ramp.apply(collo, race["fast"]["mid"], cfg["curb_ramps"], log):
            pickle.dump(collo, open(os.path.join(OUT, "coll.pkl"), "wb"), protocol=4)
    if cfg.get("track_limits"):
        race["limits"] = ac_limits.build(collo, np.concatenate([x[1] for x in valid[False]]) if valid[False] else np.zeros((0, 3, 3)), race["fast"]["mid"],
                                         race["pit"]["mid"] if race["pit"] else None, cfg["track_limits"], log, [s_[0] for s_ in race["stalls"]])
    pickle.dump(race, open(os.path.join(OUT, "race.pkl"), "wb"), protocol=4)
    fa, pi = race["fast"], race["pit"]
    seg = np.linalg.norm(np.diff(fa["mid"], axis=0), axis=1)
    log(f"racing line: {len(fa['mid'])} points, {seg.sum():.0f} m, width L {np.median(fa['sideL']):.1f} / R {np.median(fa['sideR']):.1f} m, "
        f"speeds {fa['speed'].min():.1f}..{fa['speed'].max():.1f} m/s")
    log(f"pit lane: {len(pi['mid'])} points, {np.linalg.norm(np.diff(pi['mid'], axis=0), axis=1).sum():.0f} m; "
        f"stalls {len(race['stalls'])}, grid {len(race['grid'])}")
    return race.get("stalls_fit")
