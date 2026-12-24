# AC2NH5

Converts an Assetto Corsa track into its own track for NASCAR Heat 5. Drop the track's folder or archive on the window, check the
settings, press **Convert**, then **Install**. No stock track is replaced.

It rebuilds the scenery, collision, racing line, pit road, pit stalls, start/finish line and track maps on top of Heat 5's own Road
America, which it reads from your installed copy of the game. This repository contains no game files and no tracks.

Since 0.3 it also works the other way: it turns NASCAR Heat 5's own tracks into Assetto Corsa tracks, for day and night races. See
[Heat 5 tracks in Assetto Corsa](#heat-5-tracks-in-assetto-corsa).

> **Converted tracks are for you.** The Assetto Corsa track belongs to its author, and the result also contains parts of NASCAR Heat 5.
> Don't share a converted track without permission.

## Status

Beta. Three tracks have been converted and driven in the game so far: [Lime Rock Park](https://www.assettoworld.com/track/lime-rock-park-full-circuit)
by Reboot Team, Brands Hatch Indy, which comes with Assetto Corsa, and [17 Mile Drive](https://www.assettoworld.com/track/17-mile-drive-loop) by
StreetLap, a 14 km public road without a pit road. Expect to adjust some settings for a new track, mostly around pit road. It is developed and tested on Linux
with the game running through Proton. The Windows version has been tested under Wine, but **not yet on a real Windows PC**.

## What you need

- NASCAR Heat 5 (PC, Steam)
- In the game: **H5 Core** or **H5 Track Loader**, and [H5 Track Extras](https://github.com/GrackleCrow/H5TrackExtras) from its releases page.
  Without Track Extras the AI drives into the pit wall, and the early builds included in some track packages can't prevent that.
  Tracks that use `top_gear` or `two_levels` need Track Extras 1.1 or newer.
  These are separate mods and are not included here. Get H5 Core from the [NASCAR Heat Modding Discord](https://discord.gg/nascar-heat-5-modding-1543811899009794070).
- Python 3.10 or newer, only if you run it from source
- About 8 GB of free memory and 2 GB of disk space per track
- 7-Zip for archives other than `.zip`

## Download and run

1. Get the latest file from the [releases page](https://github.com/GrackleCrow/AC2NH5/releases): `AC2NH5-Windows.zip` or `AC2NH5-Linux.tar.gz`.
2. Unpack it. Keep the files together in their folder.
3. Start `AC2NH5.exe` on Windows or `AC2NH5` on Linux.

You don't need Python for this. The Windows file isn't signed, so Windows may show a warning the first time.

### With an AI assistant

`AC2NH5-LLM-Windows.zip` and `AC2NH5-LLM-Linux.tar.gz` are for an AI assistant that can run commands on your computer, such as Claude Code. They contain the
command line version, its source code, and a skill with everything we learned from converting and test-driving tracks: the workflow, all settings, the
rules of the game's engine, and which fix belongs to which problem. Unpack the `ac2nh5` folder into `~/.claude/skills/`, or tell your assistant to read
its `SKILL.md`. You still do the test drives: the assistant can't see the game.

## Settings folder and commands

Your track settings are kept in `%APPDATA%\AC2NH5\tracks` on Windows and `~/.local/share/ac2nh5/tracks` on Linux. `ac2nh5-cli` in the same
folder takes the commands shown further down, for example `ac2nh5-cli paths`.

## Run from source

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

Start the window: `AC2NH5` from the download, or `venv/bin/python ac2nh5_gui.py` from source.

1. Drop a track folder or archive on the window, or double-click a track from your Assetto Corsa install.
2. Pick the layout and check the names, pit stalls, laps and lap times. The defaults come from the track's own `ui_track.json`.
3. Press **Convert**. It takes about 15–20 minutes, with a live log.
4. Close the game and press **Install in NH5**. **Uninstall** removes the files again.

The same from the command line (with the download, use `ac2nh5-cli` instead of `venv/bin/python ac2nh5.py`):

```bash
venv/bin/python ac2nh5.py new ~/ac-tracks/my_track       # writes tracks/<key>.json; --layout NAME picks a layout
venv/bin/python ac2nh5.py all tracks/<key>.json          # extract + build + package
venv/bin/python ac2nh5.py check tracks/<key>.json        # tests the result against the rules of the game's physics
venv/bin/python ac2nh5.py map tracks/<key>.json          # draws pit road from above
venv/bin/python ac2nh5.py install tracks/<key>.json      # game closed
venv/bin/python ac2nh5.py uninstall tracks/<key>.json
venv/bin/python ac2nh5.py log                            # the important lines of the game's last log
```

### Share settings for a track

When you've tuned a track (AI line, pit road, gearing, names, logo), others with the same Assetto Corsa track can use your settings
and get a track that drives the same. AC2NH5 never shares the converted track itself: each person converts their own copy.

- **Share:** select the converted track and press **Share settings…**, or run `ac2nh5.py share tracks/<key>.json`. That writes
  `<key>.ac2nh5.json`: every setting, the logo pictures, and a fingerprint of your copy of the track. No folders from your computer are in it.
- **Use:** open your copy of the track, then press **Use shared settings…** (or drop the `.ac2nh5.json` file on the window), then
  **Convert**. From the command line: `ac2nh5.py new ~/ac-tracks/my_track --from <key>.ac2nh5.json`.
- If your copy is another version of the track (a different AI line or different models), you get a warning: the settings still
  load, but a pit road or AI line tuned for one version may not fit another, so run `check` and test it.
- A settings file from someone else is treated as untrusted: only known settings with plain values are used, and pictures only as
  real PNG / JPEG files.


## What the Assetto Corsa track needs

- Readable `.kn5` files. Encrypted ones are skipped; this tool never decrypts anything.
- `ai/fast_lane.ai` for the layout
- `ai/pit_lane.ai` and `AC_PIT_n` markers for the pit stalls. Without a pit lane file, the pit lane is worked out from the pit boxes, the tarmac and the walls. If the track has no pit road at all, one is built beside a straight, with fewer stalls where there isn't room for 40.
- `AC_TIME_0_L` / `AC_TIME_0_R` are used for start/finish when present.
- Physics meshes with Assetto Corsa's usual names (`1ROAD`, `1KERB`, `1GRASS`, `1WALL`, …), in capital or small letters

## Heat 5 tracks in Assetto Corsa

Open the **Heat 5 → Assetto Corsa** tab, pick a track, press **Convert**, then **Install in Assetto Corsa** (Assetto Corsa closed). A track takes about 3 minutes and up to 350 MB. The 30 paved
tracks that come with NASCAR Heat 5 can be converted. The dirt tracks and tracks added by mods can't. You need both games, but none of the Heat 5 mods listed above.

You get the scenery, collision, painted pit boxes, AI racing line and speeds, pit lane, starting grid, timing, map and TV cameras.

**Night races:** each track has a **Day** and a **Night** layout. For a night race pick the Night layout **and** the weather **Night (Heat 5)**, which is installed with
the track. In the Night layout the track's lamps and signs shine. It is made for the original Assetto Corsa, without the Custom Shaders Patch. For players who have the patch, the
track also contains floodlights that should switch on after dark. Night races have **not been driven yet**, with or without the patch.

From the command line (`ac2nh5-cli` in the download):

```bash
venv/bin/python ac2nh5.py to-ac list                     # the tracks, and which are converted or installed
venv/bin/python ac2nh5.py to-ac talladega --install      # convert and install (Assetto Corsa closed)
venv/bin/python ac2nh5.py to-ac uninstall talladega
```

Only Talladega has been driven in Assetto Corsa so far, in an earlier version by day. The others pass automatic checks: no walls or holes on the AI's lines, every pit box on pit road, start/finish crossed once.

## Settings

See [example-config.json](example-config.json). `ac2nh5.py new` or the window writes this file for you. These optional keys help with a difficult track:

| Key | Default | What it does |
|---|---|---|
| `lap` | AC's AI lap | target lap in seconds for `cup`, `xfinity`, `truck` (practice goal and AI speed) |
| `ai_pace` | 1.0 | multiplies those lap times; 0.96 makes the AI 4 % faster |
| `ai_line` | on without a pit lane file | computes the AI's racing line and speeds, for tracks whose AI lap is slow or too close to the edge. `true`, or `{"margin": 2.1, "lat_g": 1.4}` |
| `track_limits` | off | "Track limits" in the window: puts Heat 5's own course penalty where cutting the course saves distance, read from the surfaces Assetto Corsa counts as valid track. Running wide is free. `true`, or `{"off": 3.5, "save": 6}` (metres past the track; distance a cut must save) |
| `pit_site` | found by itself | where to build a missing pit road: `[start, length, "left"]` in metres along the lap |
| `stalls`, `max_cars` | the track's pit boxes, up to 40 | pit stalls, and the field size for a track with fewer than 40 |
| `restart_m` | 70 % of the straight, 40–105 | where the leader goes green, in metres before the line |
| `pit_edge` | 3.8 | metres of tarmac kept on each side of the pit lane's middle |
| `pit_merge_in` | 1.5 | how far from the pit-side track edge the AI rejoins; raise it if cars run on the grass |
| `entry_lead` | 20 | how far before pit road the AI takes over |
| `car_clear` | 3.0 | distance in metres between an added stall and the nearest wall |
| `stall_shift_out`, `pit_barrier_out`, `pit_barrier_along` | off | move the stalls into boxes behind a barrier and drop the barrier's collision |
| `wagon_out`, `wagon_back` | 6.07, 4.0 | where the war wagon stands relative to its stall |
| `skip_files`, `skip_meshes` | see the example | patterns for models to leave out, such as helicopters and crowds |
| `logo`, `event_logo` | the track's own | picture files, relative to `tracks/`. Without a logo, the track's name and each race's name are drawn as logos |

## How it works

| File | Job |
|---|---|
| `ac_source.py` | finds the track in a folder or archive, writes its config |
| `ac_extract.py`, `kn5x.py` | reads the models, AI lines and markers |
| `ac_pit.py`, `ac_pitline.py`, `ac_line.py` | builds a missing pit road, finds the pit lane of a pit road without an AI file, computes an AI line |
| `ac_limits.py` | track limits: where the course penalty zones go |
| `ac_check.py` | checks, pit road map, game log |
| `ac_build.py`, `unity_write.py`, `dds_tex.py` | builds the Heat 5 scene (`.sab`) |
| `ac_package.py` | maps, track outline, pictures and `slot.txt` |
| `nh5_tracks.py`, `nh5_extract.py`, `nh5_build.py`, `nh5_check.py`, `kn5w.py` | Heat 5 to Assetto Corsa: track list and install, reading the scene, building the track, checks, the `.kn5` writer |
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
[texture2ddecoder](https://github.com/K0lb3/texture2ddecoder), NumPy, SciPy, Pillow and Qt for Python (LGPLv3). They are installed separately
and keep their own licences.

This is a fan project. It isn't affiliated with or endorsed by NASCAR, the makers of NASCAR Heat 5, or Kunos Simulazioni.
