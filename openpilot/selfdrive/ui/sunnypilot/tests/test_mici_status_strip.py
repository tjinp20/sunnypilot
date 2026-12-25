"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

from types import SimpleNamespace
from unittest import mock

import raylib_nb as rl

from openpilot.cereal import log
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.mici.onroad import status
from openpilot.selfdrive.ui.sunnypilot.mici.onroad import status_strip
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.status_strip import GREEN, WHITE, OFF, TEXT, LimitSign, Note, RoadName, StatusStrip, Swap
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.sunnypilot.selfdrive.ui.speed_notes import Why
from openpilot.sunnypilot.selfdrive.ui.stop_helper import Notice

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

    # the sign between the two speeds takes more room than the divider
    signed = 2 * status_strip.SIGN_GAP + status_strip.SIGN_W
    need = base + signed + set_speed_w
    assert status_strip.fit(need, speed_w, label_w, set_speed_w, icons_w, 0, signed)[2]
    assert not status_strip.fit(need - 1, speed_w, label_w, set_speed_w, icons_w, 0, signed)[2] and fit(need - 1)[2]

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

  def test_makes_way_for_every_alert_but_the_lane_change_prompt(self):
    from openpilot.selfdrive.selfdrived.events import EVENTS, EVENT_NAME, ET
    AlertStatus = log.SelfdriveState.AlertStatus
    stays = set()
    with mock.patch.object(ui_state, 'lane_change_light', True):
      for event, types in EVENTS.items():
        for alert_type in vars(ET).values():
          if isinstance(alert_type, str) and alert_type in types:
            name = f"{EVENT_NAME[event]}/{alert_type}"
            for alert_status in (AlertStatus.normal, AlertStatus.userPrompt, AlertStatus.critical):
              if status_strip.stays_under(SimpleNamespace(alert_type=name, status=alert_status)):
                assert alert_status == AlertStatus.normal
                stays.add(EVENT_NAME[event])
    assert stays == {'preLaneChangeLeft', 'preLaneChangeRight', 'laneChange'}

  def test_light_turned_off_makes_way_for_all_of_them(self):
    with mock.patch.object(ui_state, 'lane_change_light', False):
      for name in status_strip.LANE_CHANGE_PROMPTS:
        assert not status_strip.stays_under(SimpleNamespace(alert_type=f"{name}/warning", status=log.SelfdriveState.AlertStatus.normal))

  def test_night_tones(self):
    for tint in (GREEN, WHITE, OFF, TEXT):
      assert rgba(status_strip.night_tone(tint, 0)) == rgba(tint)
      dark = status_strip.night_tone(tint, 1)
      assert dark.a == tint.a and max(dark.r, dark.g, dark.b) < 0.7 * 255
    r, g, b, _ = rgba(status_strip.night_tone(GREEN, 1))
    assert g > 2 * max(r, b)  # who is steering stays green
    r, g, b, _ = rgba(status_strip.night_tone(WHITE, 1))
    assert r > g > b

  def test_timer_text(self):
    assert [status_strip.timer_text(s) for s in (0, 9.9, 34, 60, 754)] == ["0:00", "0:09", "0:34", "1:00", "12:34"]

  def test_road_name_gets_smaller_before_it_is_cut(self):
    def measure(words: str, size: int) -> float:
      return len(words) * size / 2
    assert status_strip.fit_road("Main St", 200, measure) == ("Main St", 27)
    assert status_strip.fit_road("Lakeview Drive", 180, measure) == ("Lakeview Drive", 24)
    name, size = status_strip.fit_road("Martin Luther King Jr Boulevard", 200, measure)
    assert size == 21 and name.endswith("...") and not name.endswith(" ...") and measure(name, size) <= 200

  def test_one_thing_at_a_time(self):
    swap = Swap()
    swap.jump("set speed")
    seen = []
    for _ in range(60):
      swap.update("timer", 1 / 60)
      seen.append((swap.shown, swap.alpha))
    faded = [alpha for shown, alpha in seen if shown == "set speed"]
    assert faded == sorted(faded, reverse=True) and seen[-1] == ("timer", 1.0)

  def test_road_name_survives_a_junction(self):
    road, now = RoadName(), 0.0
    for name, seconds, shown in (("Main St", 2, "Main St"), ("", 3, "Main St"), ("Lakeview Dr", 2, "Lakeview Dr"), ("", 8, "")):
      for _ in range(seconds * 60):
        now += 1 / 60
        road.update(now, name, 1 / 60, jump=False)
      assert road.swap.shown == shown
    assert road.opened == 0  # and the words are back

  def test_a_note_takes_the_place_of_the_road_name_for_a_while(self):
    road, now = RoadName(), 0.0
    for note, seconds, shown in ((None, 2, "Main St"), (Note.CURVE, 2, Note.CURVE), (None, 2, "Main St")):
      for _ in range(seconds * 60):
        now += 1 / 60
        road.update(now, "Main St", 1 / 60, jump=False, note=note)
      assert road.swap.shown == shown and road.opened == 1.0

  def test_a_note_shows_without_road_names_too(self):
    road, now = RoadName(), 0.0
    for note, opened in ((Note.TRAFFIC, 1.0), (None, 0.0)):
      for _ in range(120):
        now += 1 / 60
        road.update(now, "", 1 / 60, jump=False, note=note)
      assert road.opened == opened

  def test_no_street_name_until_there_is_gps(self):
    sm = mock.MagicMock(valid={'liveMapDataSP': False})
    sm.__getitem__.side_effect = {'liveMapDataSP': SimpleNamespace(roadName=" Main St ")}.__getitem__
    with mock.patch.object(ui_state, 'sm', sm), mock.patch.object(ui_state, 'road_name_toggle', True):
      assert status_strip.street_name() == ""  # nothing came in yet
      with mock.patch.object(ui_state, 'received_since_started', lambda service: True):
        assert status_strip.street_name() == ""  # the street of the drive before this one
        sm.valid['liveMapDataSP'] = True
        assert status_strip.street_name() == "Main St"
        with mock.patch.object(ui_state, 'road_name_toggle', False):
          assert status_strip.street_name() == ""

  def test_one_note_at_a_time(self):
    slowdown = SimpleNamespace(why=None)
    traffic = SimpleNamespace(seconds=None, cleared=None)
    with (mock.patch.object(ui_state, 'slowdown', slowdown), mock.patch.object(ui_state, 'drive_tracker', SimpleNamespace(traffic=traffic)),
          mock.patch.object(ui_state, 'speed_sign', SimpleNamespace(limit=45))):
      assert status_strip.current_note() is None
      traffic.seconds = 14 * 60 + 50
      assert status_strip.current_note() == (Note.TRAFFIC, "Traffic 14 min")
      slowdown.why = Why.LIMIT
      assert status_strip.current_note() == (Note.LIMIT, "New limit 45")
      slowdown.why = Why.CURVE
      assert status_strip.current_note() == (Note.CURVE, "Curve ahead")
      with mock.patch.object(ui_state, 'slow_notes', False):
        assert status_strip.current_note() == (Note.TRAFFIC, "Traffic 14 min")
        with mock.patch.object(ui_state, 'traffic_timer', False):
          assert status_strip.current_note() is None
      slowdown.why, traffic.seconds, traffic.cleared = None, None, 75 * 60
      assert status_strip.current_note() == (Note.CLEAR, "Clear after 1:15 h")

  def test_sign_turns_over_to_a_new_number(self):
    sign, seen = LimitSign(), []
    sign.update(45, True, False, 0, jump=True)
    assert (sign._limit, sign._face, sign.there) == (45, 1.0, 1.0)
    for _ in range(40):
      sign.update(35, True, False, 1 / 60, jump=False)
      seen.append((sign._limit, sign._face))
    faces = [face for _, face in seen]
    turn = faces.index(min(faces))
    assert {limit for limit, _ in seen[:turn]} == {45} and {limit for limit, _ in seen[turn:]} == {35} and faces[-1] == 1.0

  def test_sign_comes_and_goes(self):
    sign = LimitSign()
    sign.update(45, True, False, 0, jump=True)
    for _ in range(60):
      sign.update(None, False, False, 1 / 60, jump=False)
    assert sign.there == 0 and sign._limit == 45  # still the old number while it fades
    sign.update(65, True, False, 1 / 60, jump=False)
    assert sign._limit == 65  # and never the old one again

  def test_what_shows_next_to_your_speed(self):
    helper = SimpleNamespace(notice=None, stopped=None, notice_age=0.0)
    with mock.patch.object(ui_state, 'stop_helper', helper), mock.patch.object(ui_state, 'standstill_timer', True, create=True):
      assert StatusStrip._left_wanted() == "set speed"
      helper.stopped = 1.0
      assert StatusStrip._left_wanted() == "set speed"  # a short stop is not a wait
      helper.stopped = 3.0
      assert StatusStrip._left_wanted() == "timer"
      helper.notice = Notice.GREEN_LIGHT
      assert StatusStrip._left_wanted() == Notice.GREEN_LIGHT
      helper.notice = None
      with mock.patch.object(ui_state, 'standstill_timer', False, create=True):
        assert StatusStrip._left_wanted() == "set speed"
