"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from unittest import mock

from opendbc.car.toyota.values import ToyotaFlags
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_driving_rules as rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_driving_rules import Group, Lock
from openpilot.selfdrive.ui.sunnypilot.tests.test_mici_my_car_rules import COROLLA, CRV, car_params, ui_flags
from openpilot.sunnypilot.mads.helpers import MadsSteeringModeOnBrake, read_steering_mode_param
from openpilot.sunnypilot.selfdrive.car.cruise_ext import VCruiseHelperSP
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AUTO_LANE_CHANGE_TIMER, AutoLaneChangeController, AutoLaneChangeMode
from openpilot.sunnypilot.selfdrive.controls.lib.blinker_pause_lateral import BlinkerPauseLateral

# Nothing here imports the UI, so these run without a window.

RIVIAN = "RIVIAN_R1"  # a car with limited MADS support
ICBM = "IntelligentCruiseButtonManagement"


def fresh_params(settings: dict[str, bool | int] | None = None) -> Params:
  """Params as on a device where nothing was ever changed, then these settings."""
  params = Params()
  params.clear_all()  # one test may set up several cars, one after another
  for key, value in (settings or {}).items():
    if isinstance(value, bool):
      params.put_bool(key, value, block=True)
    else:
      params.put(key, value, block=True)
  return params


def options(platform: str, settings: dict[str, bool | int] | None = None, *, engaged: bool = False, offroad: bool = True,
            flags: int = 0) -> dict[Group, dict[str, rules.Offer]]:
  """The driving options for a car, from CarParams built the way card.py builds them and the real params."""
  settings = settings or {}
  params = fresh_params(settings)
  switches = {key: value for key, value in settings.items() if isinstance(value, bool)}
  CP, CP_SP = car_params(platform, switches, flags)
  has_long, has_icbm = ui_flags(CP, CP_SP, switches)
  facts = rules.read_facts(params, CP, CP_SP, has_long=has_long, has_icbm=has_icbm, engaged=engaged, offroad=offroad)
  return {group: {offer.key: offer for offer in offers} for group, offers in rules.offered_options(CP, facts).items()}


