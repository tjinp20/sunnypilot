#!/usr/bin/env python3
"""
Render one of the clips through the real comma four UI, as numbered PNGs at 30 frames per second.

  python mockups/ideas/render.py park frames_dir

Or write the engage chime of each car, as loud as the comma plays it with soft sounds on, to mockups/ideas/out:

  python mockups/ideas/render.py chimes
"""
import os
import sys
import wave

os.environ["OFFSCREEN"] = "1"  # no FPS limit, must be set before gui_app is imported
os.environ.setdefault("SCALE", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import raylib_nb as rl
from PIL import Image

from openpilot.common.params import Params
from openpilot.common.prefix import OpenpilotPrefix
from openpilot.common.version import sunnylink_consent_version, terms_version, terms_version_sp, training_version

FPS = 30


def write_chimes():
  from openpilot.selfdrive.ui.soundd import SAMPLE_RATE, AudibleAlert, Soundd
  soundd = Soundd()
  engage = soundd.gentle.pick(AudibleAlert.engage, soundd.loaded_sounds)
  for car, name in (("HONDA_CRV_6G", "crv"), ("TOYOTA_COROLLA_TSS2", "corolla")):
    soundd.car_chimes.current = soundd.car_chimes.sounds[car]
    samples = soundd.car_chimes.pick(AudibleAlert.engage, engage)
    with wave.open(os.path.join(HERE, "out", f"engage-{name}.wav"), "wb") as f:
      f.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
      f.writeframes((samples * 32767).astype(np.int16).tobytes())
    print(f"engage-{name}.wav: {len(samples) / SAMPLE_RATE:.1f} s, peak {np.abs(samples).max():.3f}")


def render(name: str, out: str):
  os.makedirs(out, exist_ok=True)
  rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  from openpilot.selfdrive.ui.ui_state import ui_state
  from openpilot.system.ui.lib.application import gui_app
  gui_app.init_window(f"idea: {name}", fps=FPS)
  import clips
  kind = clips.CLIPS[name]
  for key, value in kind.params.items():
    Params().put_bool(key, value, block=True)
  ui_state.update_params()

  frame = 0
  vars(rl).update(get_frame_time=lambda: 1.0 / FPS, get_time=lambda: 100 + frame / FPS)
  clip = kind()
  clip.open()
  moment = clip.start
  clip.before(moment)
  for _ in gui_app.render():  # the frame for this moment has been drawn by the time this comes around
    if moment >= -1e-6:
      Image.fromarray(rl.cpu.screen()[::-1, :, :3].copy()).save(os.path.join(out, f"{round(moment * FPS):04d}.png"))
    frame += 1
    moment = clip.start + frame / FPS
    if moment > clip.seconds - 0.5 / FPS:
      break
    clip.before(moment)
    ui_state.update()
    if isinstance(clip, clips.EngageGlow):
      ui_state.has_longitudinal_control = clip.view.drive.sp_controls_speed
  gui_app.close()


def main():
  with OpenpilotPrefix():
    params = Params()
    for key, value in (("HasAcceptedTerms", terms_version), ("CompletedTrainingVersion", training_version), ("HasAcceptedTermsSP", terms_version_sp),
                       ("CompletedSunnylinkConsentVersion", sunnylink_consent_version)):
      params.put(key, value, block=True)
    if sys.argv[1] == "chimes":
      write_chimes()
    else:
      render(sys.argv[1], os.path.abspath(sys.argv[2]))


if __name__ == "__main__":
  main()
