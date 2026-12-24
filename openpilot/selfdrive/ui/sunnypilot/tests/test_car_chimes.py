"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from unittest import mock

import numpy as np

from opendbc.car.structs import car
from openpilot.cereal import log
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.soundd import SAMPLE_BUFFER, SAMPLE_RATE, Soundd, sound_list
from openpilot.sunnypilot.selfdrive.ui.car_looks import CAR_LOOKS

AudibleAlert = log.SelfdriveState.AudibleAlert
CRV, COROLLA = "HONDA_CRV_6G", "TOYOTA_COROLLA_TSS2"


def pitch(samples: np.ndarray) -> float:
  spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples)), n=4 * len(samples)))
  return float(spectrum.argmax() * SAMPLE_RATE / (4 * len(samples)))


class TestCarChimes(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.params = Params()

  def sounds(self, fingerprint: str | None, *, looks=True, gentle=True, quiet=False) -> Soundd:
    self.params.put_bool("CarLooks", looks, block=True)
    self.params.put_bool("GentleSounds", gentle, block=True)
    self.params.put_bool("QuietMode", quiet, block=True)
    if fingerprint is None:
      self.params.remove("CarParamsPersistent")
    else:
      self.params.put("CarParamsPersistent", car.CarParams.new_message(carFingerprint=fingerprint).to_bytes(), block=True)
    return Soundd()

  @staticmethod
  def play(soundd: Soundd, alert: int, seconds: float = 1.5) -> np.ndarray:
    """What the speaker gets, at full volume."""
    soundd.current_volume = 1.0
    soundd.update_alert(alert)
    return np.concatenate([soundd.get_sound_data(SAMPLE_BUFFER) for _ in range(int(seconds * SAMPLE_RATE / SAMPLE_BUFFER))])

  def test_each_car_has_its_own_engage_chime(self):
    stock = self.play(self.sounds(None), AudibleAlert.engage)
    crv, corolla = (self.play(self.sounds(name), AudibleAlert.engage) for name in (CRV, COROLLA))
    assert not np.allclose(crv, stock) and not np.allclose(corolla, stock) and not np.allclose(crv, corolla)
    np.testing.assert_allclose((pitch(crv[12000:]), pitch(corolla[16000:])), (783.99, 493.88), rtol=0.01)  # the note each one ends on

  def test_as_loud_as_the_stock_chime_it_replaces(self):
    for gentle in (True, False):
      stock = self.play(self.sounds(None, gentle=gentle), AudibleAlert.engage)
      for name in (CRV, COROLLA):
        with self.subTest(gentle=gentle, car=name):
          own = self.play(self.sounds(name, gentle=gentle), AudibleAlert.engage)
          np.testing.assert_allclose(np.abs(own).max(), np.abs(stock).max(), rtol=1e-3)
          assert own.dtype == np.float32
          assert not own[SAMPLE_RATE:].any()  # played once, then silence

  def test_every_other_sound_is_untouched(self):
    for gentle in (True, False):
      for quiet in (True, False):
        before = self.sounds(None, gentle=gentle, quiet=quiet)
        for name in (CRV, COROLLA):
          after = self.sounds(name, gentle=gentle, quiet=quiet)
          for alert in sound_list:
            if alert == AudibleAlert.engage:
              continue
            with self.subTest(gentle=gentle, quiet=quiet, car=name, alert=alert):
              np.testing.assert_array_equal(self.play(before, alert, 3), self.play(after, alert, 3))
              before.current_alert = after.current_alert = AudibleAlert.none

  def test_quiet_mode_mutes_it(self):
    assert not self.play(self.sounds(CRV, quiet=True), AudibleAlert.engage).any()

  def test_stock_for_other_cars_and_when_turned_off(self):
    stock = self.play(self.sounds(None), AudibleAlert.engage)
    for soundd in (self.sounds("HONDA_CIVIC"), self.sounds(CRV, looks=False)):
      np.testing.assert_array_equal(self.play(soundd, AudibleAlert.engage), stock)

  def test_stock_when_the_car_cannot_be_read(self):
    stock = self.play(self.sounds(None), AudibleAlert.engage)
    soundd = self.sounds(CRV)
    with mock.patch.object(soundd.car_chimes, "params", mock.Mock(get=mock.Mock(side_effect=OSError))):
      soundd.car_chimes._read()
    np.testing.assert_array_equal(self.play(soundd, AudibleAlert.engage), stock)
    self.params.put("CarParamsPersistent", b"not car params", block=True)
    np.testing.assert_array_equal(self.play(Soundd(), AudibleAlert.engage), stock)

  def test_follows_a_change_of_car(self):
    soundd = self.sounds(CRV)
    assert soundd.car_chimes.current is soundd.car_chimes.sounds[CRV]
    self.sounds(COROLLA)
    for _ in range(50):
      soundd.car_chimes.load_param()
    assert soundd.car_chimes.current is soundd.car_chimes.sounds[COROLLA]
    assert set(soundd.car_chimes.sounds) == set(CAR_LOOKS)
