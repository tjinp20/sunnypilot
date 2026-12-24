#!/usr/bin/env python3
"""
Write before and after samples of the gentle sounds, made by the real sound code.

  python mockups/sounds/render.py

For each chime that the "soft sounds" switch softens, `out/<name>.wav` plays the stock
sound and then the gentle one. `out/gentle-sounds-before-after.wav` plays them all in a row.
Levels are left as the device would play them, so the difference you hear is the real one.
"""
import os
import time
import wave

import numpy as np

from openpilot.cereal import log
from openpilot.common.prefix import OpenpilotPrefix

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
GAP = 0.5  # seconds of silence between the stock sound and the gentle one
PAUSE = 1.0  # between two different chimes


def save(path: str, samples: np.ndarray, sample_rate: int):
  with wave.open(path, "wb") as f:
    f.setnchannels(1)
    f.setsampwidth(2)
    f.setframerate(sample_rate)
    f.writeframes((np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16).tobytes())


def early_level(samples: np.ndarray, stock: np.ndarray, sample_rate: int = 48000) -> float:
  """How far the sound has come up 10 ms after the chime starts, as a percentage of its loudest."""
  from openpilot.sunnypilot.selfdrive.ui.gentle_sounds import envelope
  reference = envelope(stock.astype(np.float64))
  onset = int(np.argmax(reference > 0.05 * reference.max()))
  loudness = envelope(samples.astype(np.float64))
  return 100 * loudness[onset:onset + sample_rate // 100].max() / loudness.max()


def main():
  os.makedirs(OUT, exist_ok=True)
  with OpenpilotPrefix():
    from openpilot.selfdrive.ui.soundd import Soundd, sound_list, SAMPLE_RATE

    start = time.perf_counter()
    soundd = Soundd()
    print(f"sound player ready in {time.perf_counter() - start:.2f} s, gentle sounds on: {soundd.gentle.enabled}")

    silence = lambda seconds: np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32)  # noqa: E731
    everything = []
    print(f"{'sound':24s} {'level after 10 ms':>22s} {'peak level':>19s}")
    for alert, gentle in soundd.gentle.sounds.items():
      name = sound_list[alert][0].removesuffix(".wav")
      stock = soundd.loaded_sounds[alert]
      assert len(gentle) == len(stock)
      pair = np.concatenate([stock, silence(GAP), gentle])
      save(os.path.join(OUT, f"{name}.wav"), pair, SAMPLE_RATE)
      everything += [pair, silence(PAUSE)]
      early = f"{early_level(stock, stock):4.0f}% to {early_level(gentle, stock):3.0f}%"
      print(f"{name:24s} {early:>22s} {np.abs(stock).max():11.2f} to {np.abs(gentle).max():.2f}")

    names = {number: name for name, number in log.SelfdriveState.AudibleAlert.schema.enumerants.items()}
    untouched = [f"{names[alert]} ({sound_list[alert][0]})" for alert in sound_list if alert not in soundd.gentle.sounds]
    print("left exactly as stock:", ", ".join(untouched))

    path = os.path.join(OUT, "gentle-sounds-before-after.wav")
    save(path, np.concatenate(everything), SAMPLE_RATE)
    print(path)


if __name__ == "__main__":
  main()
