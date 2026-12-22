"""AC2NH5 step 3: the built scene -> a package folder: files/ in game layout (<key>.sab + <key>_ui), manifest.json, README.txt.
No loader is included: H5 Core or H5 Track Loader in the game adds the track while the game runs.
"""
import os, json, shutil, struct, hashlib, datetime
import numpy as np, UnityPy
from PIL import Image, ImageDraw, ImageFont

import ac_levels, paths

REL_TRACKS = os.path.join("NASCARHeat5_Data", "StreamingAssets", "PC", "AssetBundles", "Tracks")
FONTS = ("/usr/share/fonts/noto/NotoSans-BlackItalic.ttf", "/usr/share/fonts/noto/NotoSans-BoldItalic.ttf",
         "/usr/share/fonts/liberation/LiberationSans-BoldItalic.ttf", "/usr/share/fonts/TTF/DejaVuSans-BoldOblique.ttf",
         r"C:\Windows\Fonts\arialbi.ttf")


def ui_dir(cfg):
    lay = cfg.get("layout", "")
    for d in (os.path.join(cfg["src"], "ui", lay) if lay else None, os.path.join(cfg["src"], "ui")):
        if d and os.path.isdir(d):
            return d
    return None


def text_logo(text, out, size_wh=(1024, 256), lines=1):
    """white text with a dark outline on a transparent picture, as big as it fits; lines=2 splits it where both halves are about as long"""
    text = text.upper(); W, H = size_wh; words = text.split()
    if lines == 2 and len(words) > 1:
        cut = min(range(1, len(words)), key=lambda i: max(len(" ".join(words[:i])), len(" ".join(words[i:]))))
        text = " ".join(words[:cut]) + "\n" + " ".join(words[cut:])
    font = next((f for f in FONTS if os.path.exists(f)), None); size = 200
    while True:
        fnt = ImageFont.truetype(font, size) if font else ImageFont.load_default(size)   # Pillow >= 10.1: a scalable default
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(img); sw = max(2, size // 18)
        x0, y0, x1, y1 = d.multiline_textbbox((0, 0), text, font=fnt, stroke_width=sw, align="center")
        if (x1 - x0 <= W - 40 and y1 - y0 <= H - 30) or size <= 24:
            break
        size -= 6
    d.multiline_text(((W - (x1 - x0)) / 2 - x0, (H - (y1 - y0)) / 2 - y0), text, font=fnt, fill=(255, 255, 255, 255),
                     stroke_width=sw, stroke_fill=(15, 15, 20, 255), align="center")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out)
    return out


def name_logo(cfg):
    """a track without a logo would show the donor track's: one is drawn from the short name"""
    return text_logo(cfg.get("short_name") or cfg.get("name") or cfg["key"], os.path.join(cfg["cache"], "name_logo.png"))


