"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

import raylib_nb as rl

from openpilot.selfdrive.ui.mici.widgets.button import BigToggle, GreyBigButton
from openpilot.selfdrive.ui.mici.widgets.dialog import BigConfirmationDialog, SettingDescriptionDialog
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_driving as driving
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_rules as rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import shots_page
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_rules import Control, Lock
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.states_page import StatesPage, count_text
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_shot import saved_shots
from openpilot.sunnypilot.selfdrive.ui.home_place import HOME_METERS
from openpilot.sunnypilot.selfdrive.ui.road_worlds import DEFAULT_WORLD, SHUFFLE
from openpilot.sunnypilot.selfdrive.ui.route_line import Place, meters_between
from openpilot.system.ui.lib.application import gui_app, MousePos
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.widgets.scroller import NavScroller

SYNC_INTERVAL = 1.0  # seconds between checks for a change made somewhere else, such as the big screen menu or sunnylink


@dataclass(frozen=True)
class SettingText:
  title: str
  hint: str          # under the title. One line of about 16 letters is all a two line title leaves room for.
  description: str   # shown on a long press. Same wording as the big screen menu, so its translations apply.
  confirm: str = ""  # the slide to confirm line, for the settings in rules.CONFIRM_KEYS. Two lines of about 13 letters fit.


TEXT = {
  rules.MADS: SettingText(
    tr_noop("mads"),
    tr_noop("steer without cruise"),
    tr_noop("Enable the beloved MADS feature. Disable toggle to revert back to stock sunnypilot engagement/disengagement."),
  ),
  rules.SCC_VISION: SettingText(
    tr_noop("smart cruise vision"),
    tr_noop("slows for curves"),
    tr_noop("Use vision path predictions to estimate the appropriate speed to drive through turns ahead."),
  ),
  rules.ICBM: SettingText(
    tr_noop("icbm (alpha)"),
    tr_noop("presses cruise buttons"),
    tr_noop("When enabled, sunnypilot will attempt to manage the built-in cruise control buttons " +
            "by emulating button presses for limited longitudinal control."),
    tr_noop("slide to try icbm"),
  ),
  rules.TOYOTA_STOCK_LONG: SettingText(
    tr_noop("use toyota cruise"),
    tr_noop("steering only"),
    tr_noop("sunnypilot will not take over control of gas and brakes. Factory Toyota longitudinal control will be used."),
    tr_noop("slide to use toyota cruise"),
  ),
  rules.TOYOTA_SNG: SettingText(
    tr_noop("stop and go (alpha)"),
    tr_noop("resumes in traffic"),
    tr_noop("sunnypilot will allow some Toyota/Lexus cars to auto resume during stop and go traffic. " +
            "This feature is only applicable to certain models that are able to use longitudinal control. " +
            "This is an alpha feature. Use at your own risk."),
    tr_noop("slide to try stop and go"),
  ),
  rules.TOYOTA_TSS2_SMOOTH: SettingText(
    tr_noop("tss2 smooth (alpha)"),
    tr_noop("gentler in traffic"),
    tr_noop("Enable smoother longitudinal control for TSS2 vehicles. " +
            "Uses a custom speed-dependent integral gain curve for smoother traffic driving."),
    tr_noop("slide to try tss2 smooth"),
  ),
  rules.TOYOTA_BSM: SettingText(
    tr_noop("blind spot (alpha)"),
    tr_noop("reads the sensors"),
    tr_noop("sunnypilot will read blind spot status directly from the blind spot sensors, for vehicles that don't report it otherwise. " +
            "Works above 7 mph (11 km/h). This is an alpha feature. Use at your own risk."),
    tr_noop("slide to try blind spot"),
  ),
}

# A locked toggle takes no presses, long ones included, so the reason has to sit on the toggle itself
LOCK_HINT = {
  Lock.CAR_ON: tr_noop("car must be off"),
  Lock.ENGAGED: tr_noop("disengage first"),
  Lock.NO_SP_LONG: tr_noop("no speed control"),
}
BSM_NOT_NEEDED_HINT = tr_noop("not needed here")
BSM_NOT_NEEDED = tr_noop("This vehicle already reports blind spot status. Not needed.")
BSM_NOT_DETECTED = tr_noop("Blind spot status was not detected on this vehicle. If it has blind spot monitors, turn this on to use them.")

