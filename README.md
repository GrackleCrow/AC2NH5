# AC2NH5

Converts an Assetto Corsa track into its own track for NASCAR Heat 5. Drop the track's folder or archive on the window, check the
settings, press **Convert**, then **Install**. No stock track is replaced.

It rebuilds the scenery, collision, racing line, pit road, pit stalls, start/finish line and track maps on top of Heat 5's own Road
America, which it reads from your installed copy of the game. This repository contains no game files and no tracks.

> **Converted tracks are for you.** The Assetto Corsa track belongs to its author, and the result also contains parts of NASCAR Heat 5.
> Don't share a converted track without permission.

## Status

Beta. Two tracks have been converted and driven in the game so far: Lime Rock Park and Brands Hatch Indy. Expect to adjust some
settings for a new track, mostly around pit road. It is developed and tested on Linux with the game running through
Proton. The code has Windows paths too, but **Windows has not been tested**.

## What you need

- NASCAR Heat 5 (PC, Steam)
- In the game: **H5 Core** or **H5 Track Loader**, and [H5 Track Extras](https://github.com/GrackleCrow/H5TrackExtras) from its releases page.
  Without Track Extras the AI drives into the pit wall, and the early builds included in some track packages can't prevent that.
  These are separate mods and are not included here.
- Python 3.10 or newer
- About 8 GB of free memory and 2 GB of disk space per track
- 7-Zip for archives other than `.zip`

## Set up

```bash
git clone https://github.com/GrackleCrow/AC2NH5
cd AC2NH5
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python paths.py
```

The last command shows which game and Assetto Corsa folders were found. If the game is somewhere else, set the `NH5_DIR` environment
variable or type the folder into the window. `AC_DIR` and `AC2NH5_CACHE` set the Assetto Corsa folder and the work folder. These variables
win over what the window saves.

On Windows, use `venv\Scripts\python` instead of `venv/bin/python`.

## Convert a track

```bash
venv/bin/python ac2nh5_gui.py
```

1. Drop a track folder or archive on the window, or double-click a track from your Assetto Corsa install.
2. Pick the layout and check the names, pit stalls, laps and lap times. The defaults come from the track's own `ui_track.json`.
3. Press **Convert**. It takes about 15–20 minutes, with a live log.
4. Close the game and press **Install in NH5**. **Uninstall** removes the files again.

The same from the command line:

```bash
venv/bin/python ac2nh5.py new ~/ac-tracks/my_track       # writes tracks/<key>.json; --layout NAME picks a layout
venv/bin/python ac2nh5.py all tracks/<key>.json          # extract + build + package
venv/bin/python ac2nh5.py install tracks/<key>.json      # game closed
venv/bin/python ac2nh5.py uninstall tracks/<key>.json
```

## What the Assetto Corsa track needs

- Readable `.kn5` files. Encrypted ones are skipped; this tool never decrypts anything.
- `ai/fast_lane.ai` and `ai/pit_lane.ai` for the layout
- `AC_PIT_n` markers for the pit stalls. `AC_TIME_0_L` / `AC_TIME_0_R` are used for start/finish when present.
- Physics meshes with Assetto Corsa's usual names (`1ROAD`, `1KERB`, `1GRASS`, `1WALL`, …)

## Settings

See [example-config.json](example-config.json). `ac2nh5.py new` or the window writes this file for you. These optional keys help with a difficult track:

| Key | Default | What it does |
|---|---|---|
| `lap` | AC's AI lap | target lap in seconds for `cup`, `xfinity`, `truck` (practice goal and AI speed) |
| `ai_pace` | 1.0 | multiplies those lap times; 0.96 makes the AI 4 % faster |
| `stalls`, `max_cars` | the track's pit boxes, up to 40 | pit stalls, and the field size for a track with fewer than 40 |
| `restart_m` | 70 % of the straight, 40–105 | where the leader goes green, in metres before the line |
| `pit_edge` | 3.8 | metres of tarmac kept on each side of the pit lane's middle |
| `pit_merge_in` | 1.5 | how far from the pit-side track edge the AI rejoins; raise it if cars run on the grass |
| `entry_lead` | 20 | how far before pit road the AI takes over |
| `car_clear` | 3.0 | distance in metres between an added stall and the nearest wall |
| `stall_shift_out`, `pit_barrier_out`, `pit_barrier_along` | off | move the stalls into boxes behind a barrier and drop the barrier's collision |
| `wagon_out`, `wagon_back` | 6.07, 4.0 | where the war wagon stands relative to its stall |
| `skip_files`, `skip_meshes` | see the example | patterns for models to leave out, such as helicopters and crowds |
| `logo`, `event_logo` | the track's own | picture files, relative to `tracks/`. Without a logo, one is drawn from the name |

## How it works

| File | Job |
|---|---|
| `ac_source.py` | finds the track in a folder or archive, writes its config |
| `ac_extract.py`, `kn5x.py` | reads the models, AI lines and markers |
| `ac_build.py`, `unity_write.py`, `dds_tex.py` | builds the Heat 5 scene (`.sab`) |
| `ac_package.py` | maps, track outline, pictures and `slot.txt` |
| `ac2nh5.py`, `ac2nh5_gui.py`, `paths.py` | commands, window, finding the game |

Assetto Corsa is right-handed and Unity is left-handed, so everything is mirrored in x. The comments in `ac_build.py` explain the rules
Heat 5 has for pit lanes, stalls and start/finish lines. Breaking one usually gives a black screen with no cars.

## Known limits

- The donor is always Road America: its sky, sounds and TV cameras stay. Ovals are untested.
- Layered road materials become one texture with an averaged colour.
- Custom Shaders Patch extras (lights, rain, grass effects, animations) don't carry over.

## Credits and licence

By GrackleCrow, under the [MIT licence](LICENSE). It covers this code only, not the tracks you convert or anything from the games.
Built on [UnityPy](https://github.com/K0lb3/UnityPy), [etcpak](https://github.com/K0lb3/etcpak),
[texture2ddecoder](https://github.com/K0lb3/texture2ddecoder), NumPy, Pillow and Qt for Python (LGPLv3). They are installed separately
and keep their own licences.

This is a fan project. It isn't affiliated with or endorsed by NASCAR, the makers of NASCAR Heat 5, or Kunos Simulazioni.