def slot_lines(cfg):
    """slot.txt: how H5 Core / H5 Track Loader adds the track to the game"""
    key = cfg["key"]
    b = os.path.join(cfg["cache"], "build.json")
    built = json.load(open(b, encoding="utf-8")) if os.path.exists(b) else {}
    slot = [("id", cfg.get("id", cfg["package"].split("_")[0])), ("bundle", key + ".sab"), ("scene", "RoadAmerica_Trk"),
            ("donor", cfg.get("donor", "WatkinsGlen,CharlotteRoval,Sonoma")),
            ("name", cfg.get("short_name", cfg["name"])), ("full_name", cfg.get("full_name", cfg["name"])),
            ("location", cfg.get("location", "")), ("length", cfg.get("length_mi", f"{built.get('length_m', 3000) / 1609.34:.2f}")),
            ("attendance_min", str(cfg.get("attendance", [15000, 30000])[0])), ("attendance_max", str(cfg.get("attendance", [15000, 30000])[1]))]
    for series, (ev, laps, stages) in cfg.get("events", {}).items():
        slot += [(f"event.{series}", ev), (f"laps.{series}", str(laps)), (f"stages.{series}", stages)]
    if cfg.get("top_gear"):                                      # H5 Track Extras 1.1: longer top gear for long straights
        slot += [("top_gear", str(float(cfg["top_gear"])))]
    decks = [] if "two_levels" in cfg else ac_levels.decks_over_line(cfg["cache"])
    if cfg.get("two_levels", bool(decks)):                       # H5 Track Extras 1.1: the track drives under its own bridge
        slot += [("two_levels", "1")]
        if decks:
            print(f"the {'pit lane' if decks[0][0] == 'pit' else 'track'} goes under a solid surface ({min(d[2] for d in decks):.1f} m above it, near {min(d[1] for d in decks):.0f} m): "
                  "two_levels = 1 written, needs H5 Track Extras 1.1")
    if cfg.get("max_cars"):                                      # H5 Track Extras field cap (a track with fewer pit stalls than 40)
        slot += [("max_cars", str(int(cfg["max_cars"])))]
    if cfg.get("hours"):
        slot += [("hours", cfg["hours"]), ("skies", cfg.get("skies", "0 1 0 0 1"))]
    # H5 Track Extras applies the ai.* lines. One pit lane, its side and offset from the build (Road America: -1 = right)
    slot += [("ai.pit_side", str(built.get("pit_side", -1))), ("ai.pit_offset1", f"{built.get('pit_offset1', 2):g}"), ("ai.pitlane_cnt1", "1"),
             ("ai.force_lane1_entry", "-1000000"),
             # after the pits the AI is held at (half width - this) on the pit side: 0 can put the right wheels on the grass.
             # Stock Martinsville: 1. config "pit_merge_in" sets it
             ("ai.ontrack_pitting_lat_offset", f"{float(cfg.get('pit_merge_in', 1.5)):g}")]
    # config "start_spread": rows of the rolling start (and restarts) this many times further apart than a stock road course
    # (SetAI_SharedParams_RoadCourse: ym_restart_intercar 7). The game's "AI Starting Grid Spread" option scales that value
    # (High 1.5 x, Low 0.5 x) before H5 Track Extras sets this one, so at this track the option has no effect.
    # A 40-car field that reaches a tight chicane two wide on lap 1 queues there; spread out it arrives no faster than it gets through
    if cfg.get("start_spread"):
        f = min(max(float(cfg["start_spread"]), 0.5), 4.0)
        slot += [("ai.ym_restart_intercar", f"{7.0 * f:g}")]
    return slot


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cover(img, w, h):
    """crop to w:h around the centre, then scale"""
    sw, sh = img.size
    if sw / sh > w / h:
        nw = int(sh * w / h); img = img.crop(((sw - nw) // 2, 0, (sw - nw) // 2 + nw, sh))
    else:
        nh = int(sw * h / w); img = img.crop((0, (sh - nh) // 2, sw, (sh - nh) // 2 + nh))
    return img.resize((w, h), Image.LANCZOS)


def export_ambience(donor, out):
    """the donor track's ambience (crowd lines, ambient sound events, cone sounds) -> ambience.txt, read by H5 Core / H5 Track Loader"""
    env = UnityPy.load(donor)
    objs = {}
    for o in env.objects:
        objs[(o.assets_file.name, o.path_id)] = o

    def get(o, ptr):
        return o.assets_file.objects.get(ptr["m_PathID"]) if ptr["m_FileID"] == 0 else None

    def qmat(q):
        x, y, z, w = q["x"], q["y"], q["z"], q["w"]
        return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])

    def world(tr):
        t = tr.read_typetree()
        m = np.eye(4)
        m[:3, :3] = qmat(t["m_LocalRotation"]) * np.array([t["m_LocalScale"][k] for k in "xyz"])
        m[:3, 3] = [t["m_LocalPosition"][k] for k in "xyz"]
        par = get(tr, t["m_Father"])
        return (world(par) @ m) if par is not None else m

    lines = []; cones = False
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            c = o.read(check_read=False).m_Script.read().m_ClassName
        except Exception:
            continue
        cones = cones or c == "MGICustomCollisionSound"
        if c not in ("MGICrowdSoundController", "MGIAmbientTrackAudioPlayer"):
            continue
        t = o.read_typetree()
        go = get(o, t["m_GameObject"]).read_typetree()
        tr = next(get(o, x["component"] if isinstance(x, dict) else x[1]) for x in go["m_Component"]
                  if get(o, x["component"] if isinstance(x, dict) else x[1]).type.name == "Transform")
        if c == "MGICrowdSoundController":
            w = world(tr)
            r = w[:3, :3] / np.linalg.norm(w[:3, :3], axis=0)
            qw = np.sqrt(max(0.0, 1 + r[0, 0] + r[1, 1] + r[2, 2])) / 2
            q = (0.0, 0.0, 0.0, 1.0) if qw < 1e-6 else ((r[2, 1] - r[1, 2]) / (4 * qw), (r[0, 2] - r[2, 0]) / (4 * qw), (r[1, 0] - r[0, 1]) / (4 * qw), qw)
            segs = ";".join(" ".join(f"{p[k]:.3f}" for p in (l["m_a"], l["m_b"]) for k in "xyz") for l in t["lines"])
            lines.append(f"crowd = {go['m_Name']} | {t['m_crowd_size']} | {w[0, 3]:.3f} {w[1, 3]:.3f} {w[2, 3]:.3f} | "
                         f"{q[0]:.5f} {q[1]:.5f} {q[2]:.5f} {q[3]:.5f} | {segs}")
        else:
            p = world(tr)[:3, 3]
            lines.append(f"ambient = {go['m_Name']} | {t['audioEvent']} | {p[0]:.3f} {p[1]:.3f} {p[2]:.3f} | {t['isCutsceneAudio']} | "
                         f"{t['cutsceneType']} | {t['activeAtRaceday']}")
    with open(out, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(f"# Heat 5 track ambience for this converted track, from {os.path.basename(donor)}. Read by the\n"
                "# H5 Track Loader (TrackAmbience) when the track loads. crowd = name | size 0-2 | x y z | qx qy qz qw | ax ay az bx by bz;...   "
                "ambient = name | FMOD event | x y z | cutscene audio | cutscene type | at raceday\n")
        f.write("\n".join(lines) + "\n")
        if cones:
            f.write("cone_sounds = 1          # MGICustomCollisionSound on rigid-body cones (objects named CONE*)\n")
    print(f"  ambience: {len(lines)} sources from {os.path.basename(donor)}" + (" + cone sounds" if cones else ""))


def donor_map_elements(name):
    """Heat 5's TrackMapData.world_to_uv_mtx.Elements of a stock track (resources.assets, raw: no type tree). The map is
    u = e0*x + e2*z + e4, v = e1*x + e3*z + e5 (TrackMapData.Matrix2D.Transform; world x / z), v counted from the image top."""
    env = UnityPy.load(os.path.join(paths.game(), "NASCARHeat5_Data", "resources.assets"))
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            if o.read(check_read=False).m_Script.read().m_ClassName != "TrackMapData":
                continue
        except Exception:
            continue
        raw = o.get_raw_data(); i = 28
        n = struct.unpack_from("<i", raw, i)[0]
        if raw[i + 4:i + 4 + n].decode() != name:
            continue
        i += 4 + n; i += (-i) % 4
        cnt = struct.unpack_from("<i", raw, i)[0]
        return list(struct.unpack_from(f"<{cnt}f", raw, i + 4))
    raise SystemExit(f"no TrackMapData {name}")


def world_points(mb, pts):
    """local -> world through the object's Transform chain (MGICenterline points are local, the cars and TrackMapData are world)"""
    P = np.asarray(pts, float)
    t = None
    for c in mb.m_GameObject.read().m_Component:
        cc = c.component if hasattr(c, "component") else c
        if cc.type.name == "Transform":
            t = cc.read(); break
    while t is not None:
        q = t.m_LocalRotation; x, y, z, w = q.x, q.y, q.z, q.w
        R = np.array([[1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w)],
                      [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w)],
                      [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y)]])
        sc = np.array([t.m_LocalScale.x, t.m_LocalScale.y, t.m_LocalScale.z])
        P = (P * sc) @ R.T + np.array([t.m_LocalPosition.x, t.m_LocalPosition.y, t.m_LocalPosition.z])
        t = t.m_Father.read() if t.m_Father and t.m_Father.path_id else None
    return P


