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

DEFAULTS = dict(margin=2.1, lat_g=1.4, brake_g=1.25, top=80.0, engine=1.0, slow_margin=None, slow_v=30.0, flat_gap=0.0, chicane_lead=0.0, chicane_f=1.0)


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


def speed_profile(X, y, o, surf_n=None):
    """fastest speeds round the closed line X (x, z), heights y, optional surface normals surf_n (banking-aware)."""
    P = np.c_[X, y]; ds = np.linalg.norm(np.roll(P, -1, 0) - P, axis=1); s = np.r_[0, np.cumsum(ds)]; L = s[-1]; N = int(L / 1.5); g = L / N
    q = np.arange(N) * g; at = lambda a: np.interp(q, s, np.r_[a, a[:1]]); sm = lambda a, m: gaussian_filter1d(a, m / g, mode="wrap")
    x, z, yy = sm(at(X[:, 0]), 3.0), sm(at(X[:, 1]), 3.0), sm(at(y), 8.0)
    d1 = lambda a: (np.roll(a, -1) - np.roll(a, 1)) / (2 * g); d2 = lambda a: (np.roll(a, -1) - 2 * a + np.roll(a, 1)) / g ** 2
    dx, dz, ddx, ddz = d1(x), d1(z), d2(x), d2(z)
    k = np.abs(dx * ddz - dz * ddx) / np.maximum((dx ** 2 + dz ** 2) ** 1.5, 1e-9)
    slope, kv = d1(yy), np.clip(d2(yy), -0.004, 0.004); G = 9.81; mu = o["lat_g"]
    if surf_n is not None:
        sn = np.column_stack([sm(at(surf_n[:, j]), 10.0) for j in range(3)])
        sn /= np.maximum(np.linalg.norm(sn, axis=1, keepdims=True), 1e-9)
        # horizontal unit vector toward turn centre (coordinate-handedness independent)
        sp2 = np.maximum(dx * dx + dz * dz, 1e-12)
        tx, tz = dx / np.sqrt(sp2), dz / np.sqrt(sp2)
        ad = ddx * tx + ddz * tz
        cx, cz = ddx - ad * tx, ddz - ad * tz
        cm = np.linalg.norm(np.c_[cx, cz], axis=1)
        cx, cz = np.where(cm > 1e-6, cx / np.maximum(cm, 1e-6), 0.0), np.where(cm > 1e-6, cz / np.maximum(cm, 1e-6), 0.0)
        sin_b = np.clip(sn[:, 0] * cx + sn[:, 2] * cz, -np.sin(np.radians(45)), np.sin(np.radians(45)))
        # zero out banking projection when road is nearly straight
        sin_b = np.where(k > 2e-4, sin_b, 0.0)
        cos_b = np.sqrt(np.maximum(0.0, 1.0 - sin_b * sin_b))
        bank_max = float(np.degrees(np.arcsin(np.clip(sin_b.max(), -1.0, 1.0))))
    else:
        sin_b = np.zeros(N); cos_b = np.ones(N); bank_max = 0.0
    # banking-aware lateral grip: v^2 k cos_b - (g + v^2 kv) sin_b <= mu * ((g + v^2 kv) cos_b + v^2 k sin_b)
    num = np.maximum(0.05 * G, G * (sin_b + mu * cos_b))
    den = k * (cos_b - mu * sin_b) - kv * (sin_b + mu * cos_b)
    v = np.where(den > 1e-6, np.minimum(o["top"], np.sqrt(num / np.maximum(den, 1e-6))), o["top"])
    pull = lambda u: o["engine"] * np.interp(u, [0, 22, 37, 52, 75, max(o["top"], 70) + 6], [0.72, 0.7, 0.65, 0.5, 0.28, 0.0])

    def left(u, i):                                            # friction circle with banking normal load
        fn = max(0.05 * G, (G + u * u * kv[i]) * cos_b[i] + u * u * k[i] * sin_b[i])
        flat = u * u * k[i] * cos_b[i] - (G + u * u * kv[i]) * sin_b[i]
        ng = fn / G; return ng * np.sqrt(max(0.05, 1.0 - min(1.0, abs(flat) / max(mu * fn, 1e-6)) ** 2))
    for _ in range(2):
        for i in range(N):
            u = v[i - 1]; a = (min(pull(u), mu * left(u, i - 1)) - slope[i - 1]) * G; v[i] = min(v[i], np.sqrt(max(25.0, u * u + 2 * g * a)))
        for i in range(N - 1, -1, -1):
            j = (i + 1) % N; u = v[j]; a = (o["brake_g"] * left(u, j) + slope[j]) * G; v[i] = min(v[i], np.sqrt(u * u + 2 * g * max(a, 0.5)))
    # tire-frame lateral g (for logging)
    fn_a = np.maximum(0.05 * G, (G + v * v * kv) * cos_b + v * v * k * sin_b)
    tire_g = np.abs(v * v * k * cos_b - (G + v * v * kv) * sin_b) / fn_a
    speed_profile.last_bank_max = bank_max
    speed_profile.last_tire_g99 = float(np.percentile(tire_g, 99))
    return np.interp(s[:-1], np.r_[q, L], np.r_[v, v[:1]]), np.interp(s[:-1], np.r_[q, L], np.r_[k, k[:1]])


