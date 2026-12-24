#!/usr/bin/env python3
"""
Render one of the clips as numbered PNGs at 30 frames per second.

  python mockups/next/render.py lane frames_dir
"""
import os
import sys
from types import SimpleNamespace

os.environ["OFFSCREEN"] = "1"  # no FPS limit, must be set before gui_app is imported
os.environ.setdefault("SCALE", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "driving")]  # the sample road lives with the driving mockups

import raylib_nb as rl
from PIL import Image

from opendbc.car.structs import car
from openpilot.common.params import Params
from openpilot.common.prefix import OpenpilotPrefix
from openpilot.common.version import sunnylink_consent_version, terms_version, terms_version_sp, training_version

FPS = 30


def render(name: str, out: str):
  os.makedirs(out, exist_ok=True)
  rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  from openpilot.selfdrive.ui.mici.onroad import alert_renderer
  from openpilot.selfdrive.ui.sunnypilot import ui_state as ui_state_sp
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad import state_welcome
  from openpilot.selfdrive.ui.ui_state import ui_state
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.system.ui.sunnypilot.widgets import painted_pictures
  gui_app.init_window(f"next: {name}", fps=FPS)
  import clips
  import five
  import gap
  CLIPS = {**clips.CLIPS, **five.CLIPS, **gap.CLIPS}
  for key, value in CLIPS[name].params.items():
    Params().put_bool(key, value, block=True)
  ui_state.update_params()

  frame = 0
  vars(rl).update(get_frame_time=lambda: 1.0 / FPS, get_time=lambda: 100 + frame / FPS)
  for module in (alert_renderer, ui_state_sp, state_welcome):  # the turn arrows blink, and the drive goes by, in video time
    vars(module)["time"] = SimpleNamespace(monotonic=rl.get_time)
  painted_pictures.threading = SimpleNamespace(Thread=lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args)))  # wait for them
  clip = CLIPS[name]()
  clip.open()
  moment = clip.start
  clip.before(moment)
  for _ in gui_app.render():  # the frame for this moment has been drawn by the time this comes around
    if moment >= -1e-6:
      Image.fromarray(rl.cpu.screen()[::-1, :, :3].copy()).save(os.path.join(out, f"{round(moment * FPS):04d}.png"), compress_level=1)
    frame += 1
    moment = clip.start + frame / FPS
    if moment > clip.seconds - 0.5 / FPS:
      break
    clip.before(moment)
    ui_state.update()
    ui_state.has_longitudinal_control = getattr(clip, "own_gas_and_brake", False)
  gui_app.close()


def main():
  with OpenpilotPrefix():
    params = Params()
    for key, value in (("HasAcceptedTerms", terms_version), ("CompletedTrainingVersion", training_version), ("HasAcceptedTermsSP", terms_version_sp),
                       ("CompletedSunnylinkConsentVersion", sunnylink_consent_version),
                       ("CarParamsPersistent", car.CarParams.new_message(carFingerprint="HONDA_CRV_6G", brand="honda").to_bytes())):
      params.put(key, value, block=True)
    render(sys.argv[1], os.path.abspath(sys.argv[2]))


if __name__ == "__main__":
  main()