def make_hudmap(bundle, style, ui_dir):
    """the in-race map, drawn from the scene's own centre line. MGICenterline holds the track's two edges alternately, so consecutive
    midpoints are the centre line. Heat 5's map style: 256 px, white line, black start / finish tick; orientation of the donor's matrix
    -> hudmap.png + hudmap.txt (the 6 TrackMapData elements)"""
    E = donor_map_elements(style)
    cl, sf = None, None
    for o in UnityPy.load(bundle).objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            mb = o.read(check_read=False)
            c = mb.m_Script.read().m_ClassName
        except Exception:
            continue
        if c == "MGICenterline":
            P = world_points(mb, [[p["x"], p["y"], p["z"]] for p in o.read_typetree()["m_p"]])[:, [0, 2]]
            if cl is None or len(P) > len(cl):
                cl = P
        elif c == "MGISFLine" and sf is None:
            t = o.read_typetree()
            sf = world_points(mb, [[t["m_a"]["x"], t["m_a"]["y"], t["m_a"]["z"]], [t["m_b"]["x"], t["m_b"]["y"], t["m_b"]["z"]]])[:, [0, 2]]
    mid = (cl[:-1] + cl[1:]) / 2
    A = np.array([[E[0], E[2]], [E[1], E[3]]])            # [u; v] = A [x; z] + t
    uv = mid @ A.T
    span = (uv.max(0) - uv.min(0)).max()
    k = 0.84 / span                                      # fill 84 % of the square
    A = A * k
    uv = mid @ A.T
    t = 0.5 - (uv.max(0) + uv.min(0)) / 2
    Ef = [A[0, 0], A[1, 0], A[0, 1], A[1, 1], t[0], t[1]]
    N = 1024
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pts = [tuple(p) for p in ((mid @ A.T + t) * N)]
    d.line(pts + [pts[0]], fill=(255, 255, 255, 255), width=18, joint="curve")
    for p in pts[::4]:
        d.ellipse([p[0] - 9, p[1] - 9, p[0] + 9, p[1] + 9], fill=(255, 255, 255, 255))
    s = (sf @ A.T + t) * N
    c, dv = s.mean(0), (s[1] - s[0]) / (np.linalg.norm(s[1] - s[0]) + 1e-9)
    d.line([tuple(c - dv * 16), tuple(c + dv * 16)], fill=(0, 0, 0, 255), width=10)
    img.resize((256, 256), Image.LANCZOS).save(os.path.join(ui_dir, "hudmap.png"))
    with open(os.path.join(ui_dir, "hudmap.txt"), "w") as f:
        f.write(" ".join(f"{v:.8f}" for v in Ef))
    print(f"  hud map: drawn from the scene's centre line ({len(mid)} points), orientation of {style}")


