"""Invisible ramps at curbs and road edges (setting "curb_ramps").

Curbs of street tracks are often drawn AND collide as blocks with vertical sides, 10-20 cm high. Assetto Corsa's tyre model climbs them; in
NASCAR Heat 5 they shove a car sideways, and a blunt curb end stops it dead. This adds collision triangles only (nothing is drawn): from the top
edge of every such step down to the ground in front of it.
  low_max  steps from 3 cm up to this height get a ramp (0.35 m; higher = a wall, left alone)
  slope    metres forward per metre of height (6 = about 9.5 degrees)
  run_max  longest ramp (2.1 m: no ramp steeper than the slope; 1.0 made 19 degree kickers at 35 cm steps)"""
import numpy as np

DEFAULTS = {"low_max": 0.35, "slope": 6.0, "run_max": 2.1}       # run_max >= low_max * slope: a short ramp is a steep kicker that flips cars


class Ground:
    """height of the drivable triangles at many points at once (1 m grid)"""

    def __init__(self, tri):
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]); tri = tri[np.abs(n[:, 1]) > 0.6 * np.maximum(np.linalg.norm(n, axis=1), 1e-12)]
        lo = np.floor(tri[:, :, [0, 2]].min(1)).astype(np.int64); hi = np.floor(tri[:, :, [0, 2]].max(1)).astype(np.int64)
        w = hi - lo + 1; cnt = w[:, 0] * w[:, 1]; idx = np.repeat(np.arange(len(tri)), cnt)
        k = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        cx = lo[idx, 0] + k % w[idx, 0]; cz = lo[idx, 1] + k // w[idx, 0]
        key = self._key(cx, cz); o = np.argsort(key, kind="stable"); self.key = key[o]; self.idx = idx[o]; self.tri = tri

    @staticmethod
    def _key(x, z):
        return (x + (1 << 30)) * (1 << 31) + (z + (1 << 30))

    def heights(self, P):
        """(point number, height) of every surface over / under the points P (n, 2)"""
        k = self._key(np.floor(P[:, 0]).astype(np.int64), np.floor(P[:, 1]).astype(np.int64))
        a = np.searchsorted(self.key, k, "left"); c = np.searchsorted(self.key, k, "right") - a
        p = np.repeat(np.arange(len(P)), c); q = self.idx[np.arange(c.sum()) - np.repeat(np.cumsum(c) - c, c) + np.repeat(a, c)]
        A, B, C = self.tri[q, 0], self.tri[q, 1], self.tri[q, 2]; x, z = P[p, 0], P[p, 1]
        d = (B[:, 2] - C[:, 2]) * (A[:, 0] - C[:, 0]) + (C[:, 0] - B[:, 0]) * (A[:, 2] - C[:, 2]); d = np.where(np.abs(d) < 1e-12, np.nan, d)
        u = ((B[:, 2] - C[:, 2]) * (x - C[:, 0]) + (C[:, 0] - B[:, 0]) * (z - C[:, 2])) / d
        v = ((C[:, 2] - A[:, 2]) * (x - C[:, 0]) + (A[:, 0] - C[:, 0]) * (z - C[:, 2])) / d
        with np.errstate(invalid="ignore"):
            m = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
        return p[m], (u * A[:, 1] + v * B[:, 1] + (1 - u - v) * C[:, 1])[m]

    def best(self, P, lo, hi, high=True):
        """highest (or lowest) surface between lo and hi at every point, nan = none"""
        p, y = self.heights(P); m = (y >= lo[p]) & (y <= hi[p]); p, y = p[m], y[m]
        r = np.full(len(P), -np.inf if high else np.inf); (np.maximum if high else np.minimum).at(r, p, y)
        return np.where(np.isfinite(r), r, np.nan)


