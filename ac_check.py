"""AC2NH5: look at a converted track without starting the game.
  check  the finished scene against the rules the game's physics has (each one was found the hard way: black screen, no cars, crash)
  map    a picture of pit road from above, straightened: collision, AI pit lane, stalls, start / finish line, pit triggers
  log    the lines of the game's own log that matter for a converted track
"""
import os, re, struct, pickle
import numpy as np
import paths

GHOST_BUF, GHOST_TABLE, STALL_REACH, PACE_PREF = 2400, 1500, 20.0, 1000000
TRIGGERS = re.compile(r"^(PitEntryWarn|WallEntry|WallExit)\d*$")


def _rot(q):
    x, y, z, w = (q[k] for k in "xyzw")
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


class Scene:
    """the race data of a .sab, in world coordinates"""
    def __init__(self, path):
        import UnityPy
        self.env = UnityPy.load(path); self.lines, self.ghosts, self.boxes, self.solid = {}, [], [], []; self.limits = []; self.sf = self.stalls = None; self.objs = {}
        for o in self.env.objects:
            self.objs[(id(o.assets_file), o.path_id)] = o
        for o in self.env.objects:
            if o.type.name == "BoxCollider":
                d = o.read_typetree(); g = self._go(o, d); nm = g and g.read_typetree()["m_Name"]
                if nm and TRIGGERS.match(nm):
                    c, s = (np.array([d[k][a] for a in "xyz"]) for k in ("m_Center", "m_Size"))
                    self.boxes.append((nm, self._w(self._mat(g), c + s * np.array([[x, 0, z] for x, z in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5))]))))
                elif nm and nm.startswith("TrackLimit_"):
                    M = self._mat(g); z = d["m_Size"]["z"] / 2; self.limits.append(self._w(M, np.array([[0, 0, u * z] for u in np.linspace(-1, 1, 9)])))
                elif d["m_Enabled"] and not d["m_IsTrigger"] and g:       # a solid box: an invisible wall when it stands on the road
                    c, s = (np.array([d[k][a] for a in "xyz"]) for k in ("m_Center", "m_Size")); self.solid.append((nm, self._mat(g), c, np.abs(s) / 2))
            if o.type.name != "MonoBehaviour":
                continue
            try:
                r = o.read(check_read=False); cls = r.m_Script.read().m_ClassName
            except Exception:
                continue
            if cls not in ("MGICenterline", "MGIPitLine", "MGISFLine", "MGIPitStalls", "MGIGhostData") and not cls.startswith("MGI"):
                continue
            b = o.get_raw_data(); p = 28; n = struct.unpack_from("<i", b, p)[0]; p += 4 + n; p += (-p) % 4
            g = self.objs.get((id(o.assets_file), r.m_GameObject.path_id)); nm = r.m_GameObject.read().m_Name if g else ""
            if cls == "MGISFLine":
                self.sf = self._w(self._mat(g), np.frombuffer(b, "<f4", 6, p).reshape(2, 3).astype(float))
            elif cls == "MGIPitStalls":
                M = self._mat(g); m = struct.unpack_from("<i", b, p)[0]; R = [struct.unpack_from("<6fiiq", b, p + 4 + 40 * i) for i in range(m)]
                self.stalls = (self._w(M, np.array([x[:3] for x in R])), np.array([x[3:6] for x in R]) @ M[:3, :3].T, np.array([x[6] for x in R]), [x[8] for x in R])
            elif cls == "MGIGhostData":
                M = self._mat(g); m = struct.unpack_from("<i", b, p)[0]; G = np.frombuffer(b, "<f4", m * 6, p + 4).reshape(-1, 6).astype(float)
                self.ghosts.append((struct.unpack_from("<fi", b, p + 4 + m * 24), self._w(M, G[:, :3]), G[:, 3:] @ M[:3, :3].T))
            elif nm in ("Centerline", "PitLine1") and nm not in self.lines and len(b) >= p + 4:
                m = struct.unpack_from("<i", b, p)[0]
                if 8 < m < 100000 and p + 4 + 12 * m <= len(b):
                    P = self._w(self._mat(g), np.frombuffer(b, "<f4", m * 3, p + 4).reshape(-1, 3).astype(float)); P = P[:len(P) // 2 * 2]
                    self.lines[nm] = (P[0::2], P[1::2])

    def _go(self, o, d):
        return self.objs.get((id(o.assets_file), d["m_GameObject"]["m_PathID"]))

    def _mat(self, g):
        t = self.objs[(id(g.assets_file), g.read_typetree()["m_Component"][0]["component"]["m_PathID"])]; M = np.eye(4)
        while t is not None:
            d = t.read_typetree(); L = np.eye(4); L[:3, :3] = _rot(d["m_LocalRotation"]) * np.array([d["m_LocalScale"][k] for k in "xyz"])
            L[:3, 3] = [d["m_LocalPosition"][k] for k in "xyz"]; M = L @ M; t = self.objs.get((id(t.assets_file), d["m_Father"]["m_PathID"]))
        return M

    @staticmethod
    def _w(M, P):
        return P @ M[:3, :3].T + M[:3, 3]


def _cross(m, a, b, closed):
    """where the line a-b crosses the polyline m: fractional indices (x / z)"""
    out = []
    for i in range(len(m) if closed else len(m) - 1):
        p = m[i][[0, 2]]; d = m[(i + 1) % len(m)][[0, 2]] - p; e = (b - a)[[0, 2]]; den = d[0] * e[1] - d[1] * e[0]
        if abs(den) > 1e-9:
            w = a[[0, 2]] - p; t = (w[0] * e[1] - w[1] * e[0]) / den; u = (w[0] * d[1] - w[1] * d[0]) / den
            if 0 <= t < 1 and 0 <= u <= 1:
                out.append(i + t)
    return out


def _off(m, X):
    """distance of each X from the open polyline m, and the length along it (x / z)"""
    a = m[:-1][:, [0, 2]]; ab = m[1:][:, [0, 2]] - a; s = np.r_[0, np.cumsum(np.linalg.norm(ab, axis=1))]; out = []
    for x in np.asarray(X)[:, [0, 2]]:
        t = np.clip(((x - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-9), 0, 1); d = np.linalg.norm(a + t[:, None] * ab - x, axis=1)
        i = int(d.argmin()); out.append((d[i], s[i] + t[i] * (s[i + 1] - s[i])))
    return np.array(out).T


def _index(m, x):
    """fractional index of x along the closed polyline m"""
    ab = np.roll(m, -1, 0) - m; t = np.clip(((x - m) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-9), 0, 1)
    i = int(np.linalg.norm(m + t[:, None] * ab - x, axis=1).argmin()); return i + t[i]


def on_road(coll, line, step=20):
    """share of AC's racing line whose highest ground is tarmac or kerb, and what is under the rest"""
    from ac_pit import Grid2D
    grids = {k: Grid2D(*coll[k]) for k in coll if k != "walls" and len(coll[k][1])}; under = {}
    for x, y, z in np.asarray(line, float)[::step]:
        h = [(q[0], k) for k, g in grids.items() for q in g.ray_down_all(x, z, y + 1.0, 4.0)]
        top = max(h)[0] if h else 0; on = {k for v, k in h if v > top - 0.02}; k = next((r for r in ("asphalt", "curbs", "grass", "sand") if r in on), "nothing"); under[k] = under.get(k, 0) + 1
    n = max(sum(under.values()), 1)
    return (under.get("asphalt", 0) + under.get("curbs", 0)) / n, {k: round(v / n, 2) for k, v in under.items()}


def check(sab, log=print, cfg=None):
    """prints PASS / WARN / FAIL lines; returns the number of FAILs"""
    S = Scene(sab); n = dict(PASS=0, WARN=0, FAIL=0)

    def say(ok, what, bad="FAIL"):
        k = "PASS" if ok else bad; n[k] += 1; log(f"{k}  {what}")
    if not {"Centerline", "PitLine1"} <= set(S.lines) or S.sf is None or S.stalls is None:
        log("FAIL  Centerline / PitLine1 / start-finish line / pit stalls missing: not a converted track"); return 1
    CL, CR = S.lines["Centerline"]; PL, PR = S.lines["PitLine1"]; cm, pm = (CL + CR) / 2, (PL + PR) / 2; N = len(cm)
    every = [CL, CR, PL, PR, S.sf, S.stalls[0]] + [x for g in S.ghosts for x in g[1:]]
    say(all(np.isfinite(a).all() for a in every), "all race data are real numbers")
    say(N <= 1249, f"Centerline: {N} pairs (longest stock track: 1249; no hard limit is known)", "WARN")
    a, b = S.sf; c, q = _cross(cm, a, b, True), _cross(pm, a, b, False)
    say(len(c) == 1 and len(q) == 1, f"start / finish line crosses the track {len(c)}x and the pit lane {len(q)}x (must be 1 and 1: otherwise a black screen, 1-3 FPS, no cars)")
    if c:
        lon = (np.array([_index(cm, x) for x in pm]) - c[0]) % N; drops = [i for i in range(1, len(lon)) if lon[i] < lon[i - 1] - 5]
        good = [i for i in drops if q and abs(i - q[0]) <= 1.5]
        say(len(drops) == len(good) and len(drops) <= 1, f"the pit lane's lap position only drops at start / finish (drops at pit points {drops}, crossing at "
            f"{[round(float(x), 1) for x in q]}): \"pitlane lonidx seems to go in reverse\"")
    P, F, pref, ban = S.stalls; car = pref < 100000; X = P[car][np.argsort(pref[car])]; ban = [x for x, k in zip(ban, car) if k]
    near, along = _off(pm, X)
    say(near.max() < STALL_REACH - 2, f"{len(X)} stalls, at most {near.max():.1f} m from the pit lane line (20 m or more: \"mapping longitude to pit stall N fails\", black screen)")
    say(len(X) < 2 or np.median(np.diff(along)) < 0, "stalls are numbered from the pit exit (otherwise the player starts at the back and the pace car stands on a car)")
    gap = np.linalg.norm(np.diff(X, axis=0), axis=1); say(len(gap) == 0 or gap.min() > 5.6, f"stalls {gap.min() if len(gap) else 0:.1f} m apart or more (a car is 5.2 m long)", "WARN")
    if (~car).any():
        e = np.linalg.norm(X - P[~car][0], axis=1).min(); say(e > 6, f"pace car stall {e:.1f} m from the nearest car stall")
    else:
        e = np.linalg.norm(X - (P[pref == pref[car].min()][0] + 10 * F[pref == pref[car].min()][0]), axis=1).min()
        say(e > 5.5, f"no pace car stall: the game puts it 10 m ahead of stall 0, {e:.1f} m from the nearest car stall", "WARN")
    say(all(ban), f"{sum(map(bool, ban))} of {len(ban)} stalls have a pit wall banner (no banner: no war wagon)", "WARN")
    if cfg is not None:
        field = int(cfg.get("max_cars", 40)); say(field <= len(X), f"field of {field} cars for {len(X)} stalls (more cars than stalls: crash; max_cars, or fewer / more stalls)")
    _rp = os.path.join(os.path.expanduser(cfg["cache"]), "race.pkl") if cfg is not None else ""
    want = len(pickle.load(open(_rp, "rb")).get("limits") or []) if os.path.isfile(_rp) else len(S.limits)
    if S.limits or want:
        from scipy.spatial import cKDTree
        Q = np.concatenate(S.limits)[:, [0, 2]] if S.limits else np.zeros((0, 2)); far = lambda L: float(cKDTree(np.asarray(L)[:, [0, 2]]).query(Q)[0].min()) if len(Q) else 0.0
        g_ = far(S.ghosts[0][1]) if S.ghosts else 99.0; p_ = far((S.lines["PitLine1"][0] + S.lines["PitLine1"][1]) / 2) if "PitLine1" in S.lines else 99.0
        say(len(S.limits) == want and g_ > 4 and p_ > 4, f"track limits: {len(S.limits)} of {want} penalty zones, {g_:.1f} m or more from the AI's lap, {p_:.1f} m from its pit lane "
            "(under 4 m: cars get the penalty for driving normally)")
    grid = lambda B: np.stack([(B[0] * (1 - u) + B[1] * u) * (1 - v) + (B[3] * (1 - u) + B[2] * u) * v for u in np.linspace(0, 1, 9) for v in np.linspace(0, 1, 9)])
    for nm, B in S.boxes:
        if nm.startswith("WallExit"):
            continue
        Q = grid(B); i = np.array([int(np.linalg.norm(cm[:, [0, 2]] - x[[0, 2]], axis=1).argmin()) for x in Q]); r = (CR - CL)[i][:, [0, 2]]; w = np.linalg.norm(r, axis=1)
        t = np.array([cm[(k + 1) % N] - cm[k - 1] for k in i])[:, [0, 2]]; t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9); rel = (Q - cm[i])[:, [0, 2]]
        on = (np.abs((rel * r).sum(1) / np.maximum(w, 1e-6)) < w / 2) & (np.abs((rel * t).sum(1)) < 25); say(not on.any(), f"pit trigger {nm}: {int(on.sum())} of {len(Q)} points "
            "on the racing surface (touching one there means a speed warning or the AI taking over)", "WARN")
    A, B = S.lines["Centerline"]; A, B = (np.concatenate([a + (np.roll(a, -1, 0) - a) * f for f in np.arange(0, 1, .1)]) for a in (A, B))
    road = np.concatenate([A + (B - A) * f + [0, y, 0] for f in np.linspace(-.1, 1.1, 13) for y in (.4, 1.2)])      # car-high points all over the road
    hit = []
    for nm, M, c, h in S.solid:
        if abs(np.linalg.det(M[:3, :3])) > 1e-9:
            if (np.abs(S._w(np.linalg.inv(M), road) - c) <= h).all(1).any():
                hit.append(nm)
    say(not hit, "no solid boxes of the donor track on the road" + (": " + ", ".join(sorted(set(hit))) if hit else ""))
    say(len(S.ghosts) >= 3, f"{len(S.ghosts)} AI laps (one each for Cup, Xfinity and Truck)", "WARN")
    first = along.min(); say(first > 100, f"first stall {first:.0f} m after the start of the AI's pit lane (stock 124-330 m; too short: the AI overshoots)", "WARN")
    for (lap, lg), G, V in sorted(S.ghosts, key=lambda g: g[0][1]):
        step = np.linalg.norm(np.diff(G, axis=0), axis=1); v = np.linalg.norm(V, axis=1); dt = lap / len(G); u = V / np.maximum(v, 1e-6)[:, None]
        A = np.gradient(V, axis=0) / dt; g_ = np.linalg.norm(A - (A * u).sum(1)[:, None] * u, axis=1) / 9.81; nm = {0: "Cup", 1: "Xfinity", 2: "Truck"}.get(lg, lg)
        say(len(G) <= GHOST_BUF and int((step > 2.5).sum()) < GHOST_TABLE, f"{nm} AI lap: {len(G)} frames (the game has room for {GHOST_BUF}, and {GHOST_TABLE} "
            "that are over 2.5 m apart; more overwrites its memory)")
        i = np.array([int(np.linalg.norm(cm[:, [0, 2]] - x[[0, 2]], axis=1).argmin()) for x in G[::4]]); r = (CR - CL)[i][:, [0, 2]]; w = np.linalg.norm(r, axis=1)
        o = np.abs(((G[::4] - cm[i])[:, [0, 2]] * r).sum(1) / np.maximum(w, 1e-6)); room = np.percentile(w / 2 - o, 5)
        say(room > 1.7 or np.median(w) > 8.5, f"{nm} AI line: {room:.1f} m or more from the track edge for 95 % of the lap, road {np.median(w):.1f} m wide "
            "(under 1.7 on a narrow road: wheels in the grass, see ai_line; stock tracks run to the kerbs)", "WARN")
        say(np.percentile(g_, 99) > 1.1, f"{nm} AI lap {lap:.1f} s, {np.linalg.norm(np.diff(G, axis=0), axis=1).sum() / lap * 2.237:.0f} mph average, up to "
            f"{np.percentile(g_, 99):.2f} g in corners (stock road courses: about 1.4-1.6; far less = slow AI)", "WARN")
    pk = [os.path.join(cfg["cache"], f) for f in ("coll.pkl", "race.pkl")] if cfg is not None else []
    if pk and all(map(os.path.isfile, pk)):
        with open(pk[0], "rb") as f, open(pk[1], "rb") as f2:
            share, under = on_road(pickle.load(f), pickle.load(f2)["fast"]["mid"])
        say(share > 0.9, f"{share:.0%} of the racing line is on tarmac / kerbs, by share: {under} (far less = the road drives and smokes like dirt: "
            "see the 'surfaces' line of extract; fine only on a real dirt road)", "WARN")
    log(f"{n['PASS']} passed, {n['WARN']} warnings, {n['FAIL']} failed"); return n["FAIL"]


def pit_map(sab, coll_pkl, out, log=print):
    """pit road from above as a PNG: 100 m and 10 m grid, left to right in driving direction, driver's right at the bottom"""
    from PIL import Image, ImageDraw, ImageFont
    S = Scene(sab); (PL, PR), (CL, CR) = S.lines["PitLine1"], S.lines["Centerline"]; pm = (PL + PR) / 2
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pm[:, [0, 2]], axis=0), axis=1))]; g = np.arange(-60, s[-1] + 60, 2.0)
    Q = np.stack([np.interp(g, s, pm[:, k]) for k in range(3)], 1)
    for k, m in ((g < 0, 0), (g > s[-1], -1)):                     # straight on past both ends
        e = pm[1] - pm[0] if m == 0 else pm[-1] - pm[-2]; e = e / np.linalg.norm(e); Q[k] = pm[m] + (g[k] - (0 if m == 0 else s[-1]))[:, None] * e
    D = np.gradient(Q[:, [0, 2]], axis=0); ker = np.ones(21) / 21
    D = np.stack([np.convolve(np.pad(D[:, k], 10, "edge"), ker, "valid") for k in (0, 1)], 1); D /= np.linalg.norm(D, axis=1, keepdims=True)

    def so(P):                                                     # metres along / to the right of the pit lane; far points: nan
        P = np.asarray(P, float).reshape(-1, 3); r = np.full((len(P), 2), np.nan); box = (P[:, [0, 2]] > Q[:, [0, 2]].min(0) - 60).all(1) & (P[:, [0, 2]] < Q[:, [0, 2]].max(0) + 60).all(1)
        for a in range(0, len(P), 4000):
            k = a + np.where(box[a:a + 4000])[0]
            if len(k):
                rel = P[k][:, None, [0, 2]] - Q[None, :, [0, 2]]; i = (rel ** 2).sum(2).argmin(1); v = rel[np.arange(len(k)), i]; ok = (np.linalg.norm(v, axis=1) < 55) & (np.abs(P[k, 1] - Q[i, 1]) < 8)
                r[k[ok]] = np.c_[g[i] + (v * D[i]).sum(1), v[:, 0] * D[i, 1] - v[:, 1] * D[i, 0]][ok]
        return r
    W, H, px, py, half = 1800, 900, 1800 / (s[-1] + 120), 10.0, 45.0; im = Image.new("RGB", (W, H), (235, 235, 230)); dr = ImageDraw.Draw(im)
    xy = lambda q: [((a + 60) * px, (b + half) * py) for a, b in q]
    coll = pickle.load(open(coll_pkl, "rb")) if os.path.isfile(coll_pkl) else {}
    for name, col in (("grass", (170, 205, 140)), ("sand", (225, 205, 150)), ("asphalt", (150, 150, 155)), ("curbs", (205, 150, 140)), ("walls", (200, 30, 30))):
        if name in coll and len(coll[name][1]):
            V, T = coll[name]; q = so(V)[T]; ok = np.isfinite(q).all((1, 2)) & (np.ptp(q[:, :, 0], axis=1) < 80)
            for t in q[ok]:
                dr.line(xy(t), fill=col, width=3) if name == "walls" else dr.polygon(xy(t), fill=col)

    def poly(P, col, w=2):
        q = so(P); k = np.isfinite(q).all(1)
        for i in range(len(q) - 1):
            if k[i] and k[i + 1] and abs(q[i + 1, 0] - q[i, 0]) < 60:
                dr.line(xy(q[i:i + 2]), fill=col, width=w)
    for x in (CL, CR): poly(x, (0, 0, 0))
    for x in (PL, PR): poly(x, (0, 90, 220))
    if S.ghosts: poly(S.ghosts[0][1], (250, 140, 0))
    poly(S.sf, (200, 0, 200), 4)
    for nm, B in S.boxes:
        q = so(B)
        if np.isfinite(q).all(): dr.polygon(xy(q), outline=(120, 0, 160)); dr.text(xy(q)[0], nm, fill=(120, 0, 160))
    font = ImageFont.load_default(); P, F, pref, _ = S.stalls
    for (a, b), k in zip(so(P), pref):
        if np.isfinite(a):
            x, y = xy([(a, b)])[0]; dr.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(255, 230, 0) if k < 100000 else (0, 200, 255), outline=(0, 0, 0))
            if k in (0, 10, 20, 30) or k >= 100000: dr.text((x - 6, y + 6), str(k) if k < 100000 else "pace", fill=(0, 0, 0), font=font)
    for m in range(0, int(s[-1]) + 1, 100): dr.line([((m + 60) * px, 0), ((m + 60) * px, 8)], fill=(0, 0, 0)); dr.text(((m + 60) * px + 3, 0), f"{m} m", fill=(0, 0, 0), font=font)
    for o in range(-40, 41, 10): dr.text((2, (o + half) * py - 5), f"{o:+d}", fill=(0, 0, 0), font=font)
    for i, (t, col) in enumerate((("track edges", (0, 0, 0)), ("AI pit lane edges", (0, 90, 220)), ("AI racing line", (250, 140, 0)), ("start / finish", (200, 0, 200)), ("yellow: stalls, cyan: pace car", (110, 100, 0)), ("walls (collision)", (200, 30, 30)), ("pit triggers", (120, 0, 160)))):
        dr.text((60 + i * 190, H - 14), t, fill=col, font=font)
    im.save(out); log(f"{out}: pit road from above, driving left to right; numbers at the left edge = metres right (+) / left (-) of the AI's pit lane, drawn "
                      "larger than the metres along it; yellow = stall points (the car stands 2.5 m from it towards the lane)")


