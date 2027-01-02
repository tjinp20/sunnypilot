"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

import raylib_nb as rl

from openpilot.selfdrive.ui.mici.widgets.dialog import BigConfirmationDialog, SettingDescriptionDialog
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_driving as driving
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_rules as rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import shots_page
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_rules import Control, Lock
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.states_page import StatesPage, count_text
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.tiles import THIRD, InfoTile, SwitchTile, TapTile, Tile, TilePage, ValueTile
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_shot import saved_shots
from openpilot.sunnypilot.selfdrive.ui.home_place import HOME_METERS
from openpilot.sunnypilot.selfdrive.ui.road_worlds import DEFAULT_WORLD, SHUFFLE
from openpilot.sunnypilot.selfdrive.ui.route_line import Place, meters_between
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr, tr_noop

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
REAL_COLORS_PARAM = "DrawnRoadRealColors"
REAL_SKY_PARAM = "DrawnRoadRealSky"


@dataclass(frozen=True)
class DeviceSwitch:
  param: str
  title: str
  hint: str
  description: str
  also: tuple[str, ...] = ()  # params that go with it. The switch shows on once all of them are


# what you hear
SOUND_SWITCHES = (
  DeviceSwitch(QUIET_PARAM, tr_noop("quiet mode"), tr_noop("fewer chimes"),
               tr_noop("Mute the engage, disengage and refuse chimes, one time prompts, and the first pay attention chime. " +
                       "Warnings that repeat until you act, like take control and driver distracted, always play.")),
  DeviceSwitch(GENTLE_PARAM, tr_noop("soft sounds"), tr_noop("gentler chimes"),
               tr_noop("The engage, disengage and refuse chimes, one time prompts, and the first pay attention chime fade in " +
                       "and play at half the level. Warnings that repeat until you act stay exactly as they are.")),
)

# the strip along the bottom of the driving screen, and all that it can show
STRIP_SWITCHES = (
  DeviceSwitch(STRIP_PARAM, tr_noop("status strip"), tr_noop("driving screen"),
               tr_noop("Fill the driving screen with the camera, and show your speed, the set speed, and what sunnypilot is controlling " +
                       "in a strip along the bottom. Turn off for the stock side panel.")),
  DeviceSwitch(RED_LIGHT_PARAM, tr_noop("red light"), tr_noop("timer and chime"),
               tr_noop("Counts how long you have been stopped, and chimes when the light turns green or the car ahead moves off. Only works " +
                       "while cruise is off, and it can miss one or get it wrong. Always look for yourself before you go."),
               also=("LeadDepartAlert", "StandstillTimer")),
  DeviceSwitch(LIMIT_SIGN_PARAM, tr_noop("limit sign"), tr_noop("amber when over"),
               tr_noop("Show the speed limit between your speed and the set speed. It turns amber when you are over the limit by more than " +
                       "your own offset, and dims when the limit is only the last one it saw. Signs can be missed or read wrong.")),
  DeviceSwitch(ROAD_NAME_PARAM, tr_noop("road name"), tr_noop("needs offline map"),
               tr_noop("Show the name of the street you are on in the status strip. It comes from the offline map, so download your area first.")),
  DeviceSwitch(GAP_PARAM, tr_noop("gap meter"), tr_noop("car ahead"),
               tr_noop("A thin line behind the car ahead, and how many seconds you are behind it while that is less than 1.8. " +
                       "It is measured by the camera and can be off by a few tenths. It is not a warning.")),
  DeviceSwitch(TRAFFIC_PARAM, tr_noop("traffic timer"), tr_noop("stop and go"),
               tr_noop("Counts how long you have been in stop and go traffic on a fast road, in the status strip and in the drive recap. " +
                       "It takes about two minutes until it is sure.")),
  DeviceSwitch(SLOW_NOTES_PARAM, tr_noop("why it slows"), tr_noop("curve or limit"),
               tr_noop("Says in the status strip when sunnypilot slows down for a curve or for a lower speed limit. " +
                       "Only on cars whose speed sunnypilot sets.")),
  DeviceSwitch(LANE_LIGHT_PARAM, tr_noop("lane light"), tr_noop("follows blinkers"),
               tr_noop("When you signal, a light runs along the status strip to that side, and the strip stays up during the lane change " +
                       "messages. Every other alert looks the way it always did. Needs the status strip.")),
  DeviceSwitch(GLOW_PARAM, tr_noop("engage glow"), tr_noop("light on the strip"),
               tr_noop("A light runs along the status strip when sunnypilot starts steering, and the edge fades out in white when it stops. " +
                       "Needs the status strip.")),
  DeviceSwitch(ELECTRIC_PARAM, tr_noop("electric glow"), tr_noop("engine is off"),
               tr_noop("The edge of the status strip is bright blue while the car drives with its engine off, and faint once the engine runs. " +
                       "The drive recap gets your electric miles. Only on the CR-V Hybrid. Needs the status strip.")),
  DeviceSwitch(CAR_LOOKS_PARAM, tr_noop("car looks"), tr_noop("color and chime"),
               tr_noop("Give each of your cars its own color around the status strip and its own engage chime: blue for the CR-V, purple for the " +
                       "Corolla. Quiet mode mutes the chime. All other sounds stay the same.")),
  DeviceSwitch(NIGHT_STRIP_PARAM, tr_noop("night strip"), tr_noop("dim and warm"),
               tr_noop("After sunset the status strip gets dimmer and warmer, so it is easier on your eyes. The steering icon stays green " +
                       "when sunnypilot steers.")),
)

