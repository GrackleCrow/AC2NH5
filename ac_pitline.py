"""AC2NH5: the pit lane of a track that has a real pit road (AC_PIT_n boxes in a row beside the track, on tarmac) but no ai/pit_lane.ai.
The AI's pit lane is found from the tarmac and the walls. Works on ac_extract's results in Heat 5's frame (metres, y up).
  1. row: the boxes must stand in a line off the track. A straight line is laid through them, turned to run along the pit wall
  2. free ground: tarmac that is not beside a wall, on a 0.5 m map -> how far every place is from the next wall / edge
  3. lane: past the boxes at a fixed distance; before and after them the cheapest way to and from the racing line that keeps clear of walls
  4. boxes closer together than Heat 5 needs are laid out again in the same row
Returns False (nothing changed) when any of this does not work out; the caller then builds a pit road (ac_pit).
"""
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree
import ac_pit

CELL = 0.5
CAR_OUT = ac_pit.CAR_OUT           # parked car's middle to the lane's middle
CLEAR = 2.0                        # the pit lane's middle stays this far from walls / tarmac edges
WALL_LANE = 4.0                    # pit wall to the lane's middle, where there is room
BEHIND = 7.5                       # free ground wanted behind a parked car's middle (war wagon)
MIN_GAP, WANT_GAP, TIGHT = 6.6, 7.6, 6.4   # boxes closer than MIN_GAP are laid out again, up to WANT_GAP and at least TIGHT apart (a car is 5.2 m long)
LATER = 45.0                       # a new row stands this much nearer the pit exit where there is room: AI cars come in fast and need the way to brake
REACH = 400.0                      # the way in / out may be this long
DS, DO = 2.0, 0.25


class Ground:
    """0.5 m map round some places: tarmac or not, metres to the next wall / edge, height"""
    def __init__(self, lap, coll, lo, hi):
        from PIL import Image, ImageDraw
        self.lo = np.asarray(lo, float); w, h = (int(np.ceil((b - a) / CELL)) + 1 for a, b in zip(lo, hi))
        im = Image.new("1", (w, h)); d = ImageDraw.Draw(im); tr = cKDTree(lap.P[:, [0, 2]]); pts = []
        def near(V, T, up, dn):
            t = V[T].astype(float); a, b = t.min(1), t.max(1)
            k = (b[:, 0] > lo[0]) & (a[:, 0] < hi[0]) & (b[:, 2] > lo[1]) & (a[:, 2] < hi[1]); t = t[k]
            if not len(t):
                return t
            y = lap.P[tr.query(t.mean(1)[:, [0, 2]])[1], 1]; return t[(t[:, :, 1].min(1) < y + up) & (t[:, :, 1].max(1) > y - dn)]
        px = lambda t: [tuple(p) for p in (t[:, [0, 2]] - self.lo) / CELL]
        for k in ("asphalt", "curbs"):
            if k in coll:
                for t in near(*coll[k], 4.0, 4.0):
                    d.polygon(px(t), fill=1, outline=1); pts.append(t)
        t0 = np.array(im); lb, n = ndimage.label(~t0); sz = np.bincount(lb.ravel()); t0 |= (sz * CELL * CELL < 6.0)[lb] & (lb > 0)   # pin holes in the drawn road
        im = Image.fromarray(t0); d = ImageDraw.Draw(im); self.tarmac = t0
        for t in near(*coll["walls"], 1.5, 3.0) if "walls" in coll and len(coll["walls"][1]) else []:
            f = np.cross(t[1] - t[0], t[2] - t[0])
            if abs(f[1]) > 0.7 * np.linalg.norm(f):                              # flat: a wall's top or a piece lying on the road
                continue
            q = px(t); d.line(q + [q[0]], fill=0)
        self.free = np.array(im); self.d = ndimage.distance_transform_edt(np.pad(self.free, 1))[1:-1, 1:-1] * CELL
        self.wall = self.tarmac & ~self.free
        P = np.vstack(pts) if pts else np.zeros((1, 3)); self.py, self.pt = P[:, 1], cKDTree(P[:, [0, 2]])

    def at(self, grid, q):
        i = np.round((np.asarray(q)[..., [0, 2]] - self.lo) / CELL).astype(int); ok = (i[..., 0] >= 0) & (i[..., 1] >= 0) & (i[..., 0] < grid.shape[1]) & (i[..., 1] < grid.shape[0])
        return np.where(ok, grid[np.clip(i[..., 1], 0, grid.shape[0] - 1), np.clip(i[..., 0], 0, grid.shape[1] - 1)], 0)

    def ray(self, p, u, far):
        """free metres from p along u, up to far"""
        r = np.arange(0, far + 0.01, 0.25); f = self.at(self.free, p[None] + r[:, None] * u[None]); return far if f.all() else float(r[np.argmin(f)])


