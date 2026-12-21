"""AC2NH5: own AI line and pace (config "ai_line": true or {...}), instead of the ones in AC's fast_lane.ai.
AC AI laps are recorded with whatever car the author used. A road car's lap makes slow AI, and a line 1.5 m from the tarmac's edge puts
two wheels off the road (a car is 2 m wide and doesn't follow the line exactly).
  line : least curvature inside the road, the car's middle at least "margin" m from both edges
  speed: grip / engine / brakes like the ghost laps of Heat 5's own road courses (Cup, 95th percentile: 1.40-1.55 g sideways,
         0.7 / 0.65 / 0.5 / 0.3 g forward at 22 / 37 / 52 / 75 m/s, 1.2-1.6 g braking, 75-82 m/s top)
Left / right edges stay as they are; mid, sideL, sideR, speed, length are replaced (same number of points, same order)."""
import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

DEFAULTS = dict(margin=2.1, lat_g=1.4, brake_g=1.25, top=80.0, engine=1.0)


def _curv_op(h):
    """second derivative on uneven closed points; h[i] = distance i -> i+1"""
    n = len(h); hm = np.roll(h, 1); i = np.arange(n); a = 2 / (hm * (hm + h)); c = 2 / (h * (hm + h))
    return sp.csc_matrix((np.r_[a, -(a + c), c], (np.r_[i, i, i], np.r_[(i - 1) % n, i, (i + 1) % n])), shape=(n, n)), (hm + h) / 2