# Choices about the device, not the car: any car, any time, so they are not part of the rules
QUIET_PARAM = "QuietMode"
GENTLE_PARAM = "GentleSounds"
STRIP_PARAM = "StatusStrip"
GLOW_PARAM = "EngageGlow"
CAR_LOOKS_PARAM = "CarLooks"
RECAP_PARAM = "DriveRecap"
SCREEN_SAVER_PARAM = "ScreenSaverEnabled"
LANE_LIGHT_PARAM = "LaneChangeLight"
RED_LIGHT_PARAM = "GreenLightAlert"
NIGHT_STRIP_PARAM = "NightStrip"
ROAD_NAME_PARAM = "RoadNameToggle"
RECORDS_PARAM = "DriveRecords"
SMOOTH_PARAM = "SmoothScore"
CAR_ON_ROAD_PARAM = "CarOnRoad"
SEASONS_PARAM = "SeasonScenes"
LIMIT_SIGN_PARAM = "SpeedLimitSign"
SLOW_NOTES_PARAM = "SlowdownNotes"
TRAFFIC_PARAM = "TrafficTimer"
GAP_PARAM = "GapMeter"
STATES_PARAM = "StateWelcome"
ART_PARAM = "DriveArt"
SHOTS_PARAM = "DriveShots"
ELECTRIC_PARAM = "ElectricGlow"
HOME_WELCOME_PARAM = "HomeWelcome"
DRAWN_ROAD_PARAM = "DrawnRoad"
DRAWN_WORLD_PARAM = "DrawnRoadWorld"
DRAWN_CAR_PARAM = "DrawnRoadCar"
SIDE_ROADS_PARAM = "DrawnRoadSideRoads"
REAL_LINES_PARAM = "DrawnRoadRealLines"
NEXT_LANES_PARAM = "DrawnRoadNextLanes"


@dataclass(frozen=True)
class DeviceSwitch:
  param: str
  title: str
  hint: str
  description: str
  also: tuple[str, ...] = ()  # params that go with it. The switch shows on once all of them are


DEVICE_SWITCHES = (
  DeviceSwitch(QUIET_PARAM, tr_noop("quiet mode"), tr_noop("fewer chimes"),
               tr_noop("Mute the engage, disengage and refuse chimes, one time prompts, and the first pay attention chime. " +
                       "Warnings that repeat until you act, like take control and driver distracted, always play.")),
  DeviceSwitch(GENTLE_PARAM, tr_noop("soft sounds"), tr_noop("gentler chimes"),
               tr_noop("The engage, disengage and refuse chimes, one time prompts, and the first pay attention chime fade in " +
                       "and play at half the level. Warnings that repeat until you act stay exactly as they are.")),
  DeviceSwitch(STRIP_PARAM, tr_noop("status strip"), tr_noop("driving screen"),
               tr_noop("Fill the driving screen with the camera, and show your speed, the set speed, and what sunnypilot is controlling " +
                       "in a strip along the bottom. Turn off for the stock side panel.")),
)

