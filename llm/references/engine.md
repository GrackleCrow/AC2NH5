# What the game's engine expects

Found by taking the game's behaviour apart and by failed tests. "Stock" means measured on the game's own road courses.

## Coordinates

Unity: left-handed, y up, metres. Assetto Corsa is right-handed, so everything is mirrored in x. To the right of a driving direction (dx, dz) is (dz, -dx).

## Race data in the scene

| Object | Contents | Rules |
|---|---|---|
| `Centerline` | pairs of left / right edge points round the lap | longest stock track 1,249 pairs; no hard limit found. Uneven spacing is fine (stock 1.2-54 m) |
| `PitLine1` | the same for the AI's pit lane, entry to exit | starts on the track, where the pit line leaves the racing line |
| `MGISFLine` | two points | must cross `Centerline` once and `PitLine1` once |
| `MGIPitStalls` | per stall 40 bytes: position, forward, order number, banner | order 0 is nearest the pit **exit**. Order 1000000 is the pace car's stall, 12-22 m ahead of stall 0 |
| `MGIGhostData` | one AI lap per series (0 Cup, 1 Xfinity, 2 Truck): position and speed per frame, lap time | 2,400 frames at most, and under 1,500 of them more than 2.5 m apart. The game checks neither |
| `WallEntry1`, `PitEntryWarn*`, `WallExit1` | trigger boxes | touching `WallEntry1` means "I'm pitting", `PitEntryWarn` gives the speed warning. Neither may reach the racing surface. `WallExit1` may |

**The black screen rule.** The physics walks along the pit lane and looks up the lap position of each point. It may drop back to 0 once, at the point just after the
start/finish line. Any other drop of more than 5 points stops the physics: no cars, 1-3 FPS.

**The 20 m rule.** Each stall must be less than 20 m from the AI's pit lane, or the physics stops in the same way.

**Without a pace car stall** the game puts the pace car 10 m ahead of stall 0.

## Pit road sizes that work

- A car is about 5.2 x 2.0 m. It stands 2.52 m from its stall point, towards the lane.
- Stalls 7-8 m apart, the stall point about 9.5 m from the lane's middle, the lane 7-8 m wide.
- 124-330 m from the start of the AI's pit lane to the first stall.
- War wagon: 6.07 m out from the car and 4.0 m behind it, with ground under it. Its place follows the stall's banner object.
- The AI's driving lane on pit road is one sideways value for the whole lane, counted from stall 0: stall 0 - 3.8 - 3.2 - `pit_offset1` metres. A stall 0
  that is out of line moves the whole field.
- `ai.pit_side` in `slot.txt` is 1 when the stalls are on the other side than at Road America, else -1.

## The AI

- It follows the ghost lap's line and speed, scaled by the difficulty. Its pace doesn't come from engine power.
- Stock ghost laps, Cup: 1.4-1.6 g in corners, 1.2-1.6 g braking, 0.7 / 0.65 / 0.5 / 0.3 g accelerating at 22 / 37 / 52 / 75 m/s, 75-82 m/s top speed. Xfinity laps
  take about 2.5 % longer, Truck laps 5 %.
- It doesn't hold its line exactly. On a narrow road keep the car's middle 2 m or more from the edge.
- Assetto Corsa's AI file may claim more road than there is (0.5 m on each side at one track). Measure the tarmac instead.

## Scenery

- Walls need collision on an active object. In Road America some parents are switched off, and collision under them does nothing.
- Collision needs both faces for tall thin walls.
- Heat 5's materials here are either solid or cut-out. Soft transparency isn't available.
- One mesh over a whole long lap is always drawn. Cut it into tiles, and hide small things far away.
- Every field and array in the game's files is written at a fixed place. The build copies Road America's objects and changes their data, and never makes an object from nothing.
