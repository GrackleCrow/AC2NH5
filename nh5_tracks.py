"""The other way round, NASCAR Heat 5 -> Assetto Corsa: which of the game's own tracks can be converted, their names, and installing the result.
Only the game's own paved tracks are listed. Mod tracks belong to their authors, and the dirt tracks have no pit road, which Assetto Corsa needs."""
import os, json, shutil, filecmp
import paths

# key: (name, place, latitude, longitude)
STOCK = {
    "atlanta": ("Atlanta Motor Speedway", "Hampton, Georgia", 33.387, -84.317), "autoclub": ("Auto Club Speedway", "Fontana, California", 34.089, -117.500),
    "bristol": ("Bristol Motor Speedway", "Bristol, Tennessee", 36.516, -82.257), "canadiantire": ("Canadian Tire Motorsport Park", "Bowmanville, Ontario", 44.054, -78.676),
    "charlotte": ("Charlotte Motor Speedway", "Concord, North Carolina", 35.352, -80.683), "charlotte_roval": ("Charlotte Roval", "Concord, North Carolina", 35.352, -80.683),
    "chicagoland": ("Chicagoland Speedway", "Joliet, Illinois", 41.475, -88.057), "darlington": ("Darlington Raceway", "Darlington, South Carolina", 34.295, -79.906),
    "daytona": ("Daytona International Speedway", "Daytona Beach, Florida", 29.185, -81.069), "dover": ("Dover International Speedway", "Dover, Delaware", 39.190, -75.530),
    "gateway": ("Gateway Motorsports Park", "Madison, Illinois", 38.651, -90.135), "homestead": ("Homestead-Miami Speedway", "Homestead, Florida", 25.452, -80.409),
    "indianapolis": ("Indianapolis Motor Speedway", "Speedway, Indiana", 39.795, -86.235), "indianapolis_roval": ("Indianapolis Road Course", "Speedway, Indiana", 39.795, -86.235),
    "iowa": ("Iowa Speedway", "Newton, Iowa", 41.675, -93.014), "kansas": ("Kansas Speedway", "Kansas City, Kansas", 39.116, -94.831),
    "kentucky": ("Kentucky Speedway", "Sparta, Kentucky", 38.711, -84.916), "lasvegas": ("Las Vegas Motor Speedway", "Las Vegas, Nevada", 36.272, -115.010),
    "martinsville": ("Martinsville Speedway", "Ridgeway, Virginia", 36.634, -79.852), "michigan": ("Michigan International Speedway", "Brooklyn, Michigan", 42.066, -84.241),
    "midohio": ("Mid-Ohio Sports Car Course", "Lexington, Ohio", 40.690, -82.636), "newhampshire": ("New Hampshire Motor Speedway", "Loudon, New Hampshire", 43.363, -71.461),
    "phoenix": ("Phoenix Raceway", "Avondale, Arizona", 33.375, -112.311), "pocono": ("Pocono Raceway", "Long Pond, Pennsylvania", 41.055, -75.511),
    "richmond": ("Richmond Raceway", "Richmond, Virginia", 37.592, -77.419), "roadamerica": ("Road America", "Elkhart Lake, Wisconsin", 43.798, -87.990),
    "sonoma": ("Sonoma Raceway", "Sonoma, California", 38.161, -122.455), "talladega": ("Talladega Superspeedway", "Lincoln, Alabama", 33.567, -86.066),
    "texas": ("Texas Motor Speedway", "Fort Worth, Texas", 33.037, -97.281), "watkinsglen": ("Watkins Glen International", "Watkins Glen, New York", 42.337, -76.927),
}
WEATHER, WEATHER_NAME = "8_nh5_night", "Night (Heat 5)"          # original AC has no night: a weather with a black sky, whose "sun" is the light of the floodlights
WEATHER_FILES = {
    "weather.ini": """[CLOUDS]
COVER=0
CUTOFF=1
COLOR=0
WIDTH=6
HEIGHT=2.5
RADIUS=6
NUMBER=0
BASE_SPEED_MULT=0.0015

[FOG]
COLOR=0.02,0.03,0.06
BLEND=0.85
DISTANCE=3000

[LAUNCHER]
NAME=Night (Heat 5)
TEMPERATURE_COEFF=-0.5
""",
    "colorCurves.ini": """[HEADER]
VERSION=3
HDR_OFF_MULT=0.45
ANGLE_GAMMA=2.0

[HORIZON]
LOW=20,26,45,0.4
HIGH=20,26,45,0.4

[SKY]
LOW=5,8,20,0.3
HIGH=5,8,20,0.3

[SUN]
LOW=255,247,230,7.0
HIGH=255,247,230,7.0

[AMBIENT]
LOW=120,130,155,3.6
HIGH=120,130,155,3.6
"""}
MARK = "made_by_ac2nh5.txt"                          # in the installed folder: what we put there, so uninstall removes nothing else


