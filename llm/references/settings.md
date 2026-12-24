# Settings (`<key>.json`)

`CLI new` writes this file. Delete a key to get its default. `~` works in paths.

## Always there

| Key | Meaning |
|---|---|
| `key` | short name, small letters and digits. Names the files, so don't change it after an install |
| `src`, `layout` | Assetto Corsa track folder; layout folder, or `""` |
| `cache` | work folder: `.pkl` work files, `<key>.sab`, `package/` |
| `package` | folder name of the result. The part before `_` is the track's id in the game |
| `name`, `short_name`, `full_name`, `location`, `length_mi` | texts in the menus. `short_name`: 20 characters at most |
| `events` | per series (`Cup`, `Xfinity17`, `Truck17`): race name, laps, stage ends `"25 50 0"` |
| `attendance`, `hours`, `skies` | crowd numbers; start hours and the sky for each (`"12 13 14 14.5 15"`, `"0 1 0 0 1"`) |
| `credits` | shown in the package's readme. Keep the track author's name in it |

## Field and pit stalls

| Key | Default | Meaning |
|---|---|---|
| `stalls` | the track's pit boxes, up to 40 | pit stalls. With more than the track has, the row is continued at both ends where there is ground, exit end first. If too few fit, all stalls are spread evenly along the row and no longer match painted boxes. `check` prints how many there are |
| `stalls_spread` | false | with fewer `stalls` than the track has boxes: spread them over the whole row. For boxes less than about 6.5 m apart (a stock car is 5.2 m long and has to drive out past the next car) |
| `max_cars` | - (40) | field size. Set it to the number of stalls when that's under 40, and delete it when there are 40 again. Needs H5 Track Extras |
| `top_gear` | - (1) | multiplies the top gear's ratio for every car. The donor's road course gearing hits the rev limiter at 188 mph (84 m/s), and holding it there breaks the engine. `0.85` moves that to 221 mph: use it at tracks with very long straights, with `ai_line` `{"top": 88}` so the AI is as fast. Needs H5 Track Extras 1.1 |
| `two_levels` | found by itself | `true` / `false`: the track drives under its own solid bridge (a figure of eight, an oval over a road course). The game takes the highest surface as the ground, so without it cars under the bridge are thrown into the air. `package` finds this and says so. Needs H5 Track Extras 1.1 and more than 3 m of clearance |
| `stall_shift_out` | 0 | moves every car this many metres away from the pit lane (negative: towards it) |
| `car_clear` | 3.0 | an added stall stays this far from walls |
| `car_gap` | 0.6 | the whole car stays this far from walls and drawn objects |
| `wagon_out`, `wagon_back` | 6.07, 4.0 | war wagon: metres out from its car, metres behind it. The game's pit stop camera is made for these defaults |
| `pit_barrier_out`, `pit_barrier_along` | off | `[from, to]` in metres: drops wall collision between the lane and boxes that lie behind a barrier. Hide the barrier's mesh with `skip_meshes` |
| `pit_banners` | true | sponsor banners on the pit wall |

## AI on pit road

| Key | Default | Meaning |
|---|---|---|
| `entry_lead` | 20 | the AI takes over this far before pit road is separated from the track |
| `pit_split`, `pit_split_max` | 2.0, 300 | the AI's pit lane starts where Assetto Corsa's pit line leaves the racing line by this many metres, at most this many metres earlier. Lower `pit_split` (1.5, 1.0) = earlier start |
| `pit_edge` | 3.8 | tarmac kept on both sides of the AI's pit lane |
| `pit_offset1` | found by the build | sideways place of the AI's driving lane on pit road, in metres: a higher value moves it away from the stalls. Leave it out unless the AI scrapes a wall |
| `pit_merge_in` | 1.5 | the AI rejoins this far inside the pit-side track edge. Raise it when cars touch the grass at the exit |

## AI pace and line

