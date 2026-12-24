#!/usr/bin/env python3
"""
Render the driving screen mockups through the real comma four UI and save them as PNGs.

  python mockups/driving/render.py                 # every screen, into mockups/driving/out
  python mockups/driving/render.py speed night     # only these

Run with WINDOWED=1 and one screen name to open it live in a window instead.
The Mac's display has to be awake, or the window system refuses to start.
"""
import os
import sys

WINDOWED = os.getenv("WINDOWED", "0") == "1"
if not WINDOWED:
  os.environ["OFFSCREEN"] = "1"  # no FPS limit, must be set before gui_app is imported
# Skips the UI's throwaway 1x1 "measure the monitor" window. Opening a second window right after it
# crashes inside macOS now and then, and on a Mac the answer is always 1 anyway.
os.environ.setdefault("SCALE", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import raylib_nb as rl
from PIL import Image

from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.prefix import OpenpilotPrefix
from openpilot.common.version import terms_version, training_version, terms_version_sp, sunnylink_consent_version

FPS = 60
SETTLE_FRAMES = 240  # 4 s: long enough for the stock set speed flash to fade and the path to settle


def setup_state():
  params = Params()
  params.put("HasAcceptedTerms", terms_version, block=True)
  params.put("CompletedTrainingVersion", training_version, block=True)
  params.put("HasAcceptedTermsSP", terms_version_sp, block=True)
  params.put("CompletedSunnylinkConsentVersion", sunnylink_consent_version, block=True)


def main():
  out_dir = os.path.join(HERE, "out")
  os.makedirs(out_dir, exist_ok=True)

  if not WINDOWED:
    rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)

  with OpenpilotPrefix():
    setup_state()
    from openpilot.selfdrive.ui.ui_state import ui_state
    from openpilot.system.ui.lib.application import gui_app
    from openpilot.system.ui.widgets import Widget

    gui_app.init_window("driving mockups", fps=FPS)

    import scene
    import screens

    names = sys.argv[1:] or list(screens.SCREENS)
    for name in names:
      if name not in screens.SCREENS:
        sys.exit(f"unknown screen: {name}. choose from {', '.join(screens.SCREENS)}")

    class Stage(Widget):
      """Holds whichever screen is being photographed."""
      def __init__(self):
        super().__init__()
        self.view = None
        self.drive = scene.COROLLA

      def show(self, name: str):
        if self.view is not None:
          self.view.close()
        cls, self.drive, strip_on = screens.SCREENS[name]
        # through the real switch from the "my car" page, so the stills show what it does
        ui_state.params.put_bool("StatusStrip", strip_on, block=True)
        ui_state.update_params()
        # the UI learns this from the car's saved parameters, which a Mac does not have
        ui_state.has_longitudinal_control = self.drive.sp_controls_speed
        self.view = cls(self.drive)

      def _render(self, rect):
        if self.view is not None:
          self.view.render(rect)

    pm = messaging.PubMaster(scene.SERVICES)
    stage = Stage()
    gui_app.push_widget(stage)

    frame = 0
    if not WINDOWED:
      vars(rl).update(get_frame_time=lambda: 1.0 / FPS, get_time=lambda: frame / FPS)

    index = 0
    shot_start = 0
    stage.show(names[index])
    for _ in gui_app.render():
      scene.publish(pm, stage.drive)
      ui_state.update()
      ui_state.has_longitudinal_control = stage.drive.sp_controls_speed
      ui_state.navigation_enabled = ui_state.nav_destination_set = stage.drive.navigation
      ui_state.is_metric = stage.drive.metric
      frame += 1
      if WINDOWED or frame - shot_start < SETTLE_FRAMES:
        continue

      screen = rl.cpu.screen()  # RGBA, rows are bottom up
      path = os.path.join(out_dir, f"{names[index]}.png")
      Image.fromarray(screen[::-1, :, :3].copy()).save(path)
      print(f"saved {path} {screen.shape[1]}x{screen.shape[0]}", flush=True)

      index += 1
      if index >= len(names):
        break
      shot_start = frame
      stage.show(names[index])

    gui_app.close()


if __name__ == "__main__":
  main()
