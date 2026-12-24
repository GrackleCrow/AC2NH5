"""AC2NH5: where the game, Assetto Corsa and the work folders are. Everything is found by itself; override with environment variables
NH5_DIR / AC_DIR / AC2NH5_CACHE, or in the settings file (python paths.py shows it; keys nh5_dir, ac_tracks, cache)."""
import os, re, sys, json, shutil, subprocess

WINDOWS = os.name == "nt"
FROZEN = getattr(sys, "frozen", False)               # the ready-to-run download (PyInstaller), not the source
HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
SETTINGS = os.path.join(os.environ.get("APPDATA", HOME), "AC2NH5", "settings.json") if WINDOWS else os.path.join(HOME, ".config", "ac2nh5.json")

# track configs: next to the source, or in the user's folders for the ready-to-run download (a new version keeps them)
TRACKS_CFG = (os.path.join(HERE, "tracks") if not FROZEN else
              os.path.join(os.path.dirname(SETTINGS), "tracks") if WINDOWS else os.path.join(HOME, ".local", "share", "ac2nh5", "tracks"))


WORKERS = {"ac_build.py": "--build-scene", "nh5_build.py": "--build-to-ac", "nh5_check.py": "--check-to-ac"}      # scripts the ready-to-run download starts through ac2nh5-cli


def worker(script, *args):
    """the command that runs ac2nh5.py or one of WORKERS in its own process"""
    if FROZEN:
        exe = os.path.join(os.path.dirname(sys.executable), "ac2nh5-cli" + (".exe" if WINDOWS else ""))
        return [exe, *([WORKERS[script]] if script in WORKERS else []), *args]
    return [sys.executable, "-I", "-u", "-X", "utf8", os.path.join(HERE, script), *args]


def settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(d):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)


def run(cmd):
    """run a helper program without a console window; its output as text"""
    env = dict(os.environ)
    if FROZEN and not WINDOWS:                       # system programs need the system's libraries, not the download's
        env.pop("LD_LIBRARY_PATH", None)
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
    return subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                          creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)


def steam_libraries():
    roots = ([r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"] if WINDOWS else
             [os.path.join(HOME, ".local/share/Steam"), os.path.join(HOME, ".steam/steam"),
              os.path.join(HOME, ".var/app/com.valvesoftware.Steam/.local/share/Steam")])
    out = []
    for r in roots:
        vdf = os.path.join(r, "steamapps", "libraryfolders.vdf")
        found = [r]
        if os.path.isfile(vdf):
            with open(vdf, encoding="utf-8", errors="replace") as f:
                found += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
        for p in found:
            if p not in out and os.path.isdir(os.path.join(p, "steamapps")):
                out.append(p)
    return out


def _steam_game(folder):
    for lib in steam_libraries():
        p = os.path.join(lib, "steamapps", "common", folder)
        if os.path.isdir(p):
            return p
    return None


def game():
    """the NASCAR Heat 5 folder (a path that does not exist when it was not found)"""
    return os.environ.get("NH5_DIR") or settings().get("nh5_dir") or _steam_game("NASCAR Heat 5") or os.path.join(HOME, "NASCAR Heat 5 not found")


def tracks():
    return os.path.join(game(), "NASCARHeat5_Data", "StreamingAssets", "PC", "AssetBundles", "Tracks")


def ac_tracks():
    if os.environ.get("AC_DIR"):
        return os.path.join(os.environ["AC_DIR"], "content", "tracks")
    return settings().get("ac_tracks") or os.path.join(_steam_game("assettocorsa") or os.path.join(HOME, "assettocorsa"), "content", "tracks")


def cache_root():
    return os.path.expanduser(os.environ.get("AC2NH5_CACHE") or settings().get("cache") or
            (os.path.join(os.environ.get("LOCALAPPDATA", HOME), "AC2NH5") if WINDOWS else os.path.join(HOME, ".cache", "ac2nh5")))


def cache(key):
    return os.path.join(cache_root(), key)


def seven_zip():
    return shutil.which("7z") or shutil.which("7za") or next((p for p in (r"C:\Program Files\7-Zip\7z.exe",) if WINDOWS and os.path.isfile(p)), None)


def _running(*exes):
    if WINDOWS:
        return any(e.lower() in run(["tasklist", "/FI", f"IMAGENAME eq {e}"]).stdout.lower() for e in exes)
    for pid in filter(str.isdigit, os.listdir("/proc")) if os.path.isdir("/proc") else ():
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                if any(a.endswith(tuple(e.encode() for e in exes)) for a in f.read().split(b"\0")):
                    return True
        except OSError:
            pass
    return False


def game_running():
    return _running("NASCARHeat5.exe")


def ac_running():
    return _running("acs.exe", "acs_x86.exe", "AssettoCorsa.exe")


def show():
    print(f"settings file : {SETTINGS}{'' if os.path.exists(SETTINGS) else ' (not there: defaults)'}\n"
          f"NASCAR Heat 5 : {game()}\n  donor track : {'found' if os.path.isfile(os.path.join(tracks(), 'roadamerica.sab')) else 'MISSING roadamerica.sab'}\n"
          f"AC tracks     : {ac_tracks()}{'' if os.path.isdir(ac_tracks()) else ' (not found)'}\n"
          f"work folder   : {cache_root()}\ntrack configs : {TRACKS_CFG}\n7-Zip         : {seven_zip() or 'not found (only .zip archives and folders work)'}\npython        : {sys.version.split()[0]}")


if __name__ == "__main__":
    show()