# what comes after a drive, or is kept from it
DRIVE_SWITCHES = (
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
)

# the screens while the car is parked, and where home is
HOME_SWITCHES = (
  DeviceSwitch(HOME_WELCOME_PARAM, tr_noop("welcome home"), tr_noop("when you park"),
               tr_noop("When you park at home, the lights of a house come on before the drive recap. " +
                       "Needs drive recap, and a home saved on this page.")),
  DeviceSwitch(CAR_ON_ROAD_PARAM, tr_noop("your car"), tr_noop("on home screen"),
               tr_noop("The car you are in pulls up on the home screen's road, with its lights on after dark.")),
  DeviceSwitch(SEASONS_PARAM, tr_noop("seasons"), tr_noop("on the road"),
               tr_noop("The loading screen's road changes with the time of the year: New Year's, spring, summer, fall, Halloween and snow in December. " +
                       "The night road and the home screen show tonight's moon.")),
  DeviceSwitch(SCREEN_SAVER_PARAM, tr_noop("night road"), tr_noop("screensaver"),
               tr_noop("Show a road at night for a few minutes when the device is parked and idle, instead of turning the screen off right away.")),
)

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
  DeviceSwitch(REAL_LINES_PARAM, tr_noop("real lines"), tr_noop("from the camera"),
               tr_noop("Shows which lane lines are solid and which have gaps, yellow lines, and the shoulder past the last line. It takes a " +
                       "few seconds of driving to tell. Where the paint is worn or covered, a line has gaps, as without this. A place to park looks " +
                       "like a shoulder. It is only a picture: the car does not steer or brake by it.")),
  DeviceSwitch(NEXT_LANES_PARAM, tr_noop("next lanes"), tr_noop("cars ahead in them"),
               tr_noop("Also shows moving cars ahead in the lanes next to yours, as this car's own radar or camera follows them. It can miss one or " +
                       "draw it a little off, and it does not see beside or behind you. Always look for yourself before you change lanes.")),
  DeviceSwitch(REAL_COLORS_PARAM, tr_noop("real colors"), tr_noop("of other cars"),
               tr_noop("The cars ahead get the color the camera sees: white, silver, gray, black, red, orange, yellow, green or blue. Only by day, " +
                       "and it takes a second or two. In the shade or against a low sun it can be wrong, and a dark blue car looks black or gray.")),
  DeviceSwitch(REAL_SKY_PARAM, tr_noop("real sky"), tr_noop("clear or cloudy"),
               tr_noop("The drawn sky is clear, cloudy or gray, as the camera sees it. Only by day, in the mountains, on the coast, in the desert " +
                       "and in fall. The other backgrounds keep their night sky.")),
)
WORLD_TITLE = tr_noop("background")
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

