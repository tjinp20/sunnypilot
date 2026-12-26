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
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.strip_light import (ACCENT_STRENGTH, ELECTRIC, GREEN, MARGIN, ON_BATTERY, WHITE, WITH_ENGINE,
                                                                       EdgeLight, ElectricLight, SignalLight, SteeringLight, pulse)
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.sunnypilot.selfdrive.ui.car_looks import CAR_LOOKS, car_look

BLUE = CAR_LOOKS["HONDA_CRV_6G"].accent
FRAME = 1 / 60


class TestElectricLight(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.light, self.now = ElectricLight(), 50.0

  def run_for(self, seconds: float, off: bool | None) -> list[float | None]:
    flows = []
    for _ in range(round(seconds / FRAME)):
      self.now += FRAME
      self.light.update(self.now, off)
      flows.append(self.light.flow(self.now))
    return flows

  def close(self, edge, tint, strength):
    np.testing.assert_allclose(edge[0], tint, atol=1)
    np.testing.assert_allclose(edge[1], strength, atol=0.01)

  def test_every_other_car_keeps_its_look(self):
    for accent in (BLUE, None):
      self.run_for(3, None)
      assert self.light.edge(accent) == (accent, ACCENT_STRENGTH) and self.light.level == 0

  def test_bright_on_battery_and_faint_with_the_engine(self):
    self.run_for(2, True)
    self.close(self.light.edge(BLUE), ELECTRIC, ON_BATTERY)
    self.run_for(2, False)
    self.close(self.light.edge(BLUE), BLUE, WITH_ENGINE)
    assert self.light.level == 0

  def test_without_car_looks_there_is_only_the_electric_light(self):
    self.run_for(2, True)
    self.close(self.light.edge(None), ELECTRIC, ON_BATTERY)
    self.run_for(2, False)
    assert self.light.edge(None) == (None, ACCENT_STRENGTH)  # so an engage light is still green

  def test_nothing_jumps(self):
    strengths = []
    for off in (None, False, True, False, True, None):
      for _ in range(90):
        self.run_for(FRAME, off)
        strengths.append(self.light.edge(BLUE)[1])
    assert max(abs(np.diff(strengths))) < 0.05

  def test_light_runs_out_only_when_the_engine_goes_off(self):
    assert not any(flow is not None for off in (None, True, False) for flow in self.run_for(2, off))
    flows = [flow for flow in self.run_for(3, True) if flow is not None]
    assert flows == sorted(flows) and flows[0] < 0.05 and flows[-1] > 0.95

  def test_old_news_after_an_alert(self):
    self.run_for(2, False)
    self.now += 5  # the strip was not there
    assert self.run_for(FRAME, True) == [None]
    self.close(self.light.edge(BLUE), ELECTRIC, ON_BATTERY)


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


class TestSignalLight(OpenpilotTestCase):
  def test_follows_the_blinker(self):
    light = SignalLight()
    for left, right, side in ((False, False, 0), (True, False, -1), (False, True, 1), (True, True, 0)):  # both are the hazard lights
      light.update(1.0, left, right, False)
      assert light.side == side

  def test_stays_until_the_lane_change_is_over(self):
    light = SignalLight()
    light.update(1.0, True, False, False)
    light.update(2.0, True, False, True)
    light.update(3.0, False, False, True)  # the blinker went off by itself
    assert light.side == -1
    light.update(4.0, False, False, False)
    assert light.side == 0
    light.update(5.0, False, False, True)  # no blinker, no side
    assert light.side == 0

  def test_runs_over_and_over(self):
    light = SignalLight()
    assert light.progress(1.0) is None
    light.update(10.0, False, True, False)
    runs = [light.progress(10 + i / 100) for i in range(400)]
    starts = [i for i in range(1, 400) if runs[i] is not None and runs[i - 1] is None]
    assert len(starts) == 4 and runs[0] == 0
    assert all(run is None or 0 <= run < 1 for run in runs)

  def test_two_pulses(self):
    ages = np.arange(-0.5, 5, 0.01)
    levels = np.array([pulse(age) for age in ages])
    assert levels.max() > 0.99 and levels[ages < 0].max() == 0 and levels[ages > 1.3].max() == 0
    assert ((levels[1:-1] > levels[:-2]) & (levels[1:-1] > levels[2:])).sum() == 2


class TestEdgeLight(OpenpilotTestCase):
  def test_signal_light_only_on_the_side_you_signal(self):
    with mock.patch.object(strip_light.rl, "load_texture_from_image"), mock.patch.object(strip_light.rl, "update_texture"):
      edge = EdgeLight(524, 54)
    for side in (-1, 1):
      middles = []
      for progress in np.linspace(0.1, 0.9, 9):
        left, pixels = edge.flow_pixels(BLUE, side, progress)
        light = np.zeros(edge.w)
        light[left:left + pixels.shape[1]] = pixels[..., 3].sum(axis=0)
        wrong = light[edge.w // 2 + 72:] if side < 0 else light[:edge.w // 2 - 72]
        assert wrong.max(initial=0) == 0
        middles.append(side * float(light.argmax()))
      assert middles == sorted(middles)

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

  def test_the_running_light_is_what_it_looks_like_written_out(self):
    """Only the top half and the rim are worked out. This is the whole light, pixel by pixel."""
    for width, height in ((512, 72), (100, 55)):
      with mock.patch.object(strip_light.rl, "load_texture_from_image"):
        edge = EdgeLight(width, height)
      yy, xx = np.mgrid[:edge.h, :edge.w].astype(np.float32) + 0.5 - MARGIN
      distance = np.hypot(xx - np.clip(xx, height / 2, width - height / 2), yy - height / 2) - height / 2
      rim = np.exp(-(distance / 1.7) ** 2)
      halo = np.where(distance > 0, np.exp(-np.maximum(distance, 0) / 4.5) * 0.55, np.exp(np.minimum(distance, 0) / 7) * 0.40)
      np.testing.assert_array_equal(edge._edge, (255 * np.clip(rim + halo * 0.6, 0, 1)).astype(np.uint8))
      for tint in (BLUE, WHITE, (12.7, 200.3, 90.9)):
        for sweep in (0.0, 0.31, 0.5, 1.0):
          left, pixels = edge.band_pixels(tint, sweep)
          part = slice(left, left + pixels.shape[1])
          band = np.exp(-((xx[:, part] - (-60 + (width + 120) * sweep)) / strip_light.BAND) ** 2)
          white = (rim[:, part] * band * 0.55)[..., None]
          rgb = np.array(tint, np.float32) * (1 - white) + 255 * white
          alpha = 255 * np.clip((rim + halo)[:, part] * band, 0, 1)
          np.testing.assert_allclose(pixels, np.dstack([rgb, alpha]).astype(np.uint8), atol=1)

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
