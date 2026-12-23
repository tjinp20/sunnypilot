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

Rendering needs the Mac's display to be awake.