def flatten_dips(v, ds, gap, log=print, lead=0.0, f=1.0, o=None):
    """two slow points less than gap m apart (a chicane): no speeding up between them. A pack brakes twice otherwise, and every
    car behind brakes harder than the one in front (AI cars check up to a crawl)."""
    v = v.copy(); n = len(v); s = np.r_[0, np.cumsum(ds)[:-1]]; L = float(ds.sum())
    def before(i):                                             # the last different speed before i (a flat stretch is one point)
        j = (i - 1) % n
        while v[j] == v[i] and j != i:
            j = (j - 1) % n
        return v[j]
    mins = [i for i in range(n) if v[i] < v[(i + 1) % n] and before(i) > v[i]]
    for a, b in zip(mins, mins[1:] + mins[:1]):
        d = (s[b] - s[a]) % L
        if d <= 0 or d > min(gap, L / 4):
            continue
        slow = max(v[a], v[b]) < dict(DEFAULTS, **(o or {}))["slow_v"]        # a real chicane: f and lead only there
        cap = max(v[a], v[b]) * (f if slow else 1.0); j = a; peak = 0.0; va, vb = v[a], v[b]
        if not slow and max(v[(a + i) % n] for i in range(((b - a) % n) + 1)) <= cap + 0.5:
            continue
        while j != b:
            peak = max(peak, v[j]); v[j] = min(v[j], cap); j = (j + 1) % n
        v[b] = min(v[b], cap)
        if slow and (lead > 0 or f < 1.0):                     # braking done before turning in: a car can't brake hard and turn at once
            j = (a - 1) % n; back = 0.0; steps = 0
            while back < min(lead, L / 8) and steps < n:
                v[j] = min(v[j], cap); back += ds[j]; j = (j - 1) % n; steps += 1
            bg = max(0.3, float(dict(DEFAULTS, **(o or {}))["brake_g"])) * 9.81 * 0.9; u = v[(j + 1) % n]   # and a braking curve up to it
            while steps < n:
                u = np.sqrt(u * u + 2 * bg * ds[j])
                if not u < v[j]:
                    break
                v[j] = u; j = (j - 1) % n; steps += 1
        log(f"AI line: chicane at {s[a]:.0f} m: {va:.1f} -> up to {peak:.1f} -> {vb:.1f} m/s: steady {cap:.1f} m/s"
            + (f", reached {lead:.0f} m before it" if lead > 0 and slow else ""))
    return v