# what the status strip can do besides the speeds, on a page of their own
STRIP_SWITCHES = (
  DeviceSwitch(LANE_LIGHT_PARAM, tr_noop("lane light"), tr_noop("follows blinkers"),
               tr_noop("When you signal, a light runs along the status strip to that side, and the strip stays up during the lane change " +
                       "messages. Every other alert looks the way it always did. Needs the status strip.")),
  DeviceSwitch(RED_LIGHT_PARAM, tr_noop("red light"), tr_noop("timer and chime"),
               tr_noop("Counts how long you have been stopped, and chimes when the light turns green or the car ahead moves off. Only works " +
                       "while cruise is off, and it can miss one or get it wrong. Always look for yourself before you go."),
               also=("LeadDepartAlert", "StandstillTimer")),
  DeviceSwitch(NIGHT_STRIP_PARAM, tr_noop("night strip"), tr_noop("dim and warm"),
               tr_noop("After sunset the status strip gets dimmer and warmer, so it is easier on your eyes. The steering icon stays green " +
                       "when sunnypilot steers.")),
  DeviceSwitch(ROAD_NAME_PARAM, tr_noop("road name"), tr_noop("needs offline map"),
               tr_noop("Show the name of the street you are on in the status strip. It comes from the offline map, so download your area first.")),
  DeviceSwitch(LIMIT_SIGN_PARAM, tr_noop("limit sign"), tr_noop("amber when over"),
               tr_noop("Show the speed limit between your speed and the set speed. It turns amber when you are over the limit by more than " +
                       "your own offset, and dims when the limit is only the last one it saw. Signs can be missed or read wrong.")),
  DeviceSwitch(SLOW_NOTES_PARAM, tr_noop("why it slows"), tr_noop("curve or limit"),
               tr_noop("Says in the status strip when sunnypilot slows down for a curve or for a lower speed limit. " +
                       "Only on cars whose speed sunnypilot sets.")),
  DeviceSwitch(TRAFFIC_PARAM, tr_noop("traffic timer"), tr_noop("stop and go"),
               tr_noop("Counts how long you have been in stop and go traffic on a fast road, in the status strip and in the drive recap. " +
                       "It takes about two minutes until it is sure.")),
  DeviceSwitch(GAP_PARAM, tr_noop("gap meter"), tr_noop("car ahead"),
               tr_noop("A thin line behind the car ahead, and how many seconds you are behind it while that is less than 1.8. " +
                       "It is measured by the camera and can be off by a few tenths. It is not a warning.")),
)
STRIP_TITLE = tr_noop("strip extras")
STRIP_HINT = tr_noop("lights, timer, roads")

# the ones that only change how the device looks and sounds, on a page of their own
LOOK_SWITCHES = (
  DeviceSwitch(GLOW_PARAM, tr_noop("engage glow"), tr_noop("light on the strip"),
               tr_noop("A light runs along the status strip when sunnypilot starts steering, and the edge fades out in white when it stops. " +
                       "Needs the status strip.")),
  DeviceSwitch(ELECTRIC_PARAM, tr_noop("electric glow"), tr_noop("engine is off"),
               tr_noop("The edge of the status strip is bright blue while the car drives with its engine off, and faint once the engine runs. " +
                       "The drive recap gets your electric miles. Only on the CR-V Hybrid. Needs the status strip.")),
  DeviceSwitch(CAR_LOOKS_PARAM, tr_noop("car looks"), tr_noop("color and chime"),
               tr_noop("Give each of your cars its own color around the status strip and its own engage chime: blue for the CR-V, purple for the " +
                       "Corolla. Quiet mode mutes the chime. All other sounds stay the same.")),
  DeviceSwitch(RECAP_PARAM, tr_noop("drive recap"), tr_noop("when you park"),
               tr_noop("When you shift into park after a drive, the sun goes down and a recap comes up: distance, time, top speed, how much " +
                       "sunnypilot steered, and alerts. It goes away when you shift out of park or when there is an alert. Tap to skip.")),
  DeviceSwitch(RECORDS_PARAM, tr_noop("records"), tr_noop("and your week"),
               tr_noop("Adds your week to the drive recap, and a gold line when a drive beats your longest one or your longest steered stretch. " +
                       "Totals are saved on this device only. Needs drive recap.")),
  DeviceSwitch(SMOOTH_PARAM, tr_noop("smoothness"), tr_noop("after a drive"),
               tr_noop("Adds a score out of 100 to the drive recap for how gently the car sped up and slowed down, with your best " +
                       "to beat. The line of the drive turns orange where it braked hard. Needs drive recap.")),
  DeviceSwitch(ART_PARAM, tr_noop("drive art"), tr_noop("after a drive"),
               tr_noop("Draws the drive as one line of light after the recap, with no map and no street names, and then it is gone. " +
                       "Where you went is never saved for it. Needs drive recap.")),
  DeviceSwitch(SHOTS_PARAM, tr_noop("shot of the day"), tr_noop("after a drive"),
               tr_noop("Saves the best looking picture the road camera saw on a drive, like a sunset, and shows it after the recap. " +
                       "Dark or dull drives have none. The pictures are on this device only, and the newest 60 are kept.")),
  DeviceSwitch(STATES_PARAM, tr_noop("state lines"), tr_noop("welcome to..."),
               tr_noop("A welcome in the state's colors when you drive into another one, and a map of all the ones you have driven in. " +
                       "Works without the internet. The list is saved on this device only.")),
  DeviceSwitch(CAR_ON_ROAD_PARAM, tr_noop("your car"), tr_noop("on home screen"),
               tr_noop("The car you are in pulls up on the home screen's road, with its lights on after dark.")),
  DeviceSwitch(SEASONS_PARAM, tr_noop("seasons"), tr_noop("on the road"),
               tr_noop("The loading screen's road changes with the time of the year: New Year's, spring, summer, fall, Halloween and snow in December. " +
                       "The night road and the home screen show tonight's moon.")),
  DeviceSwitch(SCREEN_SAVER_PARAM, tr_noop("night road"), tr_noop("screensaver"),
               tr_noop("Show a road at night for a few minutes when the device is parked and idle, instead of turning the screen off right away.")),
)
LOOKS_TITLE = tr_noop("looks")
LOOKS_HINT = tr_noop("glow, recap, chimes")

