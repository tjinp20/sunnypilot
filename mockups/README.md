# UI mockups

Design explorations for the comma four interface (536x240). These are not part of
the running software: each variant subclasses the real widgets and is rendered
through the real UI code, but with sample data.

## Home screen

- `home/variants.py`: the three options (Clock, Dashboard, Greeting)
- `home/render.py`: renders one option to a PNG
- `home/sheet.py`: stacks the stills into `home/out/home-screen-options.png`

Render one option, from the repo root with the venv active:

    python mockups/home/render.py clock mockups/home/out/clock.png

Open one in a window instead:

    WINDOWED=1 python mockups/home/render.py clock

### The welcome home screen, as built

Option 3 (Greeting) is now the real home screen:
`openpilot/selfdrive/ui/sunnypilot/mici/layouts/home_welcome.py`. It greets you, names the car
the device last detected, and says in one line whether anything needs a look:

- green, "Ready to drive": a car is known, no offroad alerts, always offroad is off
- amber, "2 things need a look": offroad alerts are waiting. A tap on the line opens them
- amber, "Always offroad is on": sunnypilot will not start with the car
- grey, "Start your car to set up": the device has not detected a car yet

The status icons, the alerts pill, the taps and the wake animation are the stock ones. The
version and branch are no longer on the home screen. They are still under settings, software.

Behind it is the road from the loading screen, under the sky as it is outside: dawn, day, sunset,
dusk or night, from the height of the sun where the device last was. That follows the seasons.

The device keeps no time zone, so the greeting goes by the longitude of its last GPS position
(morning from 4, afternoon from 12, evening from 5). That can be an hour off around those times.
With no position, or before the clock is set, it says "Welcome back" under an evening sky.

The names starting with `welcome` photograph the real screen, not a mockup, and `sheet.py`
stacks them into `home/out/welcome-built.png`:

    python mockups/home/render.py welcome mockups/home/out/welcome.png
    python mockups/home/render.py welcome-attention mockups/home/out/welcome-attention.png

## Driving screen

- `driving/screens.py`: today's screen and the three options (Speed, Night, Status strip)
- `driving/scene.py`: the sample drive (messages the real widgets read) and the painted road
- `driving/render.py`: renders every screen into `driving/out/` in one run
- `driving/sheet.py`: stacks the stills into `driving/out/driving-screen-options.png`

The lane lines, path, steering bar, confidence dot, driver monitoring icon, and side
panel icons are the real widgets. There is no camera footage on a Mac, so the road is
a drawing, projected with the UI's own camera math so it lines up with the real overlays.
Two sample cars are included because they behave differently: a Corolla, where
sunnypilot controls steering and speed, and a CR-V Hybrid, where it steers and Honda's
own cruise keeps the speed.

    python mockups/driving/render.py
    python mockups/driving/sheet.py

### The status strip, as built

Option 3 is now part of the real driving screen
(`openpilot/selfdrive/ui/sunnypilot/mici/onroad/status_strip.py`, wired into
`openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py`). The screens named
`real...` in `driving/screens.py` are that real screen, not a mockup, in the
situations that change it: engaged, not engaged, overriding, steering only,
alerts, navigation, and metric units. `driving/sheet.py` stacks them into
`driving/out/status-strip-built.png`.

Render only some screens by naming them:

    python mockups/driving/render.py real real-crv real-alert

The strip is on by default. The "status strip" switch at the end of the "my car" page
(the `StatusStrip` setting) turns it off and brings back the stock side panel, and the
stills here are taken through that same switch. While an alert shows, the screen goes back
to the stock layout on its own, so alerts look exactly as they do without the strip.

## "My car" settings page

The comma four menu has a "my car" page (`openpilot/selfdrive/ui/sunnypilot/mici/layouts/my_car.py`,
with its rules in `my_car_rules.py`). It names the detected car, says what sunnypilot
controls in it, and offers only the driving settings that apply to that car. The last
four cards are there for every car: "quiet mode", "soft sounds", the "status strip"
switch for the driving screen, and "looks", which opens a page with the switches for the
engage glow, the car looks, the drive recap and the night road screensaver.

Quiet mode is sunnypilot's own setting (`QuietMode`), which the comma four menu did not
show. It mutes the engage, disengage and refuse chimes, one time prompts, and the first
"pay attention" chime. Every warning that repeats until you act still plays, and the
driver monitoring timings are not changed.

### Driving options

Three cards on the page open a sub-page each (`my_car_driving.py`, rules in
`my_car_driving_rules.py`). Every setting on them is sunnypilot's own and was already
in the big screen menu. The comma four menu just had no switch for it. Each one follows
the big screen's rule for when it shows and when it can be changed, or a stricter one.

- "mads options", right after "mads": what steering does when you brake (remain active,
  pause, disengage), whether cruise and steering engage together, and whether the main
  cruise button turns MADS on and off. Car off and MADS on, as on the big screen.