def make_outline(bundle, out):
    """the track select outline (512 x 512, white line on transparent) from the track's own Centerline: long axis level, start / finish at
    the bottom, the lap running left to right there"""
    sf_ = next(f for k, f in next(iter(UnityPy.load(bundle).files.values())).files.items() if not k.endswith("sharedAssets"))
    C = G = None
    for o in sf_.objects.values():
        if o.type.name != "MonoBehaviour":
            continue
        try:
            cls = o.read(check_read=False).m_Script.read().m_ClassName
        except Exception:
            continue
        raw = o.get_raw_data(); p = 28; n = struct.unpack_from("<i", raw, p)[0]; p += 4 + n; p += (-p) % 4
        if cls == "MGICenterline" and o.read(check_read=False).m_GameObject.read().m_Name == "Centerline":
            n = struct.unpack_from("<i", raw, p)[0]; C = np.frombuffer(raw, np.float32, n * 3, p + 4).reshape(-1, 3)
        if cls == "MGIGhostData" and G is None:
            n = struct.unpack_from("<i", raw, p)[0]; G = np.frombuffer(raw, np.float32, n * 6, p + 4).reshape(-1, 6)
    M = ((C[0::2] + C[1::2]) / 2)[:, [0, 2]].astype(np.float64)
    ctr = M.mean(0); X = M - ctr
    ev, evec = np.linalg.eigh(np.cov(X.T)); ax = evec[:, -1]; ay = np.array([-ax[1], ax[0]])
    Q = np.stack([X @ ax, X @ ay], 1)
    sf_pt = (G[0, [0, 2]] - ctr) if G is not None else X[0]
    sfq = np.array([sf_pt @ ax, sf_pt @ ay])
    if sfq[1] > 0:                                   # start / finish to the bottom (image y grows downwards: bottom = +y)
        pass
    else:
        Q[:, 1] *= -1; sfq[1] *= -1
    nxt = (G[5, [0, 2]] - ctr) if G is not None else X[3]
    dx = np.array([nxt @ ax, nxt @ ay])[0] - sfq[0]
    if dx < 0:                                       # the lap runs left to right along the bottom
        Q[:, 0] *= -1
    N, m = 512, 34
    lo, hi = Q.min(0), Q.max(0); sc = (N - 2 * m) / (hi - lo).max()
    off = (N - (hi - lo) * sc) / 2
    pts = [tuple(v) for v in ((Q - lo) * sc + off)]
    big = 4
    img = Image.new("RGBA", (N * big, N * big), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.line([(x * big, y * big) for x, y in pts + pts[:1]], fill=(255, 255, 255, 255), width=12 * big, joint="curve")
    for x, y in pts[::1]:
        r = 6 * big; d.ellipse([x * big - r, y * big - r, x * big + r, y * big + r], fill=(255, 255, 255, 255))
    img.resize((N, N), Image.LANCZOS).save(out)


def picture(cfg, *names):
    """AC's own ui picture, kept as a copy in the cache (the AC folder may be gone when packaging again)"""
    ui = ui_dir(cfg)
    for n in names:
        keep = os.path.join(cfg["cache"], "ui_" + n)
        if ui and os.path.exists(os.path.join(ui, n)):
            os.makedirs(cfg["cache"], exist_ok=True); shutil.copyfile(os.path.join(ui, n), keep)
        if os.path.exists(keep):
            return keep
    return None


def own_picture(p):
    """config "logo" / "event_logo": a path, relative ones start in tracks/"""
    if not p:
        return None
    p = p if os.path.isabs(p) else os.path.join(paths.TRACKS_CFG, p)
    if not os.path.isfile(p):
        raise SystemExit(f"config: picture not found: {p}")
    return p


def run(cfg, pkg, log=print):
    key = cfg["key"]; files = os.path.join(pkg, "files"); tracks = os.path.join(files, REL_TRACKS); ui = os.path.join(tracks, key + "_ui")
    os.makedirs(ui)
    bundle = os.path.join(tracks, key + ".sab")
    shutil.copyfile(os.path.join(cfg["cache"], key + ".sab"), bundle)
    make_hudmap(bundle, "trackmap-CharlotteRoval-data", ui)
    export_ambience(os.path.join(paths.tracks(), "roadamerica.sab"), os.path.join(ui, "ambience.txt"))
    make_outline(bundle, os.path.join(ui, "outline.png"))
    with open(os.path.join(ui, "slot.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(f"# Own-slot track: {cfg['name']}, converted from Assetto Corsa by AC2NH5 ({key}).\n"
                "# Needs H5 Core or H5 Track Loader, and H5 Track Extras for the ai.* lines:\n"
                "# https://github.com/GrackleCrow/H5TrackExtras\n")
        for k, v in slot_lines(cfg):
            f.write(f"{k} = {v}\n")
    shot = picture(cfg, "preview.png")
    if shot:                                                     # no picture = the donor's stays
        shot = Image.open(shot).convert("RGB")
        box = shot.convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()   # black bars off
        shot = shot.crop(box)
        cover(shot, 1920, 934).save(os.path.join(ui, "loading.png"))
        cover(shot, 1600, 776).save(os.path.join(ui, "track_image.png"))
    logo = own_picture(cfg.get("logo")) or picture(cfg, "logo.png") or name_logo(cfg)
    own = own_picture(cfg.get("event_logo") or cfg.get("logo")) or picture(cfg, "logo.png")
    event = own or logo                                          # never the preview: the race's logo would be the background picture again
    for src, name in ((logo, "logo.png"), (event, "event_logo.png")):
        Image.open(src).convert("RGBA").save(os.path.join(ui, name))
    if not own:                                                  # no logo at all: each series gets its race's name
        for series, (ev, _laps, _stages) in cfg.get("events", {}).items():
            text_logo(ev, os.path.join(ui, f"event_logo.{series}.png"), (1024, 512), lines=2)
    man = {"name": cfg["package"], "version": cfg.get("version", "0.1.0-beta"), "built": datetime.date.today().isoformat(), "files": {}}
    for root, _, names in os.walk(files):
        for n in sorted(names):
            p = os.path.join(root, n); man["files"][os.path.relpath(p, files).replace(os.sep, "/")] = sha(p)
    with open(os.path.join(pkg, "README.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(f"""{cfg['name']} for NASCAR Heat 5 ({man['version']}), converted with AC2NH5 on {man['built']}

DO NOT SHARE this package without the permission of the Assetto Corsa track's author. It also contains parts of NASCAR Heat 5's own
Road America, read from your copy of the game.

NEEDS      H5 Core or H5 Track Loader, and H5 Track Extras (without it the AI drives into the pit wall):
           https://github.com/GrackleCrow/H5TrackExtras
INSTALL    python ac2nh5.py install tracks/{key}.json, or copy the contents of files into the NASCAR Heat 5 folder (game closed)
UNINSTALL  python ac2nh5.py uninstall tracks/{key}.json, or delete {key}.sab and {key}_ui from the game's Tracks folder
CREDITS    {cfg.get('credits', 'Track: its Assetto Corsa authors. Converted with AC2NH5.')}
""")
    with open(os.path.join(pkg, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, indent=1)                              # last: a package with a manifest is complete
    log(f"package {pkg}: {len(man['files'])} files, {sum(os.path.getsize(os.path.join(files, f)) for f in man['files']) / 1e6:.0f} MB")
