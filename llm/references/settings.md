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
| `max_cars` | - (40) | field size. Set it to the number of stalls when that's under 40, and delete it when there are 40 again. Needs H5 Track Extras |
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
| `ai_line` | true without a pit lane file, else off | computes a racing line and speeds instead of using Assetto Corsa's. `true` or `{"margin": 2.1, "lat_g": 1.4, "brake_g": 1.25, "top": 80, "engine": 1.0}`. `margin`: metres from the car's middle to the tarmac's edge; `lat_g`: cornering grip; `top`: m/s; `engine`: factor for acceleration. Keys you leave out keep these values |
| `restart_m` | 70 % of the straight, 40-105 | where the leader goes green, in metres before the line |
| `lap_pairs_max` | 1249 | most points for the track's edges. Matters for laps over about 6 km |

With `ai_line`, don't also set `lap`: the computed lap already fits the line.

`ai_line` isn't always faster. The `extract` log says `AI line: ... lap 432.8 -> 328.0 s`: before and after. When a racing car drove Assetto Corsa's lap, the computed one can be
slower (Lime Rock Park: 50.7 -> 52.8 s). Then use it only to keep cars on the road, with `ai_pace` for the speed, or leave it off.

## New pit road (tracks without `ai/pit_lane.ai`)

| Key | Default | Meaning |
|---|---|---|
| `pit_site` | found by the tool | `[start, length, "left" or "right"]`: metres along the AI lap. 40 stalls need about 620 m |

The start/finish line moves to the middle of the new pit road.

## Scenery

| Key | Meaning |
|---|---|
| `skip_files` | pattern (regular expression) for `.kn5` files to leave out: helicopters, blimps, crowds |
| `skip_meshes` | the same for single meshes |
| `logo`, `event_logo` | your own pictures, relative to the settings file. Without one, a logo is drawn from the name |