- "lane change": auto lane change (off, nudge, nudgeless, or a wait of 0.5 to 3 s), "road
  edge", and "pause on blinker" with its speed. A car that reports blind spots also gets
  "blind spot wait". Going from a nudge to a mode that needs none asks for a slide first,
  and the mode cannot be changed while engaged. Those two are stricter than the big screen.
- "cruise steps": how much a short and a long press of the speed buttons change the set
  speed. Only where sunnypilot owns the set speed: on the CR-V once ICBM is on. Not on
  the Corolla, whose own cruise computer keeps the speed.

Left out on purpose: the speed limit modes, neural network steering, and map based
smart cruise.

- `settings/render.py`: photographs the real page for a Corolla and a CR-V Hybrid, parked,
  driving, and with each slide to confirm open, into `settings/out/` (one `sheet-...png` per
  scene). Scenes such as `mads-options`, `lane-change`, `lane-change-modes` and
  `crv-icbm-cruise-steps` open the sub-pages the same way a tap does.

    python mockups/settings/render.py
    python mockups/settings/render.py corolla crv

## Loading screen

The screen shown while openpilot starts. The sunrise was picked and is the real one now:
`openpilot/system/ui/sunnypilot/widgets/sunrise_spinner.py`, started by `openpilot/system/ui/spinner.py`. The light
spreading along the horizon is the real progress. The sky also brightens with time, because on a normal start the
progress sits at 0 for most of the few seconds this is up. The bigger devices keep the stock spinner, and so does the
comma four if the sunrise ever fails to draw. In December it snows, as long as the clock is set.

`loading/screens.py` keeps the two directions that were not picked, `gauge` and `trails`.

    WINDOWED=1 python mockups/loading/render.py sunrise

The comma logo shown for the first couple of seconds belongs to the system image, not to this repo.

## Seven ideas in the same style, as built

All seven are part of the fork now. They share one road, `openpilot/system/ui/sunnypilot/widgets/road_scene.py`.

1. Drive recap and
2. sunset goodbye, when you park: `openpilot/selfdrive/ui/sunnypilot/mici/layouts/drive_goodbye.py`. The numbers come from
   `openpilot/sunnypilot/selfdrive/ui/drive_tracker.py`, which adds up the drive while it happens and saves nothing. A tap
   skips to the recap, another one goes home, and starting the car takes it away. It only comes up over the main screen,
   and not after less than a quarter of a mile.
3. Home sky: see the welcome home screen above.
4. Night road screensaver: `NightRoadScreenSaver` in `openpilot/system/ui/sunnypilot/widgets/screen_saver.py`. It takes the
   place of the bouncing sunnypilot name on the comma four, with the same timing.
5. December snow on the loading screen: see above.
6. Engage glow: `openpilot/selfdrive/ui/sunnypilot/mici/onroad/strip_light.py`, part of the status strip. Like the strip it is
   gone while an alert shows. Overriding does not set it off again.
7. A look for each car: `openpilot/sunnypilot/selfdrive/ui/car_looks.py` has the color and the notes, and `car_chimes.py` next
   to it plays them. Only the engage chime changes, at the level of the one it replaces. Quiet mode mutes it like before.
   Every other sound is exactly as it was, and a car that is not in the list looks and sounds like stock.

`ideas/clips.py` drives these real screens with sample messages and a sample drive. The home sky runs through a
December day.

    python mockups/ideas/render.py park frames_dir
    python mockups/ideas/render.py chimes

## Eight more ideas, now built

These run in the fork, each with its own switch: "strip extras" and "looks" on the "my car" page. `next/out/next-eight.mp4`
shows the real screens with sample drives and made up road names. Nothing here changes a warning, steering or driver
monitoring.

1. Lane change flow (`LaneChangeLight`): light runs along the strip to the side you signal, in the car's color. The strip
   makes way for every alert except the lane change prompt, and the prompt itself is unchanged. While that prompt shows
   over the strip, the driver monitoring icon is hidden like the stock screen hides it behind text. Monitoring goes on.
2. Red light helper: a stop timer in the strip, then a chime and a pulse. One switch for three stock settings that start off:
   `GreenLightAlert`, `LeadDepartAlert` and `StandstillTimer`. sunnypilot only looks for these while it is not controlling
   the cruise. See `stop_helper.py` and `stop_chimes.py` in `openpilot/sunnypilot/selfdrive/ui/`.
3. Night strip (`NightStrip`): dimmer and warmer after sunset. Green stays green, because it says who is steering.
4. Road name (the stock `RoadNameToggle`, off to start with): takes the place of the words "Steering" and "Honda". Needs the
   offline map.
