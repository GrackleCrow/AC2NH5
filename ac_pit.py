"""AC2NH5: a pit road for tracks that have none (no ai/pit_lane.ai, such as public roads). Works on ac_extract's results, in Heat 5's frame (metres, y up, right of travel = (dz, 0, -dx)):
  1. site: the lap is scanned for a nearly straight, level stretch with free ground beside it (config "pit_site": [start m, length m,
     "left" / "right"] chooses it by hand)
  2. ground: terrain (drawn + collision) is cut finer there and shaped to the road's height; plants, trees, signs in the way go;
     AC's invisible roadside walls there go (a new wall stands behind the stalls and joins their ends)
  3. pit road: tarmac apron (own mesh, the track's own plain asphalt), grass between it and the track, painted boxes, back wall
  4. race data: pit lane line, stall spots, start / finish line in the middle of the pit straight with a drawn line
Cross section from the road's middle: road edge HW | MEDIAN m grass | lane LANE m | cars CAR_OUT m from the lane's middle | wall.
"""
import re, io
import numpy as np
from scipy.spatial import cKDTree

MEDIAN, LANE, CAR_OUT = 4.0, 8.0, 7.0      # CAR_OUT 7.0: stall point 9.5 m from the lane
WALL_OUT = 8.0                             # back wall this far beyond the parked car's middle (war wagons stand 6.1 m out, like Road America)
ENTRY, EXIT = 110.0, 110.0                 # tapers between road and pit lane
GAP_IN, GAP_OUT = 70.0, 30.0               # straight pit lane before the first / after the last box
SPACING = 7.6
BLEND = 9.0                                # shaped ground runs out to the old ground over this
GROUND = re.compile(r"terrain|grass|ground|verge$|soil|dirt|sand", re.I)
KEEP = re.compile(r"horizon|sky|water|sea\b|ocean", re.I)
smooth = lambda t: (lambda x: x * x * (3 - 2 * x))(np.clip(t, 0.0, 1.0))


def movavg(a, n):
    n = max(1, int(n)) | 1; p = np.r_[a[-n:], a, a[:n]]
    return np.convolve(p, np.ones(n) / n, "same")[n:-n]


class Lap:
    """stations along the lap (closed), 1 m apart: middle, right vector, half width, road height"""
    def __init__(self, race):
        fa = race["fast"]; c = (fa["left"] + fa["right"]) / 2
        w = np.linalg.norm((fa["left"] - fa["right"])[:, [0, 2]], axis=1) / 2
        c2 = np.r_[c, c[:1]]; s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c2[:, [0, 2]], axis=0), axis=1))]
        self.n = int(round(s[-1])); self.L = float(s[-1]); self.step = self.L / self.n; self.S = np.arange(self.n) * self.step
        self.P = np.stack([movavg(np.interp(self.S, s, c2[:, i]), 7) for i in range(3)], 1); self.W = np.interp(self.S, s, np.r_[w, w[:1]])
        d = np.roll(self.P, -4, 0) - np.roll(self.P, 4, 0); d[:, 1] = 0; self.d = d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
        self.r = np.stack([self.d[:, 2], 0 * self.d[:, 0], -self.d[:, 0]], 1)
        self.h = np.unwrap(np.arctan2(self.d[:, 0], self.d[:, 2]))

    def at(self, s, o):
        """point(s) at station s (m, may wrap), o m right of the middle, at the road's height"""
        x = np.asarray(s, float) / self.step; i = np.floor(x).astype(int); t = (x - i)[..., None]
        a, b = i % self.n, (i + 1) % self.n
        r = self.r[a] * (1 - t) + self.r[b] * t; r = r / np.linalg.norm(r, axis=-1, keepdims=True)
        return self.P[a] * (1 - t) + self.P[b] * t + r * np.asarray(o, float)[..., None]

    def turn(self, i, m):
        k = (i + np.arange(m)) % self.n; h = np.unwrap(self.h[k]); return float(np.ptp(h))


def _samples(V, T):
    A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    return np.vstack([(A + B + C) / 3, (A + B) / 2, (B + C) / 2, (A + C) / 2, A, B, C]).astype(float)


def near_lap(lap, X, up=4.0):
    """points within up m of the lap's height where they are (bridges, stray road under the ground)"""
    if not len(X):
        return X
    _, i = cKDTree(lap.P[:, [0, 2]]).query(X[:, [0, 2]]); return X[np.abs(X[:, 1] - lap.P[i, 1]) < up]


