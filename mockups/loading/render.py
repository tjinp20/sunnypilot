#!/usr/bin/env python3
"""
Render a loading screen direction the way the comma four would draw it.

  python mockups/loading/render.py sunrise frames_dir     8 seconds at 30 frames per second, as numbered PNGs
  WINDOWED=1 python mockups/loading/render.py sunrise     opens it in a window instead
"""
import os
import sys

WINDOWED = os.getenv("WINDOWED", "0") == "1"
if not WINDOWED:
  os.environ["OFFSCREEN"] = "1"  # no FPS limit, must be set before gui_app is imported
os.environ.setdefault("SCALE", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import raylib_nb as rl
from PIL import Image

import screens
from openpilot.common.prefix import OpenpilotPrefix
from openpilot.system.ui.lib.application import gui_app

FPS = 30
SECONDS = 8
# (second, progress): uneven on purpose, like a real start
STEPS = ((0.0, 0), (1.2, 8), (1.8, 21), (2.6, 34), (3.2, 52), (4.1, 63), (4.6, 78), (5.5, 90), (6.2, 100))


def main():
  name = sys.argv[1]
  message = os.getenv("MESSAGE")
  out = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else None
  if not WINDOWED:
    rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  with OpenpilotPrefix():
    gui_app.init_window(f"loading: {name}", fps=FPS)
    screen = screens.SCREENS[name]()
    frame = 0
    if not WINDOWED:
      vars(rl).update(get_frame_time=lambda: 1.0 / FPS, get_time=lambda: frame / FPS)
    for _ in gui_app.render():
      now = (frame / FPS) % SECONDS if WINDOWED else frame / FPS
      screen.set_text(str([p for at, p in STEPS if at <= now][-1]))
      if message:
        screen.set_text(message)
      screen.render(rl.Rectangle(0, 0, gui_app.width, gui_app.height))
      if not WINDOWED and frame > 0:
        pixels = rl.cpu.screen()  # the frame before this one, rows are bottom up
        Image.fromarray(pixels[::-1, :, :3].copy()).save(os.path.join(out, f"{frame - 1:04d}.png"))
        if frame >= FPS * SECONDS:
          break
      frame += 1
    gui_app.close()


if __name__ == "__main__":
  main()
