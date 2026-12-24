#!/usr/bin/env python3
"""
Render one home screen mockup through the real comma four UI and save it as a PNG.

  python mockups/home/render.py clock mockups/home/out/clock.png

Run with WINDOWED=1 to open it in a window instead (close the window to quit).
"""
import datetime
import json
import os
import sys

WINDOWED = os.getenv("WINDOWED", "0") == "1"
if not WINDOWED:
  os.environ["OFFSCREEN"] = "1"  # no FPS limit, must be set before gui_app is imported
# Skips the UI's throwaway 1x1 "measure the monitor" window. Opening a second window right after it
# crashes inside macOS now and then, and on a Mac the answer is always 1 anyway.
os.environ.setdefault("SCALE", "1")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import raylib_nb as rl
from PIL import Image

from openpilot.common.params import Params
from openpilot.common.prefix import OpenpilotPrefix
from openpilot.common.version import terms_version, training_version, terms_version_sp, sunnylink_consent_version

FPS = 60
SETTLE_FRAMES = 180  # let the stock wake animation finish before the still is taken


def setup_state():
  params = Params()
  params.put("HasAcceptedTerms", terms_version, block=True)
  params.put("CompletedTrainingVersion", training_version, block=True)
  params.put("HasAcceptedTermsSP", terms_version_sp, block=True)
  params.put("CompletedSunnylinkConsentVersion", sunnylink_consent_version, block=True)
  params.put("Version", "2026.003.000", block=True)
  params.put("GitBranch", "master", block=True)
  params.put("GitCommit", "e81046d0ac0000000000000000000000000000000", block=True)
  params.put("GitCommitDate", "'1798000000 2026-12-23 00:00:00 +0000'", block=True)


# The welcome home screen as built, not a mockup: (car platform, local hour, offroad alerts, always offroad)
WELCOME = {
  "welcome": ("TOYOTA_COROLLA_TSS2", 18.5, 0, False),
  "welcome-crv-morning": ("HONDA_CRV_6G", 8.0, 0, False),
  "welcome-afternoon": ("TOYOTA_COROLLA_TSS2", 14.0, 0, False),
  "welcome-attention": ("HONDA_CRV_6G", 18.5, 2, False),
  "welcome-always-offroad": ("TOYOTA_COROLLA_TSS2", 8.0, 0, True),
  "welcome-new-device": (None, None, 0, False),  # no car detected and no GPS position yet
}


def longitude_for(hour: float) -> float:
  """A longitude where it is about this hour right now. The screen works out local time from the last GPS position."""
  now = datetime.datetime.now(datetime.UTC)
  offset = (round(hour - (now.hour + now.minute / 60)) + 12) % 24 - 12
  return offset * 15.0


def build_welcome(variant: str):
  from opendbc.car.car_helpers import interfaces
  from openpilot.selfdrive.ui.ui_state import ui_state
  from openpilot.selfdrive.ui.sunnypilot.mici.layouts.home_welcome import MiciHomeWelcome

  platform, hour, alerts, always_offroad = WELCOME[variant]
  params = Params()
  if platform is not None:
    params.put("CarParamsPersistent", interfaces[platform].get_non_essential_params(platform).to_bytes(), block=True)
  if hour is not None:
    params.put("LastGPSPositionFused", json.dumps({"latitude": 39.0, "longitude": longitude_for(hour)}), block=True)
  params.put_bool("OffroadMode", always_offroad, block=True)
  ui_state.update_params()
  return MiciHomeWelcome(), alerts


def build(variant: str):
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.selfdrive.ui.sunnypilot.mici.layouts.home import MiciHomeLayoutSP
  import variants

  alerts = 1
  if variant in WELCOME:
    widget, alerts = build_welcome(variant)
  elif variant == "current":
    widget = MiciHomeLayoutSP()
  elif variant == "clock":
    widget = variants.HomeClock()
  elif variant == "dashboard":
    widget = variants.HomeDashboard()
  elif variant == "greeting":
    widget, alerts = variants.HomeGreeting(), 0
  elif variant == "greeting-attention":
    widget = variants.HomeGreeting(needs_attention=True)
  else:
    sys.exit(f"unknown variant: {variant}")

  if variant in ("greeting-attention", "welcome-attention"):
    icon = gui_app.texture("icons_mici/offroad_alerts/orange_warning.png", 64, 64)
  else:
    icon = gui_app.texture("icons_mici/offroad_alerts/green_wheel.png", 64, 64)
  widget.set_callbacks(alert_count_callback=lambda: alerts, alert_icon_callback=lambda: icon)
  return widget


def main():
  variant = sys.argv[1] if len(sys.argv) > 1 else "clock"
  output = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else None  # the UI changes the working directory

  if not WINDOWED:
    rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)

  with OpenpilotPrefix():
    setup_state()
    from openpilot.selfdrive.ui.ui_state import ui_state
    from openpilot.system.ui.lib.application import gui_app

    gui_app.init_window(f"home mockup: {variant}", fps=FPS)
    gui_app.push_widget(build(variant))

    frame = 0
    if not WINDOWED:
      vars(rl).update(get_frame_time=lambda: 1.0 / FPS, get_time=lambda: frame / FPS)

    for _ in gui_app.render():
      ui_state.update()
      frame += 1
      if not WINDOWED and frame >= SETTLE_FRAMES:
        if output:
          screen = rl.cpu.screen()  # RGBA, rows are bottom up
          Image.fromarray(screen[::-1, :, :3].copy()).save(output)
          print(f"saved {output} {screen.shape[1]}x{screen.shape[0]}")
        break

    gui_app.close()


if __name__ == "__main__":
  main()
