"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Gentler versions of the everyday chimes.

The stock sounds are soft single tones already. What makes them feel sharp is how fast each
note starts, about 12 ms, and how loud they play. With the GentleSounds param on, each note
of a chime fades in two to four times more slowly and the chime plays at half the level. The
notes, their order and their timing stay the same, so every chime is still the one you know.

Only engage, disengage, refuse and the one time prompts are softened. Every sound about paying
attention, the first chime included, and every warning that repeats until you act is never
touched and plays exactly as stock, whatever this setting says.
"""
import numpy as np

from openpilot.cereal import log
from openpilot.common.params import Params
from openpilot.sunnypilot.selfdrive.ui.quiet_mode import ALERTS_ALWAYS_PLAY

AudibleAlert = log.SelfdriveState.AudibleAlert

PARAM = "GentleSounds"
ALWAYS_STOCK = ALERTS_ALWAYS_PLAY | {AudibleAlert.preAlert}  # preAlert is the first "pay attention" chime
ATTACK_TIME = 0.07  # seconds a long note would take to fade in. A short note peaks sooner, as it is already dying away
LEVEL = 0.5  # half the stock level, 6 dB down
ENVELOPE_RATE = 1000  # the loudness of a sound is followed this many times a second
SILENCE = 1e-3  # below this a sound is treated as silent


def is_gentle_alert(alert: int) -> bool:
  return alert != AudibleAlert.none and alert not in ALWAYS_STOCK


def envelope(samples: np.ndarray) -> np.ndarray:
  """How loud the sound is at each sample: the magnitude of its analytic signal."""
  n = len(samples)
  weights = np.zeros(n)
  weights[0] = 1.0
  weights[1:(n + 1) // 2] = 2.0
  if n % 2 == 0:
    weights[n // 2] = 1.0
  return np.abs(np.fft.ifft(np.fft.fft(samples) * weights))


def soften(samples: np.ndarray, sample_rate: int) -> np.ndarray:
  """The same sound with every note fading in slowly, at a lower level. Same length as the original."""
  n = len(samples)
  step = max(1, sample_rate // ENVELOPE_RATE)
  loudness = envelope(samples.astype(np.float64))
  blocks = np.array([loudness[i:i + step].mean() for i in range(0, n, step)])

  # follow the loudness, but rise slowly: a note that starts at once fades in instead
  rise = 1.0 - np.exp(-2.2 * step / (ATTACK_TIME * sample_rate))
  shaped = np.empty_like(blocks)
  level = 0.0
  for i, target in enumerate(blocks):
    level = level + (target - level) * rise if target > level else target
    shaped[i] = level

  gain = np.ones_like(blocks)
  audible = blocks > SILENCE
  gain[audible] = shaped[audible] / blocks[audible]
  centers = np.arange(len(blocks)) * step + (step - 1) / 2
  shaped_samples = samples * np.interp(np.arange(n), centers, gain)

  # a note that fades in slowly peaks lower. Make up for that, so the result is LEVEL of the original and no less
  peak, shaped_peak = np.abs(samples).max(), np.abs(shaped_samples).max()
  scale = LEVEL * peak / shaped_peak if shaped_peak > SILENCE else LEVEL
  return (shaped_samples * scale).astype(np.float32)


class GentleSounds:
  def __init__(self, sounds: dict[int, np.ndarray], sample_rate: int):
    self.params = Params()
    self.sounds = {alert: soften(samples, sample_rate) for alert, samples in sounds.items() if is_gentle_alert(alert)}
    self.enabled: bool = self._read()
    self._frame = 0

  def _read(self) -> bool:
    return bool(self.params.get(PARAM, return_default=True))

  def load_param(self) -> None:
    self._frame += 1
    if self._frame % 50 == 0:  # 2.5 seconds
      self.enabled = self._read()

  def pick(self, alert: int, stock: dict[int, np.ndarray]) -> np.ndarray:
    """The samples to play for an alert: the gentle ones when the setting is on and the alert has them."""
    if self.enabled and alert in self.sounds:
      return self.sounds[alert]
    return stock[alert]
