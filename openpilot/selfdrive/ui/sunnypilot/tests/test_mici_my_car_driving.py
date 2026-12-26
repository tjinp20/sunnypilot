"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from unittest import mock

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car, my_car_driving as driving
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_driving_rules as rules, my_car_rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_driving_rules import Group
from openpilot.selfdrive.ui.sunnypilot.tests.test_mici_my_car import FakeToggle
from openpilot.selfdrive.ui.sunnypilot.tests.test_mici_my_car_driving_rules import ICBM, fresh_params
from openpilot.selfdrive.ui.sunnypilot.tests.test_mici_my_car_rules import COROLLA, CRV, car_params, ui_flags
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeMode


class FakeChoicePage:
  """Stands in for the page of choices: remembers what it was opened with, and whether it was closed."""

  def __init__(self, key, values, selected, is_metric, on_pick):
    self.key, self.values, self.selected, self.is_metric, self.pick = key, values, selected, is_metric, on_pick
    self.dismissed = False

  def dismiss(self):
    self.dismissed = True


class TestMyCarDrivingPages(OpenpilotTestCase):
  """The sub-pages, without a window: their cards are stand-ins, their logic and the params are real."""

  def start(self, platform: str, settings: dict[str, bool | int] | None = None, *, engaged: bool = False, offroad: bool = True,
            metric: bool = False):
    settings = settings or {}
    self.params = fresh_params(settings)
    switches = {key: value for key, value in settings.items() if isinstance(value, bool)}
    CP, CP_SP = car_params(platform, switches)
    has_long, has_icbm = ui_flags(CP, CP_SP, switches)

    self.pushed = []
    self.state = {"offroad": offroad}
    patchers = (
      mock.patch.object(ui_state, "params", self.params),
      mock.patch.object(ui_state, "CP", CP),
      mock.patch.object(ui_state, "CP_SP", CP_SP),
      mock.patch.object(ui_state, "has_longitudinal_control", has_long),
      mock.patch.object(ui_state, "has_icbm", has_icbm),
      mock.patch.object(ui_state, "is_metric", metric),
      mock.patch.object(ui_state, "update_params", lambda: None),
      mock.patch.object(ui_state, "is_offroad", lambda: self.state["offroad"]),
      mock.patch.object(type(ui_state), "engaged", new_callable=mock.PropertyMock, return_value=engaged),
      mock.patch.object(driving.rl, "get_time", lambda: 0.0),
      mock.patch.object(driving.gui_app, "push_widget", self.pushed.append),
      mock.patch.object(driving.gui_app, "get_active_widget", lambda: self.pushed[-1] if self.pushed else None),
      mock.patch.object(driving, "BigConfirmationDialog", lambda title, icon, confirm_callback: (title, confirm_callback)),
      mock.patch.object(driving, "ChoicePage", FakeChoicePage),
    )
    for patcher in patchers:
      patcher.start()
      self.addCleanup(patcher.stop)

  def open_group(self, group: Group):
    page = object.__new__(driving.DrivingOptionsPage)
    page._group = group
    page._offers = {}
    page._last_sync = 0.0
    page._choice_page = None
    page._slide_icon = None
    page._cards = {key: FakeToggle() for key in rules.GROUP_KEYS[group]}
    page._sync()
    return page

  def open_my_car(self):
    page = object.__new__(my_car.MyCarLayoutMici)
    page._platforms = {}
    page._offers = {}
    page._groups = {}
    page._last_sync = 0.0
    page._slide_icon = None
    page._info = mock.Mock()
    page._toggles = {key: FakeToggle() for key in my_car_rules.SETTING_KEYS}
    page._device_toggles = {switch.param: FakeToggle() for switch in my_car.DEVICE_SWITCHES}
    page._group_cards = {group: FakeToggle() for group in Group}
    page._states_card = FakeToggle()
    page._home_card = FakeToggle()
    page._shots_card = FakeToggle()
    page._drawn_card = FakeToggle()
    page._sync()
    return page

  def test_cards_show_the_current_values(self):
    self.start(COROLLA)
    mads = self.open_group(Group.MADS)
    assert mads._cards[rules.MADS_STEERING_MODE].value == "remain active"
    assert mads._cards[rules.MADS_UNIFIED].checked and mads._cards[rules.MADS_UNIFIED].value == "with cruise"
    assert mads._cards[rules.MADS_MAIN_CRUISE].checked

    lane = self.open_group(Group.LANE_CHANGE)
    assert lane._cards[rules.LANE_CHANGE_MODE].value == "nudge"
    assert not lane._cards[rules.ROAD_EDGE].checked and not lane._cards[rules.BLINKER_PAUSE].checked
    assert list(lane._offers) == [rules.LANE_CHANGE_MODE, rules.ROAD_EDGE, rules.BLINKER_PAUSE]

  def test_toggle_writes_and_the_speed_card_appears(self):
    self.start(CRV)
    lane = self.open_group(Group.LANE_CHANGE)
    lane._on_toggle(rules.BLINKER_PAUSE)
    assert self.params.get_bool(rules.BLINKER_PAUSE)
    assert lane._cards[rules.BLINKER_PAUSE].checked
    assert rules.BLINKER_SPEED in lane._offers
    assert lane._cards[rules.BLINKER_SPEED].value == "20 mph"

    lane._on_toggle(rules.BLINKER_PAUSE)
    assert not self.params.get_bool(rules.BLINKER_PAUSE)
    assert rules.BLINKER_SPEED not in lane._offers

  def test_speeds_follow_the_units(self):
    self.start(CRV, {rules.BLINKER_PAUSE: True}, metric=True)
    lane = self.open_group(Group.LANE_CHANGE)
    assert lane._cards[rules.BLINKER_SPEED].value == "20 km/h"
    lane._on_choose(rules.BLINKER_SPEED)
    assert self.pushed[0].values == rules.BLINKER_SPEEDS_KPH and self.pushed[0].is_metric

  def test_picking_a_value_writes_it_and_closes_the_choices(self):
    self.start(COROLLA)
    mads = self.open_group(Group.MADS)
    mads._on_choose(rules.MADS_STEERING_MODE)
    choices = self.pushed[0]
    assert (choices.key, choices.values, choices.selected) == (rules.MADS_STEERING_MODE, rules.STEERING_MODES, 0)

    choices.pick(rules.MadsSteeringModeOnBrake.PAUSE)
    assert rules.current(self.params, rules.MADS_STEERING_MODE) == rules.MadsSteeringModeOnBrake.PAUSE
    assert mads._cards[rules.MADS_STEERING_MODE].value == "pause"
    assert choices.dismissed and len(self.pushed) == 1  # no slide for this one

  def test_no_nudge_lane_changes_wait_for_the_slide(self):
    self.start(CRV)
    lane = self.open_group(Group.LANE_CHANGE)
    lane._on_choose(rules.LANE_CHANGE_MODE)
    choices = self.pushed[0]
    assert choices.values == rules.LANE_CHANGE_MODES and choices.selected == AutoLaneChangeMode.NUDGE

    choices.pick(AutoLaneChangeMode.ONE_SECOND)
    title, confirm = self.pushed[1]
    assert title == "slide to skip the nudge"
    assert rules.current(self.params, rules.LANE_CHANGE_MODE) == AutoLaneChangeMode.NUDGE  # nothing changes until the slide
    assert not choices.dismissed

    self.pushed.pop()  # the slide closes itself, then confirms
    confirm()
    assert rules.current(self.params, rules.LANE_CHANGE_MODE) == AutoLaneChangeMode.ONE_SECOND
    assert lane._cards[rules.LANE_CHANGE_MODE].value == "1 s"
    assert choices.dismissed

    # changing the wait, or going back to a nudge, asks nothing
    for mode, label in ((AutoLaneChangeMode.THREE_SECONDS, "3 s"), (AutoLaneChangeMode.NUDGE, "nudge"), (AutoLaneChangeMode.OFF, "off")):
      self.pushed.clear()
      lane._on_choose(rules.LANE_CHANGE_MODE)
      self.pushed[0].pick(mode)
      assert len(self.pushed) == 1
      assert rules.current(self.params, rules.LANE_CHANGE_MODE) == mode
      assert lane._cards[rules.LANE_CHANGE_MODE].value == label

  def test_locked_cards_say_why_and_take_no_changes(self):
    self.start(COROLLA, offroad=False)
    mads = self.open_group(Group.MADS)
    assert {card.value for card in mads._cards.values()} == {"car must be off"}
    mads._on_toggle(rules.MADS_UNIFIED)
    assert rules.current(self.params, rules.MADS_UNIFIED) is True  # still on
    mads._on_choose(rules.MADS_STEERING_MODE)
    assert not self.pushed

  def test_mads_options_wait_for_mads(self):
    self.start(CRV, {rules.MADS: False})
    mads = self.open_group(Group.MADS)
    assert {card.value for card in mads._cards.values()} == {"turn on mads first"}
    mads._on_toggle(rules.MADS_MAIN_CRUISE)
    assert rules.current(self.params, rules.MADS_MAIN_CRUISE) is True  # still on

  def test_lane_change_mode_is_locked_while_engaged(self):
    self.start(COROLLA, engaged=True, offroad=False)
    lane = self.open_group(Group.LANE_CHANGE)
    assert lane._cards[rules.LANE_CHANGE_MODE].value == "disengage first"
    lane._on_choose(rules.LANE_CHANGE_MODE)
    assert not self.pushed
    lane._on_toggle(rules.ROAD_EDGE)  # the rest stays open, as on the big screen
    assert self.params.get_bool(rules.ROAD_EDGE)

  def test_car_starting_while_the_choices_are_open_changes_nothing(self):
    self.start(COROLLA)
    mads = self.open_group(Group.MADS)
    mads._on_choose(rules.MADS_STEERING_MODE)
    choices = self.pushed[0]

    self.state["offroad"] = False
    choices.pick(rules.MadsSteeringModeOnBrake.DISENGAGE)
    assert rules.current(self.params, rules.MADS_STEERING_MODE) == rules.MadsSteeringModeOnBrake.REMAIN_ACTIVE
    assert mads._cards[rules.MADS_STEERING_MODE].value == "car must be off"
    assert choices.dismissed

  def test_value_set_somewhere_else_still_shows(self):
    # the big screen and sunnylink take any multiple of 5, and any short press step from 1 to 10
    self.start(CRV, {ICBM: True, rules.ACC_STEPS: True, rules.ACC_SHORT: 7, rules.BLINKER_PAUSE: True, rules.BLINKER_SPEED: 65})
    assert self.open_group(Group.CRUISE_STEPS)._cards[rules.ACC_SHORT].value == "7 mph"
    assert self.open_group(Group.LANE_CHANGE)._cards[rules.BLINKER_SPEED].value == "65 mph"

  def test_cruise_steps_on_the_crv_with_icbm(self):
    self.start(CRV, {ICBM: True})
    steps = self.open_group(Group.CRUISE_STEPS)
    assert list(steps._offers) == [rules.ACC_STEPS]
    steps._on_toggle(rules.ACC_STEPS)
    assert list(steps._offers) == [rules.ACC_STEPS, rules.ACC_SHORT, rules.ACC_LONG]
    assert (steps._cards[rules.ACC_SHORT].value, steps._cards[rules.ACC_LONG].value) == ("1 mph", "5 mph")

    steps._on_choose(rules.ACC_LONG)
    self.pushed[0].pick(10)
    assert rules.current(self.params, rules.ACC_LONG) == 10
    assert steps._cards[rules.ACC_LONG].value == "10 mph"

  def test_my_car_page_shows_the_groups_each_car_gets(self):
    self.start(COROLLA)
    assert list(self.open_my_car()._groups) == [Group.MADS, Group.LANE_CHANGE]

    self.start(CRV)
    assert list(self.open_my_car()._groups) == [Group.MADS, Group.LANE_CHANGE]

    self.start(CRV, {ICBM: True})
    page = self.open_my_car()
    assert list(page._groups) == [Group.MADS, Group.LANE_CHANGE, Group.CRUISE_STEPS]
    assert [page._group_cards[group].value for group in Group] == ["brake and buttons", "and blinker options", "speed button sizes"]

  def test_my_car_page_says_why_a_group_is_locked(self):
    self.start(COROLLA, offroad=False)
    page = self.open_my_car()
    assert page._group_cards[Group.MADS].value == "car must be off"
    assert page._group_cards[Group.LANE_CHANGE].value == "and blinker options"  # open while driving

    self.start(CRV, {rules.MADS: False})
    assert self.open_my_car()._group_cards[Group.MADS].value == "turn on mads first"

  def test_every_card_has_text(self):
    for group in Group:
      assert group in driving.GROUP_TEXT
      for key in rules.GROUP_KEYS[group]:
        assert driving.TEXT[key].title and driving.describe(key), key
    for key in (rules.MADS_STEERING_MODE, rules.LANE_CHANGE_MODE):
      for value in rules.choices(key):
        assert driving.choice_label(key, value, False) and driving.choice_hint(key, value), (key, value)
    assert set(driving.LOCK_HINT) == set(rules.Lock) - {rules.Lock.NONE}
