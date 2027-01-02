"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import time
from pathlib import Path
from typing import Any
from unittest import mock

from openpilot.cereal import log
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car, my_car_rules as rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_rules import Lock
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.states_page import count_text
from openpilot.selfdrive.ui.sunnypilot.tests.test_mici_my_car_rules import COROLLA, CRV, TOYOTA_PAGE, car_params, ui_flags
from openpilot.selfdrive.selfdrived.events import EVENTS, ET
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_shot import MOST_SHOTS
from openpilot.sunnypilot.selfdrive.ui.home_place import Whereabouts
from openpilot.sunnypilot.selfdrive.ui.quiet_mode import QuietMode

AudibleAlert = log.SelfdriveState.AudibleAlert
EventName = log.OnroadEvent.EventName


class FakeToggle:
  def __init__(self):
    self.checked = False
    self.value = ""

  def set_checked(self, checked: bool):
    self.checked = checked

  def get_value(self) -> str:
    return self.value

  def set_value(self, value: str):
    self.value = value


class TestMyCarPage(OpenpilotTestCase):
  """The page itself, without a window: its widgets are stand-ins, its logic and the params are real."""

  def open_page(self, platform: str, *, engaged: bool = False, offroad: bool = True):
    self.params = Params()
    self.params.put_bool(rules.MADS, True, block=True)
    CP, CP_SP = car_params(platform)
    has_long, has_icbm = ui_flags(CP, CP_SP, {})

    self.pushed = []
    patchers = (
      mock.patch.object(ui_state, "params", self.params),
      mock.patch.object(ui_state, "CP", CP),
      mock.patch.object(ui_state, "CP_SP", CP_SP),
      mock.patch.object(ui_state, "has_longitudinal_control", has_long),
      mock.patch.object(ui_state, "has_icbm", has_icbm),
      mock.patch.object(ui_state, "update_params", lambda: None),
      mock.patch.object(ui_state, "is_offroad", lambda: offroad),
      mock.patch.object(type(ui_state), "engaged", new_callable=mock.PropertyMock, return_value=engaged),
      mock.patch.object(my_car.rl, "get_time", lambda: 0.0),
      mock.patch.object(my_car.gui_app, "push_widget", self.pushed.append),
      mock.patch.object(my_car.rules, "load_platforms", lambda: {"nothing": {}}),
      mock.patch.object(my_car, "BigConfirmationDialog", lambda title, icon, confirm_callback: (title, confirm_callback)),
    )
    for patcher in patchers:
      patcher.start()
      self.addCleanup(patcher.stop)

    my_car.PLATFORMS.clear()
    page = object.__new__(my_car.CarPage)
    page._offers = {}
    page._last_sync = 0.0
    page._slide_icon = None
    page._info = mock.Mock()
    page._toggles = {key: FakeToggle() for key in rules.SETTING_KEYS}
    page._groups = {}
    page._group_cards = {group: FakeToggle() for group in my_car.driving.Group}
    page._sync()
    return page

  def switches(self, which: tuple) -> dict[str, Any]:
    toggles: dict[str, Any] = {switch.param: FakeToggle() for switch in which}
    my_car.sync_device_toggles(toggles)
    return toggles

  def test_six_groups_and_what_is_set_in_them(self):
    self.open_page(CRV)
    self.patch_state(home=None)
    def lines() -> list[str]:
      return [my_car.section_line(section) for section in my_car.Section]
    assert lines() == ["honda crv 6g", "soft", "on", "off", "on", "not set yet"]
    my_car.set_device_switch(my_car.QUIET_PARAM, True)
    for param in (my_car.STRIP_PARAM, my_car.RECAP_PARAM):
      my_car.set_device_switch(param, False)
    my_car.set_device_switch(my_car.DRAWN_ROAD_PARAM, True)
    self.patch_state(home=(1.0, 2.0))
    assert lines() == ["honda crv 6g", "quiet", "off", "mountains", "off", "saved"]
    my_car.set_device_switch(my_car.QUIET_PARAM, False)
    my_car.set_device_switch(my_car.GENTLE_PARAM, False)
    with mock.patch.object(my_car, "saved_shots", lambda: [Path()] * 3):
      assert lines()[1:5:3] == ["normal", "3 pictures"]
    self.patch_state(CP=None)
    assert lines()[0] == "no car yet"

  def test_every_switch_is_in_one_group(self):
    groups = (my_car.SOUND_SWITCHES, my_car.STRIP_SWITCHES, my_car.DRIVE_SWITCHES, my_car.DRAWN_SWITCHES, my_car.HOME_SWITCHES)
    params = [switch.param for group in groups for switch in group]
    assert len(params) == len(set(params)) == len(my_car.SWITCH_PARAMS) == 31
    for group in groups:
      for switch in group:
        assert switch.title == switch.title.lower() and switch.hint == switch.hint.lower() and switch.description.endswith("."), switch.param

  def test_page_offers_the_cars_toggles(self):
    corolla = self.open_page(COROLLA)
    assert list(corolla._offers) == TOYOTA_PAGE
    assert corolla._toggles[rules.MADS].checked
    corolla._info.set_info.assert_called_with("toyota corolla tss2", "sunnypilot steers and controls speed")

    crv = self.open_page(CRV)
    assert list(crv._offers) == [rules.MADS, rules.ICBM]
    crv._info.set_info.assert_called_with("honda crv 6g", "sunnypilot steers. honda cruise keeps your speed.")

  def test_status_strip_switch(self):
    for platform in (COROLLA, CRV):
      self.open_page(platform)
      toggles = self.switches(my_car.STRIP_SWITCHES)
      toggle = toggles[my_car.STRIP_PARAM]
      assert toggle.checked  # on unless turned off
      my_car.set_device_switch(my_car.STRIP_PARAM, False)
      assert not self.params.get_bool(my_car.STRIP_PARAM)
      my_car.sync_device_toggles(toggles)
      assert not toggle.checked
      my_car.set_device_switch(my_car.STRIP_PARAM, True)
      my_car.sync_device_toggles(toggles)
      assert toggle.checked

  def test_quiet_mode_switch_drives_the_real_sound_rules(self):
    self.open_page(CRV)
    toggles = self.switches(my_car.SOUND_SWITCHES)
    toggle = toggles[my_car.QUIET_PARAM]
    assert not toggle.checked  # off unless turned on

    chimes = (AudibleAlert.engage, AudibleAlert.disengage, AudibleAlert.refuse, AudibleAlert.prompt, AudibleAlert.preAlert)
    warnings = (AudibleAlert.promptRepeat, AudibleAlert.promptDistracted, AudibleAlert.warningSoft,
                AudibleAlert.warningImmediateSystem, AudibleAlert.warningImmediateUser)

    sounds = QuietMode()  # what the sound process uses to decide
    assert all(sounds.should_play_sound(alert) for alert in chimes + warnings)

    my_car.set_device_switch(my_car.QUIET_PARAM, True)
    my_car.sync_device_toggles(toggles)
    assert toggle.checked
    sounds = QuietMode()
    assert not any(sounds.should_play_sound(alert) for alert in chimes)
    assert all(sounds.should_play_sound(alert) for alert in warnings)  # nothing that repeats until you act is ever muted

    my_car.set_device_switch(my_car.QUIET_PARAM, False)
    sounds = QuietMode()
    assert all(sounds.should_play_sound(alert) for alert in chimes + warnings)

  def test_gentle_sounds_switch(self):
    self.open_page(COROLLA)
    toggles = self.switches(my_car.SOUND_SWITCHES)
    toggle = toggles[my_car.GENTLE_PARAM]
    assert toggle.checked  # on unless turned off
    my_car.set_device_switch(my_car.GENTLE_PARAM, False)
    assert not self.params.get_bool(my_car.GENTLE_PARAM)
    my_car.sync_device_toggles(toggles)
    assert not toggle.checked
    assert list(toggles) == [my_car.QUIET_PARAM, my_car.GENTLE_PARAM]

  def test_look_switches(self):
    self.open_page(CRV)
    toggles = self.switches((*my_car.DRIVE_SWITCHES, *my_car.HOME_SWITCHES))
    params = list(toggles)
    assert params == ["DriveRecap", "DriveRecords", "SmoothScore", "DriveArt", "DriveShots", "StateWelcome",
                      "HomeWelcome", "CarOnRoad", "SeasonScenes", "ScreenSaverEnabled"]
    assert all(toggle.checked for toggle in toggles.values())  # on unless turned off
    for param in params:
      my_car.set_device_switch(param, False)
      my_car.sync_device_toggles(toggles)
      assert not self.params.get_bool(param) and not toggles[param].checked
      assert all(toggles[other].checked for other in params if other != param)
      my_car.set_device_switch(param, True)
      my_car.sync_device_toggles(toggles)

  def test_strip_switches(self):
    self.open_page(CRV)
    toggles = self.switches(my_car.STRIP_SWITCHES)
    # the stock settings behind two of them start off, and stay off until someone turns them on here
    assert {param: toggle.checked for param, toggle in toggles.items()} == \
           {"StatusStrip": True, "EngageGlow": True, "ElectricGlow": True, "CarLooks": True, "LaneChangeLight": True,
            "GreenLightAlert": False, "NightStrip": True, "RoadNameToggle": False,
            "SpeedLimitSign": True, "SlowdownNotes": True, "TrafficTimer": True, "GapMeter": True}

  def open_home(self) -> Any:
    home = object.__new__(my_car.HomePage)
    home._last_sync, home._icon, home._toggles = 0.0, None, {my_car.HOME_WELCOME_PARAM: FakeToggle()}
    home._set_card, home._forget_card = FakeToggle(), FakeToggle()
    home._sync()
    return home

  def test_saving_and_forgetting_home(self):
    def line() -> str:
      return my_car.section_line(my_car.Section.HOME)
    self.open_page(CRV)
    self.patch_state(home=None, parked=False, whereabouts=Whereabouts())
    home = self.open_home()
    assert home._toggles[my_car.HOME_WELCOME_PARAM].checked  # on unless turned off
    assert (line(), home._set_card.value) == ("not set yet", "in park, car on")

    ui_state.parked = True
    home._sync()
    assert home._set_card.value == "waiting for gps"
    with mock.patch.object(my_car, "SettingDescriptionDialog", lambda title, text: ("help", title)):
      home._ask_to_save()
    assert self.pushed.pop() == ("help", "this is home")

    ui_state.whereabouts.add(time.monotonic(), 1000.0, 39.73921, -104.99028, 4.0)
    home._sync()
    assert home._set_card.value == "ready, tap to save"
    home._ask_to_save()
    title, confirm = self.pushed.pop()
    assert title == "slide to save as home" and ui_state.home is None  # nothing until the slide
    ui_state.whereabouts.forget()  # GPS can be gone by then
    confirm()
    assert ui_state.home == (39.7392, -104.9903)
    assert self.params.get("HomePlace") == {"latitude": 39.7392, "longitude": -104.9903}
    ui_state.whereabouts.add(time.monotonic(), 1000.0, 39.7393, -104.9903, 4.0)
    home._sync()
    assert (line(), home._set_card.value) == ("saved", "saved")

    home._ask_to_forget()
    title, confirm = self.pushed.pop()
    assert title == "slide to forget home" and ui_state.home is not None
    confirm()
    assert ui_state.home is None and self.params.get("HomePlace") is None

  def patch_state(self, **values: Any):
    for name, value in values.items():
      patcher = mock.patch.object(ui_state, name, value)
      patcher.start()
      self.addCleanup(patcher.stop)

  def test_cards_for_the_saved_shots_and_the_states(self):
    self.open_page(CRV)
    page: Any = object.__new__(my_car.DrivesPage)
    page._last_sync, page._toggles = 0.0, {switch.param: FakeToggle() for switch in my_car.DRIVE_SWITCHES}
    page._shots_card, page._states_card = FakeToggle(), FakeToggle()
    self.patch_state(state_watch=mock.Mock(visited=["MD", "VA"]))
    for count, words in ((0, "none yet"), (1, "1 picture"), (3, "3 pictures")):
      with mock.patch.object(my_car, "saved_shots", lambda count=count: [Path()] * count):
        page._sync()
      assert (page._shots, page._shots_card.value) == (count, words)
    assert page._states_card.value == count_text(2) and all(toggle.checked for toggle in page._toggles.values())
    description, = (switch.description for switch in my_car.DRIVE_SWITCHES if switch.param == "DriveShots")
    assert f"newest {MOST_SHOTS} are kept" in description

  def test_drawn_road_and_its_worlds(self):
    self.open_page(CRV)
    def line() -> str:
      return my_car.section_line(my_car.Section.DRAWN)
    assert line() == "off" and not self.params.get("DrawnRoad", return_default=True)  # until someone turns it on
    toggles = self.switches(my_car.DRAWN_SWITCHES)
    assert {param for param, toggle in toggles.items() if toggle.checked} == {switch.param for switch in my_car.DRAWN_SWITCHES[1:]}
    worlds: Any = object.__new__(my_car.WorldPage)
    picked = worlds._on_pick = mock.Mock()
    worlds._cards = {name: FakeToggle() for name in my_car.WORLD_CHOICES}
    worlds._sync()
    assert [name for name, card in worlds._cards.items() if card.checked] == ["mountains"]

    my_car.set_device_switch(my_car.DRAWN_ROAD_PARAM, True)
    assert line() == "mountains"
    for name, (title, _) in my_car.WORLD_CHOICES.items():
      picked.reset_mock()
      worlds._pick(name)
      assert self.params.get("DrawnRoadWorld") == name and line() == title and picked.call_count == 1
      assert [other for other, card in worlds._cards.items() if card.checked] == [name]
    self.params.put("DrawnRoadWorld", "atlantis", block=True)  # from another version
    worlds._sync()
    assert line() == "mountains" and worlds._cards["mountains"].checked

    for param in ("DrawnRoadCar", "DrawnRoadSideRoads", "DrawnRoadRealLines", "DrawnRoadNextLanes", "DrawnRoadRealColors", "DrawnRoadRealSky"):
      for state in (False, True):
        my_car.set_device_switch(param, state)
        my_car.sync_device_toggles(toggles)
        assert toggles[param].checked == self.params.get_bool(param) == state
        assert self.params.get_bool("DrawnRoad")

  def test_its_switches_only_show_with_the_drawn_road(self):
    toggles = {switch.param: mock.Mock() for switch in my_car.DRAWN_SWITCHES}
    with mock.patch.object(my_car, "device_toggles", lambda switches: toggles), mock.patch.object(my_car, "WorldPage"), \
         mock.patch.object(my_car, "ValueTile") as card, \
         mock.patch.object(my_car.TilePage, "__init__", lambda page: setattr(page, "_scroller", mock.Mock(items=[1, 2, 3]))):
      page: Any = my_car.DrawnRoadPage()
    assert page._scroller.items == [1, 3, 2]  # the background comes right after the switch
    (shown,), _ = card.return_value.set_visible.call_args
    for state in (True, False):
      with mock.patch.object(ui_state, "drawn_road", state):
        assert shown() == state
    toggles[my_car.DRAWN_ROAD_PARAM].set_visible.assert_not_called()
    for param in (my_car.DRAWN_CAR_PARAM, my_car.SIDE_ROADS_PARAM, my_car.REAL_LINES_PARAM, my_car.REAL_COLORS_PARAM, my_car.REAL_SKY_PARAM):
      (visible,), _ = toggles[param].set_visible.call_args
      for state in (True, False):
        with mock.patch.object(ui_state, "drawn_road", state):
          assert visible() == state
    (visible,), _ = toggles[my_car.NEXT_LANES_PARAM].set_visible.call_args
    for on, params, shown in ((True, None, False), (True, mock.Mock(radarUnavailable=True), False), (True, mock.Mock(radarUnavailable=False), True),
                                  (False, mock.Mock(radarUnavailable=False), False), (True, mock.Mock(radarUnavailable=True, carFingerprint=CRV), True),
                                  (False, mock.Mock(radarUnavailable=True, carFingerprint=CRV), False)):
      with mock.patch.object(ui_state, "drawn_road", on), mock.patch.object(ui_state, "CP", params):
        assert visible() == shown

  def test_red_light_switch_is_three_settings(self):
    self.open_page(CRV)
    toggles: Any = {my_car.RED_LIGHT_PARAM: FakeToggle()}
    settings = ("GreenLightAlert", "LeadDepartAlert", "StandstillTimer")
    for state in (True, False, True):
      my_car.set_device_switch(my_car.RED_LIGHT_PARAM, state)
      my_car.sync_device_toggles(toggles)
      assert toggles[my_car.RED_LIGHT_PARAM].checked == state
      assert [self.params.get_bool(key) for key in settings] == [state] * 3
    self.params.put_bool("LeadDepartAlert", False, block=True)  # one of them turned off somewhere else
    my_car.sync_device_toggles(toggles)
    assert not toggles[my_car.RED_LIGHT_PARAM].checked

  def test_no_switch_touches_a_setting_of_the_car(self):
    looks = {key for keys in my_car.SWITCH_PARAMS.values() for key in keys}
    assert looks == {"QuietMode", "GentleSounds", "StatusStrip", "LaneChangeLight", "GreenLightAlert", "LeadDepartAlert", "StandstillTimer", "NightStrip",
                     "RoadNameToggle", "EngageGlow", "CarLooks", "DriveRecap", "DriveRecords", "SmoothScore", "CarOnRoad", "SeasonScenes", "ScreenSaverEnabled",
                     "SpeedLimitSign", "SlowdownNotes", "TrafficTimer", "StateWelcome", "DriveArt", "GapMeter", "ElectricGlow", "HomeWelcome", "DriveShots",
                     "DrawnRoad", "DrawnRoadCar", "DrawnRoadSideRoads", "DrawnRoadRealLines", "DrawnRoadNextLanes",
                     "DrawnRoadRealColors", "DrawnRoadRealSky"}

  def test_first_look_away_sound_in_quiet_mode_is_the_repeating_warning(self):
    # the three stages of looking away: quiet mode silences only the first, the stock timings are untouched
    stages = [EVENTS[name][ET.PERMANENT].audible_alert for name in
              (EventName.driverDistracted1, EventName.driverDistracted2, EventName.driverDistracted3)]
    assert stages == [AudibleAlert.preAlert, AudibleAlert.promptDistracted, AudibleAlert.warningImmediateUser]
    self.open_page(CRV)
    my_car.set_device_switch(my_car.QUIET_PARAM, True)
    assert [QuietMode().should_play_sound(alert) for alert in stages] == [False, True, True]

  def test_plain_toggle_writes_at_once(self):
    page = self.open_page(COROLLA)
    page._on_request(rules.MADS, False)
    assert not self.pushed
    assert not self.params.get_bool(rules.MADS)
    assert not page._toggles[rules.MADS].checked

  def test_alpha_toggle_waits_for_the_slide(self):
    page = self.open_page(COROLLA)
    page._on_request(rules.TOYOTA_SNG, True)
    assert len(self.pushed) == 1
    assert not self.params.get_bool(rules.TOYOTA_SNG)  # nothing changes until the slide

    title, confirm = self.pushed[0]
    assert title == "slide to try stop and go"
    confirm()
    assert self.params.get_bool(rules.TOYOTA_SNG)
    assert self.params.get_bool("OnroadCycleRequested")
    assert page._toggles[rules.TOYOTA_SNG].checked

    # turning it off again asks nothing
    page._on_request(rules.TOYOTA_SNG, False)
    assert len(self.pushed) == 1
    assert not self.params.get_bool(rules.TOYOTA_SNG)

  def test_factory_cruise_turns_off_and_locks_the_rest(self):
    page = self.open_page(COROLLA)
    for key in (rules.TOYOTA_SNG, rules.TOYOTA_TSS2_SMOOTH):
      self.params.put_bool(key, True, block=True)

    page._on_request(rules.TOYOTA_STOCK_LONG, True)
    self.pushed[0][1]()  # the slide
    assert self.params.get_bool(rules.TOYOTA_STOCK_LONG)
    for key in (rules.TOYOTA_SNG, rules.TOYOTA_TSS2_SMOOTH):
      assert not self.params.get_bool(key)
      assert page._offers[key].lock == Lock.NO_SP_LONG
      assert page._toggles[key].value == "no speed control"

  def test_locked_toggle_ignores_taps(self):
    page = self.open_page(COROLLA, engaged=True, offroad=False)
    assert page._toggles[rules.MADS].value == "car must be off"
    assert page._toggles[rules.TOYOTA_SNG].value == "disengage first"

    page._on_request(rules.MADS, False)
    page._on_request(rules.TOYOTA_SNG, True)
    assert not self.pushed
    assert self.params.get_bool(rules.MADS)
    assert not self.params.get_bool(rules.TOYOTA_SNG)

  def test_engaging_during_the_slide_cancels_the_change(self):
    page = self.open_page(COROLLA)
    page._on_request(rules.TOYOTA_SNG, True)
    with mock.patch.object(type(ui_state), "engaged", new_callable=mock.PropertyMock, return_value=True):
      self.pushed[0][1]()  # the slide lands after sunnypilot engaged
    assert not self.params.get_bool(rules.TOYOTA_SNG)

  def test_every_setting_has_its_text(self):
    assert set(my_car.TEXT) == set(rules.SETTING_KEYS)
    for key, text in my_car.TEXT.items():
      assert bool(text.confirm) == (key in rules.CONFIRM_KEYS), key
      for line in (text.title, text.hint, text.confirm):
        assert line == line.lower(), line
