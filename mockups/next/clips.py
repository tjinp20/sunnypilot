"""
Clips of the eight ideas as built: each one drives the fork's own screens with sample messages.

All numbers, road names and drives are samples.
"""
import datetime
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import raylib_nb as rl
from PIL import Image, ImageDraw, ImageFilter

from opendbc.car.structs import car
from openpilot.cereal import messaging
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import home_welcome
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.drive_goodbye import DriveGoodbye
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_log import Best, Day, DriveLog
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import Drive, DriveTracker
from openpilot.sunnypilot.selfdrive.ui.stop_helper import Notice
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets import seasons
from openpilot.system.ui.sunnypilot.widgets.road_scene import clamp01, smooth
from openpilot.system.ui.sunnypilot.widgets.screen_saver import NightRoadScreenSaver
from openpilot.system.ui.sunnypilot.widgets.sunrise_spinner import SunriseSpinner

import scene
from screens import RoadView

CRUISING = scene.CRV
STANDING = replace(scene.CRV, engaged=False, cruise_set=False, speed_mph=0)
CHANGING = ("Changing Lanes", "", "small", "normal", "laneChange")


class SampleMessages:
  """Sends the sample drive, with a few values changed on the way out."""

  def __init__(self):
    self.pm = messaging.PubMaster([*scene.SERVICES, "liveMapDataSP"])
    self.change = {}

  def send(self, service: str, message) -> None:
    if service in self.change:
      self.change[service](getattr(message, service))
    self.pm.send(service, message)