def apply(cfg, race, asphalt, log):
    c = cfg.get("ai_line")
    if not c:
        return
    o = dict(DEFAULTS, **(c if isinstance(c, dict) else {})); fa = race["fast"]; Le, Re = fa["left"].astype(float), fa["right"].astype(float)
    C = (Le + Re) / 2; r = (Re - Le)[:, [0, 2]]; wd = np.linalg.norm(r, axis=1); r = r / np.maximum(wd, 1e-6)[:, None]
    room = np.maximum(wd / 2 - o["margin"], 0.15); old = np.asarray(fa["mid"], float)
    n = least_curvature(C[:, [0, 2]], r, -room, room); X = C[:, [0, 2]] + r * n[:, None]
    import ac_pit
    if o["slow_margin"] is not None:                                               # chicanes: the line may use the kerbs there
        v0, _ = speed_profile(X, old[:, 1], o); sl = np.r_[0, np.cumsum(np.linalg.norm(np.diff(C[:, [0, 2]], axis=0), axis=1))]
        slow = np.zeros(len(C), bool)
        Lc = sl[-1] + float(np.linalg.norm(C[0, [0, 2]] - C[-1, [0, 2]]))             # closed lap: also across start / finish
        for i in np.flatnonzero(v0 < o["slow_v"]):
            dd = np.abs(sl - sl[i]); slow |= np.minimum(dd, Lc - dd) < 120
        room = np.where(slow, np.maximum(wd / 2 - o["slow_margin"], 0.15), room)
        n = least_curvature(C[:, [0, 2]], r, -room, room); X = C[:, [0, 2]] + r * n[:, None]
        log(f"AI line: {(v0 < o['slow_v']).mean() * 100:.1f} % of the lap slower than {o['slow_v']:.0f} m/s; margin {o['slow_margin']} m on {slow.mean() * 100:.1f} % around it")
    aG = ac_pit.Grid2D(*asphalt, cell=20.0)                                          # heights & normals: raycast tarmac (banking/bridge safe)
    y0 = old[:, 1].copy(); y = np.empty(len(X)); sn = np.tile(np.array([0.0, 1.0, 0.0]), (len(X), 1))
    for idx_ in range(len(X)):
        yh, nh = aG.ray_down_near(X[idx_, 0], X[idx_, 1], y0[idx_], half_span=4.5)
        if yh is not None:
            y[idx_] = yh; sn[idx_] = nh
        else:
            y[idx_] = y0[idx_]
    y = gaussian_filter1d(y, 2, mode="wrap")
    v, k = speed_profile(X, y, o, surf_n=sn); M = np.c_[X[:, 0], y, X[:, 1]]; ds = np.linalg.norm(np.roll(M, -1, 0) - M, axis=1)
    if o["flat_gap"]:
        v = flatten_dips(v, ds, o["flat_gap"], log, lead=o["chicane_lead"], f=o["chicane_f"], o=o)
    lap = lambda ds_, v_: float((ds_ / np.maximum((v_ + np.roll(v_, -1)) / 2, 1)).sum()); ds0 = np.linalg.norm(np.roll(old, -1, 0) - old, axis=1)
    near = np.minimum(fa["sideL"], fa["sideR"]); new = wd / 2 - np.abs(n)
    log(f"AI line: own line, car's middle {np.percentile(near, 5):.2f} -> {np.percentile(new, 5):.2f} m from the edge (5 % closest), "
        f"least {new.min():.2f}; lap {lap(ds0, fa['speed']):.1f} -> {lap(ds, v):.1f} s, {v.min():.1f}..{v.max():.1f} m/s, "
        f"up to {np.percentile(v * v * k / 9.81, 99):.2f} g sideways (max bank {speed_profile.last_bank_max:.1f} deg, tire {speed_profile.last_tire_g99:.2f} mu)")
    vm = [(v[i], i) for i in range(len(v)) if v[i] <= v[i - 1] and v[i] < v[(i + 1) % len(v)] and v[i] < 40]
    if vm: log("AI line: slow corners " + ", ".join(f"{float(np.r_[0, np.cumsum(ds)][i]):.0f} m {u:.1f} m/s" for u, i in sorted(vm, key=lambda t: t[1])))
    dt = lambda a: a.astype(np.asarray(fa["mid"]).dtype)
    fa.update(mid=dt(M), speed=dt(v), sideL=dt(wd / 2 + n), sideR=dt(wd / 2 - n))
    if "length" in fa and np.shape(fa["length"]) == (len(M),):
        fa["length"] = np.r_[0, np.cumsum(ds)[:-1]].astype(np.asarray(fa["length"]).dtype)