class Grid2D:
    """2D uniform-grid spatial index over triangles for fast vertical/horizontal raycasts (banking & bridges)."""
    def __init__(self, V, T, cell=20.0):
        self.V = np.asarray(V, np.float64); self.T = np.asarray(T, np.int32); self.cell = float(cell)
        if not len(self.T):
            self.ox = self.oz = 0.0; self.buckets = {}; return
        tv = self.V[self.T]; lo = tv.min(1); hi = tv.max(1)
        self.ox = float(lo[:, 0].min()); self.oz = float(lo[:, 2].min())
        gx0 = np.floor((lo[:, 0] - self.ox) / self.cell).astype(int)
        gx1 = np.floor((hi[:, 0] - self.ox) / self.cell).astype(int)
        gz0 = np.floor((lo[:, 2] - self.oz) / self.cell).astype(int)
        gz1 = np.floor((hi[:, 2] - self.oz) / self.cell).astype(int)
        b = {}
        for idx in range(len(self.T)):
            for ix in range(gx0[idx], gx1[idx] + 1):
                for iz in range(gz0[idx], gz1[idx] + 1):
                    b.setdefault((ix, iz), []).append(idx)
        self.buckets = {k: np.array(v, dtype=np.int32) for k, v in b.items()}

    def ray_down_all(self, x, z, y_top, tmax=20.0):
        ids = self.buckets.get((int(np.floor((x - self.ox) / self.cell)), int(np.floor((z - self.oz) / self.cell))))
        if ids is None:
            return []
        T = self.T[ids]; V = self.V
        A = V[T[:, 0]]; e1 = V[T[:, 1]] - A; e2 = V[T[:, 2]] - A
        p0 = -e2[:, 2]; p2 = e2[:, 0]; det = e1[:, 0] * p0 + e1[:, 2] * p2
        ok = np.abs(det) > 1e-9; inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        sx = x - A[:, 0]; sy = y_top - A[:, 1]; sz = z - A[:, 2]
        u = (sx * p0 + sz * p2) * inv
        q0 = sy * e1[:, 2] - sz * e1[:, 1]; q1 = sz * e1[:, 0] - sx * e1[:, 2]; q2 = sx * e1[:, 1] - sy * e1[:, 0]
        v = (-q1) * inv; t = (e2[:, 0] * q0 + e2[:, 1] * q1 + e2[:, 2] * q2) * inv
        h = ok & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (t > 0) & (t < tmax)
        if not h.any():
            return []
        out = []
        for k in np.where(h)[0]:
            fn = np.cross(e1[k], e2[k]); nm = np.linalg.norm(fn)
            if nm > 1e-12:
                fn = fn / nm
                if fn[1] < 0:
                    fn = -fn
            else:
                fn = np.array([0.0, 1.0, 0.0])
            out.append((float(y_top - t[k]), fn))
        return out

    def ray_down_near(self, x, z, y_ref, half_span=4.5):
        hits = self.ray_down_all(x, z, y_ref + half_span, tmax=2.0 * half_span)
        if not hits:
            return None, None
        return min(hits, key=lambda h: abs(h[0] - y_ref))

    def ray_horiz(self, o, d, tmax=15.0):
        if not self.buckets:
            return None
        o = np.asarray(o, np.float64); d = np.asarray(d, np.float64)
        p1 = o + d * tmax
        ix0, ix1 = sorted((int(np.floor((o[0] - self.ox) / self.cell)), int(np.floor((p1[0] - self.ox) / self.cell))))
        iz0, iz1 = sorted((int(np.floor((o[2] - self.oz) / self.cell)), int(np.floor((p1[2] - self.oz) / self.cell))))
        cand = set()
        for ix in range(ix0, ix1 + 1):
            for iz in range(iz0, iz1 + 1):
                b = self.buckets.get((ix, iz))
                if b is not None:
                    cand.update(b.tolist())
        if not cand:
            return None
        ids = np.array(list(cand), dtype=np.int32)
        T = self.T[ids]; V = self.V
        A = V[T[:, 0]]; e1 = V[T[:, 1]] - A; e2 = V[T[:, 2]] - A
        p_ = np.cross(d, e2); det = np.einsum("ij,ij->i", e1, p_); ok = np.abs(det) > 1e-9
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0); s_ = o - A
        u = np.einsum("ij,ij->i", s_, p_) * inv; q_ = np.cross(s_, e1)
        v = (q_ @ d) * inv; t_ = np.einsum("ij,ij->i", e2, q_) * inv
        h = ok & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (t_ > 0) & (t_ < tmax)
        return float(t_[h].min()) if h.any() else None