def heights(coll, X, y_ref):
    """road height at X (collision), the hit nearest to y_ref"""
    G = ac_pit.Grid2D(*coll["asphalt"]); out = X.copy(); last = None
    for i, (x, _, z) in enumerate(X):
        y, _n = G.ray_down_near(x, z, last if last is not None else y_ref[i], 3.0)
        if y is None:
            y, _n = G.ray_down_near(x, z, y_ref[i], 4.0)
        out[i, 1] = y if y is not None else (last if last is not None else y_ref[i]); last = out[i, 1]
    return out


def _beside(lap, race, G, tr, side, CLEAR, l0, l1, to_lane, row_lane):
    """the usual pit road, next to the track all the way: one sideways value per station of the lap. Returns (points, None) or (None, why)"""
    reach = min(REACH, (lap.L - (l1 - l0)) / 2 - 40)
    ss = np.arange(l0 - reach, l1 + reach, DS); W = float(lap.W.max()); O = np.arange(-W, 60.01, DO)
    fm = race["fast"]["mid"]; _, j = tr.query(fm[:, [0, 2]]); fo = ((fm - lap.P[j]) * lap.r[j]).sum(1) * side; tf = cKDTree(fm[:, [0, 2]])
    P0 = lap.at(ss, np.zeros(len(ss))); rl = fo[tf.query(P0[:, [0, 2]])[1]]
    Q = lap.at(np.repeat(ss, len(O)), side * np.tile(O, len(ss))); D = G.at(G.d, Q).reshape(len(ss), len(O))
    w_ = np.array([lap.W[int(np.floor(x / lap.step)) % lap.n] for x in ss])[:, None]
    # (a place further out than the lap's own bend radius belongs to another station)
    own = np.abs(tr.query(Q[:, [0, 2]])[0].reshape(D.shape) - np.abs(O)[None]) < 1.5
    road = np.abs(O)[None] < w_ - 1.0
    bad = ((D < CLEAR) & ~(road & (np.abs(O[None] - rl[:, None]) < 1.0))) | ~own
    cost = 0.0015 * np.abs(O[None] - rl[:, None]) + 0.15 / np.maximum(D, 0.5) ** 2; cost[bad] = 1e6
    inrow = (ss >= l0) & (ss <= l1); want = np.full(len(ss), np.nan)
    for h in np.where(inrow)[0]:                                              # past the boxes the lane is given: where the station's cross line meets it
        o_ = np.arange(0, 60, 0.1); p = lap.at(np.full(len(o_), ss[h]), side * o_); e = to_lane(p); want[h] = o_[np.argmin(np.abs(e))]
        if np.abs(e).min() > 1.0:
            return None, "it is not beside the track"
        cost[h] = np.where(np.abs(O - want[h]) <= DO, 0.0, 1e6)
    M = int(1.0 / DO); steps = np.arange(-M, M + 1); sc = (steps * DO / DS) ** 2 * 2.0
    C = np.full(len(O), 1e9); C[np.argmin(np.abs(O - rl[0]))] = 0; bk = np.zeros(D.shape, np.int16)
    for h in range(1, len(ss)):
        pad = np.pad(C, M, constant_values=1e9); al = np.stack([pad[M - t: len(pad) - M - t] + z for t, z in zip(steps, sc)]); w = al.argmin(0)
        bk[h] = steps[w]; C = al.min(0) + cost[h]
    e = int(np.argmin(np.abs(O - rl[-1]))); path = np.zeros(len(ss), int)
    if C[e] > 1e5:
        return None, "found no open way beside the track"
    for h in range(len(ss) - 1, -1, -1):
        path[h] = e; e -= bk[h][e] if h else 0
    o = O[path]
    # the free width round the way found, then the way is made smooth inside it
    a_, b_ = o.copy(), o.copy()
    for h in range(len(ss)):
        if inrow[h]:
            a_[h] = b_[h] = want[h]; continue
        g_ = ~bad[h]; p, q = path[h], path[h]
        while p > 0 and g_[p - 1]:
            p -= 1
        while q < len(O) - 1 and g_[q + 1]:
            q += 1
        e_ = min(1.0, (O[q] - O[p]) / 4); a_[h], b_[h] = O[p] + e_, O[q] - e_                    # a little more room to the walls where there is some
    o = np.clip(o, a_, b_); x = o.copy()
    for _ in range(6000):                                                     # least bending (second differences), ends held on the racing line
        y = x.copy(); y[2:-2] = (4 * (x[1:-3] + x[3:-1]) - (x[:-4] + x[4:])) / 6; y = 0.5 * x + 0.5 * y; y = np.clip(y, a_, b_); y[:2], y[-2:] = o[:2], o[-2:]
        y = np.where(road[np.arange(len(ss)), np.clip(np.round((y + W) / DO).astype(int), 0, len(O) - 1)], y + 0.0006 * (rl - y), y); x = np.clip(y, a_, b_)
    return lap.at(ss, side * x), None