def available():
    """the keys whose scene is in the game folder"""
    return [k for k in sorted(STOCK, key=lambda k: STOCK[k][0]) if os.path.isfile(scene(k))]


def scene(key):
    return os.path.join(paths.tracks(), key + ".sab")


def cache(key):
    return os.path.join(paths.cache_root(), "to_ac", key)


def folder(key):
    """the finished track folder"""
    return os.path.join(cache(key), "nh5_" + key)


def converted(key):
    return os.path.isfile(os.path.join(folder(key), "extension", "ext_config.ini"))      # the last file a build writes


def target(key):
    return os.path.join(paths.ac_tracks(), "nh5_" + key)


def installed(key):
    return os.path.isfile(os.path.join(target(key), MARK))


def _files(top):
    return sorted(os.path.relpath(os.path.join(r, n), top).replace(os.sep, "/") for r, _, ns in os.walk(top) for n in ns)


def _recorded(key):
    try:
        with open(os.path.join(target(key), MARK), encoding="utf-8") as f:
            return [x[2:] for x in f.read().splitlines() if x.startswith("I|")]
    except OSError:
        return []


def _remove(key, names):
    top = os.path.realpath(target(key))
    for n in names:
        p = os.path.realpath(os.path.join(top, n))
        if os.path.normcase(p).startswith(os.path.normcase(top + os.sep)) and os.path.isfile(p):
            os.remove(p)
    for r, _, _ in sorted(os.walk(top), reverse=True):
        if not os.listdir(r):
            os.rmdir(r)


def install(key):
    a, b = folder(key), target(key)
    if not converted(key):
        raise SystemExit("nothing to install: convert the track first")
    if not os.path.isdir(paths.ac_tracks()):
        raise SystemExit(f"Assetto Corsa's content/tracks folder not found ({paths.ac_tracks()}): set AC_DIR")
    if os.path.isdir(b) and os.listdir(b) and not installed(key):
        raise SystemExit(f"{b} is already there and not from this program - nothing copied")
    _weather_free(); names = _files(a); old = _recorded(key); os.makedirs(b, exist_ok=True)

    def record(ns):
        with open(os.path.join(b, MARK), "w", encoding="utf-8") as f:
            f.write("# Made by AC2NH5 from your own copy of NASCAR Heat 5. For personal use only: don't share this folder.\n" + "".join(f"I|{n}\n" for n in ns))

    record(sorted(set(names) | set(old)))            # first, so uninstall also cleans up after a failed copy
    for n in names:
        p = os.path.join(b, n); os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copyfile(os.path.join(a, n), p)
        if not filecmp.cmp(os.path.join(a, n), p, shallow=False):
            raise SystemExit(f"copy check failed: {n}")
    _remove(key, [n for n in old if n not in names]); record(names); install_weather()
    print(f"installed {len(names)} files in {b}")


def _weather():
    return os.path.join(os.path.dirname(os.path.normpath(paths.ac_tracks())), "weather", WEATHER)


def _weather_free():
    d = _weather()
    if os.path.isdir(d) and os.listdir(d) and not os.path.isfile(os.path.join(d, MARK)):
        raise SystemExit(f"{d} is already there and not from this program - nothing copied")
    return d


def install_weather():
    d = _weather_free()
    os.makedirs(d, exist_ok=True)
    for n, text in {MARK: "# Made by AC2NH5\n", **WEATHER_FILES}.items():
        with open(os.path.join(d, n), "w", newline="\r\n", encoding="utf-8") as f:
            f.write(text)


def uninstall_weather():
    """only when no converted track is left"""
    d, top = _weather(), paths.ac_tracks()
    if not os.path.isfile(os.path.join(d, MARK)) or any(os.path.isfile(os.path.join(top, x, MARK)) for x in os.listdir(top)):
        return
    for n in [*WEATHER_FILES, MARK]:
        if os.path.isfile(os.path.join(d, n)):
            os.remove(os.path.join(d, n))
    if not os.listdir(d):
        os.rmdir(d)


def uninstall(key):
    if not installed(key):
        raise SystemExit("not installed by this program")
    _remove(key, _recorded(key) + [MARK]); uninstall_weather(); print("uninstalled")


def show():
    ks = available()
    if not ks:
        raise SystemExit(f"no tracks found in {paths.tracks()}: set NH5_DIR to the game folder")
    for k in ks:
        print(f"{k:20}{STOCK[k][0]:36}{'converted' if converted(k) else '':12}{'installed' if installed(k) else ''}")
