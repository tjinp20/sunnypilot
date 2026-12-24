"""
Clips of the next five ideas as built: speed limit sign, why it slowed down, state welcomes, traffic mode and drive art.

Like in clips.py, each one drives the fork's own screens with sample messages. All numbers, roads and places are samples.
"""
import math
from dataclasses import replace

import numpy as np
import raylib_nb as rl
from PIL import Image, ImageFilter

from openpilot.cereal import custom, messaging
from openpilot.common.constants import CV
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import drive_goodbye as bye
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.states_page import StatesPage
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets.road_scene import clamp01

import scene
from clips import CRUISING, Clip, SampleMessages, sample_drive
from screens import RoadView

PlanSource = custom.LongitudinalPlanSP.LongitudinalPlanSource
MPH = CV.MPH_TO_MS


def track(t: float, *knots: tuple[float, float]) -> float:
  return float(np.interp(t, *zip(*knots, strict=True)))


class FiveMessages(SampleMessages):
  def __init__(self):
    super().__init__()
    self.pm = messaging.PubMaster([*scene.SERVICES, "liveMapDataSP", "longitudinalPlanSP"])


class Driving(Clip):
  start = -4.0
  params = {"RoadNameToggle": True}
  road = "US 36"

  def __init__(self):
    super().__init__()
    self.pm = FiveMessages()

  def make(self) -> RoadView:
    return RoadView(CRUISING)

  def open(self):
    self.view = self.make()
    gui_app.push_widget(self.view)

  def show(self, speed: float, set_speed: float, limit: float, known: bool = True, source=PlanSource.cruise, target: float = 0.0, held: float | None = None):
    ui_state.has_icbm = True  # the CR-V, with sunnypilot on its cruise buttons
    road = messaging.new_message("liveMapDataSP", valid=True)
    road.liveMapDataSP.roadName = self.road
    self.pm.send("liveMapDataSP", road)
    message = messaging.new_message("longitudinalPlanSP", valid=True)
    plan = message.longitudinalPlanSP
    plan.longitudinalPlanSource, plan.vTarget = source, (target or set_speed) * MPH
    resolver, assist = plan.speedLimit.resolver, plan.speedLimit.assist
    resolver.speedLimit, resolver.speedLimitValid = (limit * MPH, True) if known else (0.0, False)
    resolver.speedLimitLast, resolver.speedLimitLastValid = limit * MPH, True
    if held is not None:
      assist.active, resolver.speedLimitFinalLast = True, held * MPH
    self.pm.send("longitudinalPlanSP", message)
    self.view.drive = replace(CRUISING, speed_mph=speed, set_speed_mph=set_speed)
    scene.publish(self.pm, self.view.drive)


class LimitSign(Driving):
  title = "1   Speed limit sign: amber when you're well over"
  seconds = 9.0

  def before(self, t):
    self.show(track(t, (0, 44), (1.4, 44), (3.2, 53), (4.6, 53), (6.2, 44), (7.2, 36)), 45, 45 if t < 6.4 else 35, known=t < 7.8)


class WhySlow(Driving):
  title = "2   Why did it slow down?"
  seconds = 10.0

  def before(self, t):
    curve = 1.2 <= t < 4.4
    set_speed = 55 if t < 6.4 else 45
    speed = track(t, (1.4, 55), (3.6, 41), (4.6, 41), (6.2, 54), (6.6, 54), (9.2, 45))
    self.show(speed, set_speed, set_speed, source=PlanSource.sccVision if curve else PlanSource.cruise, target=40 if curve else 0, held=set_speed)


class Welcome(Driving):
  title = "3   Welcome to another state"
  seconds, code = 7.5, "WY"

  def before(self, t):
    watch = ui_state.state_watch
    if abs(t - 1.0) < 0.01:  # finding out takes a few seconds and half a kilometer, see test_states.py
      watch._waiting, watch._waiting_since = self.code, rl.get_time()
    self.show(66, 67, 65)


class JamView(RoadView):
  """Slow traffic on the painted road, with cars all around."""

  def __init__(self, drive):
    super().__init__(drive)
    self.cars: tuple = ()
    self._painted: tuple | None = None
    self._road: np.ndarray | None = None

  def _draw_placeholder(self, rect: rl.Rectangle) -> None:
    if self.cars != self._painted:
      self._backdrop_key, self._painted = None, self.cars
    super()._draw_placeholder(rect)

  def paint(self, transform, width, height, drive, out_scale):
    real_car = scene._car
    scene._car = lambda *args, **kwargs: None
    try:
      if self._road is None:
        self._road = scene.paint_road(transform, width, height, drive, out_scale)
    finally:
      scene._car = real_car
    k = 3
    img = Image.fromarray(self._road).resize((width * k, height * k), Image.LANCZOS).convert("RGB")
    proj = scene.Projector(transform, k)
    for ahead, lane, body in sorted(self.cars, reverse=True):
      real_car(img, proj, drive, ahead, lane * scene.LANE, body)
    out = img.filter(ImageFilter.GaussianBlur(0.8)).resize((width * out_scale, height * out_scale), Image.LANCZOS)
    return np.dstack([np.asarray(out), np.full((height * out_scale, width * out_scale), 255, np.uint8)])