def _across(lap, race, G, tr, side, CLEAR, l0, l1, to_lane, row_lane):
    """pit roads that leave the track and take their own way (Spa, Magione): the shortest open way over the tarmac to and from the racing line"""
    from scipy import sparse
    from scipy.sparse import csgraph
    reach = min(REACH, (lap.L - (l1 - l0)) / 2 - 40); k = 2; D = G.d[::k, ::k]; h, w = D.shape; ok = D >= CLEAR; num = np.full(D.shape, -1); num[ok] = np.arange(ok.sum()); m = CELL * k
    cost = 1 + 2.0 / np.maximum(D, 0.5) ** 2; A = []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1), (1, 2), (2, 1), (1, -2), (2, -1)):
        a = num[:h - dy, max(0, -dx):w - max(0, dx)]; b = num[dy:, max(0, dx):w - max(0, -dx)]; e = (a >= 0) & (b >= 0)
        ca = cost[:h - dy, max(0, -dx):w - max(0, dx)]; cb = cost[dy:, max(0, dx):w - max(0, -dx)]; A.append((a[e], b[e], (ca[e] + cb[e]) / 2 * m * np.hypot(dx, dy)))
    A = [np.concatenate(x) for x in zip(*A)]; n = int(ok.sum()); M = sparse.csr_matrix((A[2], (A[0], A[1])), (n, n)); cells = np.argwhere(ok); T = cKDTree(cells)
    node = lambda p: T.query(((p[[2, 0]] - G.lo[::-1]) / m))
    fm = race["fast"]["mid"]; _, j = tr.query(fm[:, [0, 2]]); fo = ((fm - lap.P[j]) * lap.r[j]).sum(1); tf = cKDTree(fm[:, [0, 2]])
    def rl(s_):
        p = lap.at(s_, np.zeros(len(s_))); return fo[tf.query(p[:, [0, 2]])[1]]
    parts = []
    for q, l, sg in ((row_lane[0], l0, -1), (row_lane[-1], l1, 1)):
        d, a = node(q)
        if d * m > 2.0:
            return None, "the pit lane itself is blocked"
        dist, pre = csgraph.dijkstra(M, directed=False, indices=a, return_predecessors=True, limit=8 * REACH); done = None
        for far in (reach, reach * 0.7, reach * 0.45):
            g_ = np.array([l + sg * far]); g = lap.at(g_, rl(g_))[0]; d, b = node(g)
            if d * m > 3.0 or not np.isfinite(dist[b]):
                continue
            way = [b]
            while way[-1] != a:
                way.append(pre[way[-1]])
            c = cells[way[::-1]] * m; p = np.stack([c[:, 1] + G.lo[0], np.zeros(len(c)), c[:, 0] + G.lo[1]], 1); s_ = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
            if s_[-1] > 1.6 * far + 80:
                continue
            p = np.stack([np.interp(np.arange(0, s_[-1], DS), s_, p[:, i]) for i in range(3)], 1); _, i = tr.query(p[:, [0, 2]]); o = ((p - np.where([1, 0, 1], lap.P[i], 0)) * lap.r[i]).sum(1)
            ahead = (sg * (i * lap.step - l) + lap.L / 2) % lap.L - lap.L / 2                  # metres of the lap on from the row's end
            on = (np.abs(o) < lap.W[i] - 1.0) & (ahead > 0)
            if not on.any():
                continue
            z_ = len(on) - 1 - int(np.argmax(on[::-1])); on &= np.cumsum((~on & (np.arange(len(on)) < z_))[::-1])[::-1] == 0      # on the track for good
            e = int(np.argmax(on)); s1 = np.arange(ahead[e] + DS, min(max(ahead[e] + 160, far), (lap.L - (l1 - l0)) / 2 - 10), DS); st = l + sg * s1; z = rl(st)   # back on the track: over to the racing line
            if len(s1) < 10:
                continue
            done = np.vstack([p[:e + 1], lap.at(st, z + (o[e] - z) * (1 - ac_pit.smooth((s1 - ahead[e]) / min(120, DS * len(s1)))))]); break
        if done is None:
            return None, "found no open way over the tarmac to the track"
        parts.append(done)
    x = np.vstack([parts[0][::-1], row_lane[1:-1], parts[1]]); x[:, 1] = 0; fix = np.zeros(len(x), bool); fix[len(parts[0]) + 2:len(x) - len(parts[1]) - 2] = True; fix[:3] = fix[-3:] = True
    for _ in range(4000):
        y = x.copy(); y[2:-2] = (4 * (x[1:-3] + x[3:-1]) - (x[:-4] + x[4:])) / 6; y = 0.5 * x + 0.5 * y; dy = G.at(G.d, y)
        x = np.where((~fix & ((dy >= CLEAR + 0.5) | (dy >= G.at(G.d, x))))[:, None], y, x)
    s_ = np.r_[0, np.cumsum(np.linalg.norm(np.diff(x, axis=0), axis=1))]
    return np.stack([np.interp(np.arange(0, s_[-1], DS), s_, x[:, i]) for i in range(3)], 1), None


