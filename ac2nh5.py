"""AC2NH5 - converts an Assetto Corsa track into its own NASCAR Heat 5 track.

usage: python ac2nh5.py STEP tracks/<key>.json
  new FOLDER   (instead of a config) write tracks/<key>.json for an Assetto Corsa track folder; --layout NAME picks a layout;
               --from FILE takes the settings someone shared for the same track (see share)
  share        write <key>.ac2nh5.json: this track's settings to send to someone with the same AC track (share CONFIG [FILE])
  extract      AC models / AI lines / markers -> work files in the config's cache folder
  build        the Heat 5 scene <cache>/<key>.sab, on your game's own Road America (3-20 minutes and 8 GB of memory)
  package      <cache>/package/<package>: the track's files in game layout
  all          extract + build + package
  check        test the finished scene against the rules of the game's physics (nothing is started)
  map          a picture of pit road from above: <cache>/<key>_pits.png
  install      copy the package into the game (game closed)
  uninstall    remove those files again
  paths        (instead of a config) show which folders were found
  log          (instead of a config, or with one) the important lines of the game's last log
  version
"""
import os, sys, json, shutil, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths                                         # noqa: E402

VERSION = "0.2.1"
MEM = 12_000_000 * 1024                              # the build needs ~8 GB: stop it before the machine runs out (Linux)


def new(folder, layout=None):
    import ac_source
    found = ac_source.find_tracks(os.path.abspath(folder))
    if not found:
        sys.exit("no Assetto Corsa track there (needs .kn5 files and ai/fast_lane.ai)")
    lays = ac_source.layouts(found[0])
    pick = next((L for L in lays if L["layout"] == layout), None) if layout is not None else next((L for L in lays if L["ok"]), None)
    if not pick or not pick["ok"]:
        sys.exit("no such / no convertible layout. Layouts: " + "; ".join(f"{L['layout'] or '(main)'} {L['problems'] or 'ok'}" for L in lays))
    cfg = ac_source.default_config(found[0], pick["layout"], pick["ui"])
    if os.path.exists(ac_source.config_path(cfg["key"])):
        sys.exit(f"{ac_source.config_path(cfg['key'])} is already there")
    print(ac_source.save_config(cfg))


def inside(base, rel):
    """rel below base, or None (an install record is a text file: never delete outside the game)"""
    p = os.path.realpath(os.path.join(base, rel.replace("\\", "/")))
    return p if os.path.normcase(p).startswith(os.path.normcase(os.path.realpath(base) + os.sep)) else None


def recorded(rec):
    """the files an install record lists, with / between folders"""
    if not os.path.isfile(rec):
        return []
    with open(rec, encoding="utf-8") as f:
        return [line[2:].replace("\\", "/") for line in f.read().splitlines() if line.startswith("I|")]


def install(cfg, pkg):
    from ac_package import REL_TRACKS, sha
    game, key = paths.game(), cfg["key"]
    if not os.path.isdir(paths.tracks()):
        sys.exit(f"NASCAR Heat 5 not found ({game}): set NH5_DIR")
    files = os.path.join(pkg, "files")
    if not os.path.isfile(os.path.join(files, REL_TRACKS, key + ".sab")):
        sys.exit("nothing to install: run package first")
    if not any(os.path.isdir(os.path.join(game, d)) for d in ("H5TrackLoader", "H5Core")):
        print("WARNING: no H5 Core / H5 Track Loader found in the game folder - the track will not show up without one")
    rec = os.path.join(game, "H5TrackLoader", f"{key}_install.txt")
    rels = [os.path.relpath(os.path.join(r, n), files).replace(os.sep, "/") for r, _, ns in os.walk(files) for n in sorted(ns)]
    old = recorded(rec)
    for rel in rels:
        if rel not in old and os.path.lexists(os.path.join(game, rel)):
            sys.exit(f"{rel} is already in the game and not from AC2NH5 - nothing copied")
    gone = [r for r in old if r not in rels]                         # from an earlier version of this track
    os.makedirs(os.path.dirname(rec), exist_ok=True)

    def record(names):
        with open(rec, "w", encoding="utf-8", newline="\r\n") as f:
            f.write(f"# {cfg['name']} install record (AC2NH5). I = installed by the mod\n" + "".join("I|" + r.replace("/", "\\") + "\n" for r in names))

    record(rels + gone)                              # first, so uninstall also cleans up after a failed copy
    for rel in rels:
        a, b = os.path.join(files, rel), os.path.join(game, rel)
        os.makedirs(os.path.dirname(b), exist_ok=True); shutil.copyfile(a, b)
        if sha(a) != sha(b):
            sys.exit(f"copy check failed: {rel}")
    for rel in gone:
        p = inside(game, rel)
        if p and os.path.isfile(p):
            os.remove(p)
    record(rels)
    print(f"installed {len(rels)} files (record {rec})")


