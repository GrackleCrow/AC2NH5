"""AC2NH5: look at a dropped Assetto Corsa track (folder or archive) and make a tracks/<key>.json config for it.
Archives are unpacked into their own empty folder and only read - nothing inside them is ever run.
"""
import os, re, json, shutil, zipfile
import paths

TRACKS_CFG = paths.TRACKS_CFG
ARCHIVES = (".zip", ".7z", ".rar", ".tar", ".gz", ".tgz", ".xz", ".bz2")
SERIES = [("Cup", "Cup"), ("Xfinity17", "Xfinity"), ("Truck17", "Truck")]


def slug(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())[:24] or "actrack"


def camel(s):
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", s) if w)[:40] or "ACTrack"


def use_zipfile(archive):
    """no 7-Zip installed: .zip files still work"""
    return not paths.seven_zip() and zipfile.is_zipfile(archive)


def _entries(archive):
    if use_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            return z.namelist()
    if archive.lower().endswith(".zip") and not paths.seven_zip():
        raise RuntimeError("this .zip file is damaged")
    if not paths.seven_zip():
        raise RuntimeError("7-Zip is needed for this archive type: install it, or unpack the archive yourself and drop the folder")
    r = paths.run([paths.seven_zip(), "l", "-slt", "-ba", "-p-", "--", archive])
    if r.returncode != 0:
        raise RuntimeError(f"7z cannot read it:\n{(r.stderr or r.stdout)[-600:]}")
    if re.search(r"^(Symbolic Link|Hard Link) = \S|^Attributes = .*\bl[rwx-]{9}", r.stdout, re.M):
        raise RuntimeError("the archive contains links (not unpacked)")
    return [l[7:] for l in r.stdout.splitlines() if l.startswith("Path = ")]