def find(cfg, vis, coll, race, boxes, log=print):
    best = None; N = int(cfg.get("stalls", 40))
    for clear in (CLEAR, 1.4):                                                # a second try closer to the walls, for narrow pit roads
        r2 = dict(race); msg = []
        if _find(cfg, vis, coll, r2, boxes, msg.append, clear) and (best is None or len(r2["stalls"]) > len(best[0]["stalls"])):
            best = (r2, msg)
        if best and len(best[0]["stalls"]) >= N:
            break
    for m in (best[1] if best else msg):
        log(m)
    if best:
        race.update(best[0])
    return best is not None


def _find(cfg, vis, coll, race, boxes, log, CLEAR):
    N = int(cfg.get("stalls", 40))
    if len(boxes) < 8 or "asphalt" not in coll:
        return False
    no = lambda why: (log(f"pit boxes without a pit lane file: {why}"), False)[1]
    lap = ac_pit.Lap(race); B = np.array([b[0] for b in boxes], float); tr = cKDTree(lap.P[:, [0, 2]])
    d, i = tr.query(B[:, [0, 2]]); off = ((B - lap.P[i]) * lap.r[i]).sum(1); side = 1 if np.median(off) > 0 else -1
    if (np.abs(off) > lap.W[i] + 1.5).mean() < 0.9 or (np.sign(off) == side).mean() < 0.95:
        return no("they stand on the track itself, not on a pit road")
    # 1. the row, in driving order
    c = B.mean(0); u = np.linalg.svd((B - c)[:, [0, 2]], full_matrices=False)[2][0]; u = np.array([u[0], 0, u[1]])
    if u @ lap.d[i[len(i) // 2]] < 0:
        u = -u
    s = np.sort((B - c) @ u); r = np.array([u[2], 0, -u[0]]) * side                                       # r: away from the track
    sb, ob_ = (B - c) @ u, (B - c) @ r; bend = np.polyfit(sb, ob_, 3 if len(B) > 11 else 2); db = np.polyder(bend)   # rows may bend a little (Vallelunga, Black Cat County)
    def base(s_):
        t = np.clip(s_, s[0], s[-1]); return np.polyval(bend, t) + np.polyval(db, t) * (np.asarray(s_, float) - t)
    if np.abs(np.polyval(db, np.linspace(s[0], s[-1], 50))).max() > 0.35:
        return no("their row bends too much")
    res = np.abs(ob_ - base(sb)); gap = float(np.median(np.diff(s)))
    if np.percentile(res, 98) > 2.0 or gap < 2.0 or np.percentile(np.diff(s), 10) < 0.5 * gap or not 40 < s[-1] - s[0] < 900 or np.diff(s).max() > 8 * gap:
        return no("they do not stand in one row")
    lo, hi = np.minimum(B.min(0), B.max(0) - 1)[[0, 2]] - REACH - 60, B.max(0)[[0, 2]] + REACH + 60
    G = Ground(lap, coll, lo, hi); near_y = float(np.median(B[:, 1]))
    # 2. how far to the pit wall (towards the track) and to things behind the boxes, along the row and as far as it can be made longer
    st = np.arange(s[0] - 120, s[-1] + 120.1, 2.0); at = lambda s_, o: c + np.multiply.outer(s_, u) + np.multiply.outer(np.broadcast_to(o, np.shape(s_)), r)
    front = np.array([G.ray(p, -r, 30.0) for p in at(st, base(st))]); in_row = (st >= s[0]) & (st <= s[-1])
    k = in_row & (front > 0)
    if k.sum() < 0.8 * in_row.sum():
        return no("no tarmac under them")
    hit = at(st, base(st))[k] - front[k][:, None] * r; onwall = np.any([G.at(G.wall, hit - x * r) for x in (-0.25, 0.0, 0.25, 0.5)], axis=0)
    walled = np.median(front[k]) < 25 and onwall.mean() > 0.5
    fit = np.polyfit(st[k], front[k], 1) if walled else [0.0, 0.0]; tilt = float(np.clip(fit[0], -0.06, 0.06))   # the row is turned to run along the pit wall
    F0 = float(np.percentile(front[k] - tilt * st[k], 3 if walled else 10))      # (tarmac's edge where there is no wall)
    if F0 < CLEAR + 3.0:
        return no(f"only {F0:.1f} m between them and the pit wall")
    # drawn things behind the boxes (garages often have no collision)
    ob = []
    for g in vis.values():
        V = g["V"]; T = g["T"]; m = (V[T[:, 0], 0] > lo[0]) & (V[T[:, 0], 0] < hi[0]) & (V[T[:, 0], 2] > lo[1]) & (V[T[:, 0], 2] < hi[1])
        if m.any():
            X = ac_pit._samples(V, T[m]); a, b = (X - c) @ u, (X - c) @ r
            X = X[(a > st[0]) & (a < st[-1]) & (b - base(a) > 0.5) & (b - base(a) < 14)]; ob.append(X)
    ob = np.vstack(ob) if ob else np.zeros((0, 3)); ob = ob[np.argsort((ob - c) @ u)]; oy = G.py[G.pt.query(ob[:, [0, 2]])[1]] if len(ob) else ob[:, 1]
    ob = ob[(ob[:, 1] > oy + 0.4) & (ob[:, 1] < oy + 2.5)]
    oa, obk = (ob - c) @ u, (ob - c) @ r + tilt * ((ob - c) @ u) - base((ob - c) @ u); m = (oa > s[0]) & (oa < s[-1])
    back = float(np.percentile(obk[m], 2)) if m.sum() > 20 else 99.0
    room = max(0.0, F0 - WALL_LANE - CAR_OUT); shift = float(np.clip(BEHIND - back, 0, room)); lane = min(CAR_OUT, F0 - shift - (3.0 if CLEAR >= 2 else 1.8))
    # row line: o (away from the track) as a function of s; lane line = the same, lane m nearer the track
    row = lambda s_: base(s_) - shift - tilt * np.asarray(s_, float)
    log(f"pit boxes without a pit lane file: {len(B)} boxes {gap:.1f} m apart in a row, " + (f"pit wall {F0:.1f} m in front of them, " if walled else "") +
        (f"buildings {back:.1f} m behind them, " if back < 50 else "") + f"cars {shift:.1f} m nearer the track, lane middle {lane:.1f} m from the cars")
    # 3. boxes: AC's spacing if cars fit, else laid out again; longer than AC's row only where the lane and the cars have room
    okc = np.array([G.at(G.d, p) for p in at(st, row(st))]) >= 1.8; okl = np.array([G.at(G.d, p) for p in at(st, row(st) - lane)]) >= min(CLEAR, 1.8); ok = okc & okl
    lb, n = ndimage.label(ok); part = np.bincount(lb[in_row], minlength=n + 1); part[0] = 0                      # the open stretch with most of AC's row in it
    if not part.any():
        return no("the row is blocked by walls")
    a, b = np.where(lb == part.argmax())[0][[0, -1]]
    # AC's own boxes stay the row unless they are too close together or too few for the field
    x0, x1 = max(s[0], st[a]), min(s[-1], st[b]); S = s[(s >= x0 - 0.1) & (s <= x1 + 0.1)]; x0, x1 = max(st[a] + 4, s[0] - 40), st[b] - 14   # (not much nearer the pit entry than AC's first box)
    room = int(max(x1 - x0, 0) / TIGHT) + 1; n = min(N, room)
    if n >= 8 and (gap < MIN_GAP or n > len(S)):
        why = f"boxes {gap:.1f} m apart are too close for stock cars" if gap < MIN_GAP else f"{len(S)} boxes are not enough for {N} cars"
        g_ = min(WANT_GAP, (x1 - x0) / (n - 1)); S = np.arange(n) * g_
        mid = np.clip((s[0] + s[-1]) / 2 + LATER, x0 + S[-1] / 2, max(x1 - S[-1] / 2, x0 + S[-1] / 2)); S = S - S[-1] / 2 + mid
        log(f"  {why}: {n} boxes {g_:.2f} m apart in the same row")
    elif gap < MIN_GAP:
        return no("the row is blocked by walls")
    if len(S) < N:
        race["stalls_fit"] = len(S); log(f"  room for {len(S)} boxes only")
    if len(S) < 8:
        return no("the row is blocked by walls")
    # 4. lane
    ln = lambda s_: row(s_) - lane
    q0, q1 = (at(np.array([v]), ln(np.array([v])))[0] for v in (S[0] - 8, S[-1] + 8))
    im = i[np.argsort(sb)[len(sb) // 2]]; hs = int(((S[-1] - S[0]) * 0.75 + 80) / lap.step); near = im + np.arange(-hs, hs + 1)      # only the lap's part beside the row (twin straights)
    l0, l1 = (float(near[np.argmin(np.linalg.norm(lap.P[near % lap.n][:, [0, 2]] - q[[0, 2]], axis=1))]) * lap.step for q in (q0, q1))
    if l1 <= l0:
        return no("the track beside them runs the other way")
    if (lap.L - (l1 - l0)) / 2 - 40 < 100:
        return no("the lap is too short")
    mid = None
    for how in (_beside, _across):
        mid, why = how(lap, race, G, tr, side, CLEAR, l0, l1, lambda p: (p - c) @ r - ln((p - c) @ u), at(np.arange(S[0] - 8, S[-1] + 8.1, DS), ln(np.arange(S[0] - 8, S[-1] + 8.1, DS))))
        if mid is None:
            no(f"{why} (with {CLEAR} m to the walls)"); continue
        _, j = tr.query(mid[:, [0, 2]]); mid = heights(coll, mid, lap.P[j, 1]); clr = G.at(G.d, mid); out = np.abs(((mid - lap.P[j]) * lap.r[j]).sum(1)) > lap.W[j]
        mr = float(np.min(clr[out])) if out.any() else 0.0
        if mr >= min(CLEAR - 0.6, 1.2):
            break
        no(f"the way found passes a wall at {mr:.1f} m"); mid = None
    if mid is None:
        return False
    H = ac_pit.LANE / 2; t = np.gradient(mid, axis=0); t[:, 1] = 0; t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9); rt = np.stack([t[:, 2], 0 * t[:, 0], -t[:, 0]], 1); n = len(mid)
    race["pit"] = dict(mid=mid, left=mid - rt * H, right=mid + rt * H, speed=np.full(n, 25.0), length=float(n * DS), sideL=np.full(n, H), sideR=np.full(n, H))
    sl = (row(S + 1) - row(S - 1)) / 2; f = u + sl[:, None] * r; f /= np.linalg.norm(f, axis=1, keepdims=True); X = heights(coll, at(S, row(S)), np.full(len(S), lap.P[int(l0 / lap.step) % lap.n, 1]))
    race["stalls"] = [(p, v) for p, v in zip(X, f)]
    away = np.r_[0, np.cumsum(np.linalg.norm(np.diff(mid[:, [0, 2]], axis=0), axis=1))]; first, last = (away[int(np.argmin(np.linalg.norm((mid - q)[:, [0, 2]], axis=1)))] for q in (X[0], X[-1]))
    e0, e1 = away[np.argmax(out)], away[len(mid) - 1 - np.argmax(out[::-1])]
    log(f"pit lane from the pit boxes: leaves the track {first - e0:.0f} m before the first box, back on it {e1 - last:.0f} m after the last, "
        f"{len(S)} boxes, at least {mr:.1f} m from walls")
    return True