DRAWN_SWITCHES = (
  DeviceSwitch(DRAWN_ROAD_PARAM, tr_noop("drawn road"), tr_noop("instead of camera"),
               tr_noop("Shows a drawn road with your car on it instead of the camera picture. The lanes, the bends and up to two cars ahead are what " +
                       "sunnypilot sees. It does not show cars beside or behind you. The camera picture comes back for every warning.")),
  DeviceSwitch(DRAWN_CAR_PARAM, tr_noop("your car"), tr_noop("or just its path"),
               tr_noop("Shows your own car on the drawn road, with its brake lights and blinkers. Turn it off to see just the road, up to two cars " +
                       "ahead and, while sunnypilot steers, the path it plans to take.")),
  DeviceSwitch(SIDE_ROADS_PARAM, tr_noop("side roads"), tr_noop("from your maps"),
               tr_noop("Shows the side streets, forks and ramps that meet your road. They come from the maps you downloaded and from GPS, not from " +
                       "the camera, so a new road can be missing and they can be a few car lengths off. It is only a picture: the car does " +
                       "not steer or brake by it.")),
  DeviceSwitch(REAL_LINES_PARAM, tr_noop("real lines"), tr_noop("as the camera sees them"),
               tr_noop("Shows which lane lines are solid and which have gaps, yellow lines, and the shoulder past the last line. It takes a " +
                       "few seconds of driving to tell. Where the paint is worn or covered, a line has gaps, as without this. A place to park looks " +
                       "like a shoulder. It is only a picture: the car does not steer or brake by it.")),
  DeviceSwitch(NEXT_LANES_PARAM, tr_noop("next lanes"), tr_noop("cars your radar sees"),
               tr_noop("Also shows moving cars ahead in the lanes next to yours, as this car's radar follows them. It can miss one or draw it a little " +
                       "off, and it does not see beside or behind you. Always look for yourself before you change lanes.")),
)
DRAWN_TITLE, DRAWN_OFF = tr_noop("drawn road"), tr_noop("off")
# what it goes through: all of road_worlds.WORLDS, with a title and a hint
SHUFFLE_TEXT = (tr_noop("shuffle"), tr_noop("new every drive"))
WORLD_TEXT = {
  "mountains": (tr_noop("mountains"), tr_noop("pines and snow")),
  "coast": (tr_noop("coast"), tr_noop("sea and palms")),
  "desert": (tr_noop("desert"), tr_noop("cactus, red rock")),
  "fall": (tr_noop("fall"), tr_noop("falling leaves")),
  "city": (tr_noop("city"), tr_noop("always at night")),
  "winter": (tr_noop("winter"), tr_noop("northern lights")),
  "moon": (tr_noop("moon"), tr_noop("earth in the sky")),
}
WORLD_CHOICES = {SHUFFLE: SHUFFLE_TEXT} | WORLD_TEXT