def trim_width(lap_race, asphalt, log, walls=None):
    """AI files may claim more road than there is: trace real tarmac edge along slope (banking-safe) and stop at walls (twin straights)."""
    fa = lap_race["fast"]; m = fa["mid"].astype(np.float64)
    aG = Grid2D(*asphalt, cell=20.0)
    wG = Grid2D(*walls, cell=20.0) if walls is not None and len(walls[1]) else None
    n = []; max_trim = []
    for nm, sd in (("left", "sideL"), ("right", "sideR")):
        u = fa[nm].astype(np.float64) - m; w = np.linalg.norm(u[:, [0, 2]], axis=1)
        u2 = np.c_[u[:, 0], np.zeros(len(m)), u[:, 2]] / np.maximum(w, 1e-6)[:, None]
        ex = np.zeros(len(m))
        for i in range(len(m)):
            ym, _ = aG.ray_down_near(m[i, 0], m[i, 2], m[i, 1], half_span=3.0)
            if ym is None:
                ex[i] = w[i]; continue
            lim = float(min(w[i] + 0.5, 12.0))
            if wG is not None:
                wd = wG.ray_horiz(np.array([m[i, 0], ym + 0.6, m[i, 2]]), u2[i], tmax=lim + 0.5)
                if wd is not None:
                    lim = min(lim, max(0.0, wd - 0.1))
            last = 0.0; py = ym
            for o in np.arange(0.2, lim + 1e-6, 0.2):
                qx = m[i, 0] + u2[i, 0] * o; qz = m[i, 2] + u2[i, 2] * o
                y, _ = aG.ray_down_near(qx, qz, py, half_span=1.2)
                if y is None:
                    break
                last = o; py = y
            ex[i] = last
        new = np.minimum(w, np.maximum(ex - 0.5, 1.4)); k = np.ones(9) / 9
        new = np.minimum(w, np.convolve(np.r_[new[-4:], new, new[:4]], k, "valid"))
        n.append(float(np.median(w - new))); max_trim.append(float(np.max(w - new)))
        fa[nm] = (m + u2 * new[:, None]).astype(fa[nm].dtype); fa[sd] = new.astype(fa[sd].dtype)
    log(f"track edges: AI file wider than the tarmac by {n[0]:.2f} m left / {n[1]:.2f} m right (median; max {max_trim[0]:.2f} / {max_trim[1]:.2f} m) -> trimmed")


def find_site(cfg, lap, vis, coll, need, log):
    width = lap.W.max() + MEDIAN + LANE / 2 + CAR_OUT + WALL_OUT
    if cfg.get("pit_site"):
        s0, L, side = cfg["pit_site"]; return float(s0), float(L), 1 if str(side).lower().startswith("r") else -1
    g = [_samples(*coll[k]) for k in ("grass", "sand") if k in coll]
    if not g:
        raise SystemExit("no grass / sand collision beside the road: no ground to build a pit road on")
    g = near_lap(lap, np.vstack(g), 12.0)
    if not len(g):
        return None
    a = near_lap(lap, _samples(*coll["asphalt"]))
    ob = [np.full((1, 3), 1e7)]
    for m, x in vis.items():
        nm = m.split(":", 1)[-1]
        if not (GROUND.search(nm) or KEEP.search(nm) or re.search(r"road|street|asph|plants|shade|gutter|kerb|_ao|ao_", nm, re.I)):
            ob.append(near_lap(lap, _samples(x["V"], x["T"]), 12.0))
    ob = np.vstack(ob).astype(float); tg, ta, to = (cKDTree(x[:, [0, 2]]) for x in (g, a, ob))
    st = np.arange(0, lap.L, 5.0); off = np.arange(lap.W.max() + 2.5, width, 2.0); best = None
    for side in (1, -1):
        bad = np.zeros(len(st)); dh = np.zeros(len(st))
        for o in off:
            q = lap.at(st, np.full(len(st), side * o)); dg, ig = tg.query(q[:, [0, 2]]); da, _ = ta.query(q[:, [0, 2]]); do, _ = to.query(q[:, [0, 2]])
            bad += (dg > 4) * 3.0 + (da < 1.2) * 2.0 + (do < 1.5) * 1.0; dh = np.maximum(dh, np.abs(g[ig, 1] - q[:, 1]))
        for L in need:
            m = int(L / 5)
            for i in range(len(st)):
                k = (i + np.arange(m)) % len(st); turn = np.degrees(lap.turn(int(st[i] / lap.step), int(L / lap.step)))
                if turn > 40 or bad[k].mean() > 1.5 or np.percentile(dh[k], 95) > 4.0:
                    continue
                hy = lap.P[(st[k] / lap.step).astype(int) % lap.n, 1]
                sc = turn * 0.15 + np.percentile(dh[k], 90) * 2.5 + np.ptp(hy) / L * 100 + bad[k].mean() * 12 - (L - need[-1]) * 0.02
                if best is None or sc < best[0]:
                    best = (sc, float(st[i]), float(L), side, turn, float(np.percentile(dh[k], 90)), float(bad[k].mean()))
    if best is None:
        return None
    log(f"pit road site: {best[1]:.0f}..{best[1] + best[2]:.0f} m of the lap, {'right' if best[3] > 0 else 'left'} side, bends {best[4]:.0f} deg, "
        f"ground within {best[5]:.1f} m of the road's height, things in the way {best[6]:.2f} (score {best[0]:.1f})")
    return best[1], best[2], best[3]


