"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.cereal import log
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.soundd import Soundd, sound_list, SAMPLE_RATE
from openpilot.sunnypilot.selfdrive.ui import gentle_sounds
from openpilot.sunnypilot.selfdrive.ui.gentle_sounds import ALWAYS_STOCK, GentleSounds, envelope, soften
from openpilot.sunnypilot.selfdrive.ui.quiet_mode import ALERTS_ALWAYS_PLAY

AudibleAlert = log.SelfdriveState.AudibleAlert

WARNINGS = (AudibleAlert.promptRepeat, AudibleAlert.promptDistracted, AudibleAlert.warningSoft,
            AudibleAlert.warningImmediateSystem, AudibleAlert.warningImmediateUser)
CHIMES = (AudibleAlert.engage, AudibleAlert.disengage, AudibleAlert.refuse, AudibleAlert.prompt)


def beep(frequency: float = 1000.0, seconds: float = 0.5, level: float = 0.8) -> np.ndarray:
  """A tone that starts at once and dies away, like the stock chimes."""
  t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
  return (level * np.sin(2 * np.pi * frequency * t) * np.exp(-t / 0.15)).astype(np.float32)


def early_level(samples: np.ndarray, onset: int) -> float:
  """How far the sound has come up 10 ms after it starts, as a share of its loudest."""
  loudness = envelope(samples.astype(np.float64))
  return float(loudness[onset:onset + SAMPLE_RATE // 100].max() / loudness.max())


def onset_of(samples: np.ndarray) -> int:
  loudness = envelope(samples.astype(np.float64))
  return int(np.argmax(loudness > 0.05 * loudness.max()))


class TestGentleSounds(OpenpilotTestCase):
  def test_soften_fades_in_and_halves_the_level(self):
    stock = beep()
    gentle = soften(stock, SAMPLE_RATE)
    assert gentle.dtype == np.float32 and len(gentle) == len(stock)
    assert np.isfinite(gentle).all()
    np.testing.assert_allclose(np.abs(gentle).max(), gentle_sounds.LEVEL * np.abs(stock).max(), rtol=0.01)
    # the stock tone is at full level at once. The gentle one has barely begun 2 ms in, and is not there yet at 10 ms
    start = SAMPLE_RATE // 500
    assert np.abs(stock[:start]).max() > 0.9 * np.abs(stock).max()
    assert np.abs(gentle[:start]).max() < 0.15 * np.abs(gentle).max()
    assert early_level(stock, 0) > 0.9
    assert early_level(gentle, 0) < 0.5

  def test_soften_keeps_the_notes(self):
    # two notes, like engage: both are still there, at the same pitch, in the same place
    stock = np.concatenate([beep(880.0, 0.2), beep(1175.0, 0.3)])
    gentle = soften(stock, SAMPLE_RATE)
    for start, end, pitch in ((0.0, 0.2, 880.0), (0.2, 0.5, 1175.0)):
      note = gentle[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE)]
      spectrum = np.abs(np.fft.rfft(note * np.hanning(len(note))))
      loudest = np.fft.rfftfreq(len(note), 1 / SAMPLE_RATE)[spectrum.argmax()]
      assert abs(loudest - pitch) < 10
      assert np.abs(note).max() > 0.2 * np.abs(stock).max()

  def test_soften_never_gets_louder(self):
    for stock in (beep(), beep(level=0.1), np.zeros(4800, dtype=np.float32), beep(seconds=0.01)):
      gentle = soften(stock, SAMPLE_RATE)
      assert len(gentle) == len(stock)
      assert np.abs(gentle).max() <= np.abs(stock).max() * gentle_sounds.LEVEL * 1.01 + 1e-9

  def test_only_chimes_that_quiet_mode_may_mute_are_softened(self):
    for alert in WARNINGS:
      assert alert in ALERTS_ALWAYS_PLAY
      assert not gentle_sounds.is_gentle_alert(alert)
    assert not gentle_sounds.is_gentle_alert(AudibleAlert.preAlert)  # the first "pay attention" chime
    for alert in CHIMES:
      assert gentle_sounds.is_gentle_alert(alert)
    assert not gentle_sounds.is_gentle_alert(AudibleAlert.none)

  def test_real_sound_player(self):
    soundd = Soundd()
    assert soundd.gentle.enabled  # on unless turned off
    assert set(soundd.gentle.sounds) == {alert for alert in sound_list if alert not in ALWAYS_STOCK}

    for alert, stock in soundd.loaded_sounds.items():
      played = soundd.gentle.pick(alert, soundd.loaded_sounds)
      assert len(played) == len(stock)  # the player counts on this to loop and to stop
      if alert in ALWAYS_STOCK:
        assert played is stock  # attention sounds and warnings that repeat until you act are the stock ones, untouched
      else:
        np.testing.assert_allclose(np.abs(played).max(), gentle_sounds.LEVEL * np.abs(stock).max(), rtol=0.01)
        onset = onset_of(stock)
        assert early_level(played, onset) < 0.6 * early_level(stock, onset)  # every chime starts softer

  def test_what_actually_reaches_the_speaker(self):
    soundd = Soundd()
    soundd.current_volume = 1.0
    frames = len(soundd.loaded_sounds[AudibleAlert.engage])

    def play(alert):
      soundd.current_alert, soundd.current_sound_frame = alert, 0
      return soundd.get_sound_data(frames)

    stock_engage = soundd.loaded_sounds[AudibleAlert.engage]
    assert np.abs(play(AudibleAlert.engage)).max() < 0.55 * np.abs(stock_engage).max()

    # the looking away warning and the take over warnings come out exactly as stock
    for alert in (AudibleAlert.preAlert, AudibleAlert.promptDistracted, AudibleAlert.warningImmediateUser, AudibleAlert.warningImmediateSystem):
      stock = soundd.loaded_sounds[alert]
      count = min(frames, len(stock))
      np.testing.assert_array_equal(play(alert)[:count], stock[:count])

    soundd.gentle.enabled = False
    np.testing.assert_array_equal(play(AudibleAlert.engage), stock_engage)

  def test_switch_is_read_while_running(self):
    params = Params()
    stock = {AudibleAlert.engage: beep()}
    gentle = GentleSounds(stock, SAMPLE_RATE)
    assert gentle.enabled
    assert gentle.pick(AudibleAlert.engage, stock) is not stock[AudibleAlert.engage]
    params.put_bool(gentle_sounds.PARAM, False, block=True)
    for _ in range(50):  # 2.5 seconds of the player's loop
      gentle.load_param()
    assert not gentle.enabled
    assert gentle.pick(AudibleAlert.engage, stock) is stock[AudibleAlert.engage]
