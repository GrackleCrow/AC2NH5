"""AC2NH5: shared track settings.

Someone who tuned a track (AI line, pit road, gearing, names, logos ...) can hand those settings to someone else who has the same
Assetto Corsa track, so both get a track that drives the same:

  python ac2nh5.py share tracks/<key>.json [FILE]     writes FILE (default <key>.ac2nh5.json): settings + the track's fingerprint
  python ac2nh5.py new FOLDER --from FILE             makes tracks/<key>.json for your copy of that track from FILE

A shared file never holds folders of the computer it was made on (no "src" / "cache"); pictures it names are packed into it.
The fingerprint (AC folder name, layout, sizes and checksums of the AI line and models) says whether the other copy is the same
version of the track: a different version still converts, with a warning, because a pit road or AI line tuned for one version may
not fit another.
A file from someone else is data: only known settings with plain values are taken from it, and pictures only as PNG / JPEG.
"""
import base64, hashlib, io, json, math, os, re

import paths

FORMAT = "ac2nh5-share"
MACHINE = ("src", "cache")                                       # this computer's folders: never shared, never taken
PICTURES = ("logo", "event_logo")
MAX_PICTURE = 4 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
# settings a shared file may set (anything else in it is ignored and listed)
KNOWN = {
    "_note", "key", "layout", "package", "name", "short_name", "full_name", "location", "attendance", "events", "hours", "skies",
    "credits", "version", "length_mi", "id", "donor", "skip_files", "skip_meshes", "ai_pace", "ai_line", "lap", "lap_pairs_max",
    "curb_ramps", "track_limits", "stalls", "stalls_spread", "stall_shift_out", "max_cars", "top_gear", "two_levels", "restart_m", "car_gap",
    "car_clear", "entry_lead", "pit_site", "pit_edge", "pit_split", "pit_split_max", "pit_barrier_out", "pit_barrier_along",
    "pit_banners", "wagon_out", "wagon_back", "logo", "event_logo", "wide_edges", "start_spread", "start_line",
}


def _text(v, n=80):
    """a value from someone else's file, safe to print: printable, short"""
    return re.sub(r"[^\x20-\x7e]", "?", str(v))[:n]


def _sha(path, n=16):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:n]


def fingerprint(src, lay):
    """what identifies one version of an AC track layout"""
    ai = os.path.join(src, lay, "ai", "fast_lane.ai") if lay else os.path.join(src, "ai", "fast_lane.ai")
    kn5 = sorted(f for f in os.listdir(src) if f.lower().endswith(".kn5"))
    models = hashlib.sha256("|".join(f"{f}:{os.path.getsize(os.path.join(src, f))}" for f in kn5).encode()).hexdigest()[:16]
    pit = os.path.join(os.path.dirname(ai), "pit_lane.ai")
    return {"folder": os.path.basename(os.path.normpath(src)), "layout": lay or "",
            "fast_lane": _sha(ai) if os.path.isfile(ai) else None, "pit_lane": _sha(pit) if os.path.isfile(pit) else None,
            "models": models, "kn5_files": len(kn5)}


def compare(a, b):
    """differences between two fingerprints, in words (empty: the same track version)"""
    out = []
    if a.get("folder") != b.get("folder"):
        out.append(f"track folder {b.get('folder')!r} here, {_text(a.get('folder'))!r} in the shared file")
    if a.get("layout", "") != b.get("layout", ""):
        out.append(f"layout {b.get('layout') or '(main)'!r} here, {_text(a.get('layout') or '(main)')!r} in the shared file")
    if a.get("fast_lane") != b.get("fast_lane"):
        out.append("a different AI line file (ai/fast_lane.ai): another version of the track")
    if a.get("pit_lane") != b.get("pit_lane"):
        out.append("a different pit lane file (ai/pit_lane.ai)")
    if a.get("models") != b.get("models"):
        out.append(f"different models ({b.get('kn5_files')} .kn5 files here, {_text(a.get('kn5_files'), 8)} there, or other sizes)")
    return out


def _plain(v, depth=0):
    """JSON values only (no surprises from a file someone sent)"""
    if isinstance(v, float):
        return math.isfinite(v)
    if isinstance(v, (str, int, bool)) or v is None:
        return not isinstance(v, str) or len(v) < 4000
    if depth > 4:
        return False
    if isinstance(v, list):
        return len(v) < 200 and all(_plain(x, depth + 1) for x in v)
    if isinstance(v, dict):
        return len(v) < 200 and all(isinstance(k, str) and len(k) < 100 and _plain(x, depth + 1) for k, x in v.items())
    return False


