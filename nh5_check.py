"""NASCAR Heat 5 -> Assetto Corsa, step 3: check a finished track folder without Assetto Corsa.  Runs in its own process: nh5_check.py KEY"""
import sys, os, glob, re, struct
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kn5x, ac_pit, nh5_tracks                                              # noqa: E402
F = nh5_tracks.folder(sys.argv[1]); bad = 0
def say(ok, t):
    global bad; bad += not ok; print("PASS" if ok else "FAIL", t)
LAY = sys.argv[2] if len(sys.argv) > 2 else "day"; files = re.findall(r"FILE=(\S+)", open(f"{F}/models_{LAY}.ini").read()); KS = [kn5x.read(f"{F}/{n}") for n in files]; print(f"--- {LAY}: {', '.join(files)}")
D = {d["name"]: d["W"] for K in KS for d in K["dummies"]}; M = [m for K in KS for m in K["meshes"]]; TEX = [(n, b) for K in KS for n, b in K["textures"].items()]
say(all(len(m["v"]) <= 65535 and m["idx"].max() < len(m["v"]) and all(np.isfinite(m["v"][q]).all() for q in ("pos", "nrm", "uv", "tan")) for m in M), f"{len(M)} meshes: indices in range, all numbers real, {sum(len(m['idx']) for m in M) // 3} triangles")
say(all(t in K["textures"] for K in KS for q in K["materials"] for t in q["textures"].values()) and all(b[:4] == b"DDS " for _, b in TEX), f"{len(TEX)} textures, every material finds its own")
def dds_ok(b):
    h, w, _, _, mips = struct.unpack_from("<5I", b, 12); s = 8 if b[84:88] == b"DXT1" else 16; n = 0
    for i in range(max(mips, 1)): n += max(1, (max(w >> i, 1) + 3) // 4) * max(1, (max(h >> i, 1) + 3) // 4) * s
    return len(b) == 128 + n
say(all(dds_ok(b) for _, b in TEX), "texture sizes match their headers, small versions included: " + str([n for n, b in TEX if not dds_ok(b)][:5]))
def join(rx, rend):
    V, T, o = [], [], 0
    for m in M:
        if re.match(rx, m["name"]) and bool(m["renderable"]) == rend: V.append(m["v"]["pos"]); T.append(m["idx"].reshape(-1, 3).astype(int) + o); o += len(m["v"])
    return (np.concatenate(V).astype(float), np.concatenate(T)) if V else (np.zeros((0, 3)), np.zeros((0, 3), int))
R = {k: join("1" + k, False) for k in ("ROAD", "APRON", "PITS", "KERB", "SAND", "GRASS", "WALL")}; R = {k: x for k, x in R.items() if len(x[1])}; DRIVE = [k for k in R if k != "WALL"]; g = {k: ac_pit.Grid2D(V, T, 10.0) for k, (V, T) in R.items()}
for k in DRIVE: V, T = R[k]; n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); dn = (n[:, 1] < -.2 * np.linalg.norm(n, axis=1)).mean(); say(dn < .01, f"{k}: {dn:.1%} of the physics faces down")
def under(x, up=1.5, keys=DRIVE):
    h = [(q[0], k) for k in keys for q in g[k].ray_down_all(x[0], x[2], x[1] + up, 2 * up + 1)]; return max(h) if h else (None, None)
A = kn5x.read_ai(f"{F}/{LAY}/ai/fast_lane.ai"); P = kn5x.read_ai(f"{F}/{LAY}/ai/pit_lane.ai"); L, E = A["pos"], A["extras"]; f = E["forward"]; r = np.cross(f, [0, 1, 0]); r /= np.linalg.norm(r, axis=1, keepdims=True)
from scipy.spatial import cKDTree
way = cKDTree(np.concatenate([L, P["pos"]])[:, [0, 2]]); V, T = join("sc_", True); n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); T = T[(np.abs(n[:, 1]) > .7 * np.linalg.norm(n, axis=1)) & (way.query(V[T].mean(1)[:, [0, 2]], distance_upper_bound=80)[0] < 80)]; gv = ac_pit.Grid2D(V, T, 10.0)      # what you see of the ground
gap, miss, off = [], 0, 0
for i in range(0, len(L), 5):
    for u in np.linspace(-E["sideLeft"][i] + .5, E["sideRight"][i] - .5, 9):
        x = L[i] + r[i] * u; x[1] += u * -(E["normal"][i] @ r[i]) / E["normal"][i][1]; h, k = under(x)
        if h is None: miss += 1; continue
        off += k == "GRASS"; q = gv.ray_down_all(x[0], x[2], h + 1, 2); gap += [min((h - a[0] for a in q), key=abs)] if q else []
Uv = join("1WALL_under", False); gu = ac_pit.Grid2D(*Uv, 10.0); dep, hole = [], 0
for i in range(0, len(L), 5):
    for u in np.linspace(-E["sideLeft"][i] + .5, E["sideRight"][i] - .5, 9):
        x = L[i] + r[i] * u; x[1] += u * -(E["normal"][i] @ r[i]) / E["normal"][i][1]; h, k = under(x)
        if h is None: continue
        q = [h - z[0] for z in gu.ray_down_all(x[0], x[2], h + 1, 3)]
        if q: dep.append(min(q, key=abs))
        else: hole += 1
