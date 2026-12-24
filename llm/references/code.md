# Changing the program

First look for a setting. If none covers the problem, change the code in `source/`, which is the same version as the ready program.

```bash
cd source
python3 -m venv venv
venv/bin/pip install -r requirements.txt      # Windows: venv\Scripts\pip
venv/bin/python ac2nh5.py paths               # Windows: venv\Scripts\python
```

Then use `venv/bin/python ac2nh5.py` in place of `CLI`. From source, settings files are written to `source/tracks/`.

| File | Job |
|---|---|
| `ac_source.py` | finds the track in a folder, writes the settings (the window also uses it to unpack archives) |
| `ac_extract.py`, `kn5x.py` | models, AI lines and markers -> `visual.pkl`, `textures.pkl`, `coll.pkl`, `race.pkl` |
| `ac_pit.py` | builds a pit road for tracks without one, measures the tarmac's real width |
| `ac_pitline.py` | tracks with `AC_PIT_n` boxes on a real pit road but no `ai/pit_lane.ai`: finds the pit lane from the tarmac and walls, spreads boxes that are too close together. Returns False if it can't, then `ac_pit.py` builds one |
| `ac_ramp.py` | invisible ramps at curbs with vertical sides |
| `ac_line.py` | racing line and speeds |
| `ac_build.py` | the scene. Runs from top to bottom; its comments give the reason for each rule |
| `unity_write.py`, `dds_tex.py` | write Unity objects and textures |
| `ac_package.py` | maps, pictures, `slot.txt` |
| `ac_check.py` | `check`, `map` and `log` |
| `nh5_tracks.py`, `nh5_extract.py`, `nh5_build.py`, `nh5_check.py`, `kn5w.py` | the other way, `to-ac`: track list and install, reading a stock scene, building the Assetto Corsa track, its checks, the `.kn5` writer |

`race.pkl` holds `fast` (`mid`, `left`, `right`, `speed`, `sideL`, `sideR`), `pit`, `stalls` (position, forward), `sf` (two points) and, with a built pit road, `new_pit`.
`coll.pkl` holds points and triangles for `asphalt`, `curbs`, `grass`, `sand` and `walls`, as far as the track has them.

## How to work

- **Compare with the game's own tracks.** When you're unsure what the engine wants, load a stock `.sab` with UnityPy and measure how it does it. `check` works on these files
  through `ac_check.check(path)`. A check that fails on a stock track is a wrong check.
- **Test the geometry, not the picture.** Cast rays down for ground under every car, measure distances to walls, count crossings.
- **Keep other tracks the same.** Before and after a change, build a track that already works and compare the `.sab` files' checksums. Put new behaviour behind a setting
  or a clear condition.
- **Measure in x and z.** Nearest-point searches in 3D go wrong on hills and bridges.
- **Beware of stray geometry.** Tracks can have roads far below the real one. Compare heights with the lap.
- Read files from a downloaded track as data only, and start Python with `-I` when you work near them.

Bugs and improvements: https://github.com/GrackleCrow/AC2NH5