HOME_SWITCHES = (
  DeviceSwitch(HOME_WELCOME_PARAM, tr_noop("welcome home"), tr_noop("when you park"),
               tr_noop("When you park at home, the lights of a house come on before the drive recap. " +
                       "Needs drive recap, and a home saved on this page.")),
)
HOME_TITLE, HOME_SAVED, HOME_NOT_SET = tr_noop("home"), tr_noop("saved"), tr_noop("not set yet")
SET_HOME_TITLE, FORGET_HOME_TITLE = tr_noop("this is home"), tr_noop("forget home")
SET_HOME_CONFIRM, FORGET_HOME_CONFIRM = tr_noop("slide to save as home"), tr_noop("slide to forget home")
SET_HOME_HELP = tr_noop("Do this parked at home: shift into park, leave the car on, and wait until this card says it is ready. After a start, " +
                        "GPS can take a few minutes. The place is saved on this device only.")


class HomeHint(StrEnum):
  NOT_PARKED = tr_noop("in park, car on")
  NO_GPS = tr_noop("waiting for gps")
  READY = tr_noop("ready, tap to save")
  HERE = tr_noop("saved")


NO_CAR_TITLE = tr_noop("no car yet")
NO_CAR_LINE = tr_noop("start your car once so sunnypilot can detect it")
CONTROL_LINE = {
  Control.STEERING_AND_SPEED: tr_noop("sunnypilot steers and controls speed"),
  Control.STEERING_AND_BUTTONS: tr_noop("sunnypilot steers and sets {brand} cruise speed"),
  Control.STEERING_ONLY: tr_noop("sunnypilot steers. {brand} cruise keeps your speed."),
}


class CarInfoCard(GreyBigButton):
  """The car's name, and one line on what sunnypilot controls in it."""
  LINE_FONT_SIZES = (36, 32, 28)

  def set_info(self, name: str, line: str):
    if (name, line) == (self.text, self.value):
      return
    self.set_text(name)
    self.set_value(line)
    # a long car or brand name makes the line wrap further: shrink it until it fits under the name
    width = self._subtitle_width_hint()
    room = self._rect.height - 2 * self.LABEL_VERTICAL_PADDING - self._label.get_content_height(self._title_width_hint())
    for size in self.LINE_FONT_SIZES:
      self._sub_label.set_font_size(size)
      if self._sub_label.get_content_height(width) <= room:
        break


class CarSettingToggle(BigToggle):
  """A toggle that asks before it flips, so the page can require a slide to confirm first."""

  def __init__(self, key: str, on_request: Callable[[str, bool], None], describe: Callable[[str], str]):
    text = TEXT[key]
    super().__init__(tr(text.title), tr(text.hint))
    self.key = key
    self._on_request = on_request
    # built on each long press, since the details depend on the car
    self.set_long_press_callback(lambda: gui_app.push_widget(SettingDescriptionDialog(tr(text.title), describe(key))))

  def _get_label_font_size(self):
    # a title that takes two lines has to leave room for the hint under it
    return 48 if len(self.text) <= 12 else 42

  def _handle_mouse_release(self, mouse_pos: MousePos):
    super(BigToggle, self)._handle_mouse_release(mouse_pos)  # the tap itself. BigToggle would flip the pill right away.
    self._on_request(self.key, not self._checked)


SWITCH_PARAMS = {switch.param: (switch.param, *switch.also)
                 for switch in (*DEVICE_SWITCHES, *STRIP_SWITCHES, *LOOK_SWITCHES, *DRAWN_SWITCHES, *HOME_SWITCHES)}


def set_device_switch(param: str, state: bool):
  for key in SWITCH_PARAMS[param]:
    ui_state.params.put_bool(key, state, block=True)
  ui_state.update_params()  # the screens read these from ui_state. The sound process reads its own itself


