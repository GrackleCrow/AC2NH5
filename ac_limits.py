#!/usr/bin/env python3
"""Track limits (config "track_limits"): Heat 5's own course-cut penalty zones, placed from Assetto Corsa's track data.

AC marks every surface as valid track or not (surfaces.ini IS_VALID_TRACK). Heat 5 has thin trigger boxes of surface type 1001 (Sonoma has 12 of them):
a car that touches one gets the course penalty (slowed to a stop for 2 s, then the power comes back over 6 s; not again for 10 s). A box stands OFF m
beyond the valid track, so a car is completely off before it touches it, and only where a short cut across the grass saves distance: running wide on the
outside of a bend costs nothing, and neither does a cut that a wall already blocks."""
import re
import numpy as np

RES = 0.5                                                         # m per pixel; coarser on very big tracks (memory)
DEFAULTS = dict(off=3.5, save=6.0, reach=40.0, longest=400.0)   # m: past the valid track; distance a cut must save; furthest from the line; longest cut looked at


def valid_keys(ini_text):
    """surfaces.ini KEY -> valid track? (AC's own ROAD / KERB / GRASS / SAND apply without being listed)"""
    out = {"ROAD": True, "KERB": True, "GRASS": False, "SAND": False, "WALL": False}
    for sec in re.split(r"\n(?=\[)", ini_text or ""):
        m = re.search(r"^\s*KEY\s*=\s*([^\s;]+)", sec, re.M | re.I); v = re.search(r"^\s*IS_VALID_TRACK\s*=\s*(\d+)", sec, re.M | re.I)
        if m:
            out[m.group(1).upper()] = bool(v and int(v.group(1)))
    return out


def _raster(tris, lo, shape, res, line=False):
    from PIL import Image, ImageDraw
    im = Image.new("1", (shape[1], shape[0]), 0); dr = ImageDraw.Draw(im)
    for t in ((np.asarray(tris, float)[:, :, [0, 2]] - lo) / res):
        p = [tuple(x) for x in t.tolist()]
        if line: dr.line(p + p[:1], fill=1)
        else: dr.polygon(p, fill=1)
    return np.array(im, bool)


def _resample(P, step):
    P = np.asarray(P, float); Q = np.vstack([P, P[:1]]); s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q[:, [0, 2]], axis=0), axis=1))]
    n = max(int(s[-1] / step), 8); w = np.arange(n) * s[-1] / n
    return np.stack([np.interp(w, s, Q[:, c]) for c in range(3)], 1), s[-1] / n