| Key | Default | Meaning |
|---|---|---|
| `lap` | Assetto Corsa's AI lap | target laps in seconds: `{"cup": 75.0, "xfinity": 77.0, "truck": 79.0}`. Missing ones: Cup x 1.025 and x 1.05 |
| `ai_pace` | 1.0 | multiplies all lap times, also computed ones. 0.96 is 4 % faster |
| `ai_line` | true without a pit lane file, else off | computes a racing line and speeds instead of using Assetto Corsa's. `true` or `{"margin": 2.1, "lat_g": 1.4, "brake_g": 1.25, "top": 80, "engine": 1.0}`. `margin`: metres from the car's middle to the tarmac's edge; `lat_g`: cornering grip; `top`: m/s; `engine`: factor for acceleration. `slow_margin` (off): a smaller margin within 120 m of corners slower than `slow_v` (30 m/s), so the line uses the kerbs at chicanes. `flat_gap` (0 = off): two slow points closer than this many metres (a chicane) get a steady speed between them instead of speeding up and braking again; that second braking makes an AI pack check up to a crawl (modern Monza: 80). At chicanes slower than `slow_v`, `chicane_f` (1.0) scales that speed and `chicane_lead` (0 m) makes the AI reach it that far before the first turn: AI cars can't brake hard and turn at once, arrive too fast, run wide and spin, and the pack piles into them (Monza: 0.95 and 30). Leave `slow_margin` off there: a line on the kerbs puts a car running beside another off the road. `wide_edges` `[[from_m, to_m, extra_m]]` (top level, not in `ai_line`): moves the track edges the game's AI keeps to out over kerbs and tarmac (not grass, not past walls) in that stretch, without moving the racing line, so a lap-1 pack can go through a chicane two wide (modern Monza: `[[870, 1020, 3.5]]`, road 9.5 -> 10-12 m). Lap metres count from the racing line's first point, as in the `extract` log's slow corners. `start_spread` (top level, 0.5-4): rows of the rolling start and restarts this many times further apart than a stock road course (writes slot `ai.ym_restart_intercar` = 7 x it; replaces the game's "AI Starting Grid Spread" option at that track). A 40-car field reaching a tight chicane two wide on lap 1 queues there; modern Monza: 2. Watch where the last row starts. `start_line` (top level): `"grid"` puts the game's start / finish just ahead of AC's pole spot (AC_START_0) instead of AC's timing line (AC_TIME_0), or a number = metres up the track from it. For tracks whose race start is further up the straight than the finish line (Monza: 310 m), so the rolling start goes green nearer the first corner. Laps, start and finish all move. Stock AI laps brake at 1.6-1.8 g: `brake_g` 1.6 shortens braking zones. Keys you leave out keep these values |
| `restart_m` | 70 % of the straight, 40-105 | where the leader goes green, in metres before the line |
| `lap_pairs_max` | 1249 | most points for the track's edges. Matters for laps over about 6 km |

With `ai_line`, don't also set `lap`: the computed lap already fits the line.

`curb_ramps`: `true` puts invisible ramps in front of curbs and road edges with vertical sides (steps of 3-35 cm), so they no longer shove or stop a car. Only for blocky curbs (street tracks such as 17 Mile Drive): where the curbs are already sloped, leave it off, because AI cars crossing a ramp side by side can flip (modern Monza). Or
`{"low_max": 0.35, "slope": 6, "run_max": 1.0}`. Needs `extract`. On in new settings files.

`track_limits`: `true` places Heat 5's own course penalty zones (the car is slowed to a stop for 2 s) 3.5 m past the surfaces Assetto Corsa marks as valid track, only where a short cut
saves 6 m or more and no wall blocks it. Running wide on the outside of a bend is free. `{"off": 5}` is more lenient, `{"save": 15}` keeps only bigger cuts. Needs `extract`. Off by default.

`ai_line` isn't always faster. The `extract` log says `AI line: ... lap 432.8 -> 328.0 s`: before and after. When a racing car drove Assetto Corsa's lap, the computed one can be
slower (Lime Rock Park: 50.7 -> 52.8 s). Then use it only to keep cars on the road, with `ai_pace` for the speed, or leave it off.

## New pit road (tracks without `ai/pit_lane.ai`)

If the track's `AC_PIT_n` boxes stand on a real pit road, that one is used and nothing is built. Setting `pit_site` forces a new one. Where fewer boxes fit than `stalls` asks for, the converter builds as many as fit and lowers `stalls` and `max_cars` in the track's settings (the log says so).

| Key | Default | Meaning |
|---|---|---|
| `pit_site` | found by the tool | `[start, length, "left" or "right"]`: metres along the AI lap. 40 stalls need about 620 m |

The start/finish line moves to the middle of the new pit road.

## Scenery

| Key | Meaning |
|---|---|
| `skip_files` | pattern (regular expression) for `.kn5` files to leave out: helicopters, blimps, crowds |
| `skip_meshes` | the same for single meshes |
| `logo`, `event_logo` | your own pictures, relative to the settings file. Without one, the track's name and each race's name are drawn as logos |