def device_toggles(switches: tuple[DeviceSwitch, ...]) -> dict[str, BigToggle]:
  return {
    switch.param: BigToggle(tr(switch.title), tr(switch.hint), description=tr(switch.description),
                            toggle_callback=lambda state, param=switch.param: set_device_switch(param, state))
    for switch in switches
  }


def sync_device_toggles(toggles: dict[str, BigToggle]):
  for param, toggle in toggles.items():
    toggle.set_checked(all(ui_state.params.get(key, return_default=True) for key in SWITCH_PARAMS[param]))


class SwitchPage(NavScroller):
  """A page with some of the device's own switches."""

  def __init__(self, switches: tuple[DeviceSwitch, ...]):
    super().__init__()
    self._last_sync = 0.0
    self._toggles = device_toggles(switches)
    self._scroller.add_widgets(list(self._toggles.values()))

  def show_event(self):
    super().show_event()
    self._sync()

  def _update_state(self):
    super()._update_state()
    if rl.get_time() - self._last_sync > SYNC_INTERVAL:
      self._sync()

  def _sync(self):
    self._last_sync = rl.get_time()
    sync_device_toggles(self._toggles)


class DrawnRoadPage(SwitchPage):
  """The switch for the drawn road, and a card for each of its worlds, the current one lit."""

  def __init__(self):
    super().__init__(DRAWN_SWITCHES)
    for param in (DRAWN_CAR_PARAM, SIDE_ROADS_PARAM, REAL_LINES_PARAM):
      self._toggles[param].set_visible(lambda: ui_state.drawn_road)
    self._toggles[NEXT_LANES_PARAM].set_visible(lambda: ui_state.drawn_road and ui_state.CP is not None and not ui_state.CP.radarUnavailable)
    self._world_cards = {name: driving.TapCard(tr(title), tr(hint), lambda name=name: self._pick(name))
                         for name, (title, hint) in WORLD_CHOICES.items()}
    for card in self._world_cards.values():
      card.set_visible(lambda: ui_state.drawn_road)
    self._scroller.add_widgets(list(self._world_cards.values()))

  def _sync(self):
    super()._sync()
    for name, card in self._world_cards.items():
      card.set_checked(name == current_world())

  def _pick(self, name: str):
    ui_state.params.put(DRAWN_WORLD_PARAM, name, block=True)
    ui_state.update_params()
    self._sync()


def current_world() -> str:
  name = ui_state.params.get(DRAWN_WORLD_PARAM, return_default=True)
  return name if name in WORLD_CHOICES else DEFAULT_WORLD


def home_hint() -> HomeHint:
  """What the card to save your home says."""
  if not ui_state.parked:
    return HomeHint.NOT_PARKED
  here = ui_state.here
  if here is None:
    return HomeHint.NO_GPS
  saved = ui_state.home is not None and meters_between(here, ui_state.home) <= HOME_METERS
  return HomeHint.HERE if saved else HomeHint.READY


class HomePage(SwitchPage):
  """The switch for the welcome home, and where home is."""

  def __init__(self):
    super().__init__(HOME_SWITCHES)
    self._icon = gui_app.texture("icons_mici/settings/device/lkas.png", 110, 110)
    self._set_card = driving.ValueCard(tr(SET_HOME_TITLE), "", self._ask_to_save)
    self._forget_card = driving.ValueCard(tr(FORGET_HOME_TITLE), tr(HOME_SAVED), self._ask_to_forget)
    self._set_card.set_visible(lambda: ui_state.home_welcome)  # with it off nobody looks where the car is
    self._forget_card.set_visible(lambda: ui_state.home is not None)
    self._scroller.add_widgets([self._set_card, self._forget_card])

  def _sync(self):
    super()._sync()
    hint = tr(home_hint())
    if self._set_card.get_value() != hint:
      self._set_card.set_value(hint)

  def _ask_to_save(self):
    here = ui_state.here
    if here is None:
      gui_app.push_widget(SettingDescriptionDialog(tr(SET_HOME_TITLE), tr(SET_HOME_HELP)))
      return
    # the place from when you tapped, however long the slide takes
    gui_app.push_widget(BigConfirmationDialog(tr(SET_HOME_CONFIRM), self._icon, confirm_callback=lambda: self._set_home(here)))

  def _ask_to_forget(self):
    gui_app.push_widget(BigConfirmationDialog(tr(FORGET_HOME_CONFIRM), self._icon, confirm_callback=lambda: self._set_home(None)))

  def _set_home(self, place: Place | None):
    ui_state.set_home(place)
    self._sync()


