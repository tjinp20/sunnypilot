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

## Notes

Rendering needs the Mac's display to be awake (`caffeinate -u -t 120 &` wakes it).