def unpack(archive, dest, log=print, depth=0):
    """archive -> dest (made here, must not exist). Every entry is checked BEFORE anything is written: no absolute paths,
    no '..', no links. Afterwards links / special files are removed anyway."""
    names = _entries(archive)
    bad = [n for n in names if n.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", n) or ".." in re.split(r"[\\/]", n)]
    if bad:
        raise RuntimeError(f"unsafe paths in the archive (not unpacked): {bad[:3]}")
    os.makedirs(dest)
    if use_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            z.extractall(dest)
    else:
        r = paths.run([paths.seven_zip(), "x", "-y", "-p-", f"-o{dest}", "--", archive])
        if r.returncode != 0:
            shutil.rmtree(dest, ignore_errors=True)              # made above
            raise RuntimeError(f"7z could not unpack it (exit {r.returncode}):\n{(r.stderr or r.stdout)[-800:]}")
    root = os.path.realpath(dest); n = 0
    for d, dirs, files in os.walk(dest):
        for x in dirs + files:
            p = os.path.join(d, x)
            if os.path.islink(p) or not (os.path.isdir(p) or os.path.isfile(p)) or not os.path.realpath(p).startswith(root + os.sep):
                os.unlink(p) if (os.path.islink(p) or not os.path.isdir(p)) else shutil.rmtree(p); n += 1
    if n:
        log(f"removed {n} links / special files from the unpacked archive")
    if not find_tracks(dest) and depth == 0:                       # a track archive packed inside an archive: one level only
        inner = [os.path.join(d, f) for d, _, fs in os.walk(dest) for f in fs if f.lower().endswith(ARCHIVES)]
        if inner:
            unpack(inner[0], os.path.join(dest, "_inner_" + os.urandom(3).hex()), log, depth + 1)


def is_track(d):
    try:
        names = os.listdir(d)
    except OSError:
        return False
    return any(n.lower().endswith(".kn5") for n in names) and (
        os.path.isfile(os.path.join(d, "ai", "fast_lane.ai")) or
        any(os.path.isfile(os.path.join(d, n, "ai", "fast_lane.ai")) for n in names if os.path.isdir(os.path.join(d, n))))


def find_tracks(top):
    """track folders under top (a track folder has .kn5 files and <layout>/ai/fast_lane.ai or ai/fast_lane.ai)"""
    if is_track(top):
        return [top]
    out = []
    for d, dirs, _ in os.walk(top):
        if is_track(d):
            out.append(d); dirs[:] = []
        if d.count(os.sep) - top.count(os.sep) > 5:
            dirs[:] = []
    return sorted(out)


def read_json(p):
    try:
        t = open(p, "rb").read().decode("utf-8-sig", errors="replace")
        t = re.sub(r",\s*([}\]])", r"\1", t)                         # AC ui files often have trailing commas
        t = t.replace("\t", " ").replace("\r", " ").replace("\n", " ")
        d = json.loads(t)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def length_mi(v):
    s = str(v or "").lower()
    s = re.sub(r"(\d),(\d{3})(?=\s*m\b)", r"\1\2", s).replace(",", ".")      # "2,450 m" is 2450 m, "2,45 km" is 2.45 km
    m = re.search(r"(\d+(?:\.\d+)?)\s*(km|mi|m)?", s)
    if not m or float(m.group(1)) <= 0:
        return None
    x = float(m.group(1)); u = m.group(2) or ("m" if x > 100 else "km")
    if u == "m" and x < 50:                                                   # "5.543m" (Sepang): kilometres with a typo
        u = "km"
    return x / 1609.34 if u == "m" else x / 1.60934 if u == "km" else x


def layouts(src):
    """[{layout, ui (dict), ok, problems}] - layout "" = single-layout track (ai/ in the root)"""
    out = []
    cands = [""] if os.path.isfile(os.path.join(src, "ai", "fast_lane.ai")) else []
    try:
        names = os.listdir(src)
    except OSError:
        return []
    cands += sorted(n for n in names if os.path.isfile(os.path.join(src, n, "ai", "fast_lane.ai")))
    for lay in cands:
        ai = os.path.join(src, lay, "ai")
        ui = read_json(os.path.join(src, "ui", lay, "ui_track.json")) if lay else {}
        ui = ui or read_json(os.path.join(src, "ui", "ui_track.json"))
        prob = []
        if not os.path.isfile(os.path.join(ai, "pit_lane.ai")):
            prob.append("no ai/pit_lane.ai: a pit road is built beside the track")
        mi = (os.path.join(src, f"models_{lay}.ini") if lay else None)
        if lay and not os.path.isfile(mi) and not os.path.isfile(os.path.join(src, "models.ini")):
            n_kn5 = sum(f.lower().endswith(".kn5") for f in os.listdir(src))
            if n_kn5 > 1:
                prob.append("no models_<layout>.ini: every .kn5 in the folder is used")
        out.append(dict(layout=lay, ui=ui, ok=not any("needed" in p for p in prob), problems=prob))
    return out


def default_config(src, lay, ui, cache_root=None):
    own_pit = not os.path.isfile(os.path.join(src, lay, "ai", "pit_lane.ai"))      # none in the track: ac_pit builds one, room for 40
    ui = {k: (v if isinstance(v, (str, int, float)) else "") for k, v in (ui or {}).items()}
    name = (str(ui.get("name") or "") or os.path.basename(src.rstrip("/\\")).replace("_", " ")).strip()
    base = name.split(" - ")[0].strip() or name                 # "Lime Rock Park - Full Circuit" -> "Lime Rock Park"
    key = slug(base)[:16] + (slug(lay)[:8] if lay else "")
    taken = {os.path.splitext(f)[0] for f in os.listdir(paths.tracks()) if f.endswith(".sab")} if os.path.isdir(paths.tracks()) else set()
    own = {os.path.splitext(f)[0] for f in os.listdir(TRACKS_CFG) if f.endswith(".json")} if os.path.isdir(TRACKS_CFG) else set()
    k0, n = key, 1
    while key in taken and key not in own:                     # a stock / other track already has this name
        key = f"ac{k0}"[:24] if n == 1 else f"ac{k0}"[:22] + str(n); n += 1
    mi = length_mi(ui.get("length"))
    laps = max(5, int(round((150 if mi < 5 else 100) / mi))) if mi else 60
    try:
        pits = int(re.search(r"\d+", str(ui.get("pitboxes", ""))).group(0))
    except Exception:
        pits = 40
    stalls = 40 if own_pit else max(1, min(40, pits))
    loc = ", ".join(str(x) for x in (ui.get("city"), ui.get("country")) if x)
    cfg = {
        "_note": f"{name} from Assetto Corsa ({os.path.basename(src.rstrip('/' + os.sep))}{', layout ' + lay if lay else ''}). Made with AC2NH5: do not share "
                 "the converted track without its author's permission.",
        "key": key, "src": src, "layout": lay, "cache": paths.cache(key),
        "skip_files": "^(heli_|blimp|bal_|airliner|crowds|groove)",
        "ai_pace": 1.0, "curb_ramps": True, "stalls": stalls,
        "package": camel(base + (" " + lay if lay else "")) + "_Heat5", "name": name, "short_name": base[:20], "full_name": name, "location": loc,
        "attendance": [15000, 30000],
        "events": {s: [f"{base} {int(round(laps * mi)) if mi else laps}"[:40], laps,
                       f"{int(round(laps * .35))} {int(round(laps * .7))} 0"] for s, _ in SERIES},
        "hours": "12 13 14 14.5 15", "skies": "0 1 0 0 1",
        "credits": f"Track: {ui.get('author') or 'its Assetto Corsa authors'} (Assetto Corsa). Converted with AC2NH5.",
        "version": "0.1.0-beta",
    }
    if stalls < 40:
        cfg["max_cars"] = stalls                                 # needs H5 Track Extras (field cap)
    if own_pit:
        cfg["ai_line"] = True                                    # a road without a pit lane: rarely a racing car's AI lap
    if mi:
        cfg["length_mi"] = f"{mi:.2f}"
    return cfg


def config_path(key):
    key = slug(str(key))                                         # never a path
    return os.path.join(TRACKS_CFG, key + ".json")


def read_config(path):
    """a tracks/<key>.json, checked; raises ValueError with the reason"""
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    if not isinstance(cfg, dict):
        raise ValueError("not a track config")
    for k in ("key", "src", "package", "name"):
        if not isinstance(cfg.get(k), str) or not cfg[k]:
            raise ValueError(f'"{k}" is missing')
    if not re.fullmatch(r"[a-z0-9]{1,24}", cfg["key"]):
        raise ValueError('"key" must be up to 24 small letters / digits')
    if re.search(r'[\\/:*?"<>|]', cfg["package"]) or cfg["package"] in (".", ".."):
        raise ValueError('"package" must be a plain folder name')
    if os.path.dirname(os.path.abspath(path)) == TRACKS_CFG and os.path.basename(path) != cfg["key"] + ".json":
        raise ValueError(f"rename the file to {cfg['key']}.json (its key)")
    cfg.setdefault("cache", paths.cache(cfg["key"]))
    for k in ("src", "cache"):
        cfg[k] = os.path.expanduser(cfg[k])
    return cfg


def save_config(cfg):
    os.makedirs(TRACKS_CFG, exist_ok=True)
    out = dict(cfg); home = os.path.expanduser("~")
    for k in ("src", "cache"):                                   # stored with ~ (no user paths in shipped configs)
        if out[k].startswith(home + os.sep):
            out[k] = "~" + out[k][len(home):]
    p = config_path(cfg["key"]); tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    os.replace(tmp, p)                                           # never a half-written config
    return p