LOG_LINES = re.compile(r"BGPanic|Exception|pitlane|pit ?stall|fabricating|ai settings|Track Extras|field cap|H5TrackLoader \d|skipped, no|needs id|cannot load|failed to|crash", re.I)


def game_logs():
    tail = os.path.join("AppData", "LocalLow", "704Games", "NASCAR Heat 5"); out = []
    homes = [os.path.expanduser("~")] if paths.WINDOWS else [os.path.join(lib, "steamapps", "compatdata", d, "pfx", "drive_c", "users", "steamuser")
             for lib in paths.steam_libraries() if os.path.isdir(os.path.join(lib, "steamapps", "compatdata")) for d in os.listdir(os.path.join(lib, "steamapps", "compatdata"))]
    for h in homes:
        out += [p for p in (os.path.join(h, tail, n) for n in ("output_log.txt", "Player.log")) if os.path.isfile(p)]
    return sorted(out, key=os.path.getmtime, reverse=True)


def show_log(key=None, log=print, most=60):
    import time
    found = game_logs()
    if not found:
        log("no NASCAR Heat 5 log found (704Games/NASCAR Heat 5/output_log.txt)"); return
    log(f"{found[0]} ({time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(found[0])))}: the last time the game ran)"); seen = {}
    with open(found[0], encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f, 1):
            t = line.strip()[:300]
            if t and (LOG_LINES.search(t) or key and key.lower() in t.lower()):
                k = re.sub(r"\d+", "#", t); seen.setdefault(k, [i, t, 0])[2] += 1
    for i, t, c in list(seen.values())[:most]:
        log(f"{i}: {t}" + (f"   ({c}x)" if c > 1 else ""))
    log(f"{len(seen)} different lines" + (f", first {most} shown" if len(seen) > most else ""))