class Traffic(Driving):
  title = "4   Traffic mode: how long you've been crawling"
  seconds = 11.5
  GRAYS = ((168, 172, 178), (112, 118, 128), (70, 76, 86), (196, 198, 202), (134, 58, 54), (90, 104, 124))

  def make(self):
    return JamView(replace(CRUISING, lead_m=9.0))

  def before(self, t):
    watch = ui_state.drive_tracker.traffic
    if 1.0 <= t < 6.6:  # minutes go by in seconds here
      watch._certain, watch._crawled = True, 60 * (5 + 9 * clamp01((t - 1.4) / 4.6))
    if abs(t - 7.4) < 0.01:
      watch._reset()
      watch.cleared, watch._cleared_at = 14 * 60, rl.get_time()
    gone, sway = max(0.0, t - 6.2), 0.9 * math.sin(max(t, 0.0) * 0.9)
    cars = ((8.6 + sway + 5.5 * gone ** 1.7, 0), (11.5 - 0.6 * sway + 6.5 * gone ** 1.7, -1), (13.0 + 0.8 * sway + 5 * gone ** 1.7, 1),
            (19 + sway + 7 * gone ** 1.7, 0), (22 + 8 * gone ** 1.7, -1), (24 + 7 * gone ** 1.7, 1))
    self.view.cars = tuple((round(a * 4) / 4, lane, self.GRAYS[i]) for i, (a, lane) in enumerate(cars) if a < 140)
    self.show(track(t, (0, 7), (1.2, 4), (2.0, 0), (3.0, 0), (4.0, 8), (5.2, 5), (6.0, 9), (7.0, 16), (9.6, 57)), 65, 65)


def sample_route() -> list[tuple[float, float]]:
  """A made up drive: a few blocks, a highway with long bends, and winding streets at the end."""
  town = [(0.02, 0.80), (0.02, 0.66), (0.09, 0.66), (0.09, 0.74), (0.17, 0.74), (0.17, 0.57), (0.24, 0.57)]
  highway = [(0.30, 0.50), (0.36, 0.30), (0.47, 0.20), (0.56, 0.32), (0.60, 0.52), (0.70, 0.62), (0.80, 0.50), (0.83, 0.32)]
  points = np.array([*town, *highway, (0.86, 0.22), (0.92, 0.20), (0.95, 0.27), (0.91, 0.34), (0.94, 0.41), (0.985, 0.39)])
  for turn in range(4):  # cut the corners, less so in town
    cut = np.full((len(points) - 1, 1), 0.25)
    if turn == 0:
      cut[:len(town)] = 0.12
    a, b = points[:-1], points[1:]
    points = np.vstack([points[:1], np.stack([a + (b - a) * cut, b - (b - a) * cut], 1).reshape(-1, 2), points[-1:]])
  return [(39.74 - 0.12 * y + 0.10 * x, -104.99 + 0.30 * x) for x, y in points]


class Goodbye(Clip):
  """The recap with the minutes in traffic, the drive as light, and a new state."""
  title = "3, 4 and 5   After you park: traffic, drive art and a new state"
  seconds = 24.0
  visited, new = ["CO", "NM", "UT", "WY"], ["WY"]

  def open(self):
    drive = replace(sample_drive(), traffic=14 * 60, places=sample_route(), new_states=self.new)
    self.page = bye.DriveGoodbye(drive, "Honda CR-V", art=True, visited=self.visited)
    gui_app.push_widget(self.page)

  def before(self, t):
    if t < 1e-6:  # without the sunset
      self.page._start = rl.get_time() - bye.SUNSET_SECONDS
      self.page._page_start = rl.get_time()


class YourStates(Clip):
  title = "3   The map of your states, any time"
  seconds = 4.0

  def open(self):
    ui_state.state_watch.visited = list(Goodbye.visited)
    gui_app.push_widget(StatesPage())


CLIPS = {"sign": LimitSign, "why": WhySlow, "welcome": Welcome, "traffic": Traffic, "park": Goodbye, "states": YourStates}