HOME_SAVED, HOME_NOT_SET = tr_noop("saved"), tr_noop("not set yet")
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


class CarSettingTile(TapTile):
  """A setting of the car. It asks the page before it flips, which can want a slide to confirm first."""

  def __init__(self, key: str, on_request: Callable[[str, bool], None], describe: Callable[[str], str]):
    text = TEXT[key]
    super().__init__(tr(text.title), tr(text.hint), lambda: on_request(key, not self._checked))
    self.key = key
    # built on each long press, since the details depend on the car
    self.set_long_press_callback(lambda: gui_app.push_widget(SettingDescriptionDialog(tr(text.title), describe(key))))


SWITCH_PARAMS = {switch.param: (switch.param, *switch.also)
                 for switch in (*SOUND_SWITCHES, *STRIP_SWITCHES, *DRIVE_SWITCHES, *DRAWN_SWITCHES, *HOME_SWITCHES)}


def set_device_switch(param: str, state: bool):
  for key in SWITCH_PARAMS[param]:
    ui_state.params.put_bool(key, state, block=True)
  ui_state.update_params()  # the screens read these from ui_state. The sound process reads its own itself


def device_toggles(switches: tuple[DeviceSwitch, ...]) -> dict[str, SwitchTile]:
  return {
    switch.param: SwitchTile(tr(switch.title), tr(switch.hint), description=tr(switch.description),
                             toggle_callback=lambda state, param=switch.param: set_device_switch(param, state))
    for switch in switches
  }


def sync_device_toggles(toggles: dict[str, SwitchTile]):
  for param, toggle in toggles.items():
    toggle.set_checked(all(ui_state.params.get(key, return_default=True) for key in SWITCH_PARAMS[param]))


def show_value(tile: Tile, value: str):
  if tile.get_value() != value:
    tile.set_value(value)


class SwitchPage(TilePage):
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


class WorldPage(TilePage):
  """The backgrounds of the drawn road, the current one lit."""

  def __init__(self, on_pick: Callable[[], None]):
    super().__init__()
    self._on_pick = on_pick
    self._cards = {name: TapTile(tr(title), tr(hint), lambda name=name: self._pick(name)) for name, (title, hint) in WORLD_CHOICES.items()}
    self._scroller.add_widgets(list(self._cards.values()))

  def show_event(self):
    super().show_event()
    self._sync()

  def _sync(self):
    for name, card in self._cards.items():
      card.set_checked(name == current_world())

  def _pick(self, name: str):
    ui_state.params.put(DRAWN_WORLD_PARAM, name, block=True)
    ui_state.update_params()
    self._sync()
    self._on_pick()


class DrawnRoadPage(SwitchPage):
  """The switch for the drawn road, its background, and what it shows."""

  def __init__(self):
    super().__init__(DRAWN_SWITCHES)
    for param in (DRAWN_CAR_PARAM, SIDE_ROADS_PARAM, REAL_LINES_PARAM, REAL_COLORS_PARAM, REAL_SKY_PARAM):
      self._toggles[param].set_visible(lambda: ui_state.drawn_road)
    self._toggles[NEXT_LANES_PARAM].set_visible(lambda: ui_state.drawn_road and ui_state.sees_next_lanes)
    self._world_page = WorldPage(self._sync)
    self._world_card = ValueTile(tr(WORLD_TITLE), "", lambda: gui_app.push_widget(self._world_page))
    self._world_card.set_visible(lambda: ui_state.drawn_road)
    self._scroller.add_widget(self._world_card)
    self._scroller.items.insert(1, self._scroller.items.pop())  # right below the switch

  def _sync(self):
    super()._sync()
    show_value(self._world_card, tr(WORLD_CHOICES[current_world()][0]))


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
  """What the screen shows while parked, and where home is."""

  def __init__(self):
    super().__init__(HOME_SWITCHES)
    self._icon = gui_app.texture("icons_mici/settings/device/lkas.png", 110, 110)
    self._set_card = ValueTile(tr(SET_HOME_TITLE), "", self._ask_to_save)
    self._forget_card = ValueTile(tr(FORGET_HOME_TITLE), tr(HOME_SAVED), self._ask_to_forget)
    self._set_card.set_visible(lambda: ui_state.home_welcome)  # with it off nobody looks where the car is
    self._forget_card.set_visible(lambda: ui_state.home is not None)
    self._scroller.add_widgets([self._set_card, self._forget_card])

  def _sync(self):
    super()._sync()
    show_value(self._set_card, tr(home_hint()))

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