class MyCarLayoutMici(NavScroller):
  """The detected car, what sunnypilot controls in it, and the driving settings that apply to it."""

  def __init__(self):
    super().__init__()
    self._platforms = rules.load_platforms()
    self._offers: dict[str, rules.Offer] = {}
    self._last_sync = 0.0

    self._slide_icon = gui_app.texture("icons_mici/settings/device/lkas.png", 110, 110)
    self._info = CarInfoCard(tr(NO_CAR_TITLE), tr(NO_CAR_LINE))

    self._toggles = {key: CarSettingToggle(key, self._on_request, self._describe) for key in rules.SETTING_KEYS}
    for key, toggle in self._toggles.items():
      toggle.set_visible(lambda k=key: k in self._offers)
      toggle.set_enabled(lambda k=key: k in self._offers and self._offers[k].enabled)

    # sunnypilot's driving options that the small screen had no switch for, one sub-page for each group
    self._groups: dict[driving.Group, list[driving.Offer]] = {}
    self._group_pages = {group: driving.DrivingOptionsPage(group) for group in driving.Group}
    self._group_cards = {group: driving.ValueCard(tr(driving.GROUP_TEXT[group][0]), tr(driving.GROUP_TEXT[group][1]),
                                                  lambda g=group: gui_app.push_widget(self._group_pages[g]))
                         for group in driving.Group}
    for group, card in self._group_cards.items():
      card.set_visible(lambda g=group: g in self._groups)
      card.set_enabled(lambda g=group: g in self._groups and driving.rules.group_lock(self._groups[g]) == driving.Lock.NONE)

    self._device_toggles = device_toggles(DEVICE_SWITCHES)
    self._strip_page = SwitchPage(STRIP_SWITCHES)
    self._strip_card = driving.ValueCard(tr(STRIP_TITLE), tr(STRIP_HINT), lambda: gui_app.push_widget(self._strip_page))
    self._looks_page = SwitchPage(LOOK_SWITCHES)
    self._looks_card = driving.ValueCard(tr(LOOKS_TITLE), tr(LOOKS_HINT), lambda: gui_app.push_widget(self._looks_page))

    self._drawn_page = DrawnRoadPage()
    self._drawn_card = driving.ValueCard(tr(DRAWN_TITLE), "", lambda: gui_app.push_widget(self._drawn_page))
    self._home_page = HomePage()
    self._home_card = driving.ValueCard(tr(HOME_TITLE), "", lambda: gui_app.push_widget(self._home_page))
    self._states_page = StatesPage()
    self._states_card = driving.ValueCard(tr("your states"), "", lambda: gui_app.push_widget(self._states_page))
    self._states_card.set_visible(lambda: ui_state.state_lines and bool(ui_state.state_watch.visited))
    self._shots = 0  # how many there are
    self._shots_page = shots_page.ShotsPage()
    self._shots_card = driving.ValueCard(tr("your shots"), "", lambda: gui_app.push_widget(self._shots_page))
    self._shots_card.set_visible(lambda: self._shots > 0 and (ui_state.parked or not ui_state.started))  # not something to look at on the road

    # the MADS options sit right after MADS, the other two groups after the car's own toggles
    car_toggles = [toggle for key, toggle in self._toggles.items() if key != rules.MADS]
    self._scroller.add_widgets([self._info, self._toggles[rules.MADS], self._group_cards[driving.Group.MADS], *car_toggles,
                                self._group_cards[driving.Group.LANE_CHANGE], self._group_cards[driving.Group.CRUISE_STEPS],
                                *self._device_toggles.values(), self._strip_card, self._looks_card, self._drawn_card,
                                self._home_card, self._states_card, self._shots_card])

    ui_state.add_offroad_transition_callback(self._sync)
    ui_state.add_engaged_transition_callback(self._sync)

  def show_event(self):
    super().show_event()
    ui_state.update_params()
    self._sync()

  def _update_state(self):
    super()._update_state()
    if rl.get_time() - self._last_sync > SYNC_INTERVAL:
      self._sync()

  def _sync(self):
    """Match the page to the car and the params."""
    self._last_sync = rl.get_time()
    params = ui_state.params
    CP, CP_SP = ui_state.CP, ui_state.CP_SP
    has_long, has_icbm = ui_state.has_longitudinal_control, ui_state.has_icbm

    offers = rules.offered_settings(CP, CP_SP, has_long=has_long, has_icbm=has_icbm,
                                    enforce_stock=params.get_bool(rules.TOYOTA_STOCK_LONG),
                                    engaged=ui_state.engaged, offroad=ui_state.is_offroad())
    self._offers = {offer.key: offer for offer in offers}
    sync_device_toggles(self._device_toggles)
    states = count_text(len(ui_state.state_watch.visited))
    if self._states_card.get_value() != states:
      self._states_card.set_value(states)
    self._shots = len(saved_shots())
    shots = shots_page.count_text(self._shots)
    if self._shots_card.get_value() != shots:
      self._shots_card.set_value(shots)

    drawn = tr(WORLD_CHOICES[current_world()][0] if params.get_bool(DRAWN_ROAD_PARAM) else DRAWN_OFF)
    if self._drawn_card.get_value() != drawn:
      self._drawn_card.set_value(drawn)
    home = tr(HOME_SAVED if ui_state.home is not None else HOME_NOT_SET)
    if self._home_card.get_value() != home:
      self._home_card.set_value(home)

    self._groups = driving.current_groups()
    for group, group_offers in self._groups.items():
      lock = driving.rules.group_lock(group_offers)
      line = tr(driving.GROUP_TEXT[group][1] if lock == driving.Lock.NONE else driving.LOCK_HINT[lock])
      if self._group_cards[group].get_value() != line:
        self._group_cards[group].set_value(line)

    for offer in offers:
      toggle = self._toggles[offer.key]
      toggle.set_checked(not offer.shown_off and params.get_bool(offer.key))
      hint = self._hint(offer)
      if toggle.get_value() != hint:
        toggle.set_value(hint)

    mode = rules.control_mode(CP, has_long, has_icbm)
    if mode == Control.UNKNOWN:
      title, line = tr(NO_CAR_TITLE), tr(NO_CAR_LINE)
    else:
      title = rules.car_name(CP.carFingerprint, CP.brand, self._platforms, params.get("CarPlatformBundle")).lower()
      line = tr(CONTROL_LINE[mode]).format(brand=CP.brand)
    self._info.set_info(title, line)

  @staticmethod
  def _hint(offer: rules.Offer) -> str:
    if not offer.enabled:
      return tr(LOCK_HINT[offer.lock])
    if offer.redundant:
      return tr(BSM_NOT_NEEDED_HINT)
    return tr(TEXT[offer.key].hint)

  def _describe(self, key: str) -> str:
    parts = []
    offer = self._offers.get(key)
    if key == rules.TOYOTA_BSM and offer is not None:
      parts.append(tr(BSM_NOT_NEEDED if offer.redundant else BSM_NOT_DETECTED))
    parts.append(tr(TEXT[key].description))
    return " ".join(parts)

  def _on_request(self, key: str, state: bool):
    offer = self._offers.get(key)
    if offer is None or not offer.enabled:
      return

    if state and key in rules.CONFIRM_KEYS:
      gui_app.push_widget(BigConfirmationDialog(tr(TEXT[key].confirm), self._slide_icon,
                                                confirm_callback=lambda: self._apply(key, True)))
    else:
      self._apply(key, state)

  def _apply(self, key: str, state: bool):
    # the car may have started or engaged while the slide to confirm was open
    ui_state.update_params()
    self._sync()
    offer = self._offers.get(key)
    if offer is None or not offer.enabled:
      return

    rules.apply_setting(ui_state.params, key, state)
    ui_state.update_params()
    self._sync()
