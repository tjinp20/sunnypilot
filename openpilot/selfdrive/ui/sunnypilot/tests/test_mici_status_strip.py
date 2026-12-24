"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

from types import SimpleNamespace
from unittest import mock

import raylib_nb as rl

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.mici.onroad import status
from openpilot.selfdrive.ui.sunnypilot.mici.onroad import status_strip
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.status_strip import GREEN, WHITE, OFF, StatusStrip
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus

CONTENT = rl.Rectangle(0, 0, 536, 240)


def rgba(color: rl.Color) -> tuple[int, int, int, int]:
  return color.r, color.g, color.b, color.a


class TestMiciStatusStrip(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    patchers = (
      mock.patch.object(status.rl, 'get_time', lambda: 100.0),
      mock.patch.object(ui_state.sm, 'frame', 0),  # the fade steps once per frame, and no frame has run yet
      mock.patch.object(ui_state, 'received_since_started', lambda service: False),
      mock.patch.object(ui_state, 'CP', SimpleNamespace(brand='honda')),
    )
    for patcher in patchers:
      patcher.start()
      self.addCleanup(patcher.stop)

  def _items(self, ui_status: UIStatus, sp_controls_speed: bool, car_cruise_on: bool = False):
    strip = object.__new__(StatusStrip)
    strip._txt_wheel = strip._txt_dial = None
    strip._status = status.StatusFade(0.1)  # a new fade starts at the current status
    strip._car_cruise_filter = FirstOrderFilter(float(car_cruise_on), 0.1, 0.05)
    with mock.patch.object(ui_state, 'status', ui_status), mock.patch.object(ui_state, 'has_longitudinal_control', sp_controls_speed):
      (_, steering_word, steering, _), (_, speed_word, speed, _) = strip._items()
    return steering_word, rgba(steering), speed_word, rgba(speed)

  def test_green_only_where_sunnypilot_is_in_control(self):
    expected = {
      UIStatus.ENGAGED: (GREEN, GREEN),
      UIStatus.LAT_ONLY: (GREEN, OFF),
      UIStatus.LONG_ONLY: (OFF, GREEN),
      UIStatus.OVERRIDE: (WHITE, WHITE),
      UIStatus.DISENGAGED: (OFF, OFF),
    }
    assert set(expected) == set(UIStatus)
    for ui_status, (steering, speed) in expected.items():
      with self.subTest(status=ui_status):
        steering_word, steering_color, speed_word, speed_color = self._items(ui_status, sp_controls_speed=True)
        assert (steering_word, speed_word) == ("Steering", "Speed")
        assert steering_color == rgba(steering)
        assert speed_color == rgba(speed)

  def test_car_cruise_is_named_and_never_green(self):
    for ui_status in UIStatus:
      for car_cruise_on in (False, True):
        with self.subTest(status=ui_status, car_cruise_on=car_cruise_on):
          _, _, speed_word, speed_color = self._items(ui_status, sp_controls_speed=False, car_cruise_on=car_cruise_on)
          assert speed_word == "Honda"
          assert speed_color == rgba(WHITE if car_cruise_on else OFF)

  def test_steering_shows_when_the_car_keeps_the_speed(self):
    _, steering_color, _, _ = self._items(UIStatus.LAT_ONLY, sp_controls_speed=False)
    assert steering_color == rgba(GREEN)

  def test_car_cruise_label(self):
    for brand, label in (('honda', 'Honda'), ('toyota', 'Toyota'), ('gm', 'GM'), ('mock', 'Car'), ('', 'Car')):
      with self.subTest(brand=brand), mock.patch.object(ui_state, 'CP', SimpleNamespace(brand=brand)):
        assert status_strip.car_cruise_label() == label
    with mock.patch.object(ui_state, 'CP', None):
      assert status_strip.car_cruise_label() == 'Car'

  def test_fit_drops_the_label_then_the_words_then_the_set_speed(self):
    speed_w, label_w, set_speed_w, icons_w, words_w = 52, 48, 40, 83, 190
    base = 2 * status_strip.PADDING + speed_w + status_strip.MIN_GAP + icons_w
    set_speed = 2 * status_strip.DIVIDER_GAP + status_strip.DIVIDER_WIDTH + set_speed_w
    label = label_w + status_strip.SET_LABEL_GAP

    def fit(width):
      return status_strip.fit(width, speed_w, label_w, set_speed_w, icons_w, words_w)

    # (set speed label, item words, set speed)
    assert fit(base + set_speed + label + words_w) == (True, True, True)
    assert fit(base + set_speed + label + words_w - 1) == (False, True, True)
    assert fit(base + set_speed + words_w - 1) == (False, False, True)
    assert fit(base + set_speed - 1) == (False, False, False)

  def test_strip_stays_inside_the_view_below_the_hud(self):
    strip = status_strip.strip_rect(CONTENT)
    hud = status_strip.area_above(CONTENT)
    assert strip.x >= CONTENT.x and strip.x + strip.width <= CONTENT.x + CONTENT.width
    assert strip.y + strip.height <= CONTENT.y + CONTENT.height
    assert (hud.x, hud.y, hud.width) == (CONTENT.x, CONTENT.y, CONTENT.width)
    assert strip.y <= hud.y + hud.height <= strip.y + 4

  def test_background_is_a_pill(self):
    pixels = status_strip.pill_pixels(524, 54)
    assert pixels.shape == (54, 524, 4) and pixels.dtype.name == 'uint8'
    for y, x in ((0, 0), (0, 523), (53, 0), (53, 523)):
      assert pixels[y, x, 3] == 0  # corners are cut away
    assert tuple(pixels[27, 262]) == status_strip.FILL

  def test_setting_is_on_until_turned_off(self):
    params = Params()
    assert params.get("StatusStrip") is None  # a device that has never seen the switch
    with mock.patch.object(ui_state, 'params', params), mock.patch.object(ui_state, 'CP', None), mock.patch.object(ui_state, 'CP_SP', None):
      ui_state.update_params()
      assert ui_state.status_strip
      params.put_bool("StatusStrip", False, block=True)
      ui_state.update_params()
      assert not ui_state.status_strip
      params.put_bool("StatusStrip", True, block=True)
      ui_state.update_params()
      assert ui_state.status_strip

  def test_off_switch(self):
    with mock.patch.object(status_strip.gui_app, 'sunnypilot_ui', lambda: True):
      with mock.patch.object(status_strip, 'ENABLED', True), mock.patch.object(ui_state, 'status_strip', True):
        assert status_strip.enabled()
      # the "status strip" switch on the my car page
      with mock.patch.object(status_strip, 'ENABLED', True), mock.patch.object(ui_state, 'status_strip', False):
        assert not status_strip.enabled()
      with mock.patch.object(status_strip, 'ENABLED', False), mock.patch.object(ui_state, 'status_strip', True):
        assert not status_strip.enabled()
    with mock.patch.object(status_strip.gui_app, 'sunnypilot_ui', lambda: False), mock.patch.object(status_strip, 'ENABLED', True):
      assert not status_strip.enabled()