def uninstall(cfg):
    game = paths.game(); rec = os.path.join(game, "H5TrackLoader", f"{cfg['key']}_install.txt")
    if not os.path.isfile(rec):
        sys.exit("not installed (no install record)")
    for rel in recorded(rec):
        p = inside(game, rel)
        if p and os.path.isfile(p):
            os.remove(p)
            if os.path.basename(os.path.dirname(p)) == cfg["key"] + "_ui" and not os.listdir(os.path.dirname(p)):
                os.rmdir(os.path.dirname(p))
    os.remove(rec); print("uninstalled")


def main():
    if sys.argv[1:2] == ["--build-scene"]:           # the ready-to-run download has no separate ac_build.py to start
        sys.argv = sys.argv[1:]
        import ac_build                              # noqa: F401  (runs the build)
        return
    args = [a for a in sys.argv[1:] if a != "--group"]
    if args == ["paths"]:
        return paths.show()
    if args[:1] == ["version"]:
        return print("AC2NH5", VERSION)
    if args == ["log"]:
        import ac_check
        return ac_check.show_log()
    if len(args) < 2:
        print(__doc__); sys.exit(2)
    if not paths.WINDOWS:
        if "--group" in sys.argv:
            os.setsid()                              # the window's Stop button ends this process and its children together
        import resource
        hard = resource.getrlimit(resource.RLIMIT_AS)[1]
        resource.setrlimit(resource.RLIMIT_AS, (MEM if hard == resource.RLIM_INFINITY else min(MEM, hard), hard))
    step = args[0]
    opt = lambda k: args[args.index(k) + 1] if k in args[:-1] else None
    if step == "new":
        if opt("--from"):
            import ac_share
            return print(ac_share.make_config(opt("--from"), args[1], opt("--layout")))
        return new(args[1], opt("--layout"))
    import ac_package, ac_source
    try:
        cfg = ac_source.read_config(os.path.abspath(args[1]))
    except (OSError, ValueError) as e:
        sys.exit(f"config {args[1]}: {e}")
    pkg = os.path.join(cfg["cache"], "package", cfg["package"])
    if step == "share":
        import ac_share
        out = ac_share.export(cfg, args[2] if len(args) > 2 else None)
        return print(f"{out}\nsend this file: the other person runs  ac2nh5 new <their AC track folder> --from {os.path.basename(out)}")
    for s in ["extract", "build", "package"] if step == "all" else [step]:
        print(f"== {s} {cfg['key']}", flush=True)
        if s in ("build", "package") and not os.path.isfile(os.path.join(paths.tracks(), "roadamerica.sab")):
            sys.exit(f"NASCAR Heat 5's roadamerica.sab not found in {paths.tracks()}: set NH5_DIR to the game folder")
        if s in ("install", "uninstall") and paths.game_running():
            sys.exit("NASCAR Heat 5 is running - close it first")
        if s == "extract":
            if not os.path.isdir(cfg["src"]):
                sys.exit(f"the track folder is not there: {cfg['src']} (moved, or a drive that is not connected?)")
            import ac_extract
            ac_extract.run(cfg)
        elif s == "build":
            os.makedirs(cfg["cache"], exist_ok=True)
            tmp = os.path.join(cfg["cache"], "config.json")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f)
            if subprocess.run(paths.worker("ac_build.py", tmp)).returncode:
                sys.exit("build failed - see the lines above")
        elif s == "package":
            if not os.path.isfile(os.path.join(cfg["cache"], cfg["key"] + ".sab")):
                sys.exit("nothing to package: run build first")
            if os.path.isdir(pkg):
                shutil.rmtree(pkg)                   # our own build output only
            os.makedirs(pkg)
            ac_package.run(cfg, pkg)
        elif s in ("check", "map"):
            import ac_check
            sab = os.path.join(cfg["cache"], cfg["key"] + ".sab")
            if not os.path.isfile(sab):
                sys.exit("nothing to look at: run build first")
            if s == "map":
                ac_check.pit_map(sab, os.path.join(cfg["cache"], "coll.pkl"), os.path.join(cfg["cache"], cfg["key"] + "_pits.png"))
            elif ac_check.check(sab, cfg=cfg):
                sys.exit("do not install this build: see the FAIL lines")
        elif s == "log":
            import ac_check
            ac_check.show_log(cfg["key"])
        elif s == "install":
            install(cfg, pkg)
        elif s == "uninstall":
            uninstall(cfg)
        else:
            sys.exit(f"unknown step {s}")


if __name__ == "__main__":
    main()
