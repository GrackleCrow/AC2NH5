# From a test report to a fix

Most rows come from real test drives. First run `CLI check CFG` and `CLI log CFG`: the log is from the last time the game ran, so read it before
the user starts the game again.

## It doesn't load right

| Report | Cause | Fix |
|---|---|---|
| Black screen, 1-3 FPS, no cars. Log: `pitlane lonidx seems to go in reverse` | the pit lane's lap position jumps back somewhere other than at the start/finish line, often because the line doesn't cross the pit lane | `check` shows it. The build stretches the line across the pit lane; if the pit lane is far off there, look at the map and move start/finish: `race["sf"]` in `ac_extract.py` |
| Black screen. Log: `mapping longitude to pit stall N fails` | stall N is 20 m or more from the AI's pit lane | fewer `stalls` (and `max_cars` to match), or a lower `stall_shift_out`. `check` already fails at 18 m |
| The track isn't in the menu | no loader, or the log has `skipped, no <file>` or `needs id, bundle and donor` | check that H5 Core or H5 Track Loader is installed, then `package` and `install` again |
| Crash or odd behaviour on a very long lap | the AI lap has more points than the game has room for | the build limits it. `check` shows the number |
| Crash when the field loads | more cars than stalls | `max_cars` = `stalls`, and H5 Track Extras installed. Its log line: `field cap: <track> 40 -> 35` |

These log lines are harmless: `Missing track image`, `LoadingScreens project is missing screenshot`, `CutSceneManager: Couldn't load prefab`.

## Spawning and pit stalls

| Report | Cause | Fix |
|---|---|---|
| The player starts at the back of pit road | the stalls are numbered from the pit entry | fixed in 0.1.1: build again. If `check` still fails, see `race["stalls"]` at the top of `ac_build.py` |
| The pace car stands on a car. Log: `fabricating pacecar stall` | no pace car stall, so the game puts it 10 m ahead of stall 0. That's normal and fine when stall 0 is at the exit with free road ahead | as above; else fewer `stalls`, or a pace car stall (`_pace` in `ac_build.py`) |
| Cars clip the wall or stand at an angle | added stalls next to a slanted wall, or Assetto Corsa's spots too close to it | fewer `stalls` (the track's own number) is the best fix; else `stall_shift_out` (negative = towards the lane), `car_clear`, `car_gap` |
| Cars stand on the pit lane's line | Assetto Corsa's spots are on it | `stall_shift_out` 1-2 |
| No war wagons | the stall has no banner, or there is no ground behind it | build log, line `war wagons`. Check `wagon_out` and `wagon_back` |
| War wagon in the pit stop camera's view | it isn't where the game expects it | back to `wagon_out` 6.07 and `wagon_back` 4.0 |
| Painted boxes don't match | they are often crew boxes behind a wall, not parking places | ask the user what they want before removing a barrier. A user who says "use the painted boxes" may still want the barrier |

## AI and pit road

| Report | Cause | Fix |
|---|---|---|
| The AI drives into the wall between pit road and track when leaving its stall | H5 Track Extras is missing or old, so `ai.pit_side` is not applied | the log must show `ai settings: <track>: pit_side -1 -> 1` or similar. If not, install the plugin's latest version |
| The AI overshoots pit entry under green and hits the wall | its pit lane starts too close to the first stall, so it arrives at full speed | lower `pit_split` or raise `pit_split_max` so it starts at the corner exit. Stock tracks have 124-330 m before the first stall |
| The game takes over the player's car on the track | the pit lane or its trigger begins on the racing surface | lower `entry_lead`. `check` tests the triggers; on the map no purple one except `WallExit1` may touch the track |
| Pit speed warning while passing on the track | a `PitEntryWarn` trigger reaches the track | same |
| Cars touch the grass after leaving the pits | they merge too close to the edge | raise `pit_merge_in`: 1.5, then 2.5 |
| Restarts begin before the last corner | the restart point is too far back | lower `restart_m` |

## AI on the track

| Report | Cause | Fix |
|---|---|---|
| The whole road drives and smokes like dirt | AC2NH5 0.2 and older cut surface names at a "-" (Spa, Nordschleife endurance) and took the road for grass. `check` in 0.2.1 warns when the racing line is not on tarmac | update to 0.2.1, run `CLI all CFG`, install again |
| `extract` ends with "need at least one array to concatenate", or finds no asphalt | the track names its physics meshes in small letters (`01road`); 0.2.1 and older only read capitals | update to 0.2.2 |
| Grass or sand is white or pale grey | the colour is only in the grass material's second picture (`txVariation`); 0.2.1 and older ignored it | update to 0.2.2, run `CLI all CFG`, install again |
| Penalty for a car that did not cut, or cutting is too cheap | the `track_limits` zones | `{"off": 5}` moves them further out, `{"save": 15}` keeps only bigger cuts, `false` turns them off; then `CLI all CFG` |
| The AI is slow everywhere | Assetto Corsa's AI lap was driven with a road car. `check` shows cornering far below 1.4 g (it warns under 1.1) | `"ai_line": true`, if the `extract` log shows a faster lap with it; else `ai_pace` |
| The AI is a little slow | - | `ai_pace` 0.96, or `lat_g` 1.5 with `ai_line`. More engine power doesn't make this AI faster: it follows its recorded lap |
| Two wheels off the road | the AI line is under 1.7 m from the edge, or the file claims more road than there is | `"ai_line": true` (margin 2.1). If it is on already, `{"margin": 2.3}`. A road under 5 m wide leaves no room |
| The AI slides off in fast corners | too fast for the grip there | lower `lat_g` or raise `ai_pace` |

To see where a car really drives, use the car trace of H5 Track Extras: put `<track id> <x> <z> <radius>` into `H5TrackLoader/car_trace.txt` in the game folder. After the
drive, `car_trace.csv` has every car inside that circle ten times a second. Delete the text file afterwards.

## Looks

| Report | Cause | Fix |
|---|---|---|
| Curbs shove the car sideways or stop it dead | the track's curbs are blocks with vertical sides | `"curb_ramps": true`, then `all` |
| Road or grass looks pale or white | layered materials: the main picture is only a grey base | handled by an averaged colour. For a material that still looks wrong, see `ML_GAIN` and `ml_tint` in `ac_build.py` |
| Black or hard patches on the ground | soft shade decals drawn as cut-outs | add their name to `skip_meshes` |
| The wrong track's logo | the track has none and none was drawn | set `logo`, then `package` |
| Low frame rate | too many triangles in view. 2.4 million still ran at 72 FPS on a handheld with 24 cars | leave out crowds and small objects with `skip_files` / `skip_meshes`. Laps over 7 km are cut into tiles already |
