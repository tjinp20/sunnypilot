"""
The seven ideas as built: every clip here drives the fork's own screens with sample messages, for a moment in its own time.

The numbers on the drive recap are a sample drive.
"""
import datetime
import os
import sys
from dataclasses import replace

from opendbc.car.structs import car
from openpilot.cereal import log, messaging
from openpilot.common.params import Params
from openpilot.selfdrive.ui.mici.layouts.main import MiciMainLayout
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import home_welcome
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.home_welcome import MiciHomeWelcome
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import Drive
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets.road_scene import smooth
from openpilot.system.ui.sunnypilot.widgets.screen_saver import make_screen_saver
from openpilot.system.ui.sunnypilot.widgets.sunrise_spinner import SunriseSpinner

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "driving"))
import scene
from screens import RoadView

SAMPLE_DRIVE = Drive(duration=540, distance=4023, top_speed=16.54, moving=400, steered=348, alerts=2)


class Clip:
  seconds = 5.0
  start = 0.0  # below 0 the screen settles first, and no pictures are kept
  params: dict[str, bool] = {}

  def __init__(self):
    self.pm = messaging.PubMaster(scene.SERVICES)

  def open(self) -> None:
    """Put the screen up."""

  def before(self, t: float) -> None:
    """Runs ahead of the frame for this moment."""


def publish_parked(pm: messaging.PubMaster) -> None:
  device_state = messaging.new_message("deviceState", valid=True)
  device_state.deviceState.started = False
  device_state.deviceState.networkType = log.DeviceState.NetworkType.wifi
  pm.send("deviceState", device_state)
  pandas = messaging.new_message("pandaStates", 1, valid=True)
  pandas.pandaStates[0].pandaType = log.PandaState.PandaType.dos
  pm.send("pandaStates", pandas)


class Park(Clip):
  """Ideas 3 and 1, in the whole app: driving, then the ignition goes off."""
  seconds, start = 10.0, -4.0

  def open(self):
    Params().put("CarParamsPersistent", car.CarParams.new_message(carFingerprint="HONDA_CRV_6G", brand="honda").to_bytes(), block=True)
    MiciMainLayout()  # puts itself up

  def before(self, t):
    if t < 0:
      scene.publish(self.pm, replace(scene.CRV, speed_mph=37))
      if ui_state.drive_tracker._drive is not None:
        ui_state.drive_tracker._drive = replace(SAMPLE_DRIVE)
    else:
      publish_parked(self.pm)


class HomeSky(Clip):
  """Idea 2: a whole December day in ten seconds. On the device it follows the clock and hardly moves."""
  seconds = 10.0
  NEAR_DENVER = (40.0, -105.0)

  def open(self):
    self.home = MiciHomeWelcome()
    self.home.set_callbacks(alert_count_callback=lambda: 0, alert_icon_callback=lambda: gui_app.texture("icons_mici/offroad_alerts/green_wheel.png", 64, 64))
    self.home._refresh = lambda: None
    gui_app.push_widget(self.home)
    self.home._wake_start = None

  def before(self, t):
    now = datetime.datetime(2026, 12, 23, 7, 12, tzinfo=datetime.UTC) + datetime.timedelta(hours=5 + 16.6 * t / self.seconds)
    self.home._greeting = home_welcome.greeting(home_welcome.local_hour(now, self.NEAR_DENVER[1]))
    self.home._look = home_welcome.sky_look(now, self.NEAR_DENVER)
    self.home._car, self.home._car_known = "Honda CR-V", True


class NightRoad(Clip):
  """Idea 4."""
  seconds = 7.0

  def open(self):
    gui_app.push_widget(make_screen_saver(Params()))


class SnowySunrise(Clip):
  """Idea 5: the loading screen in December."""
  seconds = 8.0

  def open(self):
    self.spinner = SunriseSpinner(snowy=True)
    gui_app.push_widget(self.spinner)

  def before(self, t):
    self.spinner.set_text(str(round(100 * smooth((t - 3.5) / 3.6))))


class EngageGlow(Clip):
  """Idea 6, in a car without its own look."""
  seconds, start = 6.0, -4.0
  params = {"CarLooks": False}
  drive_on = scene.CRV
  on_at, off_at = 1.2, 4.6

  def open(self):
    self.view = RoadView(self.drive_on)
    gui_app.push_widget(self.view)

  def before(self, t):
    on = self.on_at <= t < self.off_at
    self.view.drive = self.drive_on if on else replace(self.drive_on, engaged=False, cruise_set=False)
    scene.publish(self.pm, self.view.drive)


class CrvLook(EngageGlow):
  """Idea 7, the CR-V."""
  seconds, off_at = 6.0, 4.0
  params = {}


class CorollaLook(CrvLook):
  """Idea 7, the Corolla."""
  drive_on = scene.COROLLA


CLIPS = {"park": Park, "home": HomeSky, "night": NightRoad, "snow": SnowySunrise, "engage": EngageGlow, "crv": CrvLook, "corolla": CorollaLook}