n_ = np.cross(Uv[0][Uv[1][:, 1]] - Uv[0][Uv[1][:, 0]], Uv[0][Uv[1][:, 2]] - Uv[0][Uv[1][:, 0]]); say(hole <= .01 * len(dep) and np.percentile(dep, .5) > .15 and (n_[:, 1] > 0).mean() > .99, f"hidden layer under the road: {min(dep) * 100:.0f} to {max(dep) * 100:.0f} cm deep, {hole} holes, {(n_[:, 1] > 0).mean():.1%} faces up")
fv, ft = join("1WALL_feet", False); ft = ft.reshape(-1, 3); fn = np.cross(fv[ft[:, 1]] - fv[ft[:, 0]], fv[ft[:, 2]] - fv[ft[:, 0]]); wv, wt = R["WALL"]; j = cKDTree(L[:, [0, 2]]).query(fv[ft].mean(1)[:, [0, 2]])[1]; to = ((L[j] - fv[ft].mean(1)) * fn * [1, 0, 1]).sum(1)
say(not len(ft) or (to > 0).mean() > .4, f"wall feet: {len(ft) // 2} pieces, {(to > 0).mean() if len(ft) else 0:.0%} face the racing line")
for nm_, Z in (("racing line", L), ("pit lane line", P["pos"])):
    hv = [z[1] - max(q[0] for q in a_) for z in Z[::5] for a_ in [gv.ray_down_all(z[0], z[2], z[1] + 1, 3)] if a_]; lo, hi = np.percentile(hv, (2, 98)); say(lo > .10 and hi < .45, f"{nm_}: {lo * 100:.0f} to {hi * 100:.0f} cm above the road you see (Kunos 24-30)")
say(miss + off <= .005 * len(L[::5]) * 9, f"road edge to edge around the lap: {miss} holes, {off} points on grass"); say(np.percentile(np.abs(gap), 99.5) < .08, f"physics road against the visible one: 99.5 % within {np.percentile(np.abs(gap), 99.5) * 100:.1f} cm, worst {np.abs(gap).max() * 100:.1f} cm")
def profile(X):
    h = np.array([under(x)[0] if under(x)[0] is not None else np.nan for x in X]); return h
X = L[:, :]; n = 4; S = np.concatenate([X + (np.roll(X, -1, 0) - X) * j / 6 for j in range(6)]).reshape(6, -1, 3).transpose(1, 0, 2).reshape(-1, 3); h = profile(S); d2 = np.abs(np.diff(h, 2)); w = np.argsort(np.nan_to_num(d2))[::-1][:6]; print("     worst at", [(int(i) // 6, S[i].round(1).tolist(), np.round(h[i - 2:i + 5] - h[i], 3).tolist(), [under(x)[1] for x in S[i - 1:i + 3]]) for i in w]); print(f"     bumps on the racing line: slope change per 25 cm: 99 % {np.degrees(np.nanpercentile(d2, 99) / .25):.2f} deg, worst {np.degrees(np.nanmax(d2) / .25):.2f} deg")
def hit(a, b):
    d = b - a; l = np.linalg.norm(d); return l > 1e-6 and g["WALL"].ray_horiz(a, d / l, l) is not None
walls = lambda Q, c: [i for i in range(len(Q) - (0 if c else 1)) if hit(Q[i] + [0, .5, 0], Q[(i + 1) % len(Q)] + [0, .5, 0])]
say(not walls(L, True), f"racing line meets no wall {walls(L, True)[:5]}"); say(not walls(P["pos"], False), f"pit lane line meets no wall {walls(P['pos'], False)[:5]}")
pk = [under(x)[1] for x in P["pos"]]; say(None not in pk and pk.count("GRASS") <= .003 * len(pk), f"pit lane line runs on {({k: pk.count(k) for k in set(pk)})}")
st = [D[f"AC_START_{i}"] for i in range(200) if f"AC_START_{i}" in D]; pt = [D[f"AC_PIT_{i}"] for i in range(200) if f"AC_PIT_{i}" in D]; say(len(st) == len(pt) and len(st) > 1, f"{len(st)} grid places, {len(pt)} pit boxes")
for nm, Q, keys in (("grid", st, ("ROAD", "APRON", "PITS")), ("pit boxes", pt, ("PITS",))):
    X = np.array([m[3, :3] for m in Q]); dist = np.linalg.norm(X[:, None] - X[None], axis=2) + np.eye(len(X)) * 99; b = [under(x)[1] for x in X]; near = min([1e9] + [w for m in Q for s in (-1, 1) for w in [g["WALL"].ray_horiz(m[3, :3], s * m[0, :3], 8)] if w])
    say(all(k in keys for k in b) and dist.min() > 4 and near > 1.2, f"{nm}: all on {set(b)}, {dist.min():.1f} m apart or more, nearest wall beside a car {near:.1f} m"); i = [int(np.linalg.norm((L if nm == 'grid' else P['pos']) - x, axis=1).argmin()) for x in X]
    ff = f if nm == "grid" else np.gradient(P["pos"], axis=0); c = [float(m[2, :3] @ ff[j] / np.linalg.norm(ff[j])) for m, j in zip(Q, i)]; say(min(c) > .9, f"{nm}: cars face the driving direction (cosine {min(c):.3f} or more), rows are right handed {all(np.linalg.det(m[:3, :3]) > .99 for m in Q)}")
for j in range(3):
    l, q = D[f"AC_TIME_{j}_L"][3, :3], D[f"AC_TIME_{j}_R"][3, :3]
    def cross(Z, c): w = np.cross(q - l, [0, 1, 0]); s = (Z - l) @ w; t = (Z - l) @ (q - l) / ((q - l) @ (q - l)); return [i for i in range(0 if c else 1, len(Z)) if s[i] * s[i - 1] < 0 and 0 < t[i] < 1]
    i = cross(L, True); say(len(i) == 1 and (q - l) @ r[i[0]] > 0, f"timing line {j}: crossed once by the racing line (point {i}), left and right correct, pit lane crosses {len(cross(P['pos'], False))}x")
print(f"{bad} failed"); sys.exit(bad > 0)
