"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.cereal import log
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.stop_chimes import LEVEL, StopChimes
from openpilot.sunnypilot.selfdrive.ui.stop_helper import NOTICE_SECONDS, Notice, StopHelper

AudibleAlert = log.SelfdriveState.AudibleAlert
CHIME = "e2eChime/permanent"


class TestStopHelper(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.helper, self.now = StopHelper(), 100.0

  def run_for(self, seconds: float, waiting: bool = True, alert: str = "", car_ahead: bool = False):
    for _ in range(round(seconds / 0.05)):
      self.now += 0.05
      self.helper.update(self.now, waiting, alert, car_ahead)

  def test_counts_from_when_you_stopped(self):
    self.run_for(5, waiting=False)
    assert self.helper.stopped is None
    self.run_for(34)
    assert self.helper.stopped is not None and abs(self.helper.stopped - 34) < 0.1
    self.run_for(0.05, waiting=False)
    assert self.helper.stopped is None
    self.run_for(3)
    assert self.helper.stopped is not None and self.helper.stopped < 3

  def test_which_one_it_was(self):
    for car_ahead, notice in ((False, Notice.GREEN_LIGHT), (True, Notice.CAR_MOVED)):
      with self.subTest(car_ahead=car_ahead):
        self.setUp()
        self.run_for(10)
        self.run_for(0.1, alert=CHIME, car_ahead=car_ahead)
        assert self.helper.notice == notice
        self.run_for(1, alert=CHIME, car_ahead=not car_ahead)  # the car ahead comes and goes: it stays what it was
        assert self.helper.notice == notice

  def test_a_notice_goes_away_by_itself_and_when_you_go(self):
    self.run_for(10)
    self.run_for(3, alert=CHIME)
    self.run_for(NOTICE_SECONDS - 3 - 0.2)
    assert self.helper.notice is not None
    self.run_for(0.4)
    assert self.helper.notice is None and self.helper.stopped is not None
    self.run_for(0.1, alert=CHIME)
    self.run_for(0.05, waiting=False)
    assert self.helper.notice is None

  def test_other_alerts_are_no_notice(self):
    self.run_for(10)
    self.run_for(1, alert="laneChange/warning")
    self.run_for(1, alert="driverDistracted3/permanent")
    assert self.helper.notice is None

  def test_nothing_while_driving(self):
    self.run_for(3, waiting=False, alert=CHIME)
    assert self.helper.notice is None and self.helper.stopped is None


class TestStopChimes(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.stock = 0.5 * np.sin(np.arange(48000) / 20, dtype=np.float32)
    self.chimes = StopChimes(self.stock, 48000)

  def test_only_the_one_alert_sounds_different(self):
    self.chimes.update("steerSaturated/warning", AudibleAlert.prompt, False)
    assert self.chimes.pick(AudibleAlert.prompt, self.stock) is self.stock
    self.chimes.update(CHIME, AudibleAlert.prompt, False)
    assert self.chimes.pick(AudibleAlert.prompt, self.stock) is not self.stock
    for alert in AudibleAlert.schema.enumerants.values():
      if alert != AudibleAlert.prompt:
        assert self.chimes.pick(alert, self.stock) is self.stock

  def play(self, car_ahead: bool, stock: np.ndarray) -> np.ndarray:
    self.chimes.update("", AudibleAlert.none, False)
    self.chimes.update(CHIME, AudibleAlert.prompt, car_ahead)
    return self.chimes.pick(AudibleAlert.prompt, stock)

  def test_as_long_as_what_it_replaces_and_never_too_loud_to_play(self):
    for level in (2.0, 1.5, 1.0, 0.5):  # of a tone that peaks at half
      for car_ahead, notice in ((False, Notice.GREEN_LIGHT), (True, Notice.CAR_MOVED)):
        replaced = self.play(car_ahead, level * self.stock)
        assert len(replaced) == len(self.stock)
        np.testing.assert_allclose(np.abs(replaced).max(), min(1.0, level * 0.5 * LEVEL[notice]), rtol=0.02)

  def test_the_green_light_is_louder(self):
    def loudest(samples: np.ndarray) -> float:
      """The loudest eighth of a second in dB, weighted the way ears hear it (A weighting)."""
      f = np.fft.rfftfreq(len(samples), 1 / 48000)
      weight = 12194 ** 2 * f ** 4 / ((f ** 2 + 20.6 ** 2) * (f ** 2 + 12194 ** 2) * np.sqrt((f ** 2 + 107.7 ** 2) * (f ** 2 + 737.9 ** 2)))
      total = np.concatenate([[0], np.cumsum(np.fft.irfft(np.fft.rfft(samples) * weight, len(samples)) ** 2)])
      return 10 * float(np.log10((total[6000:] - total[:-6000]).max()))

    for level in (1.54, 0.77):  # stock, and gentle
      assert loudest(self.play(False, level * self.stock)) > loudest(self.play(True, level * self.stock)) + 1.5

  def test_nothing_like_a_warning(self):
    for notice, samples in self.chimes.sounds.items():
      power = np.abs(np.fft.rfft(samples, 48000)) ** 2  # one step is 1 Hz
      for warning in (877, 1046, 1318):
        assert power[warning - 20:warning + 20].sum() < 0.05 * power.sum(), (notice, warning)

  def test_two_different_ones(self):
    green, car = (int(np.abs(np.fft.rfft(self.chimes.sounds[n], 48000)).argmax()) for n in (Notice.GREEN_LIGHT, Notice.CAR_MOVED))
    assert green > 1.5 * car

  def test_plays_to_the_end_and_then_makes_way(self):
    self.chimes.update(CHIME, AudibleAlert.prompt, False)
    chosen = self.chimes.pick(AudibleAlert.prompt, self.stock)
    self.chimes.update("", AudibleAlert.none, True)  # the alert is gone, the tone is still playing
    np.testing.assert_array_equal(self.chimes.pick(AudibleAlert.prompt, self.stock), chosen)
    self.chimes.update("steerSaturated/warning", AudibleAlert.prompt, True)
    assert self.chimes.pick(AudibleAlert.prompt, self.stock) is self.stock
