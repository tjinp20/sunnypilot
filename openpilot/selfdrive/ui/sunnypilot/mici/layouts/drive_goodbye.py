"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

What the comma four shows when you park: the road slows to a stop while the sun goes down, then a recap of the drive.
If the drive set a record it says so. Then come the best looking picture of the road, the drive as a line of light, the states
you had not been to before, your week, and how smooth the drive was.

It comes up in park with the car still on, because without constant power the device goes off together with the car. If it
did not get the chance there, it comes up when the car goes off.

The pages turn by themselves and a tap turns them sooner. A tap on the last one closes it. With the car on, it goes away at
once when you shift out of park or when there is an alert: it never covers one. With the car off it stays until the screen
would have turned off anyway, or until you turn the car back on.
"""
import datetime
import math
from collections.abc import Callable
from typing import Any

import raylib_nb as rl

from openpilot.common.constants import CV
from openpilot.common.swaglog import cloudlog
from openpilot.common.time_helpers import system_time_valid
from openpilot.selfdrive.ui.onroad.alert_renderer import get_alert
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import drive_art, my_car_rules as rules, shots_page
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.states_page import StatesMap, star
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_shot import Album, Shot
from openpilot.sunnypilot.selfdrive.ui.drive_log import PARAM as LOG_PARAM, Best, DriveLog, Record, Saved, Week
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import HARD_BRAKE, HARD_BRAKE_OVER, Drive
from openpilot.sunnypilot.selfdrive.ui.sky import last_position, local_time
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.lib.multilang import tr, tr_noop, trn
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.road_scene import GOLD, NIGHT_HOUR, ORANGE, SUNSET_HOUR, WHITE, RGB, RoadScene
from openpilot.system.ui.sunnypilot.widgets.road_scene import clamp01, color, fill, look_at, mix, smooth
from openpilot.system.ui.sunnypilot.widgets.sunrise_spinner import is_snow_season
from openpilot.system.ui.widgets import Widget

MIN_DISTANCE = 400.0  # meters, a quarter of a mile. Moving the car in the driveway is not a drive

STOP_SECONDS = 3.6  # the road has come to a stop
SUNSET_SECONDS = 4.6  # it is dark, and the recap comes up
ROAD_SPEED = 1.5  # dashes of the center line per second, before it slows down
PARK_PACE = 2.0  # that much faster in park, before you turn the car off
COVER_SECONDS = 1.0  # home needs to be drawn a little longer, to slide into place underneath
RECORD_AT, RECORD_SECONDS = 2.1, 4.0  # on the recap page
PAGE_SECONDS = 5.6  # then the next one slides in. The last one stays
SLIDE_SECONDS = 0.7

LEFT = 24
STAT_WIDTH = 172
STAT_FONT_SIZES = (68, 58, 50)
CAR_FONT_SIZES = (26, 22, 18)
CAR_GAP = 24  # least space between the title and the car
BAR_HEIGHT = 14
BAR_TINT = mix(ORANGE, GOLD, 0.25)
TRAFFIC_TINT = mix(ORANGE, GOLD, 0.35)
ELECTRIC_TINT = (92, 214, 255)
LEAST_ELECTRIC = 160.0  # meters, a tenth of a mile
VEIL = (4, 4, 14)
CALM = (92, 214, 170)
WEEKDAYS = tr_noop("MTWTFSS")  # one letter for each day, Monday first


def worth_showing(drive: Drive) -> bool:
  return drive.distance >= MIN_DISTANCE


def clear_in_park() -> bool:
  """In park with the car on, and nothing on the driving screen that you need to see."""
  return ui_state.parked and get_alert(ui_state.sm) is None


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


def distance_text(meters: float, is_metric: bool) -> tuple[str, str]:
  distance = meters / 1000 * (1.0 if is_metric else CV.KPH_TO_MPH)
  return f"{distance:.{1 if distance < 99.95 else 0}f}", tr("km") if is_metric else tr("miles")


def record_text(record: Record, is_metric: bool) -> tuple[str, str]:
  if record.best == Best.STEERED:
    minutes = round(record.value / 60)
    return tr("Longest steered stretch"), tr("{n} min").format(n=minutes) if minutes < 60 else tr("{h} h {m} min").format(h=minutes // 60, m=minutes % 60)
  return tr("Longest drive"), " ".join(distance_text(record.value, is_metric))


def brakes_text(count: int) -> str:
  return trn("{n} hard brake", "{n} hard brakes", count).format(n=count) if count else tr("No hard brakes")


def against_best_text(score: int, before: int | None) -> str:
  if before is None:
    return tr("Your first score")
  if score > before:
    return tr("A new best")
  if score == before:
    return tr("Same as your best")
  return trn("{n} point from your best", "{n} points from your best", before - score).format(n=before - score)


def electric_text(drive: Drive, is_metric: bool) -> str:
  distance, _ = distance_text(drive.electric, is_metric)
  return tr("{n} km electric").format(n=distance) if is_metric else tr("{n} mi electric").format(n=distance)


def into_drive_text(shot: Shot, is_metric: bool) -> str:
  return tr("{distance} in").format(distance=" ".join(distance_text(shot.distance, is_metric)))


def line_text(drive: Drive, is_metric: bool) -> str:
  """27.0 miles, 38 minutes"""
  (distance, unit), (duration, label), _ = stats(drive, is_metric)
  return f"{distance} {unit}, {duration} {label}"


class DriveGoodbye(Widget):
  VEIL_STRENGTH = 0.66  # how much darker it gets behind the pages

  def __init__(self, drive: Drive, car: str, saved: Saved | None = None, smooth_score: bool = False, art: bool = False,
               visited: list[str] | None = None, pace: float = 1.0, shot: Shot | None = None):
    """
    visited is every state you have driven in until now. With None there is no page for the new ones. pace is how fast the
    sun goes down. shot is the shot of the day, None when there was nothing worth keeping.
    """
    super().__init__()
    self._drive = drive
    self._car = car
    self._saved = saved = saved or Saved()
    self._is_metric = ui_state.is_metric
    self._scene = RoadScene(gui_app.width, gui_app.height)
    self._pace = pace
    self._opening = SUNSET_SECONDS / pace  # in seconds on the clock
    self._start = rl.get_time()

    self._pages: list[Callable[[rl.Rectangle, float], None]] = [self._render_recap]
    self._shot, self._shot_view = shot, shots_page.ShotView(shot) if shot is not None else None
    self._shot_page = -1
    if self._shot_view is not None:
      self._shot_page = len(self._pages)
      self._pages.append(self._render_shot)
    self._art = drive_art.DriveArt(drive.places) if art else None
    drive.places.clear()  # from here on there is only the picture
    self._art_page = -1
    if self._art is not None and self._art.ready_to_show:
      self._art_page = len(self._pages)
      self._pages.append(self._render_art)
    self._map = StatesMap(visited, drive.new_states) if visited and drive.new_states else None
    if self._map is not None:
      self._pages.append(self._render_states)
    if saved.week is not None:
      self._pages.append(lambda rect, t: self._render_week(rect, t, saved.week))
    if smooth_score:
      self._pages.append(self._render_smooth)
    self._page = self._page_before = 0
    self._page_start = self._start + self._opening

  @property
  def _elapsed(self) -> float:
    """Since it came up. SUNSET_SECONDS is always when the recap starts, however fast the sun went down."""
    passed = rl.get_time() - self._start
    return passed * self._pace if passed < self._opening else SUNSET_SECONDS + passed - self._opening

  @property
  def covers_screen(self) -> bool:
    return self._elapsed > COVER_SECONDS

  def show_event(self):
    super().show_event()
    self._start = rl.get_time()
    self._page, self._page_start = 0, self._start + self._opening
    for picture in (self._shot_view, self._art, self._map):  # there is time to paint them while the sun goes down
      if picture is not None:
        picture.start()

  def hide_event(self):
    super().hide_event()
    for picture in (self._shot_view, self._art, self._map):
      if picture is not None:
        picture.clear()

  @property
  def _page_after(self) -> int | None:
    """None on the last one. A picture that is not there is left out."""
    after = self._page + 1
    if after == self._shot_page and self._shot_view is not None and not self._shot_view.ready:
      after += 1
    return after if after < len(self._pages) else None

  def _next_page(self):
    after = self._page_after
    if after is not None:
      self._page_before, self._page = self._page, after
      self._page_start = rl.get_time()
    else:
      self._close()

  def _close(self):
    if gui_app.get_active_widget() is self:
      gui_app.pop_widget()

  def _update_state(self):
    super()._update_state()
    if ui_state.ignition and not clear_in_park():
      self._close()
    elif self._page == self._art_page:  # nothing is left of it at the end, so it is never the one that stays
      if rl.get_time() - self._page_start >= drive_art.SECONDS:
        self._next_page()
    elif self._page_after is not None and rl.get_time() - self._page_start >= (shots_page.SECONDS if self._page == self._shot_page else PAGE_SECONDS):
      self._next_page()

  def _handle_mouse_release(self, mouse_pos: MousePos):
    super()._handle_mouse_release(mouse_pos)
    if self._elapsed < SUNSET_SECONDS:
      self._start = rl.get_time() - self._opening
      self._page_start = rl.get_time()
    else:
      self._next_page()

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
    self._render_opening(rect, t)
    if t > SUNSET_SECONDS:
      rl.draw_rectangle(0, 0, math.ceil(rect.width), math.ceil(rect.height), color(VEIL, self.VEIL_STRENGTH * smooth((t - SUNSET_SECONDS) / 0.8)))
      self._render_pages(rect, rl.get_time() - self._page_start)

  def _render_opening(self, rect: rl.Rectangle, t: float):
    """What the recap comes up over. It stays behind the pages."""
    moving = min(t, STOP_SECONDS)
    travel = ROAD_SPEED * (moving - moving ** 2 / (2 * STOP_SECONDS))
    hour = SUNSET_HOUR + (NIGHT_HOUR - SUNSET_HOUR) * smooth(t / SUNSET_SECONDS)
    self._scene.draw(look_at(hour), t, travel)

    goodbye = smooth((t - 0.6) / 0.8) * (1 - smooth((t - 3.7) / 0.7))
    if goodbye > 0.01:
      self._text(tr("See you soon"), rect.width / 2, 26, 52, FontWeight.SEMI_BOLD, goodbye, align=0.5)

  def _render_pages(self, rect: rl.Rectangle, t: float):
    """The page you are on. The one before it slides out to the left."""
    arrived = smooth(t / SLIDE_SECONDS) if self._page > 0 else 1.0
    if arrived < 1:
      self._shifted(-rect.width * arrived, lambda: self._pages[self._page_before](rect, 60.0))
    # it starts counting up once most of it is in view
    self._shifted(rect.width * (1 - arrived), lambda: self._pages[self._page](rect, t - (0.4 if self._page > 0 else 0.0)))

  @staticmethod
  def _shifted(x: float, draw: Callable[[], None]):
    rl.rl_push_matrix()
    rl.rl_translatef(x, 0, 0)
    draw()
    rl.rl_pop_matrix()

  def _render_recap(self, rect: rl.Rectangle, t: float):
    up = smooth(t / 0.8)
    drop = 22 * (1 - up)
    count = smooth((t - 0.3) / 1.5)
    right = rect.width - LEFT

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
    traffic, late = round(self._drive.traffic / 60), smooth((t - 1.6) / 0.5)
    if ui_state.electric_glow and self._drive.electric >= LEAST_ELECTRIC:
      self._text(electric_text(self._drive, self._is_metric), LEFT + 2, 148 + 6 * (1 - late), 20, FontWeight.SEMI_BOLD, late, ELECTRIC_TINT)
    if ui_state.traffic_timer and traffic > 0:
      self._text(tr("{n} min in traffic").format(n=traffic), LEFT + STAT_WIDTH + 2, 148 + 6 * (1 - late), 20, FontWeight.SEMI_BOLD, late, TRAFFIC_TINT)

    y, full = 172 + drop, right - LEFT
    share = self._drive.steered_share
    rl.draw_rectangle_rounded(rl.Rectangle(LEFT, y, full, BAR_HEIGHT), 1, 12, color(WHITE, 0.14 * up))
    if share > 0:
      rl.draw_rectangle_rounded(rl.Rectangle(LEFT, y, max(BAR_HEIGHT, full * share * count), BAR_HEIGHT), 1, 12, color(BAR_TINT, up))
    self._text(tr("{n}% steered for you").format(n=round(100 * share * count)), LEFT, y + 21, 26, FontWeight.MEDIUM, 0.92 * up)
    self._text(alerts_text(self._drive.alerts), right, y + 21, 26, FontWeight.MEDIUM, 0.6 * up, align=1.0)
    if self._saved.record is not None:
      self._render_record(rect, t - RECORD_AT, *record_text(self._saved.record, self._is_metric))

  def _render_record(self, rect: rl.Rectangle, t: float, words: str, value: str):
    """A gold card over the bottom rows of the recap. It leaves with the page, or on its own when this is the only one."""
    stays = len(self._pages) > 1
    up = smooth(t / 0.5) * (1.0 if stays else 1 - smooth((t - RECORD_SECONDS) / 0.5))
    if up <= 0.01:
      return
    card = rl.Rectangle(LEFT - 6, 166 + 40 * (1 - up), rect.width - 2 * LEFT + 12, 62)
    rl.draw_rectangle(0, 160, math.ceil(rect.width), math.ceil(rect.height) - 160, color(VEIL, 0.97 * up))
    rl.draw_rectangle_rounded(card, 0.5, 16, color(mix(VEIL, GOLD, 0.16), up))
    rl.draw_rectangle_rounded_lines_ex(card, 0.5, 16, 2, color(GOLD, 0.75 * up))
    shine = (t - 0.4) / 0.9
    if 0 < shine < 1:
      x = card.x + 20 + (card.width - 90) * shine
      for i in range(6):
        rl.draw_rectangle(int(x + i * 7), int(card.y + 2), 7, int(card.height - 4), color(GOLD, 0.16 * math.sin(math.pi * (i + 0.5) / 6)))
    pop = 1 + 0.35 * math.sin(math.pi * clamp01((t - 0.25) / 0.45))
    star(card.x + 34, card.y + 31, 15 * pop * up, color(GOLD, up))
    self._text(words, card.x + 62, card.y + 17, 27, FontWeight.SEMI_BOLD, up)
    self._text(value, card.x + card.width - 20, card.y + 17, 27, FontWeight.BOLD, up, GOLD, align=1.0)

  def _render_shot(self, rect: rl.Rectangle, t: float):
    assert self._shot is not None and self._shot_view is not None
    self._shot_view.draw(rect, t, into_drive_text(self._shot, self._is_metric))

  def _render_art(self, rect: rl.Rectangle, t: float):
    assert self._art is not None
    self._art.draw(rect, t)
    words = smooth((t - drive_art.DRAW) / 0.6) * (1 - smooth((t - drive_art.HOLD - 0.2) / 0.8))
    if words > 0.01:
      self._text(tr("Today's drive"), rect.width - LEFT, 176, 32, FontWeight.SEMI_BOLD, words, align=1.0)
      self._text(line_text(self._drive, self._is_metric), rect.width - LEFT, 210, 21, FontWeight.MEDIUM, 0.66 * words, align=1.0)

  def _render_states(self, rect: rl.Rectangle, t: float):
    assert self._map is not None
    self._map.draw(rect, t, tr("New state") if len(self._map.new) == 1 else tr("New states"))

  def _render_week(self, rect: rl.Rectangle, t: float, week: Week):
    count = smooth(t / 1.2)
    self._text(tr("This week"), LEFT, 12, 38, FontWeight.SEMI_BOLD, 1.0)
    before = max(week.distance - self._drive.distance, 0.0)
    total, unit = distance_text(before + (week.distance - before) * count, self._is_metric)
    size = self._fit(distance_text(week.distance, self._is_metric)[0], (76, 66, 56), FontWeight.DISPLAY, 240)
    self._text(total, LEFT, 60 + (76 - size) * 0.8, size, FontWeight.DISPLAY, 1.0)
    self._text(unit, LEFT + 2, 134, 26, FontWeight.MEDIUM, 0.6)
    self._text(trn("{n} drive", "{n} drives", week.drives).format(n=week.drives), LEFT + 2, 172, 26, FontWeight.MEDIUM, 0.92)
    self._text(tr("{n}% steered for you").format(n=round(100 * week.steered_share)), LEFT + 2, 202, 24, FontWeight.MEDIUM, 0.6)

    left, bottom, step, tall = 286, 196, 33, 146
    most = max(*week.distances, 1.0)
    for i, (letter, distance) in enumerate(zip(tr(WEEKDAYS), week.distances, strict=False)):
      x, today = left + i * step, i == week.today
      rl.draw_rectangle_rounded(rl.Rectangle(x, bottom - 6, 20, 6), 1, 8, color(WHITE, 0.16))
      if distance > 0:
        height = max(8.0, tall * distance / most * (count if today else 1.0))
        rl.draw_rectangle_rounded(rl.Rectangle(x, bottom - height, 20, height), 0.5, 10, color(BAR_TINT if today else mix(VEIL, WHITE, 0.42)))
      self._text(letter, x + 10, bottom + 8, 22, FontWeight.SEMI_BOLD if today else FontWeight.MEDIUM, 1.0 if today else 0.5, align=0.5)

  def _render_smooth(self, rect: rl.Rectangle, t: float):
    score, before = self._drive.smoothness, self._saved.smooth_before
    right = rect.width - LEFT
    self._text(tr("Smooth drive") if score >= 80 else tr("Smoothness"), LEFT, 12, 38, FontWeight.SEMI_BOLD, 1.0)
    self._text(self._car, right, 20, self._fit(self._car, CAR_FONT_SIZES, FontWeight.ROMAN, 230), FontWeight.ROMAN, 0.6, align=1.0)

    count, known = smooth(t / 2.2), smooth((t - 2.2) / 0.5)
    center, radius, begin, sweep = rl.Vector2(LEFT + 70, 146), 70, 120, 300

    def on_ring(share: float, r: float) -> rl.Vector2:
      angle = math.radians(begin + sweep * share)
      return rl.Vector2(center.x + r * math.cos(angle), center.y + r * math.sin(angle))

    rl.draw_ring(center, radius - 11, radius, begin, begin + sweep, 60, color(WHITE, 0.14))
    if count > 0 and score > 0:
      rl.draw_ring(center, radius - 11, radius, begin, begin + sweep * score / 100 * count, 60, color(CALM))
      for share in (0.0, score / 100 * count):
        rl.draw_circle_v(on_ring(share, radius - 5.5), 5.5, color(CALM))
    if before is not None:
      rl.draw_line_ex(on_ring(before / 100, radius - 14), on_ring(before / 100, radius + 6), 3.5, color(GOLD, known))
    self._text(str(round(score * count)), center.x, 105, 62, FontWeight.DISPLAY, 1.0, align=0.5)
    self._text(tr("of 100"), center.x, 168, 20, FontWeight.MEDIUM, 0.6, align=0.5)

    left, mark = 200, self._render_line(rl.Rectangle(200, 70, right - 200, 90), count)
    self._text(brakes_text(self._drive.hard_brakes), left, 178, 25, FontWeight.MEDIUM, 0.92 * (mark if self._drive.hard_brakes else count))
    if before is not None:
      words = tr("Best: {n}").format(n=max(before, score))
      star(right - measure_text_cached(gui_app.font(FontWeight.SEMI_BOLD), words, 25).x - 18, 192, 10 * known, color(GOLD, known))
      self._text(words, right, 178, 25, FontWeight.SEMI_BOLD, known, GOLD, align=1.0)
    self._text(against_best_text(score, before), left, 206, 25, FontWeight.MEDIUM, 0.6 * known)

  def _render_line(self, area: rl.Rectangle, count: float) -> float:
    """The speed over the drive, drawn while the score counts up, and orange where you braked hard. Returns how far the first of those has come up."""
    line, bottom = self._drive.line, area.y + area.height
    rl.draw_line_ex(rl.Vector2(area.x, bottom + 6), rl.Vector2(area.x + area.width, bottom + 6), 1.5, color(WHITE, 0.14))
    if len(line) < 2:
      return count
    fastest, last = max(*(speed for speed, _ in line), 1.0), len(line) - 1
    points = [rl.Vector2(area.x + area.width * i / last, bottom - area.height * speed / fastest) for i, (speed, _) in enumerate(line)]
    hard = [clamp01((brake - HARD_BRAKE_OVER) / (HARD_BRAKE - HARD_BRAKE_OVER)) if brake > HARD_BRAKE else 0.0 for _, brake in line]
    shown = int(last * count)
    for i in range(shown):
      a, b = points[i], points[i + 1]
      tint = mix(CALM, ORANGE, max(hard[i], hard[i + 1]))
      fill([a, b, rl.Vector2(b.x, bottom + 5), rl.Vector2(a.x, bottom + 5)], color(tint, 0.13))
      rl.draw_line_ex(a, b, 4, color(tint))
      rl.draw_circle_v(b, 2, color(tint))
    if 0 < count < 1:
      rl.draw_circle_v(points[shown], 6, color(WHITE))
    marks = [i for i, h in enumerate(hard) if h > 0 and (i == 0 or hard[i - 1] == 0)]
    for i in marks:
      rl.draw_circle_v(points[i], 7 * smooth((count - i / last) / 0.08), color(ORANGE))
    return smooth((count - marks[0] / last) / 0.08) if marks else count


class DriveEnd:
  """Watches for the end of a drive. Saves it, and brings the recap up over the main screen."""

  def __init__(self, main: Widget):
    self._main = main
    self._log_before: Any = None  # what the device remembered before this drive
    self._shown = 0.0  # meters. How long this drive was the last time there was a recap of it
    self._waiting: tuple[Drive, Saved | None, bool, Shot | None] | None = None  # the bool is whether you are home
    self._album = Album()

  def update(self) -> None:
    """Called every frame."""
    drive = ui_state.drive_tracker.take_finished()
    if drive is not None:
      self._waiting = self._arrived(drive)
    if self._waiting is not None:
      self._show(*self._waiting)

  def _arrived(self, drive: Drive) -> tuple[Drive, Saved | None, bool, Shot | None] | None:
    if not drive.again:
      self._log_before, self._shown = None, 0.0
    if ui_state.is_body or not worth_showing(drive):
      return None
    saved = self._save(drive)
    shot = ui_state.shot_watch.best if ui_state.drive_shots else None
    self._album.keep(shot, drive.again)
    home = ui_state.home_welcome and ui_state.whereabouts.at(ui_state.home, drive.distance)
    # moving the car to another spot is no reason for another recap
    return (drive, saved, home, shot) if ui_state.drive_recap and drive.distance >= self._shown + MIN_DISTANCE else None

  def _show(self, drive: Drive, saved: Saved | None, home: bool, shot: Shot | None) -> None:
    if ui_state.ignition and ui_state.parked and not clear_in_park():
      return  # after the alert
    self._waiting = None
    # over the main screen only, so it never lands on settings or a dialog you have open
    if (ui_state.ignition and not ui_state.parked) or gui_app.get_active_widget() is not self._main:
      return
    self._shown = drive.distance
    CP = ui_state.CP
    car, platform = "", str(CP.carFingerprint) if CP is not None else ""
    if CP is not None and rules.car_known(CP):
      car = rules.car_name(CP.carFingerprint, CP.brand, rules.load_platforms(), ui_state.params.get("CarPlatformBundle"))
    pages: dict[str, Any] = {"smooth_score": ui_state.smooth_score, "art": ui_state.drive_art, "shot": shot,
                             "visited": ui_state.state_watch.visited if ui_state.state_lines else None}
    if home:
      from openpilot.selfdrive.ui.sunnypilot.mici.layouts.welcome_home import WelcomeHome  # it is built on this one
      gui_app.push_widget(WelcomeHome(drive, car, saved, platform=platform, holiday=ui_state.season_scenes and is_snow_season(), **pages))
    else:
      gui_app.push_widget(DriveGoodbye(drive, car, saved, pace=PARK_PACE if ui_state.ignition else 1.0, **pages))

  def _save(self, drive: Drive) -> Saved | None:
    """
    Adds the drive to what the device remembers. When you drive on after park, the longer drive takes the place of the
    shorter one. Whatever goes wrong with that, the recap still comes up.
    """
    if not (ui_state.drive_records or ui_state.smooth_score):
      return None
    try:
      today = None
      position = last_position(ui_state.params.get("LastGPSPositionFused"))
      if position is not None and system_time_valid():
        local = local_time(datetime.datetime.now(datetime.UTC), position[1])
        today = local.date() if local is not None else None
      if self._log_before is None:
        self._log_before = ui_state.params.get(LOG_PARAM) or {}
      log = DriveLog.load(self._log_before)
      saved = log.add(drive, today, records=ui_state.drive_records, smooth=ui_state.smooth_score)
      ui_state.params.put(LOG_PARAM, log.dump())
      return saved
    except Exception:
      cloudlog.exception("drive log: could not save the drive")
      return None
