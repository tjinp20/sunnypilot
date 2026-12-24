"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace
from unittest import mock

import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.onroad import status_strip, strip_light
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.strip_light import ACCENT_STRENGTH, GREEN, MARGIN, WHITE, EdgeLight, SteeringLight
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.sunnypilot.selfdrive.ui.car_looks import CAR_LOOKS, car_look

BLUE = CAR_LOOKS["HONDA_CRV_6G"].accent
FRAME = 1 / 60


class TestSteeringLight(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.light, self.now = SteeringLight(), 50.0

  def run_for(self, seconds: float, on: bool, accent=None, glow=True):
    """Every frame's light, over this many seconds."""
    frames = []
    for _ in range(round(seconds / FRAME)):
      self.now += FRAME
      self.light.update(self.now, on)
      frames.append(self.light.light(self.now, accent, glow))
    return frames

  def test_dark_when_nothing_changes(self):
    for on in (False, True):
      with self.subTest(on=on):
        self.light = SteeringLight()  # also when the screen comes up while already steering
        assert all(strength == 0 and sweep is None for _, strength, sweep in self.run_for(2, on))

  def test_light_runs_along_once_when_steering_turns_on(self):
    self.run_for(1, False)
    frames = self.run_for(3, True)
    sweeps = [sweep for _, _, sweep in frames if sweep is not None]
    assert sweeps == sorted(sweeps) and sweeps[0] < 0.05 and sweeps[-1] > 0.95
    assert len(sweeps) * FRAME <= strip_light.SWEEP_SECONDS + FRAME
    assert {tint for tint, _, _ in frames} == {GREEN}
    assert frames[-1][1] < 0.01  # and it is over

  def test_white_fade_when_it_turns_off(self):
    self.run_for(1, False)
    self.run_for(3, True)
    frames = self.run_for(2, False)
    assert all(sweep is None for _, _, sweep in frames)
    assert {tint for tint, _, _ in frames} == {WHITE}
    strengths = [strength for _, strength, _ in frames]
    assert strengths == sorted(strengths, reverse=True) and strengths[0] > 0.4 and strengths[-1] < 0.01

  def test_a_cars_color_stays_and_flashes_white_at_the_end(self):
    frames = self.run_for(1, False, BLUE) + self.run_for(3, True, BLUE)
    assert all(tint == BLUE and strength >= ACCENT_STRENGTH for tint, strength, _ in frames)
    frames = self.run_for(2, False, BLUE)
    assert min(frames[0][0]) > 240 and frames[-1][0] == BLUE
    assert all(strength >= ACCENT_STRENGTH for _, strength, _ in frames)

  def test_glow_turned_off_leaves_the_cars_color(self):
    self.run_for(1, False, BLUE, glow=False)
    for on in (True, False):
      assert set(self.run_for(2, on, BLUE, glow=False)) == {(BLUE, ACCENT_STRENGTH, None)}
      assert set(self.run_for(2, not on, None, glow=False)) == {(GREEN, 0.0, None)}
      self.run_for(1, on)

  def test_nothing_plays_late_after_an_alert(self):
    self.run_for(1, False)
    self.run_for(2, True)
    self.now += 3  # an alert was up, and steering stopped behind it
    assert all(strength == 0 for _, strength, _ in self.run_for(2, False))


class TestEdgeLight(OpenpilotTestCase):
  def test_the_running_light_stays_on_the_strip(self):
    with mock.patch.object(strip_light.rl, "load_texture_from_image"), mock.patch.object(strip_light.rl, "update_texture"):
      for width in (524, 262, 100):  # full, next to the navigation panel, and narrower than the light itself
        edge = EdgeLight(width, 54)
        middles = []
        for sweep in np.linspace(0, 1, 11):
          left, pixels = edge.band_pixels(GREEN, sweep)
          assert left >= 0 and left + pixels.shape[1] <= edge.w and pixels.shape[0] == edge.h
          assert pixels.dtype == np.uint8 and pixels.flags["C_CONTIGUOUS"]
          middles.append(left + pixels[..., 3].sum(axis=0).argmax())
        assert middles == sorted(middles) and middles[0] <= MARGIN + 2 and middles[-1] >= edge.w - MARGIN - 2

  def test_status_that_counts_as_steering(self):
    expected = {UIStatus.ENGAGED: True, UIStatus.LAT_ONLY: True, UIStatus.OVERRIDE: True, UIStatus.LONG_ONLY: False, UIStatus.DISENGAGED: False}
    assert set(expected) == set(UIStatus)
    for status, on in expected.items():
      with mock.patch.object(ui_state, "status", status):
        assert status_strip.steering_on() == on

  def test_only_known_cars_have_a_color(self):
    assert car_look(None) is None
    for car, accent in (("HONDA_CRV_6G", (84, 170, 255)), ("TOYOTA_COROLLA_TSS2", (178, 112, 255)), ("HONDA_CIVIC", None), ("", None)):
      CP = SimpleNamespace(carFingerprint=car)
      with mock.patch.object(ui_state, "CP", CP), mock.patch.object(ui_state, "received_since_started", lambda service: False):
        with mock.patch.object(ui_state, "car_looks", True):
          assert status_strip.car_accent() == accent
        with mock.patch.object(ui_state, "car_looks", False):
          assert status_strip.car_accent() is None

  def test_the_looks_are_for_cars_that_exist(self):
    from opendbc.car.values import PLATFORMS
    assert set(CAR_LOOKS) <= set(PLATFORMS)