class TestMyCarDrivingRules(OpenpilotTestCase):
  def test_both_cars_get_mads_and_lane_change_options(self):
    for platform in (COROLLA, CRV):
      groups = options(platform)
      assert list(groups) == [Group.MADS, Group.LANE_CHANGE], platform
      assert list(groups[Group.MADS]) == [rules.MADS_STEERING_MODE, rules.MADS_UNIFIED, rules.MADS_MAIN_CRUISE]
      # no blind spot card without blind spot monitoring, no speed card until pause on blinker is on
      assert list(groups[Group.LANE_CHANGE]) == [rules.LANE_CHANGE_MODE, rules.ROAD_EDGE, rules.BLINKER_PAUSE]
      assert all(offer.enabled for offers in groups.values() for offer in offers.values())

  def test_cruise_steps_only_where_sunnypilot_owns_the_set_speed(self):
    # the Corolla's cruise computer keeps the speed, so the big screen never enables the steps there
    CP, _ = car_params(COROLLA)
    assert CP.openpilotLongitudinalControl and CP.pcmCruise
    assert Group.CRUISE_STEPS not in options(COROLLA)
    assert Group.CRUISE_STEPS not in options(COROLLA, {rules.ACC_STEPS: True})

    # the CR-V gets them once ICBM presses the cruise buttons
    assert Group.CRUISE_STEPS not in options(CRV)
    steps = options(CRV, {ICBM: True})[Group.CRUISE_STEPS]
    assert list(steps) == [rules.ACC_STEPS] and steps[rules.ACC_STEPS].enabled

    # the step sizes show once the toggle is on
    steps = options(CRV, {ICBM: True, rules.ACC_STEPS: True})[Group.CRUISE_STEPS]
    assert list(steps) == [rules.ACC_STEPS, rules.ACC_SHORT, rules.ACC_LONG]

    # only while the car is off
    steps = options(CRV, {ICBM: True, rules.ACC_STEPS: True}, offroad=False)[Group.CRUISE_STEPS]
    assert [offer.lock for offer in steps.values()] == [Lock.CAR_ON] * 3
    assert rules.group_lock(list(steps.values())) == Lock.CAR_ON

  def test_mads_options_need_mads_on_and_the_car_off(self):
    mads = options(CRV, offroad=False)[Group.MADS]
    assert {offer.lock for offer in mads.values()} == {Lock.CAR_ON}
    assert rules.group_lock(list(mads.values())) == Lock.CAR_ON

    mads = options(COROLLA, {rules.MADS: False})[Group.MADS]
    assert {offer.lock for offer in mads.values()} == {Lock.MADS_OFF}
    assert rules.group_lock(list(mads.values())) == Lock.MADS_OFF

    # the car being on wins: turning MADS on would not unlock them
    mads = options(COROLLA, {rules.MADS: False}, offroad=False)[Group.MADS]
    assert {offer.lock for offer in mads.values()} == {Lock.CAR_ON}

  def test_limited_mads_cars_get_no_mads_options(self):
    groups = options(RIVIAN)
    assert Group.MADS not in groups
    assert Group.LANE_CHANGE in groups

  def test_lane_change_mode_does_not_change_while_engaged(self):
    lane = options(COROLLA, engaged=True, offroad=False)[Group.LANE_CHANGE]
    assert lane[rules.LANE_CHANGE_MODE].lock == Lock.ENGAGED
    assert lane[rules.ROAD_EDGE].enabled and lane[rules.BLINKER_PAUSE].enabled
    assert rules.group_lock(list(lane.values())) == Lock.NONE  # the page still opens

    lane = options(COROLLA, offroad=False)[Group.LANE_CHANGE]
    assert lane[rules.LANE_CHANGE_MODE].enabled  # car on, not engaged: same as the big screen

  def test_blind_spot_wait_needs_blind_spots_and_a_mode_without_a_nudge(self):
    assert rules.LANE_CHANGE_BSM not in options(CRV)[Group.LANE_CHANGE]

    # a Corolla whose blind spot monitors are found, or read through the enhanced blind spot setting
    for car in ({"flags": ToyotaFlags.HAS_BSM.value}, {"settings": {"ToyotaEnhancedBsm": True}}):
      settings = car.get("settings", {})
      lane = options(COROLLA, settings, flags=car.get("flags", 0))[Group.LANE_CHANGE]
      assert list(lane) == [rules.LANE_CHANGE_MODE, rules.LANE_CHANGE_BSM, rules.ROAD_EDGE, rules.BLINKER_PAUSE]
      assert lane[rules.LANE_CHANGE_BSM].lock == Lock.NO_TIMER  # the default mode waits for a nudge

      for mode in (AutoLaneChangeMode.OFF, AutoLaneChangeMode.NUDGE):
        lane = options(COROLLA, {**settings, rules.LANE_CHANGE_MODE: mode}, flags=car.get("flags", 0))[Group.LANE_CHANGE]
        assert lane[rules.LANE_CHANGE_BSM].lock == Lock.NO_TIMER
      for mode in (AutoLaneChangeMode.NUDGELESS, AutoLaneChangeMode.THREE_SECONDS):
        lane = options(COROLLA, {**settings, rules.LANE_CHANGE_MODE: mode}, flags=car.get("flags", 0))[Group.LANE_CHANGE]
        assert lane[rules.LANE_CHANGE_BSM].enabled

  def test_pause_speed_shows_once_pause_on_blinker_is_on(self):
    lane = options(CRV, {rules.BLINKER_PAUSE: True})[Group.LANE_CHANGE]
    assert list(lane) == [rules.LANE_CHANGE_MODE, rules.ROAD_EDGE, rules.BLINKER_PAUSE, rules.BLINKER_SPEED]
    assert lane[rules.BLINKER_SPEED].enabled

  def test_no_car_no_options(self):
    params = fresh_params()
    facts = rules.read_facts(params, None, None, has_long=False, has_icbm=False, engaged=False, offroad=True)
    assert rules.offered_options(None, facts) == {}

  def test_every_setting_belongs_to_one_group_and_one_kind(self):
    keys = [key for group in Group for key in rules.GROUP_KEYS[group]]
    assert len(keys) == len(set(keys))
    assert sorted(keys) == sorted(rules.TOGGLE_KEYS + rules.CHOICE_KEYS)

  def test_choices_are_values_the_big_screen_also_offers(self):
    assert rules.choices(rules.MADS_STEERING_MODE) == (MadsSteeringModeOnBrake.REMAIN_ACTIVE, MadsSteeringModeOnBrake.PAUSE,
                                                       MadsSteeringModeOnBrake.DISENGAGE)
    assert set(rules.choices(rules.LANE_CHANGE_MODE)) == set(AUTO_LANE_CHANGE_TIMER)  # every mode the controller knows
    for metric in (False, True):
      speeds = rules.choices(rules.BLINKER_SPEED, metric)
      assert all(0 <= speed <= 255 and speed % 5 == 0 for speed in speeds)  # steering.py: 0 to 255 in steps of 5
    assert all(1 <= step <= 10 for step in rules.choices(rules.ACC_SHORT))  # cruise.py: 1 to 10
    assert rules.choices(rules.ACC_LONG) == (1, 5, 10)                      # cruise.py: 1, 5 or 10

    # sunnypilot's own default is always one of the choices, so a fresh device shows its value lit
    params = fresh_params()
    for key in rules.CHOICE_KEYS:
      assert rules.current(params, key) in rules.choices(key), key
    assert rules.current(params, rules.LANE_CHANGE_MODE) == AutoLaneChangeMode.NUDGE
    assert rules.current(params, rules.MADS_STEERING_MODE) == MadsSteeringModeOnBrake.REMAIN_ACTIVE

  def test_only_listed_values_are_written(self):
    params = fresh_params()
    for key, value in ((rules.LANE_CHANGE_MODE, 6), (rules.MADS_STEERING_MODE, 3), (rules.BLINKER_SPEED, 7), (rules.ACC_LONG, 2)):
      with self.assertRaises(AssertionError):
        rules.apply_choice(params, key, value)
      assert rules.current(params, key) != value
    with self.assertRaises(AssertionError):
      rules.apply_toggle(params, rules.LANE_CHANGE_MODE, True)
    with self.assertRaises(AssertionError):
      rules.apply_toggle(params, "OpenpilotEnabledToggle", False)  # nothing outside this page's settings

  def test_starting_without_a_nudge_asks_first(self):
    nudge, off = AutoLaneChangeMode.NUDGE, AutoLaneChangeMode.OFF
    for now in (off, nudge):
      for value in (AutoLaneChangeMode.NUDGELESS, AutoLaneChangeMode.HALF_SECOND, AutoLaneChangeMode.THREE_SECONDS):
        assert rules.needs_confirm(rules.LANE_CHANGE_MODE, value, now)
      assert not rules.needs_confirm(rules.LANE_CHANGE_MODE, nudge, now)
      assert not rules.needs_confirm(rules.LANE_CHANGE_MODE, off, now)
    # already without a nudge: changing the wait, or going back, asks nothing
    assert not rules.needs_confirm(rules.LANE_CHANGE_MODE, AutoLaneChangeMode.TWO_SECONDS, AutoLaneChangeMode.NUDGELESS)
    assert not rules.needs_confirm(rules.LANE_CHANGE_MODE, nudge, AutoLaneChangeMode.NUDGELESS)
    assert not rules.needs_confirm(rules.MADS_STEERING_MODE, MadsSteeringModeOnBrake.DISENGAGE, MadsSteeringModeOnBrake.REMAIN_ACTIVE)

  def test_what_is_written_is_what_sunnypilot_reads_while_driving(self):
    params = fresh_params()
    CP, CP_SP = car_params(CRV, {ICBM: True})

    # lane changes
    rules.apply_choice(params, rules.LANE_CHANGE_MODE, AutoLaneChangeMode.ONE_SECOND)
    rules.apply_toggle(params, rules.LANE_CHANGE_BSM, True)
    lane_change = AutoLaneChangeController(mock.Mock())
    assert lane_change.lane_change_set_timer == AutoLaneChangeMode.ONE_SECOND
    assert lane_change.lane_change_bsm_delay
    rules.apply_choice(params, rules.LANE_CHANGE_MODE, AutoLaneChangeMode.OFF)
    lane_change.read_params()  # read again while driving
    assert lane_change.lane_change_set_timer == AutoLaneChangeMode.OFF

    # pausing steering on the blinker
    pause = BlinkerPauseLateral()
    assert not pause.enabled
    rules.apply_toggle(params, rules.BLINKER_PAUSE, True)
    rules.apply_choice(params, rules.BLINKER_SPEED, 30)
    pause.get_params()
    assert pause.enabled and pause.min_speed == 30

    # what steering does on the brake
    assert read_steering_mode_param(CP, CP_SP, params) == MadsSteeringModeOnBrake.REMAIN_ACTIVE
    rules.apply_choice(params, rules.MADS_STEERING_MODE, MadsSteeringModeOnBrake.PAUSE)
    assert read_steering_mode_param(CP, CP_SP, params) == MadsSteeringModeOnBrake.PAUSE
    for key in (rules.MADS_UNIFIED, rules.MADS_MAIN_CRUISE):
      assert rules.current(params, key) is True  # both on unless turned off
      rules.apply_toggle(params, key, False)
      assert not params.get_bool(key)  # what mads.py reads

    # cruise speed steps
    stock = VCruiseHelperSP(CP, CP_SP)
    assert stock.update_v_cruise_delta(False, 1.0)[1] == 1.0 and stock.update_v_cruise_delta(True, 1.0)[1] == 5.0
    rules.apply_toggle(params, rules.ACC_STEPS, True)
    rules.apply_choice(params, rules.ACC_SHORT, 2)
    rules.apply_choice(params, rules.ACC_LONG, 10)
    custom = VCruiseHelperSP(CP, CP_SP)
    assert custom.update_v_cruise_delta(False, 1.0)[1] == 2.0 and custom.update_v_cruise_delta(True, 1.0)[1] == 10.0