def apply(coll, line, opt=None, log=print, reach=25.0):
    """coll: {surface: (V, T)}, line: racing line (n, 3). Adds the ramps to the surface in front of each step; returns their number"""
    from scipy.spatial import cKDTree
    o = dict(DEFAULTS); o.update(opt if isinstance(opt, dict) else {}); near = cKDTree(np.asarray(line, float)[:, [0, 2]])
    kinds = [k for k in coll if k != "walls"]; tri = {k: np.asarray(coll[k][0], float)[np.asarray(coll[k][1])] for k in kinds}
    G = {k: Ground(t) for k, t in tri.items()}; F = np.concatenate([tri[k] for k in kinds])
    n = np.cross(F[:, 1] - F[:, 0], F[:, 2] - F[:, 0]); a = np.linalg.norm(n, axis=1); ok = a > 1e-9
    ok &= np.abs(n[:, 1]) < 0.5 * a; F, n = F[ok], n[ok]
    ok = near.query(F.mean(1)[:, [0, 2]])[0] < reach; F, n = F[ok], n[ok]
    # the triangle of each face that has two corners at the top: its top edge a-b, h = height of the step
    s = np.argsort(-F[:, :, 1], axis=1); F = np.take_along_axis(F, s[:, :, None], 1); A, B, C = F[:, 0], F[:, 1], F[:, 2]
    e = B - A; L = np.hypot(e[:, 0], e[:, 2]); h = (A[:, 1] + B[:, 1]) / 2 - C[:, 1]
    m = (L > 0.02) & (np.abs(e[:, 1]) < np.maximum(0.5 * h, 0.35 * L)) & (np.abs(e[:, 1]) < 0.8 * h) & (h > 0.03) & (h <= o["low_max"])
    A, B, e, L, h = A[m], B[m], e[m], L[m], h[m]; N = np.c_[-e[:, 2], e[:, 0]] / L[:, None]; M = (A + B) / 2
    # low side: ground near the bottom in front, a surface near the top behind (else it is a thin board)
    top, bot = M[:, 1], M[:, 1] - h; ALL = Ground(np.concatenate(list(tri.values())))
    def step(sgn):
        f = ALL.best(M[:, [0, 2]] + sgn * N * 0.08, bot - 0.12, top + 0.10); r = ALL.best(M[:, [0, 2]] - sgn * N * 0.08, top - 0.05, top + 0.12)
        return np.isfinite(f) & np.isfinite(r) & (f < top - 0.03)
    p, q = step(1), step(-1); m = p ^ q; N = np.where(p[:, None], N, -N); A, B, N, h = A[m], B[m], N[m], h[m]
    if not len(A):
        log("curb ramps: no steps found"); return 0
    q = np.round(np.stack([A, B], 1) / 0.01).astype(np.int64); q = np.where((q[:, 0] < q[:, 1]).any(1)[:, None, None] & (q[:, 0, :1] <= q[:, 1, :1])[:, None], q, q[:, ::-1]).reshape(len(A), 6)
    u = np.unique(np.c_[q, np.round(N * 2).astype(np.int64)], axis=0, return_index=True)[1]; A, B, N, h = A[u], B[u], N[u], h[u]      # doubled faces once
    # one direction per corner point where neighbouring faces nearly agree, so the ramps join without gaps
    pts = np.concatenate([A, B]); nn = np.concatenate([N, N]); hh = np.concatenate([h, h]); _, g = np.unique(np.round(pts / 0.01).astype(np.int64), axis=0, return_inverse=True); g = g.ravel()
    order = np.argsort(g, kind="stable"); cut = np.r_[0, np.where(np.diff(g[order]))[0] + 1, len(g)]; D = nn.copy(); fans = []; ends = []; half = len(A)
    for i, j in zip(cut[:-1], cut[1:]):
        c = order[i:j]; hh[c] = hh[c].max()
        for k in c:                                             # nothing goes on beside this corner: a rounded side is needed
            if not any(nn[x] @ nn[k] > -0.3 for x in c if x % half != k % half):
                ends.append(k)
        if len(c) > 1:
            for k in c:
                w = nn[c][nn[c] @ nn[k] > 0.7].sum(0); D[k] = w / np.linalg.norm(w)
            for x in range(len(c)):
                for y in range(x + 1, len(c)):
                    if -0.3 < nn[c[x]] @ nn[c[y]] <= 0.7:
                        fans.append((c[x], c[y]))
    run = np.minimum(hh * o["slope"], o["run_max"]); foot = pts[:, [0, 2]] + D * run[:, None]
    y = ALL.best(foot, pts[:, 1] - hh - 0.25, pts[:, 1] + 0.05); y = np.where(np.isfinite(y), y, pts[:, 1] - hh) - 0.01
    side = []                                                   # rounded sides: foot points at 30 / 60 / 90 degrees from the ramp to the open end
    if ends:
        ends = np.array(ends); o_ = np.where(ends < half, ends + half, ends - half); w = (pts[ends] - pts[o_])[:, [0, 2]]; w -= (w * D[ends]).sum(1, keepdims=True) * D[ends]; w /= np.maximum(np.linalg.norm(w, axis=1, keepdims=True), 1e-9)
        for g_ in (30, 60, 90):
            d = D[ends] * np.cos(np.radians(g_)) + w * np.sin(np.radians(g_)); f = pts[ends][:, [0, 2]] + d * run[ends][:, None]; z = ALL.best(f, pts[ends, 1] - hh[ends] - 0.25, pts[ends, 1] + 0.05)
            side.append(np.c_[f[:, 0], np.where(np.isfinite(z), z, pts[ends, 1] - hh[ends]) - 0.01, f[:, 1]])
    foot = np.c_[foot[:, 0], y, foot[:, 1]]; k = len(A); i = np.arange(k)
    # (top a, top b, foot b), (top a, foot b, foot a) and the corners; the tops sit 2 mm low, under the curb's own edge
    V = np.concatenate([pts - [0, 0.002, 0], foot]); T = np.concatenate([np.c_[i, i + k, i + 3 * k], np.c_[i, i + 3 * k, i + 2 * k]] + ([np.array([[x, x + 2 * k, y_ + 2 * k] for x, y_ in fans])] if fans else []))
    if len(side):
        n0 = len(V); m = len(ends); V = np.concatenate([V] + side); j = np.arange(m); ring = [ends + 2 * k, n0 + j, n0 + m + j, n0 + 2 * m + j]
        T = np.concatenate([T] + [np.c_[ends, ring[x], ring[x + 1]] for x in range(3)])
    c = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); T[c[:, 1] < 0] = T[c[:, 1] < 0][:, ::-1]; T = T[np.linalg.norm(c, axis=1) > 1e-8]
    # surface: what lies in front of the step
    f = V[T].mean(1); kind = np.zeros(len(T), int); bd = np.full(len(T), np.inf)
    for z, kd in enumerate(kinds):
        r = G[kd].best(f[:, [0, 2]], f[:, 1] - 0.4, f[:, 1] + 0.05); d = np.where(np.isfinite(r), f[:, 1] - r, np.inf); w = d < bd; kind[w] = z; bd[w] = d[w]
    for z, kd in enumerate(kinds):
        t = T[kind == z]
        if len(t):
            u, inv = np.unique(t, return_inverse=True); v0, t0 = coll[kd]
            coll[kd] = (np.concatenate([np.asarray(v0), V[u].astype(np.asarray(v0).dtype)]), np.concatenate([np.asarray(t0), inv.reshape(-1, 3) + len(v0)]))
    log(f"curb ramps: {k} steps (median {np.median(h) * 100:.0f} cm, {np.linalg.norm(B - A, axis=1).sum() / 1000:.1f} km) got an invisible ramp, median {np.median(run):.2f} m long; "
        + ", ".join(f"{(kind == z).sum()} triangles on {kd}" for z, kd in enumerate(kinds)))
    return k