def subdivide(V, T, attrs, pick, edge):
    """triangles in pick(V, T) cut in 4 until their edges are <= edge m"""
    V = V.astype(np.float64); attrs = [a.astype(np.float64) for a in attrs]
    for _ in range(9):
        e = np.max([np.linalg.norm(V[T[:, i]] - V[T[:, (i + 1) % 3]], axis=1) for i in range(3)], axis=0)
        k = (e > edge) & pick(V, T)
        if not k.any():
            break
        t = T[k]; E = np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]); E.sort(axis=1)
        u, inv = np.unique(E, axis=0, return_inverse=True); inv = inv.ravel(); n = len(V); m = len(t)
        V = np.vstack([V, (V[u[:, 0]] + V[u[:, 1]]) / 2]); attrs = [np.vstack([a, (a[u[:, 0]] + a[u[:, 1]]) / 2]) for a in attrs]
        a, b, c = inv[:m] + n, inv[m:2 * m] + n, inv[2 * m:] + n
        T = np.vstack([T[~k], np.c_[t[:, 0], a, c], np.c_[a, t[:, 1], b], np.c_[c, b, t[:, 2]], np.c_[a, b, c]])
    return V, T, attrs


def normals(V, T):
    f = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); N = np.zeros_like(V)
    for i in range(3):
        np.add.at(N, T[:, i], f)
    return N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)


def grid(rows):
    """(n, m, 3) points -> V, T facing up"""
    n, m = rows.shape[:2]; V = rows.reshape(-1, 3); i = (np.arange(n - 1)[:, None] * m + np.arange(m - 1)).ravel()
    T = np.vstack([np.c_[i, i + 1, i + m], np.c_[i + 1, i + m + 1, i + m]])
    if np.median(np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])[:, 1]) < 0:
        T = T[:, ::-1]
    return V, T


def png(rgb):
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (8, 8), rgb).save(b, "PNG"); return b.getvalue()


