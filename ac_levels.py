"""AC2NH5: does the track drive under its own surface (a bridge with a solid deck)? The game takes the highest surface as the ground, so
cars under such a deck are thrown up to it unless slot.txt has two_levels = 1 (H5 Track Extras 1.1 keeps each tire on its level)."""
import os, pickle
import numpy as np

CLEAR = 3.0          # m: H5 Track Extras tells two levels apart from this height difference on


def decks_over_line(cache, offsets=(-4.0, 0.0, 4.0), step=1.0):
    """[(line, distance m, height above the line m)] for every solid surface more than CLEAR above the racing line or the pit lane"""
    files = [os.path.join(cache, f) for f in ("coll.pkl", "race.pkl")]
    if not all(os.path.isfile(f) for f in files):
        return []
    coll, race = (pickle.load(open(f, "rb")) for f in files)
    tris = [np.asarray(coll[k][0], float)[np.asarray(coll[k][1])] for k in coll if k != "walls" and len(coll[k][1])]
    if not tris:
        return []
    T = np.concatenate(tris); lo, hi = T.min(1), T.max(1); out = []
    for name in ("fast", "pit"):
        if name not in race:
            continue
        M = np.asarray(race[name]["mid"], float)
        if name == "fast":
            M = np.r_[M, M[:1]]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(M, axis=0), axis=1))]; q = np.arange(0, s[-1], step)
        P = np.stack([np.interp(q, s, M[:, c]) for c in range(3)], 1); t = np.gradient(P, axis=0)
        r = np.c_[t[:, 2], 0 * q, -t[:, 0]]; r /= np.maximum(np.linalg.norm(r, axis=1), 1e-9)[:, None]
        P = np.concatenate([P + r * o for o in offsets]); D = np.concatenate([q] * len(offsets))
        cells = {}
        for j, (x, z) in enumerate(np.floor(P[:, [0, 2]] / 20).astype(int)):
            cells.setdefault((x, z), []).append(j)
        for (x, z), J in cells.items():
            J = np.array(J); p = P[J]
            near = np.where((lo[:, 0] <= p[:, 0].max()) & (hi[:, 0] >= p[:, 0].min()) & (lo[:, 2] <= p[:, 2].max()) & (hi[:, 2] >= p[:, 2].min())
                            & (hi[:, 1] > p[:, 1].min() + CLEAR))[0]
            for i in near:
                a, b, c = T[i]; d = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2])
                if abs(d) < 1e-9:
                    continue
                u = ((b[2] - c[2]) * (p[:, 0] - c[0]) + (c[0] - b[0]) * (p[:, 2] - c[2])) / d
                v = ((c[2] - a[2]) * (p[:, 0] - c[0]) + (a[0] - c[0]) * (p[:, 2] - c[2])) / d
                h = u * a[1] + v * b[1] + (1 - u - v) * c[1] - p[:, 1]
                out += [(name, float(D[J[k]]), float(h[k])) for k in np.where((u >= 0) & (v >= 0) & (u + v <= 1) & (h > CLEAR))[0]]
    return out