5. Records and the week so far (`DriveRecords`): `drive_log.py` keeps the totals of each day for five weeks and your bests, in
   one param. No places, times of day or routes. It is not in the driving logs or the backup, and sunnylink cannot read it.
6. Smoothness score (`SmoothScore`), with a line of the drive that turns orange where the car braked hard.
7. Your car on the home screen (`CarOnRoad`): `car_pictures.py` paints both cars, in white, and `car_on_road.py` drives them in.
   A car that is not in the list leaves the road empty.
8. More seasons (`SeasonScenes`): `openpilot/system/ui/sunnypilot/widgets/seasons.py` for the loading screen, and for the
   screensaver when it suits the night. The moon there and on the home screen is the real one.

    for c in $(python mockups/next/video.py names); do python mockups/next/render.py $c frames/$c; done
    python mockups/next/video.py frames

## Five after that, now built too

Same pages for the switches, and the same rule: no warning, steering or driver monitoring changes, and nothing here sets a
speed. The clips are in `next/five.py`; add `five` after `names` or `frames` above to get them.

1. Speed limit sign (`SpeedLimitSign`): takes the place of the divider between the two speeds. Amber when you are over the limit
   by more than your own offset (at least 5 mph or 10 km/h), and dim while the limit is only the last one it saw. It shows
   what the speed limit setting works out, from the car's camera or from the map.
2. Why did it slow down (`SlowdownNotes`): "Curve ahead" or "New limit 45" in place of the road name, from the planner's own
   reason. Only while sunnypilot has the speed. See `speed_notes.py` in `openpilot/sunnypilot/selfdrive/ui/`.
3. State lines (`StateWelcome`): `states.py` finds the state you are in from the GPS, offline, and a card and the edge of the
   strip welcome you. Any alert goes first. A map after a drive that added one, and any time on the "my car" page.
   The list (`StatesVisited`) stays on the device: not in the driving logs or the backup, and sunnylink cannot read it.
   The outlines are made by `openpilot/sunnypilot/tools/states_outline.py` from a public domain map.
4. Traffic timer (`TrafficTimer`): `traffic.py` tells stop and go on a fast road from lights and slow streets. It takes about
   two minutes to be sure, then counts from where it began. The total is in the recap.
5. Drive art (`DriveArt`): the drive as one line of light after the recap, turned until it lies flat, with no map under it.
   `route_line.py` keeps the places in memory only, and they are gone once the line is painted.

### Gap meter

`openpilot/sunnypilot/selfdrive/ui/gap_meter.py` decides when, `gap_line.py` in the onroad folder draws it, and
`next/gap.py` previews it (use `gap` where the clips above use `five`). A thin line behind the car ahead, and the seconds
next to it only while they are under 1.8. White is comfortable, amber is close: green on this screen says that sunnypilot is
driving. No sound and no words, so nobody takes it for a warning, and every alert takes it away. The switch is `GapMeter`.

In a recorded highway drive the camera's distance was within about 0.15 seconds of what the car's own dashboard showed, and
the car's cruise kept about 2.3 seconds. The line was there 71% of the time above 20 mph, the number
9%. With 2 seconds as the cutoff it would be 19%.

A blind spot light was looked into at the same time and left out. The Corolla has no sensors for it, and the 2023 CR-V does
not send its own to the plug the comma uses: no bit in 37 minutes of messages followed the cars that were beside it.

## Gentle sounds

Not a screen either, but you can listen to it. The "soft sounds" switch on the "my car"
page (the `GentleSounds` setting, on by default) makes the everyday chimes softer:
`openpilot/sunnypilot/selfdrive/ui/gentle_sounds.py` takes each stock chime, lets every note
fade in instead of starting at once, and plays it at half the level. The notes and their
timing do not change.

It only touches the sounds that quiet mode is allowed to mute: engage, disengage, refuse, the
one time prompts and the first "pay attention" chime. The warnings that repeat until you act
(driver distracted, take control, the critical ones) play exactly as stock.

- `sounds/render.py`: writes before and after samples with the real sound code into
  `sounds/out/`. Each file plays the stock chime, then the gentle one.
  `gentle-sounds-before-after.wav` plays all seven pairs in a row.

    python mockups/sounds/render.py

## Per-car memory

Not a screen, so there is nothing to render. When the detected car changes,
`openpilot/sunnypilot/selfdrive/car/per_car_memory.py` stashes the calibration and learned
steering values of the car you left and brings back the ones for the car you are in.

## Tests

The repo's own runner works for all three. `SCALE=1` keeps the UI from opening a
throwaway window that can crash on a Mac.

    SCALE=1 python tools/test_runner.py openpilot/selfdrive/ui/sunnypilot/tests openpilot/sunnypilot/selfdrive/car/tests/test_per_car_memory.py

## Notes

Rendering needs the Mac's display to be awake (`caffeinate -u -t 120 &` wakes it).