class DrivesPage(SwitchPage):
  """What comes after a drive, and what there is to look at from them: the pictures and the states."""

  def __init__(self):
    super().__init__(DRIVE_SWITCHES)
    self._shots = 0  # how many there are
    self._shots_page = shots_page.ShotsPage()
    self._shots_card = ValueTile(tr("your shots"), "", lambda: gui_app.push_widget(self._shots_page))
    self._shots_card.set_visible(lambda: self._shots > 0 and (ui_state.parked or not ui_state.started))  # not something to look at on the road
    self._states_page = StatesPage()
    self._states_card = ValueTile(tr("your states"), "", lambda: gui_app.push_widget(self._states_page))
    self._states_card.set_visible(lambda: ui_state.state_lines and bool(ui_state.state_watch.visited))
    self._scroller.add_widgets([self._shots_card, self._states_card])

  def _sync(self):
    super()._sync()
    self._shots = len(saved_shots())
    show_value(self._shots_card, shots_page.count_text(self._shots))
    show_value(self._states_card, count_text(len(ui_state.state_watch.visited)))


class CarPage(TilePage):
  """The detected car, what sunnypilot controls in it, and the driving settings that apply to it."""

  def __init__(self):
    super().__init__()
    self._offers: dict[str, rules.Offer] = {}
    self._last_sync = 0.0

    self._slide_icon = gui_app.texture("icons_mici/settings/device/lkas.png", 110, 110)
    self._info = InfoTile(tr(NO_CAR_TITLE), tr(NO_CAR_LINE))

    self._toggles = {key: CarSettingTile(key, self._on_request, self._describe) for key in rules.SETTING_KEYS}
    for key, toggle in self._toggles.items():
      toggle.set_visible(lambda k=key: k in self._offers)
      toggle.set_enabled(lambda k=key: k in self._offers and self._offers[k].enabled)

    # sunnypilot's driving options that the small screen had no switch for, one sub-page for each group
    self._groups: dict[driving.Group, list[driving.Offer]] = {}
    self._group_pages = {group: driving.DrivingOptionsPage(group) for group in driving.Group}
    self._group_cards = {group: ValueTile(tr(driving.GROUP_TEXT[group][0]), tr(driving.GROUP_TEXT[group][1]),
                                          lambda g=group: gui_app.push_widget(self._group_pages[g]))
                         for group in driving.Group}
    for group, card in self._group_cards.items():
      card.set_visible(lambda g=group: g in self._groups)
      card.set_enabled(lambda g=group: g in self._groups and driving.rules.group_lock(self._groups[g]) == driving.Lock.NONE)

    # the MADS options sit right below MADS, the other two groups after the car's own toggles
    car_toggles = [toggle for key, toggle in self._toggles.items() if key != rules.MADS]
    self._scroller.add_widgets([self._info, self._toggles[rules.MADS], self._group_cards[driving.Group.MADS], *car_toggles,
                                self._group_cards[driving.Group.LANE_CHANGE], self._group_cards[driving.Group.CRUISE_STEPS]])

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

    self._groups = driving.current_groups()
    for group, group_offers in self._groups.items():
      lock = driving.rules.group_lock(group_offers)
      show_value(self._group_cards[group], tr(driving.GROUP_TEXT[group][1] if lock == driving.Lock.NONE else driving.LOCK_HINT[lock]))

    for offer in offers:
      toggle = self._toggles[offer.key]
      toggle.set_checked(not offer.shown_off and params.get_bool(offer.key))
      show_value(toggle, self._hint(offer))

    mode = rules.control_mode(CP, has_long, has_icbm)
    self._info.set_info(current_car() or tr(NO_CAR_TITLE),
                        tr(NO_CAR_LINE) if mode == Control.UNKNOWN else tr(CONTROL_LINE[mode]).format(brand=CP.brand))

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