def build(cfg, vis, textures, coll, race, log=print):
    if "asphalt" not in coll:
        raise SystemExit("no road collision found (surfaces / mesh names): cannot build a pit road")
    coll.setdefault("walls", (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.int32)))
    trim_width(race, coll["asphalt"], log)
    import ac_line
    ac_line.apply(cfg, race, coll["asphalt"], log)
    lap = Lap(race); N = int(cfg.get("stalls", 40))
    # no room for that many boxes: fewer, on a shorter pit road (ac2nh5.py then sets stalls / max_cars in the track's settings)
    for n in [N] + [x for x in (32, 26, 20, 16, 12) if x < N and not cfg.get("pit_site")]:
        row = (n - 1) * SPACING; full = ENTRY + GAP_IN + row + GAP_OUT + EXIT
        site = find_site(cfg, lap, vis, coll, [full + 60, full + 30, full], log) if lap.L >= full + 200 or cfg.get("pit_site") else None
        if site:
            break
    if not site:
        raise SystemExit("no pit road, and no free, level stretch beside the track where even 12 pit boxes fit. If you know a place, set \"pit_site\" in the "
                         "track's settings: [start in metres along the lap, length in metres, \"left\" or \"right\"]. Otherwise please report the track")
    if n < N:
        log(f"no level stretch is long enough for {N} pit boxes -> {n}"); race["stalls_fit"] = n
    N = n; s0, L, side = site
    s0 += (L - full) / 2; s1 = s0 + full; HW = float(lap.W[np.arange(int(s0 / lap.step), int(s1 / lap.step)) % lap.n].max())
    if lap.L < full + 200:
        raise SystemExit(f"the lap ({lap.L:.0f} m) is too short for a {full:.0f} m pit road: fewer stalls")
    sa, sb = s0 + ENTRY + GAP_IN, s0 + ENTRY + GAP_IN + row                         # first / last box
    lane_in, lane_full = HW - 2.0, HW + MEDIAN + LANE / 2
    log(f"pit road: {N} boxes {SPACING} m apart, {full:.0f} m with entry and exit, from {s0:.0f} m, lane middle {lane_full:.1f} m "
        f"{'right' if side > 0 else 'left'} of the road's middle")
    ramp = lambda s: np.minimum(smooth((s - s0) / ENTRY), smooth((s1 - s) / EXIT))
    mid_o = lambda s: lane_in + (lane_full - lane_in) * ramp(s)                      # lane middle (m from the road's middle)
    bay = lambda s: np.minimum(smooth((s - (sa - 42)) / 30), smooth((sb + 42 - s) / 30))
    out_o = lambda s: mid_o(s) + LANE / 2 + (CAR_OUT + WALL_OUT - LANE / 2) * bay(s)  # tarmac's outer edge = the wall
    in_o = lambda s: np.maximum(RE - 0.3, mid_o(s) - LANE / 2)                       # tarmac's inner edge (never on the road itself)

    # road height along the site from the drawn road / its collision, at the edge on the pit side
    A = _samples(*coll["asphalt"]); _, ia = cKDTree(lap.P[:, [0, 2]]).query(A[:, [0, 2]])
    A = A[np.abs(A[:, 1] - lap.P[ia, 1]) < 2.5]; ta = cKDTree(A[:, [0, 2]])          # (no stray road far below)
    # where the tarmac really ends on the pit side: AI files may claim more
    qs = np.arange(s0, s1, 3.0); pr = np.arange(1.5, HW + 1.01, 0.1)
    hitr = np.array([ta.query(lap.at(qs, np.full(len(qs), side * o))[:, [0, 2]])[0] < 0.35 for o in pr])
    RE = -0.3 + float(np.percentile([pr[np.argmin(h_)] if not h_.all() else pr[-1] for h_ in hitr.T], 10)); RE = min(max(RE, HW - 1.5), HW)
    log(f"pit road: the road's tarmac ends {RE:.1f} m from its middle there (AI file: {HW:.1f} m)")
    sg = np.arange(s0 - 40, s1 + 40.5, 1.0)
    def road_y(o):
        q = lap.at(sg, np.full(len(sg), side * o)); d, i = ta.query(q[:, [0, 2]], k=6)
        near = np.abs(A[i, 1] - q[:, None, 1]) < 1.5
        y = np.where(near, A[i, 1], np.nan); return np.where(np.isfinite(y).any(1), np.nanmedian(np.where(np.isfinite(y).any(1)[:, None], y, 0), axis=1), q[:, 1])
    ye = road_y(RE - 0.4); k = np.ones(5) / 5; edge_y = np.convolve(np.r_[[ye[0]] * 2, ye, [ye[-1]] * 2], k, "valid")
    k = np.ones(31) / 31; flat_y = np.convolve(np.r_[[edge_y[0]] * 15, edge_y, [edge_y[-1]] * 15], k, "valid")
    def plat(s, o):
        """height of the new ground: the road's edge at the road, smoothed further out, 1 % down away from the road"""
        t = smooth((o - RE) / 5.0); return np.interp(s, sg, edge_y) * (1 - t) + np.interp(s, sg, flat_y) * t - 0.01 * np.clip(o - RE, 0, 30)

    # station / offset of any point near the site
    ks = np.arange(int(np.floor((s0 - 60) / lap.step)), int(np.floor((s1 + 60) / lap.step))); kt = cKDTree(lap.P[ks % lap.n][:, [0, 2]]); lo = lap.P[ks % lap.n].min(0) - 60; hi = lap.P[ks % lap.n].max(0) + 60
    def so(V):
        V = np.asarray(V, float); s = np.full(len(V), -1e9); o = np.full(len(V), 1e9)
        b = np.where((V[:, 0] > lo[0]) & (V[:, 0] < hi[0]) & (V[:, 2] > lo[2]) & (V[:, 2] < hi[2]))[0]
        if len(b):
            d, j = kt.query(V[b][:, [0, 2]]); i = ks[j] % lap.n; rel = V[b] - lap.P[i]
            ok = (d < 58) & (np.abs(rel[:, 1]) < 20); s[b] = np.where(ok, ks[j] * lap.step + (rel * lap.d[i]).sum(1), -1e9); o[b] = np.where(ok, (rel * lap.r[i]).sum(1) * side, 1e9)
        return s, o
    def zone(s, o, m):                                            # inside the pit road area + m
        return (s > s0 - m) & (s < s1 + m) & (o > RE + 0.02) & (o < out_o(np.clip(s, s0, s1)) + m)
    def shape(V, base):
        """ground heights: the pit road's level inside, blending out; under the tarmac a little lower. base = the coarse terrain below"""
        s, o = so(V); sc = np.clip(s, s0, s1); e = out_o(sc)
        w = smooth(1 - np.maximum(o - e, 0) / BLEND) * smooth(1 - np.maximum(np.maximum(s0 - s, s - s1), 0) / 25.0) * (o > RE + 0.02)
        y = plat(s, o); under = np.minimum(np.minimum(o - in_o(sc), e - o), 1.0) * (s > s0) * (s < s1)
        y = y - np.where(under > 0, 0.04 + 0.26 * under, 0.0)
        new = V[:, 1] * (1 - w) + y * w
        if base:                                                  # only ever lowered, well under the new surface
            new = np.minimum(V[:, 1], np.where(w > 0, V[:, 1] * (1 - w) + (y - 0.35) * w, V[:, 1]))
        return np.where(w > 0, new, V[:, 1]), int((w > 0).sum())

    # drawn scenery
    n_gone = n_shaped = 0
    # the coarse terrain lies under a finer strip (StreetLap: terrain_* ~2 m below terrainedge_*): it stays below
    fine = any(re.search(r"terrainedge", m) for m in vis)
    for m, g in vis.items():
        nm = m.split(":", 1)[-1]
        if KEEP.search(nm) or not len(g["T"]):
            continue
        V, T = g["V"].astype(float), g["T"].astype(np.int64)
        s, o = so(V); hit = zone(s, o, BLEND + 2)
        if not hit.any():
            continue
        if GROUND.search(nm):
            pick = lambda V_, T_: zone(*so(V_), BLEND + 6)[T_].any(1) | zone(*so(V_[T_].mean(1)), BLEND + 6)
            V, T, (Nn, U) = subdivide(V, T, [g["N"], g["U"]], pick, 1.6)
            V[:, 1], c = shape(V, fine and "edge" not in nm and "pave" not in nm); n_shaped += c
            k_ = zone(*so(V), BLEND + 2); Nw = normals(V, T); Nn[k_] = np.where((np.einsum("ij,ij->i", Nw, Nn) < 0)[:, None], -Nw, Nw)[k_]
            Nn /= np.maximum(np.linalg.norm(Nn, axis=1, keepdims=True), 1e-9)
            g.update(V=V.astype(np.float32), N=Nn.astype(np.float32), U=U.astype(np.float32), T=T.astype(np.int32))
        else:                                                     # plants, trees, signs, posts, footpaths in the way
            cs, co = so(V[T].mean(1)); drop = zone(cs, co, 1.0) & (co > RE + 0.4)
            if re.search(r"plant|grass|shade", nm, re.I):
                drop |= zone(cs, co, BLEND)
            n_gone += int(drop.sum()); T = T[~drop]; us, inv = np.unique(T, return_inverse=True)
            # unused points go too: ac_build looks for drawn points beside the parked cars
            g.update(V=g["V"][us], N=g["N"][us], U=g["U"][us], T=inv.reshape(-1, 3).astype(np.int32))
    # collision
    for key in ("grass", "sand"):
        if key in coll:
            V, T = coll[key][0].astype(float), coll[key][1].astype(np.int64)
            V, T, _ = subdivide(V, T, [], lambda V_, T_: zone(*so(V_), BLEND + 6)[T_].any(1) | zone(*so(V_[T_].mean(1)), BLEND + 6), 1.6)
            V[:, 1], _ = shape(V, False); coll[key] = (V.astype(np.float32), T.astype(np.int32))
    Vw, Tw = coll["walls"]; cs, co = so(Vw[Tw].mean(1)); kill = (cs > s0 - 4) & (cs < s1 + 4) & (co > 0) & (co < out_o(np.clip(cs, s0, s1)) + 4)
    wo = float(np.median(co[kill])) if kill.any() else HW + 6.0
    log(f"pit road: ground shaped at {n_shaped} points, {n_gone} plant / object triangles removed, {int(kill.sum())} roadside wall triangles "
        f"({wo:.1f} m from the road's middle) replaced")

    # tarmac
    def P(s, o, up=0.0):
        q = lap.at(s, side * np.asarray(o, float)); q[..., 1] = plat(s, np.asarray(o, float)) + up; return q
    st = np.arange(s0, s1 + 0.01, 2.0); t = np.linspace(0, 1, 13)
    O = in_o(st)[:, None] * (1 - t) + out_o(st)[:, None] * t; Sg = np.repeat(st[:, None], 13, 1)
    Pa = P(Sg, O); Pa[:, 0, 1] -= 0.02                           # tucked under the road's own edge
    Va, Ta = grid(Pa); V0, T0 = coll["asphalt"]
    coll["asphalt"] = (np.vstack([V0, Va]).astype(np.float32), np.vstack([T0, Ta + len(V0)]).astype(np.int32))
    # the look of the track's own plain asphalt
    ref = next((g for m, g in vis.items() if re.search(r"(asphalt|street|road)_?plain", m.split(":", 1)[-1], re.I)), None) or \
        next((g for m, g in vis.items() if re.search(r"road|asph", m, re.I) and g["tex_name"]), None)
    def add(name, V, T, U, tex=None, like=None):
        d = dict(V=V.astype(np.float32), N=normals(V, T).astype(np.float32), U=U.astype(np.float32), T=T.astype(np.int32), tex_name=tex, norm_name=None,
                 alpha=False, shader="ksPerPixel", n_obj=1, blend=0, layers=None)
        if like is not None:
            d.update({k_: like[k_] for k_ in ("tex_name", "norm_name", "shader", "layers")})
        vis["newpit:" + name] = d
    add("pit_asphalt", Va, Ta, np.c_[O.ravel() / 8.0, Sg.ravel() / 8.0], like=ref)
    # paint
    textures["newpit_white.png"] = png((226, 226, 220)); textures["newpit_dark.png"] = png((22, 22, 22)); textures["newpit_wall.png"] = png((178, 176, 170))
    pv, pt = [], []
    def strip(a, b, w, up=0.02, dst=None):
        """painted line from (s, o) a to b, w m wide"""
        a, b = np.array(a, float), np.array(b, float); n = max(2, int(np.linalg.norm(b - a) / 2) + 1); q = a + (b - a) * np.linspace(0, 1, n)[:, None]
        u = (b - a) / np.linalg.norm(b - a); pr = np.array([-u[1], u[0]]) * w / 2
        V, T = grid(np.stack([P((q + pr)[:, 0], (q + pr)[:, 1], up), P((q - pr)[:, 0], (q - pr)[:, 1], up)], 1))
        l = dst if dst is not None else (pv, pt); l[1].append(T + sum(len(x) for x in l[0])); l[0].append(V)
    boxes = sa + np.arange(N) * SPACING; co_ = lane_full + CAR_OUT; bi, bo = co_ - 1.7, co_ + 1.7
    for b in np.r_[boxes - SPACING / 2, boxes[-1] + SPACING / 2]:
        strip((b, bi), (b, bo), 0.12)
    strip((boxes[0] - SPACING / 2, bi), (boxes[-1] + SPACING / 2, bi), 0.12)
    for a_ in np.arange(s0 + ENTRY, s1 - EXIT, 10.0):                               # lane's track side, solid; its other side dashed
        strip((a_, lane_full - LANE / 2 + 0.25), (min(a_ + 10, s1 - EXIT), lane_full - LANE / 2 + 0.25), 0.12)
        strip((a_, lane_full + LANE / 2 - 0.4), (min(a_ + 4, s1 - EXIT), lane_full + LANE / 2 - 0.4), 0.12)
    Vp, Tp = np.vstack(pv), np.vstack(pt); add("pit_paint", Vp, Tp, np.zeros((len(Vp), 2)) + 0.5, "newpit_white.png")
    # start / finish: across the road at the middle box, checkered 2 x 0.6 m
    sf = (boxes[0] + boxes[-1]) / 2 + SPACING / 2; A_up = 0.03; SW = min(HW, RE); cols = max(2, int(round(2 * (SW - 0.3) / 0.6))); wv = ([], []); bk = ([], [])
    ry = lambda q: (lambda d, i: np.median(A[i, 1], axis=1))(*ta.query(q[:, [0, 2]], k=5))
    for i in range(cols):
        for j in range(2):
            o0 = -(SW - 0.3) + i * 0.6; a_ = sf - 0.6 + j * 0.6
            q = np.stack([lap.at(np.array([a_, a_ + 0.6]), np.full(2, x_)) for x_ in (o0, o0 + 0.6)], 1); q[..., 1] = ry(q.reshape(-1, 3)).reshape(2, 2) + A_up
            V, T = grid(q); l = (wv, bk)[(i + j) % 2]; l[1].append(T + sum(len(x) for x in l[0])); l[0].append(V)
    for nm, l, tx in (("sf_white", wv, "newpit_white.png"), ("sf_dark", bk, "newpit_dark.png")):
        V, T = np.vstack(l[0]), np.vstack(l[1]); add(nm, V, T, np.zeros((len(V), 2)) + 0.5, tx)
    # back wall: along the tarmac's outer edge, its ends running out to AC's own roadside wall line (or to the ends where that is further in)
    sw = np.arange(s0 - 4, s1 + 4.01, 2.0); ow = np.maximum(out_o(np.clip(sw, s0, s1)) + 0.15, 0)
    if kill.any():
        # (no sideways step where AC's wall line is further out than the tarmac: it closes in over 30 m)
        t_ = np.maximum(smooth((s0 + ENTRY - sw) / 30), smooth((sw - (s1 - EXIT)) / 30)); ow = np.maximum(ow, ow + (wo - ow) * t_)
    H, TH = 1.0, 0.3; prof = [(0, -0.6), (0, H), (TH, H), (TH, -0.6)]
    base = lambda s, o: P(s, np.minimum(o, out_o(np.clip(s, s0, s1)) + 0.5))[..., 1]
    R = np.stack([np.stack([lap.at(sw, side * (ow + dx))[:, 0], base(sw, ow) + dy, lap.at(sw, side * (ow + dx))[:, 2]], 1) for dx, dy in prof], 1)
    i = (np.arange(len(sw) - 1)[:, None] * 4 + np.arange(3)).ravel(); Tv = np.vstack([np.c_[i, i + 1, i + 4], np.c_[i + 1, i + 5, i + 4]]); Vv = R.reshape(-1, 3)
    fn = np.cross(Vv[Tv[:, 1]] - Vv[Tv[:, 0]], Vv[Tv[:, 2]] - Vv[Tv[:, 0]]); f0 = i % 4 == 0; f0 = np.r_[f0, f0]
    to_road = lap.r[int(np.floor((s0 + s1) / 2 / lap.step)) % lap.n] * -side
    _mq = np.argsort(np.abs(np.r_[i, i][f0] // 4 - len(sw) // 2))[:9]
    if np.median((fn[f0] @ to_road)[_mq]) < 0:
        Tv = Tv[:, ::-1]
    # (one flat-shaded quad strip per face: no smoothing round the wall's corners)
    Vf = Vv[Tv].reshape(-1, 3); Tf = np.arange(len(Vf)).reshape(-1, 3); add("pit_wall_concrete", Vf, Tf, np.zeros((len(Vf), 2)) + 0.5, "newpit_wall.png")
    hs = np.stack([R[:, 0] - [0, 0.4, 0], R[:, 0] + [0, 2.0, 0]], 1); Vh = hs.reshape(-1, 3); j = np.arange(len(sw) - 1) * 2   # collision: one tall sheet, both sides
    Th = np.vstack([np.c_[j, j + 1, j + 2], np.c_[j + 1, j + 3, j + 2]]); Th = np.vstack([Th, Th[:, ::-1]]); keep = Tw[~kill]
    coll["walls"] = (np.vstack([Vw, Vh]).astype(np.float32), np.vstack([keep, Th + len(Vw)]).astype(np.int32))

    # race data
    # the pit line runs on AC's racing line up to the entry, like AC's own pit_lane.ai (ac_build starts the AI's pit lane where they split)
    fm = race["fast"]["mid"]; tf = cKDTree(fm[:, [0, 2]])
    sp = np.arange(s0 - 160, s1 + 60.01, 2.0); _, i1 = cKDTree(lap.P[:, [0, 2]]).query(fm[:, [0, 2]])
    fo = ((fm - lap.P[i1]) * lap.r[i1]).sum(1) * side; q0 = lap.at(sp, np.zeros(len(sp))); rl = fo[tf.query(q0[:, [0, 2]])[1]]
    t_ = np.minimum(smooth((sp - (s0 - 40)) / 60), smooth((s1 + 40 - sp) / 60)); mo = rl * (1 - t_) + mid_o(np.clip(sp, s0, s1)) * t_
    pm = P(sp, mo); on = mo < RE; pm[on, 1] = ry(pm)[on]
    race["pit"] = dict(mid=pm, left=pm - lap.r[np.floor(sp / lap.step).astype(int) % lap.n] * LANE / 2, right=pm + lap.r[np.floor(sp / lap.step).astype(int) % lap.n] * LANE / 2, speed=np.full(len(sp), 25.0), length=float(len(sp) * 2),
                       sideL=np.full(len(sp), LANE / 2), sideR=np.full(len(sp), LANE / 2))
    f = lap.at(boxes + 1, np.zeros(N)) - lap.at(boxes - 1, np.zeros(N)); f[:, 1] = 0; f /= np.linalg.norm(f, axis=1, keepdims=True)
    race["stalls"] = [(p, v) for p, v in zip(P(boxes, np.full(N, co_)), f)]
    race["sf"] = tuple(lap.at(np.array([sf, sf]), np.array([-HW, HW])))
    race["new_pit"] = dict(s0=float(s0), s1=float(s1), side=side, sf=float(sf))
    log(f"pit road: boxes at {boxes[0]:.0f}..{boxes[-1]:.0f} m, start / finish moved to {sf:.0f} m, back wall {co_ + WALL_OUT:.1f} m out")