def build(coll, valid, line, pit=None, opt=None, log=print, stalls=()):
    """coll {role: (V, T)}, valid (n, 3, 3) triangles, line = racing line, pit = pit lane line. -> [(a, b, y0, y1)] boxes along a-b"""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    import ac_pit
    o = dict(DEFAULTS); o.update(opt if isinstance(opt, dict) else {}); off = max(float(o["off"]), 2.5)
    tri = lambda k: np.asarray(coll[k][0], float)[np.asarray(coll[k][1])] if k in coll and len(coll[k][1]) else np.zeros((0, 3, 3))
    C, ds = _resample(line, 4.0); n = len(C)
    lo = C[:, [0, 2]].min(0) - 80; hi = C[:, [0, 2]].max(0) + 80; res = max(RES, float(np.sqrt(np.prod(hi - lo) / 30e6))); shape = tuple(int(x) for x in np.ceil((hi - lo)[::-1] / res).astype(int) + 1)
    near = lambda t: t[((t[:, :, [0, 2]].max(1) > lo) & (t[:, :, [0, 2]].min(1) < hi)).all(1)] if len(t) else t
    ij = lambda P: (np.clip(((P[..., 1] - lo[1]) / res).round().astype(int), 0, shape[0] - 1), np.clip(((P[..., 0] - lo[0]) / res).round().astype(int), 0, shape[1] - 1))
    road = _raster(near(np.concatenate([tri("asphalt"), tri("curbs")])), lo, shape, res); c2 = C[:, [0, 2]]
    legal = _raster(near(np.asarray(valid, float).reshape(-1, 3, 3)), lo, shape, res)
    soft = _raster(near(np.concatenate([tri("grass"), tri("sand")])), lo, shape, res) & ~road
    src = "Assetto Corsa's valid track surfaces"
    if legal[ij(c2)].mean() < 0.9 or (soft.any() and (legal & soft).sum() > 0.5 * soft.sum()):   # not marked, or the grass is "valid" too
        legal, src = road, "road and kerbs (Assetto Corsa's surfaces do not mark the limits)"
    if pit is not None and len(pit) and len(stalls):                                               # a pit file over a whole lap: only the part near the stalls
        pit = np.asarray(pit, float); sp = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pit[:, [0, 2]], axis=0), axis=1))]
        if sp[-1] > 0.7 * n * ds:
            at = np.median([sp[np.argmin(np.linalg.norm((pit - x)[:, [0, 2]], axis=1))] for x in stalls]); pit = pit[np.abs(sp - at) < 600]
    # always legal: 3 m around the AI's line, 7 m around its pit lane
    for P, w, closed in ((C, 3.0, True), (pit, 7.0, False)):
        if P is None or not len(P): continue
        Q = np.asarray(P, float)[:, [0, 2]]; Q = np.vstack([Q, Q[:1]]) if closed else Q
        q = np.vstack([a + (b - a) * np.linspace(0, 1, max(int(np.linalg.norm(b - a) / res), 1) + 1)[:, None] for a, b in zip(Q[:-1], Q[1:])])
        m = np.zeros(shape, bool); m[ij(q)] = True; legal = legal | (ndimage.distance_transform_edt(~m).astype(np.float32) * res <= w); del m
    legal = ndimage.binary_closing(np.pad(legal, 4), iterations=2)[4:-4, 4:-4]                       # seams between road and kerb meshes
    depth = ndimage.distance_transform_edt(~legal).astype(np.float32) * res; D = lambda P: depth[ij(P)]
    wall = _raster(near(tri("walls")), lo, shape, res, line=True) if len(tri("walls")) else np.zeros(shape, bool)
    ground = ndimage.binary_dilation(road | soft, iterations=2); del road, soft, legal
    d = np.roll(c2, -2, 0) - np.roll(c2, 2, 0); d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9); nrm = np.stack([d[:, 1], -d[:, 0]], 1)
    h = np.unwrap(np.arctan2(d[:, 0], d[:, 1])); dh = np.diff(np.r_[h, h[0]]); dh = (dh + np.pi) % (2 * np.pi) - np.pi
    curv = ndimage.uniform_filter1d(dh / ds, 5, mode="wrap")                                        # + = turning towards +nrm (right)

    # the line OFF m outside the valid track, on both sides
    T = np.arange(0, o["reach"], res / 2); seg = []
    for side in (1, -1):
        P = c2[:, None] + nrm[:, None] * (side * T)[None, :, None]; dp = D(P); F = np.full((n, 2), np.nan)
        for i in range(n):
            hit = np.where(dp[i] >= off)[0]
            if not len(hit): continue
            out = np.where(dp[i, :hit[0]] > 0.75)[0]
            if len(out) and (dp[i, out[0]:hit[0]] == 0).any(): continue                            # over another piece of the track
            F[i] = P[i, hit[0]]
        for i in range(n):
            a, b = F[i], F[(i + 1) % n]
            if np.isfinite(a).all() and np.isfinite(b).all() and 0.2 < np.linalg.norm(b - a) < 14:
                m = (a + b) / 2; way = c2[i] + (m - c2[i]) * np.linspace(0, 1, 160)[:, None]
                if ground[ij(m)] and not wall[ij(way)].any(): seg.append((side, i, a, b))               # a car can get there
    if not seg:
        log("track limits: no place found outside the valid track"); return []
    mids = np.array([(a + b) / 2 for _, _, a, b in seg]); tree = cKDTree(mids); mark = np.zeros(len(seg), bool); n_cut = 0
    for i in range(n):                                                                              # every short cut from i to a later point of the lap
        for k in range(int(20 / ds), min(int(o["longest"] / ds), n // 2)):
            a, b = c2[i], c2[(i + k) % n]; L = np.linalg.norm(b - a)
            if k * ds - L < o["save"]: continue
            Q = a + (b - a) * np.linspace(0, 1, max(int(2 * L / res), 3) + 1)[:, None]; dq = D(Q) >= off
            if not dq.any() or wall[ij(Q)].any(): continue
            w = np.where(dq)[0]; dd, jj = tree.query(Q[[w[0], w[-1]]], distance_upper_bound=6.0)
            ok = np.isfinite(dd); mark[jj[ok]] = True; n_cut += 1
    # a car running wide leaves on the outside of a bend: no box there, nor along the 100 m after it, unless the box is on the inside of a bend
    w3, back = max(int(12 / ds), 1), int(100 / ds); free = 0; R = 1 / 600.0; keep = np.zeros(len(seg), bool); idx = {(s, i): q for q, (s, i, _, _) in enumerate(seg)}
    for q in np.where(mark)[0]:
        for e in (-1, 0, 1):                                                                        # close one-segment gaps
            j = idx.get((seg[q][0], (seg[q][1] + e) % n))
            if j is not None: keep[j] = True
    for q in np.where(keep)[0]:
        side, i, _, _ = seg[q]; loc = curv[(np.arange(i - w3, i + w3 + 1)) % n]; loc = loc[np.argmax(np.abs(loc))] * side
        old = curv[(np.arange(i - back, i + 1)) % n]; old = old[np.argmax(np.abs(old))] * side
        if loc < R and old < -R: keep[q] = False; free += 1
    # join neighbours into longer straight boxes
    G = [ac_pit.Grid2D(coll[k][0], coll[k][1]) for k in coll if k != "walls" and len(coll[k][1])]
    def height(p, yc):                                                                              # the ground nearest this part of the lap's height (bridges)
        hs = [y for g in G for y, _ in g.ray_down_all(p[0], p[1], yc + 15.0, tmax=35.0)]
        return min(hs, key=lambda y: abs(y - yc)) if hs else yc
    runs, cur = [], None
    for q in np.where(keep)[0]:
        side, i, a, b = seg[q]; ya = [height(p, C[i, 1]) for p in (a, (a + b) / 2, b)]
        if cur and cur[0] == side and cur[1] == i - 1 and max(cur[3] + ya) - min(cur[3] + ya) < 3.0:
            pts = cur[2] + [b]; p0, p1 = pts[0], pts[-1]; u = p1 - p0; L = np.linalg.norm(u)
            if 0.5 < L <= 40 and max(abs(u[0] * (p - p0)[1] - u[1] * (p - p0)[0]) for p in pts) / L < 0.4: cur[1] = i; cur[2] = pts; cur[3] += ya; continue
        cur = [side, i, [a, b], ya]; runs.append(cur)
    out = []; close = 0
    for _, _, pts, ys in runs:
        a, b = np.array(pts[0]), np.array(pts[-1]); L = np.linalg.norm(b - a)
        if L < 0.5: continue
        Q = a + (b - a) * np.linspace(-0.3 / L, 1 + 0.3 / L, max(int(2 * L / res), 2) + 1)[:, None]
        if (D(Q) < off - 0.9).any(): close += 1; continue
        out.append((a, b, float(min(ys)) - 1.0, float(max(ys)) + 4.0))
    log(f"track limits: {len(out)} penalty zones, {sum(np.linalg.norm(b - a) for a, b, _, _ in out):.0f} m long together, {off:.1f} m outside {src}; "
        f"{n_cut} short cuts of {o['save']:.0f} m or more looked at, {free} pieces left out where a car only runs wide" + (f", {close} too close to the track" if close else ""))
    return out