def widen_edges(cfg, race, coll, log):
    """config "wide_edges": [[from_m, to_m, extra_m], ...] (lap metres along the racing line, from its first point). There the track
    edges the game's AI keeps to are moved out over kerbs and tarmac (never grass, never past a wall), up to extra_m on each side.
    For a chicane a lap-1 pack has to pass single file: with room for two cars it can go two wide. The racing line is not moved."""
    zones = cfg.get("wide_edges")
    if not zones:
        return
    import ac_pit
    surf = [coll[k] for k in ("asphalt", "curbs") if k in coll and len(coll[k][1])]
    if not surf:
        log("wide edges: no tarmac / kerbs to widen onto"); return
    V = np.concatenate([np.asarray(v, float) for v, _ in surf]); off = np.cumsum([0] + [len(v) for v, _ in surf])
    T = np.concatenate([np.asarray(t) + o for (_, t), o in zip(surf, off)])
    G = ac_pit.Grid2D(V, T, cell=20.0)
    W = ac_pit.Grid2D(*coll["walls"], cell=20.0) if "walls" in coll and len(coll["walls"][1]) else None
    fa = race["fast"]; m = np.asarray(fa["mid"], float); s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(m[:, [0, 2]], axis=0), axis=1))]
    for z in zones:
        a, b, extra = float(z[0]), float(z[1]), float(z[2])
        ramp = np.clip(np.minimum(s - a, b - s) / 25.0, 0, 1)                  # full room 25 m inside the zone, tapering at its ends
        got = []
        for nm, sd in (("left", "sideL"), ("right", "sideR")):
            E = np.asarray(fa[nm], float).copy(); u = E - m; w = np.linalg.norm(u[:, [0, 2]], axis=1)
            d = np.c_[u[:, 0], np.zeros(len(m)), u[:, 2]] / np.maximum(w, 1e-6)[:, None]; add = np.zeros(len(m))
            for i in np.flatnonzero(ramp > 0):
                lim = extra * ramp[i]; y0 = E[i, 1]
                py, _ = G.ray_down_near(E[i, 0], E[i, 2], y0, half_span=1.0)  # the surface at the edge (edge points sit at the line's height)
                if py is None:
                    continue
                if W is not None:
                    hit = W.ray_horiz(np.array([E[i, 0], py + 0.6, E[i, 2]]), d[i], tmax=lim + 1.0)
                    if hit is not None:
                        lim = min(lim, max(0.0, hit - 1.0))
                last = 0.0
                for o in np.arange(0.25, lim + 1e-6, 0.25):
                    y, _ = G.ray_down_near(E[i, 0] + d[i, 0] * o, E[i, 2] + d[i, 2] * o, py, half_span=0.5)
                    if y is None or abs(y - py) > 0.15:                        # off the tarmac / kerb, or a step
                        break
                    last, py = o, y
                add[i] = last
            add = np.minimum(add, np.convolve(np.r_[add[-3:], add, add[:3]], np.ones(7) / 7, "valid"))   # no saw teeth, never past what was found
            fa[nm] = (E + d * add[:, None]).astype(np.asarray(fa[nm]).dtype); fa[sd] = (np.asarray(fa[sd], float) + add).astype(np.asarray(fa[sd]).dtype)
            got.append(add.max())
        log(f"wide edges {a:.0f}-{b:.0f} m: up to {got[0]:.1f} m more road on the left, {got[1]:.1f} m on the right (kerbs / tarmac)")