def export(cfg, out=None):
    import ac2nh5, ac_package
    if not os.path.isdir(cfg["src"]):
        raise SystemExit(f"the track folder is not there: {cfg['src']} (the fingerprint needs it: connect the drive)")
    if not re.fullmatch(r"[a-z0-9]{1,24}", str(cfg.get("key", ""))):
        raise SystemExit('"key" must be up to 24 small letters / digits')
    settings = {k: v for k, v in cfg.items() if k in KNOWN and k not in MACHINE}
    files = {}
    for k in PICTURES:
        if settings.get(k):
            p = ac_package.own_picture(settings[k])
            if os.path.getsize(p) > MAX_PICTURE:
                raise SystemExit(f"{k}: {p} is over 4 MB")
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(p))
            with open(p, "rb") as f:
                files[k] = {"name": name, "data": base64.b64encode(f.read()).decode()}
            settings[k] = name
    share = {"format": FORMAT, "format_version": 1, "made_with": "AC2NH5 " + ac2nh5.VERSION,
             "track": fingerprint(cfg["src"], cfg.get("layout", "")), "settings": settings, "files": files}
    out = out or os.path.join(os.getcwd(), cfg["key"] + ".ac2nh5.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(share, f, indent=1, ensure_ascii=False)
    return out


def load(path):
    if os.path.getsize(path) > MAX_FILE:
        raise SystemExit(f"{path}: too big for a settings file (over 16 MB)")

    def bad(c):
        raise ValueError(f"{c} is not allowed")
    try:
        with open(path, encoding="utf-8") as f:
            share = json.load(f, parse_constant=bad)
    except (ValueError, RecursionError) as e:
        raise SystemExit(f"{path}: not a readable settings file ({_text(e, 120)})")
    if not isinstance(share, dict) or share.get("format") != FORMAT:
        raise SystemExit(f"{path}: not an AC2NH5 shared settings file")
    if not isinstance(share.get("settings"), dict) or not isinstance(share.get("track"), dict):
        raise SystemExit(f"{path}: damaged (no settings / track)")
    return share


def make_config(share_path, folder, layout=None, log=print):
    """tracks/<key>.json for the track in folder, with the shared settings; returns its path"""
    import ac_source
    share = load(share_path); want = share["track"]
    found = ac_source.find_tracks(os.path.abspath(folder))
    if not found:
        raise SystemExit("no Assetto Corsa track there (needs .kn5 files and ai/fast_lane.ai)")
    src = next((t for t in found if os.path.basename(os.path.normpath(t)) == want.get("folder")), found[0])
    lays = ac_source.layouts(src)
    lay_name = layout if layout is not None else str(want.get("layout") or "")
    pick = next((L for L in lays if L["layout"] == lay_name), None)
    if not pick or not pick["ok"]:
        raise SystemExit(f"layout {lay_name or '(main)'} is not in {src} or cannot be converted. Layouts: "
                         + "; ".join(f"{L['layout'] or '(main)'} {L['problems'] or 'ok'}" for L in lays))
    cfg = ac_source.default_config(src, pick["layout"], pick["ui"])
    diff = compare(want, fingerprint(src, pick["layout"]))
    for d in diff:
        log("WARNING: " + d)
    log("same track version as the shared settings" if not diff else
        "the settings were made for another version of this track: they may not fit (pit road, AI line). Check the result with 'check'.")
    ignored = []
    for k, v in share["settings"].items():
        if k in MACHINE or k in PICTURES:
            continue
        if k in KNOWN and _plain(v):
            cfg[k] = v
        else:
            ignored.append(k)
    if ignored:
        log("ignored (unknown or not plain values): " + ", ".join(repr(_text(k, 40)) for k in sorted(ignored)[:30]))
    cfg["layout"] = pick["layout"]
    if not isinstance(cfg.get("key"), str) or not re.fullmatch(r"[a-z0-9]{1,24}", cfg["key"]):
        raise SystemExit('shared "key" must be up to 24 small letters / digits')
    pk = cfg.get("package")
    if not isinstance(pk, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_ .-]{0,60}", pk) or pk.endswith((".", " ")) \
            or pk.split(".")[0].upper() in ("CON", "PRN", "AUX", "NUL", "COM1", "LPT1"):
        raise SystemExit('shared "package" must be a plain folder name')
    taken = {os.path.splitext(f)[0].lower() for f in os.listdir(paths.tracks()) if f.lower().endswith(".sab")} if os.path.isdir(paths.tracks()) else set()
    if cfg["key"] in taken and not os.path.exists(ac_source.config_path(cfg["key"])):
        raise SystemExit(f"the game already has a track {cfg['key']}.sab that is not from AC2NH5")
    if os.path.exists(ac_source.config_path(cfg["key"])):
        raise SystemExit(f"{ac_source.config_path(cfg['key'])} is already there: move it away first")
    cfg["cache"] = paths.cache(cfg["key"])
    files = share.get("files") if isinstance(share.get("files"), dict) else {}
    for k in PICTURES:
        e = files.get(k)
        if not isinstance(e, dict):
            continue
        raw = e.get("data")
        if not isinstance(raw, str) or len(raw) > (MAX_PICTURE + 2) // 3 * 4:
            log(f"ignored {k}: not a picture under 4 MB"); continue
        try:
            from PIL import Image
            data = base64.b64decode(raw, validate=True)
            Image.MAX_IMAGE_PIXELS = 4096 * 4096
            with Image.open(io.BytesIO(data)) as im:
                if im.format not in ("PNG", "JPEG") or im.width > 4096 or im.height > 4096:
                    raise ValueError("not a PNG / JPEG up to 4096 x 4096")
                im.load()                                        # decodes it all: a damaged picture stops here
                kind = ".png" if im.format == "PNG" else ".jpg"
        except Exception as ex:
            log(f"ignored {k}: {_text(ex, 100)}"); continue
        name = f"{cfg['key']}_{k}{kind}"                         # our own name: nothing from the file decides where it goes
        dest = os.path.join(paths.TRACKS_CFG, name)
        if os.path.lexists(dest):
            raise SystemExit(f"{dest} is already there: move it away first")
        os.makedirs(paths.TRACKS_CFG, exist_ok=True)
        with open(dest, "xb") as f:
            f.write(data)
        cfg[k] = name
    note = f"Settings shared with AC2NH5 ({_text(share.get('made_with', '?'), 40)})."
    cfg["_note"] = (str(cfg.get("_note", "")) + " " + note).strip()
    return ac_source.save_config(cfg)
