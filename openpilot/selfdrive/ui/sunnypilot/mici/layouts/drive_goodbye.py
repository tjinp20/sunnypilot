"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

What the comma four shows when you park: the road slows to a stop while the sun goes down, then a recap of the drive.

A tap skips to the recap, and another one goes home. Left alone it stays until the screen would have turned off anyway.
Turning the car back on takes it away at once.
"""
import math

import raylib_nb as rl

from openpilot.common.constants import CV
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_rules as rules
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import Drive
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.lib.multilang import tr, trn
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.road_scene import GOLD, NIGHT_HOUR, ORANGE, SUNSET_HOUR, WHITE, RGB, RoadScene, color, look_at, mix, smooth
from openpilot.system.ui.widgets import Widget

MIN_DISTANCE = 400.0  # meters, a quarter of a mile. Moving the car in the driveway is not a drive

STOP_SECONDS = 3.6  # the road has come to a stop
SUNSET_SECONDS = 4.6  # it is dark, and the recap comes up
ROAD_SPEED = 1.5  # dashes of the center line per second, before it slows down
COVER_SECONDS = 1.0  # home needs to be drawn a little longer, to slide into place underneath

LEFT = 24
STAT_WIDTH = 172
STAT_FONT_SIZES = (68, 58, 50)
CAR_FONT_SIZES = (26, 22, 18)
CAR_GAP = 24  # least space between the title and the car
BAR_HEIGHT = 14
BAR_TINT = mix(ORANGE, GOLD, 0.25)


def worth_showing(drive: Drive) -> bool:
  return drive.distance >= MIN_DISTANCE


def stats(drive: Drive, is_metric: bool, count: float = 1.0) -> list[tuple[str, str]]:
  """The three numbers with their labels. count runs from 0 to 1 while they count up."""
  distance = drive.distance / 1000 * (1.0 if is_metric else CV.KPH_TO_MPH)
  top = drive.top_speed * (CV.MS_TO_KPH if is_metric else CV.MS_TO_MPH)
  minutes = max(1, round(drive.duration / 60))

  if minutes < 100:
    time_text, time_label = str(round(minutes * count)), trn("minute", "minutes", minutes)
  else:
    shown = round(minutes * count)
    time_text, time_label = f"{shown // 60}:{shown % 60:02d}", tr("hours")
  return [
    (f"{distance * count:.{1 if distance < 99.95 else 0}f}", tr("km") if is_metric else tr("miles")),
    (time_text, time_label),
    (str(round(top * count)), tr("top km/h") if is_metric else tr("top mph")),
  ]


def alerts_text(count: int) -> str:
  return trn("{n} alert", "{n} alerts", count).format(n=count) if count else tr("no alerts")


class DriveGoodbye(Widget):
  def __init__(self, drive: Drive, car: str):
    super().__init__()
    self._drive = drive
    self._car = car
    self._is_metric = ui_state.is_metric
    self._scene = RoadScene(gui_app.width, gui_app.height)
    self._start = rl.get_time()

  @property
  def _elapsed(self) -> float:
    return rl.get_time() - self._start

  @property
  def covers_screen(self) -> bool:
    return self._elapsed > COVER_SECONDS

  def show_event(self):
    super().show_event()
    self._start = rl.get_time()

  def _close(self):
    if gui_app.get_active_widget() is self:
      gui_app.pop_widget()

  def _update_state(self):
    super()._update_state()
    if ui_state.ignition:
      self._close()

  def _handle_mouse_release(self, mouse_pos: MousePos):
    super()._handle_mouse_release(mouse_pos)
    if self._elapsed < SUNSET_SECONDS:
      self._start = rl.get_time() - SUNSET_SECONDS
    else:
      self._close()

  @staticmethod
  def _text(words: str, x: float, y: float, size: int, weight: FontWeight, alpha: float, tint: RGB = WHITE, align: float = 0.0):
    font = gui_app.font(weight)
    width = measure_text_cached(font, words, size).x
    rl.draw_text_ex(font, words, rl.Vector2(round(x - width * align), round(y)), size, 0, color(tint, alpha))

  @staticmethod
  def _fit(words: str, sizes: tuple[int, ...], weight: FontWeight, room: float) -> int:
    font = gui_app.font(weight)
    return next((size for size in sizes if measure_text_cached(font, words, size).x <= room), sizes[-1])

  def _render(self, rect: rl.Rectangle):
    t = self._elapsed
    moving = min(t, STOP_SECONDS)
    travel = ROAD_SPEED * (moving - moving ** 2 / (2 * STOP_SECONDS))
    hour = SUNSET_HOUR + (NIGHT_HOUR - SUNSET_HOUR) * smooth(t / SUNSET_SECONDS)
    self._scene.draw(look_at(hour), t, travel)

    goodbye = smooth((t - 0.6) / 0.8) * (1 - smooth((t - 3.7) / 0.7))
    if goodbye > 0.01:
      self._text(tr("See you soon"), rect.width / 2, 26, 52, FontWeight.SEMI_BOLD, goodbye, align=0.5)
    if t > SUNSET_SECONDS:
      self._render_recap(rect, t - SUNSET_SECONDS)

  def _render_recap(self, rect: rl.Rectangle, t: float):
    up = smooth(t / 0.8)
    drop = 22 * (1 - up)
    count = smooth((t - 0.3) / 1.5)
    right = rect.width - LEFT
    rl.draw_rectangle(0, 0, math.ceil(rect.width), math.ceil(rect.height), color((4, 4, 14), 0.66 * up))

    title = tr("Nice drive")
    self._text(title, LEFT, 12 + drop, 38, FontWeight.SEMI_BOLD, up)
    room = right - LEFT - CAR_GAP - measure_text_cached(gui_app.font(FontWeight.SEMI_BOLD), title, 38).x
    self._text(self._car, right, 20 + drop, self._fit(self._car, CAR_FONT_SIZES, FontWeight.ROMAN, room), FontWeight.ROMAN, 0.6 * up, align=1.0)

    # sized for the final numbers, so nothing changes size while they count up
    size = min(self._fit(value, STAT_FONT_SIZES, FontWeight.DISPLAY, STAT_WIDTH - 12) for value, _ in stats(self._drive, self._is_metric))
    for i, (value, label) in enumerate(stats(self._drive, self._is_metric, count)):
      x = LEFT + i * STAT_WIDTH
      self._text(value, x, 58 + (STAT_FONT_SIZES[0] - size) * 0.8 + drop, size, FontWeight.DISPLAY, up)
      self._text(label, x + 2, 124 + drop, 24, FontWeight.MEDIUM, 0.6 * up)

    y, full = 172 + drop, right - LEFT
    share = self._drive.steered_share
    rl.draw_rectangle_rounded(rl.Rectangle(LEFT, y, full, BAR_HEIGHT), 1, 12, color(WHITE, 0.14 * up))
    if share > 0:
      rl.draw_rectangle_rounded(rl.Rectangle(LEFT, y, max(BAR_HEIGHT, full * share * count), BAR_HEIGHT), 1, 12, color(BAR_TINT, up))
    self._text(tr("{n}% steered for you").format(n=round(100 * share * count)), LEFT, y + 21, 26, FontWeight.MEDIUM, 0.92 * up)
    self._text(alerts_text(self._drive.alerts), right, y + 21, 26, FontWeight.MEDIUM, 0.6 * up, align=1.0)


def show_if_drive_ended(main: Widget) -> None:
  """Called every frame. Comes up over the main screen only, so it never lands on settings or a dialog you have open."""
  drive = ui_state.drive_tracker.take_finished()
  if drive is None or not ui_state.drive_recap or ui_state.is_body or not worth_showing(drive):
    return
  if gui_app.get_active_widget() is not main:
    return
  CP = ui_state.CP
  car = ""
  if CP is not None and rules.car_known(CP):
    car = rules.car_name(CP.carFingerprint, CP.brand, rules.load_platforms(), ui_state.params.get("CarPlatformBundle"))
  gui_app.push_widget(DriveGoodbye(drive, car))