PLATFORMS: dict[str, dict] = {}


def current_car() -> str:
  """The name of the detected car, empty before there was one."""
  CP = ui_state.CP
  if rules.control_mode(CP, ui_state.has_longitudinal_control, ui_state.has_icbm) == Control.UNKNOWN:
    return ""
  if not PLATFORMS:
    PLATFORMS.update(rules.load_platforms())
  return rules.car_name(CP.carFingerprint, CP.brand, PLATFORMS, ui_state.params.get("CarPlatformBundle")).lower()


class Section(StrEnum):
  """What is on the first page: six tiles that are all on the screen at once."""
  DRIVING = tr_noop("driving")
  SOUNDS = tr_noop("sounds")
  STRIP = tr_noop("status strip")
  DRAWN = tr_noop("drawn road")
  DRIVES = tr_noop("after a drive")
  HOME = tr_noop("home")


ON, OFF = tr_noop("on"), tr_noop("off")
QUIET, SOFT, NORMAL = tr_noop("quiet"), tr_noop("soft"), tr_noop("normal")


def section_line(section: Section) -> str:
  """What is set in there, for the tile that opens it."""
  def on(param: str) -> bool:
    return bool(ui_state.params.get(param, return_default=True))
  match section:
    case Section.DRIVING:
      return current_car() or tr(NO_CAR_TITLE)
    case Section.SOUNDS:
      return tr(QUIET if on(QUIET_PARAM) else SOFT if on(GENTLE_PARAM) else NORMAL)
    case Section.STRIP:
      return tr(ON if on(STRIP_PARAM) else OFF)
    case Section.DRAWN:
      return tr(WORLD_CHOICES[current_world()][0] if on(DRAWN_ROAD_PARAM) else OFF)
    case Section.DRIVES:
      shots = len(saved_shots())
      return shots_page.count_text(shots) if shots else tr(ON if on(RECAP_PARAM) else OFF)
    case Section.HOME:
      return tr(HOME_SAVED if ui_state.home is not None else HOME_NOT_SET)


class MyCarLayoutMici(TilePage):
  """The way in: a tile for each group of settings, with what is set in it."""

  def __init__(self):
    super().__init__()
    self._last_sync = 0.0
    self._pages: dict[Section, TilePage] = {
      Section.DRIVING: CarPage(),
      Section.SOUNDS: SwitchPage(SOUND_SWITCHES),
      Section.STRIP: SwitchPage(STRIP_SWITCHES),
      Section.DRAWN: DrawnRoadPage(),
      Section.DRIVES: DrivesPage(),
      Section.HOME: HomePage(),
    }
    self._tiles = {section: ValueTile(tr(section), "", lambda s=section: gui_app.push_widget(self._pages[s]), wide=THIRD) for section in Section}
    self._scroller.add_widgets(list(self._tiles.values()))

  def show_event(self):
    super().show_event()
    ui_state.update_params()
    self._sync()

  def _update_state(self):
    super()._update_state()
    if rl.get_time() - self._last_sync > SYNC_INTERVAL:
      self._sync()

  def _sync(self):
    self._last_sync = rl.get_time()
    for section, tile in self._tiles.items():
      show_value(tile, section_line(section))