class StopView(RoadView):
  """Standing at a traffic light on the painted road, with or without a car ahead."""

  def __init__(self, drive: scene.Drive):
    super().__init__(drive)
    self.lead: float | None = None
    self.green = False
    self._painted: tuple | None = None

  def _draw_placeholder(self, rect: rl.Rectangle) -> None:
    if (self.lead, self.green) != self._painted:
      self._backdrop_key, self._painted = None, (self.lead, self.green)
    super()._draw_placeholder(rect)

  def paint(self, transform, width, height, drive, out_scale):
    real_car = scene._car
    scene._car = lambda *args, **kwargs: None
    try:
      pixels = scene.paint_road(transform, width, height, drive, out_scale)
    finally:
      scene._car = real_car
    k = 3
    img = Image.fromarray(pixels).resize((width * k, height * k), Image.LANCZOS).convert("RGB")
    proj = scene.Projector(transform, k)
    self._traffic_light(img, proj)
    if self.lead is not None:
      real_car(img, proj, drive, self.lead, 0.0, (150, 154, 160))
      img = img.filter(ImageFilter.GaussianBlur(0.8))
    out = img.resize((width * out_scale, height * out_scale), Image.LANCZOS)
    return np.dstack([np.asarray(out), np.full((height * out_scale, width * out_scale), 255, np.uint8)])

  def _traffic_light(self, img: Image.Image, proj) -> None:
    ahead, k = 62.0, proj.scale
    base = proj(ahead, 0.0, 0.0)[0]
    x, y, u = base[0] + 34 * k, 30 * k, 13 * k  # larger than life, so it reads on this small screen
    draw = ImageDraw.Draw(img)
    draw.line([(x, y - 14 * k), (img.width, y - 14 * k)], fill=(38, 40, 44), width=int(3 * k))
    draw.line([(x, y - 14 * k), (x, y)], fill=(38, 40, 44), width=int(3 * k))
    draw.rounded_rectangle([x - u * 0.72, y - u * 0.4, x + u * 0.72, y + u * 3.0], radius=u * 0.3, fill=(20, 21, 24), outline=(64, 66, 70), width=k)
    lamps = (((255, 58, 48), not self.green), ((255, 190, 40), False), ((40, 235, 110), self.green))
    glow = Image.new("RGB", img.size, (0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    for i, (tint, on) in enumerate(lamps):
      cy, r = y + u * (0.3 + i), u * 0.4
      draw.ellipse([x - r, cy - r, x + r, cy + r], fill=tint if on else tuple(int(c * 0.18) for c in tint))
      if on:
        glow_draw.ellipse([x - r * 2.4, cy - r * 2.4, x + r * 2.4, cy + r * 2.4], fill=tuple(int(c * 0.8) for c in tint))
    glow = glow.filter(ImageFilter.GaussianBlur(9 * k))
    img.paste(Image.fromarray(np.clip(np.asarray(img, np.int32) + np.asarray(glow, np.int32), 0, 255).astype(np.uint8)))


class Clip:
  title = ""
  chimes: tuple[tuple[float, Notice], ...] = ()  # when, and which
  seconds = 5.0
  start = 0.0  # below 0 the screen settles first, and no pictures are kept
  params: dict[str, bool] = {}

  def __init__(self):
    self.pm = SampleMessages()

  def open(self) -> None:
    """Put the screen up."""

  def before(self, t: float) -> None:
    """Runs ahead of the frame for this moment."""


class LaneChange(Clip):
  title = "1   Lane change flow"
  seconds, start = 8.0, -4.0

  def open(self):
    self.view = RoadView(CRUISING)
    gui_app.push_widget(self.view)

  def before(self, t):
    alert, left, right = None, False, False
    for begin, side in ((0.7, "Left"), (4.6, "Right")):
      if begin <= t < begin + 3.1:
        alert = (f"Steer {side} to Start Lane Change Once Safe", "", "small", "normal", f"preLaneChange{side}") if t < begin + 1.9 else CHANGING
        signaling = t < begin + 2.4  # the blinker goes off before the car is all the way over
        left, right = signaling and side == "Left", signaling and side == "Right"

    def blink(car_state):
      car_state.leftBlinker, car_state.rightBlinker = left, right
    self.pm.change["carState"] = blink
    self.view.drive = replace(CRUISING, alert=alert)
    scene.publish(self.pm, self.view.drive)


class RedLight(Clip):
  title = "2   Red light helper: a timer, then a chime and a pulse"
  seconds, start = 10.0, -4.0
  params = {"StandstillTimer": True}
  GREEN_AT, CAR_AT, SECOND = 2.2, 7.0, 5.0
  chimes = ((GREEN_AT + 0.25, Notice.GREEN_LIGHT), (CAR_AT + 0.6, Notice.CAR_MOVED))

  def open(self):
    self.view = StopView(STANDING)
    gui_app.push_widget(self.view)

  def before(self, t):
    if abs(t + 1.0) < 0.01:
      ui_state.stop_helper._stopped_since -= 30  # a wait that began a while ago
    view, first = self.view, t < self.SECOND
    view.lead, view.green = None, t >= self.GREEN_AT
    notice = self.GREEN_AT + 0.25
    if not first:
      view.lead, view.green = round(9.0 + 3.6 * max(0.0, t - self.CAR_AT) ** 2, 2), True
      notice = self.CAR_AT + 0.6

    def stand(car_state):
      car_state.standstill = not self.SECOND <= t < self.SECOND + 0.1

    def lead(radar_state):
      radar_state.leadOne.present = view.lead is not None

    def chime(state):
      if notice <= t < notice + 3:
        state.alertType = "e2eChime/permanent"
    self.pm.change = {"carState": stand, "radarState": lead, "selfdriveState": chime}
    scene.publish(self.pm, view.drive)


class NightStrip(Clip):
  title = "3   Night strip: dim and warm after sunset"
  seconds, start = 7.0, -4.0

  def open(self):
    self.view = RoadView(CRUISING)
    gui_app.push_widget(self.view)

  def before(self, t):
    ui_state.darkness = smooth(clamp01((t - 1.2) / 3.4))
    scene.publish(self.pm, self.view.drive)


class RoadName(Clip):
  title = "4   Road name in the strip"
  seconds, start = 9.0, -4.0
  params = {"RoadNameToggle": True}
  NAMES = ((1.0, "Main St"), (4.2, "Lakeview Dr"), (6.6, "Martin Luther King Jr Boulevard"))

  def open(self):
    self.view = RoadView(replace(CRUISING, speed_mph=41, set_speed_mph=42))
    gui_app.push_widget(self.view)

  def before(self, t):
    message = messaging.new_message("liveMapDataSP", valid=True)
    message.liveMapDataSP.roadName = next((name for begin, name in reversed(self.NAMES) if t >= begin), "")
    self.pm.send("liveMapDataSP", message)
    scene.publish(self.pm, self.view.drive)


TODAY = datetime.date(2026, 12, 24)  # a Thursday


def sample_drive() -> Drive:
  """38 minutes through town and down a highway, with one hard stop. Added up by the real drive tracker."""
  tracker, step = DriveTracker(), 0.1
  knots = ((0, 0), (0.5, 12), (3, 14), (4, 13), (4.4, 0), (5.2, 0), (5.8, 13), (8.6, 14), (9.4, 27.5), (17, 28.4), (24, 27.6), (24.05, 27.6),
           (24.12, 13), (24.6, 12), (27, 17), (31, 18.5), (35, 12), (37.4, 11), (37.8, 0), (38, 0))
  minutes = np.arange(0, 38, step / 60)
  speed = np.convolve(np.pad(np.interp(minutes, *zip(*knots, strict=True)), 20, mode="edge"), np.ones(41) / 41, mode="valid")
  accel = np.gradient(speed, step)
  for minute, v, a in zip(minutes, speed, accel, strict=True):
    tracker.update(float(minute) * 60, True, True, float(v), float(v), steering=not 5.9 < minute < 8.5 and not 24.03 < minute < 24.9, accel=float(a))
  tracker.update(38 * 60 + 1, False, False, 0, 0, False)
  drive = tracker.take_finished()
  assert drive is not None
  return drive


def sample_log() -> DriveLog:
  days = {21: (10_000, 0.84, 1), 22: (19_000, 0.9, 2), 24: (2_400, 0.7, 1)}  # this week until now: distance, steered, drives
  log = DriveLog(drives=9, bests={Best.STEERED: 13 * 60, Best.DISTANCE: 61_000, Best.SMOOTH: 95})
  log.days = {datetime.date(2026, 12, day): Day(meters, meters / 14, share * meters / 14, drives) for day, (meters, share, drives) in days.items()}
  return log


class Goodbye(Clip):
  """All the pages after a drive, one after the other."""
  title = "5 and 6   A record, your week, and how smooth it was"
  seconds = 23.0
  records = smooth = True

  def open(self):
    drive = sample_drive()
    saved = sample_log().add(drive, TODAY, records=self.records, smooth=self.smooth)
    print(f"sample: score {drive.smoothness}, {drive.hard_brakes} hard brakes, steered at a stretch {drive.longest_steered / 60:.1f} min, {saved}")
    gui_app.push_widget(DriveGoodbye(drive, "Honda CR-V", saved, smooth_score=self.smooth))


class CarHome(Clip):
  """The home screen greets you, and the car pulls up. The clock and the place are samples."""
  title = "7   Your car on the road: the CR-V in the evening"
  seconds = 5.5
  car, brand = "HONDA_CRV_6G", "honda"
  when = datetime.datetime(2026, 12, 24, 1, 40, tzinfo=datetime.UTC)  # evening in Denver, with the moon almost full

  def open(self):
    when = self.when

    class Clock(datetime.datetime):
      @classmethod
      def now(cls, tz=None):
        return when
    home_welcome.datetime = SimpleNamespace(datetime=Clock, UTC=datetime.UTC)
    home_welcome.system_time_valid = lambda: True
    ui_state.params.put("LastGPSPositionFused", '{"latitude": 39.74, "longitude": -104.99}', block=True)
    ui_state.params.put("CarParamsPersistent", car.CarParams.new_message(carFingerprint=self.car, brand=self.brand).to_bytes(), block=True)
    ui_state.update_params()
    self.home = home_welcome.MiciHomeWelcome()
    self.home.set_callbacks(alert_count_callback=lambda: 0, alert_icon_callback=lambda: gui_app.texture("icons_mici/offroad_alerts/green_wheel.png", 64, 64))
    gui_app.push_widget(self.home)

  def before(self, t):
    picture = self.home._car_picture
    if t < 0.5:
      picture._arrived_at = rl.get_time() + 0.5  # not yet
    while t > 0.1 and picture._pixels is None and not picture._textures:
      time.sleep(0.01)  # it is painted on the side, and the frames here do not wait for the clock


class CorollaHome(CarHome):
  title = "7   Your car on the road: the Corolla in the morning"
  car, brand = "TOYOTA_COROLLA_TSS2", "toyota"
  when = datetime.datetime(2026, 12, 24, 15, 25, tzinfo=datetime.UTC)  # just after sunrise


class Loading(Clip):
  """The loading screen on a day in this season. The progress is a sample."""
  seconds = 6.0
  season: type[seasons.Season] | None = None

  def open(self):
    self.spinner = SunriseSpinner(season=self.season)
    gui_app.push_widget(self.spinner)

  def before(self, t):
    self.spinner.set_text(str(round(100 * smooth((t - 1.0) / 4.5))))


class NightRoad(Clip):
  """The screensaver under tonight's moon."""
  title = "8   More seasons: the moon as it is tonight"
  seconds = 4.0

  def open(self):
    saver = NightRoadScreenSaver(ui_state.params)
    saver.initialize()
    gui_app.push_widget(saver)


def loading(season: type[seasons.Season], words: str) -> type[Clip]:
  return type(season.__name__, (Loading,), {"season": season, "title": f"8   More seasons: {words}"})


CLIPS = {
  "lane": LaneChange, "light": RedLight, "night": NightStrip, "road": RoadName, "goodbye": Goodbye, "crv": CarHome, "corolla": CorollaHome,
  "newyear": loading(seasons.NewYear, "New Year's"), "spring": loading(seasons.Spring, "spring blossoms"),
  "summer": loading(seasons.Summer, "summer fireflies"), "fall": loading(seasons.Fall, "fall leaves"),
  "halloween": loading(seasons.Halloween, "Halloween"), "moon": NightRoad,
}