def least_curvature(C, R, lo, hi, iters=6000):
    """offsets n (lo <= n <= hi) so that C + n R bends least (ADMM: one factorisation, then cheap steps)"""
    h = np.maximum(np.linalg.norm(np.roll(C, -1, 0) - C, axis=1), 0.05); D, w = _curv_op(h); W = sp.diags(w)
    B = sp.vstack([D @ sp.diags(R[:, j]) for j in (0, 1)]).tocsc(); W2 = sp.block_diag([W, W]); d = np.r_[D @ C[:, 0], D @ C[:, 1]]
    H = (B.T @ W2 @ B).tocsc(); f = B.T @ (W2 @ d); n = np.clip(np.zeros(len(C)), lo, hi); z = n.copy(); u = 0 * n; last = None
    for rho in (1e-5, 1e-4, 1e-3, 1e-4):                       # small: long waves settle; large: the limits settle
        lu = splu((H + rho * sp.identity(len(C))).tocsc()); u = u * (last / rho) if last else u; last = rho   # u is scaled by rho: rescale it
        for _ in range(iters // 4):
            n = lu.solve(rho * (z - u) - f); z = np.clip(n + u, lo, hi); u += n - z
    return z


def speed_profile(X, y, o):
    """fastest speeds round the closed line X (x, z), heights y; returns speed and curvature per point"""
    P = np.c_[X, y]; ds = np.linalg.norm(np.roll(P, -1, 0) - P, axis=1); s = np.r_[0, np.cumsum(ds)]; L = s[-1]; N = int(L / 1.5); g = L / N
    q = np.arange(N) * g; at = lambda a: np.interp(q, s, np.r_[a, a[:1]]); sm = lambda a, m: gaussian_filter1d(a, m / g, mode="wrap")
    x, z, yy = sm(at(X[:, 0]), 3.0), sm(at(X[:, 1]), 3.0), sm(at(y), 8.0)
    d1 = lambda a: (np.roll(a, -1) - np.roll(a, 1)) / (2 * g); d2 = lambda a: (np.roll(a, -1) - 2 * a + np.roll(a, 1)) / g ** 2
    k = np.abs(d1(x) * d2(z) - d1(z) * d2(x)) / np.maximum((d1(x) ** 2 + d1(z) ** 2) ** 1.5, 1e-9); slope, kv = d1(yy), np.clip(d2(yy), -0.004, 0.004); G = 9.81; mu = o["lat_g"]
    # grip: v^2 k <= mu (g + v^2 kv) (kv < 0 on crests)
    v = np.minimum(o["top"], np.sqrt(mu * G / np.maximum(k - mu * kv, 1e-6)))
    pull = lambda u: o["engine"] * np.interp(u, [0, 22, 37, 52, 75, max(o["top"], 70) + 6], [0.72, 0.7, 0.65, 0.5, 0.28, 0.0])

    def left(u, i):                                            # friction circle; the load changes over crests and dips
        ng = max(0.05, 1 + u * u * kv[i] / G); return ng * np.sqrt(max(0.05, 1 - min(1.0, u * u * k[i] / (mu * G * ng)) ** 2))
    for _ in range(2):
        for i in range(N):
            u = v[i - 1]; a = (min(pull(u), mu * left(u, i - 1)) - slope[i - 1]) * G; v[i] = min(v[i], np.sqrt(max(25.0, u * u + 2 * g * a)))
        for i in range(N - 1, -1, -1):
            j = (i + 1) % N; u = v[j]; a = (o["brake_g"] * left(u, j) + slope[j]) * G; v[i] = min(v[i], np.sqrt(u * u + 2 * g * max(a, 0.5)))
    return np.interp(s[:-1], np.r_[q, L], np.r_[v, v[:1]]), np.interp(s[:-1], np.r_[q, L], np.r_[k, k[:1]])


def apply(cfg, race, asphalt, log):
    c = cfg.get("ai_line")
    if not c:
        return
    o = dict(DEFAULTS, **(c if isinstance(c, dict) else {})); fa = race["fast"]; Le, Re = fa["left"].astype(float), fa["right"].astype(float)
    C = (Le + Re) / 2; r = (Re - Le)[:, [0, 2]]; wd = np.linalg.norm(r, axis=1); r = r / np.maximum(wd, 1e-6)[:, None]
    room = np.maximum(wd / 2 - o["margin"], 0.15); old = np.asarray(fa["mid"], float)
    n = least_curvature(C[:, [0, 2]], r, -room, room); X = C[:, [0, 2]] + r * n[:, None]
    A = asphalt[0][np.unique(asphalt[1])].astype(float); t = cKDTree(A)              # heights: the tarmac under the line
    y0 = C[:, 1] + (Re - Le)[:, 1] * n / np.maximum(wd, 1e-6); d, i = t.query(np.c_[X[:, 0], y0, X[:, 1]], k=4)
    wt = 1 / np.maximum(d, 0.05); y = np.where(d[:, 0] < 3, (A[i, 1] * wt).sum(1) / wt.sum(1), y0); y = gaussian_filter1d(y, 2, mode="wrap")
    v, k = speed_profile(X, y, o); M = np.c_[X[:, 0], y, X[:, 1]]; ds = np.linalg.norm(np.roll(M, -1, 0) - M, axis=1)
    lap = lambda ds_, v_: float((ds_ / np.maximum((v_ + np.roll(v_, -1)) / 2, 1)).sum()); ds0 = np.linalg.norm(np.roll(old, -1, 0) - old, axis=1)
    near = np.minimum(fa["sideL"], fa["sideR"]); new = wd / 2 - np.abs(n)
    log(f"AI line: own line, car's middle {np.percentile(near, 5):.2f} -> {np.percentile(new, 5):.2f} m from the edge (5 % closest), "
        f"least {new.min():.2f}; lap {lap(ds0, fa['speed']):.1f} -> {lap(ds, v):.1f} s, {v.min():.1f}..{v.max():.1f} m/s, "
        f"up to {np.percentile(v * v * k / 9.81, 99):.2f} g sideways")
    dt = lambda a: a.astype(np.asarray(fa["mid"]).dtype)
    fa.update(mid=dt(M), speed=dt(v), sideL=dt(wd / 2 + n), sideR=dt(wd / 2 - n))
    if "length" in fa and np.shape(fa["length"]) == (len(M),):
        fa["length"] = np.r_[0, np.cumsum(ds)[:-1]].astype(np.asarray(fa["length"]).dtype)
