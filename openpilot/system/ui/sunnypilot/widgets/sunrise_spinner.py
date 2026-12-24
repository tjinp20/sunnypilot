"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The loading screen of the comma four: an empty road before dawn, with the sun coming up while openpilot starts.

It takes the same input as the stock spinner, a number from 0 to 100 or a message such as "finishing update".
The light spreading along the horizon is the real progress. The sky also brightens a little with time, because on a
normal start the progress sits at 0 for most of the few seconds this is up. In December it snows, and other times of the
year have a road of their own, see seasons.py.

This runs before anything has been compiled, so it can only import what the stock spinner imports, and it shares the
processor with the compiler, so everything that does not move is worked out once.
"""
import datetime
import math
import traceback

import raylib_nb as rl

from openpilot.common.time_helpers import system_time_valid
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.road_scene import (GOLD, HORIZON, NIGHT_GROUND, ORANGE, ROAD_EDGE, ROAD_HALF_WIDTH, SUN_RADIUS, WHITE,
                                                               RoadScene, Snow, Star, clamp01, color, draw_dashes, draw_stars, fill, hill_strips, mix, smooth,
                                                               star_field)
from openpilot.system.ui.sunnypilot.widgets.seasons import Season, season_now, switched_on
from openpilot.system.ui.text import wrap_text
from openpilot.system.ui.widgets import Widget

PALE_SUN = (255, 226, 160)
HORIZON_LIGHT = (255, 238, 200)
STARS = 34

EASE_RATE = 5.0  # per second, how fast the picture catches up with a jump in the progress
DAWN_LEVEL = 0.70  # how far the sky brightens from time alone
DAWN_SECONDS = 4.5

SPEED = 1.5  # dashes of the center line per second
SEASON_SPEED = 1.1  # slower, there is more to look at

MESSAGE_SIZES = (40, 32, 26)  # the first one that fits
MESSAGE_MARGIN = 30

# hills and ground, each before dawn and with the sun up
FAR_HILLS, NEAR_HILLS = ((15, 12, 34), (104, 38, 74)), ((9, 8, 22), (48, 18, 52))
SNOWY_FAR_HILLS, SNOWY_NEAR_HILLS = ((44, 48, 84), (206, 156, 186)), ((66, 72, 112), (238, 208, 220))
SNOWY_GROUND = ((74, 80, 122), (246, 224, 230))


def is_snow_season() -> bool:
  """December. Never on a guess: the clock can still be unset this early, and then there is no snow."""
  return system_time_valid() and datetime.datetime.now().month == 12


class SunriseSpinner(Widget):
  def __init__(self, snowy: bool | None = None, season: type[Season] | None = None):
    """For a picture of a certain time of the year, say which. Otherwise it follows the date, if the seasons are switched on."""
    super().__init__()
    if snowy is None and season is None and switched_on():
      season, snowy = season_now(), is_snow_season()
    self._season_type = season
    self._season: Season | None = None
    self._scene: RoadScene | None = None
    self._snowy = bool(snowy)
    self._snow: Snow | None = None
    self._target = 0.0
    self._progress = 0.0
    self._time = 0.0
    self._message = ""
    self._message_lines: tuple[int, list[str]] | None = None  # size, lines
    self._size: tuple[float, float] | None = None
    self._stars: list[Star] = []
    self._hills: list[list[rl.Vector2]] = []  # far row, near row

  def set_text(self, text: str) -> None:
    if text.isdigit():
      self._target = clamp01(int(text) / 100)
      text = ""
    if text != self._message:
      self._message = text
      self._message_lines = None

  @property
  def daylight(self) -> float:
    """0 at night, 1 with the sun up. Time brings it part of the way, the progress the rest."""
    dawn = DAWN_LEVEL * (1 - math.exp(-self._time / DAWN_SECONDS))
    return smooth(1 - (1 - dawn) * (1 - self._progress))

  def _lay_out(self, w: float, h: float) -> None:
    self._size = (w, h)
    self._stars = star_field(w, h, STARS)
    self._hills = hill_strips(w, h, w / 2)
    self._snow = Snow(w, h) if self._snowy else None
    if self._season_type is not None:
      try:
        self._scene = RoadScene(w, h)
        self._season = self._season_type(self._scene)
      except Exception:
        traceback.print_exc()
        self._season = None

  def _render(self, rect: rl.Rectangle):
    w, h = rect.width, rect.height
    if self._size != (w, h):
      self._lay_out(w, h)

    dt = min(rl.get_frame_time(), 0.1)
    self._time += dt
    self._progress += (self._target - self._progress) * (1 - math.exp(-EASE_RATE * dt))

    day = self.daylight
    if not self._draw_season(day):
      self._draw_sky(w, h, day)
      self._draw_road(w, h, day)
    self._draw_horizon(w, h)
    if self._snow is not None and self._season is None:
      self._snow.draw(self._time)
    if self._message:
      self._draw_message(w, h)

  def _draw_season(self, day: float) -> bool:
    if self._season is None or self._scene is None:
      return False
    try:
      travel = self._time * SEASON_SPEED
      self._scene.draw(self._season.look_at(day), self._time, travel)
      self._season.draw(self._time, travel, day)
    except Exception:  # the plain sunrise is always there
      traceback.print_exc()
      self._season = None
      return False
    return True

  def _draw_sky(self, w: float, h: float, day: float) -> None:
    horizon = h * HORIZON
    top = mix((5, 6, 18), (54, 22, 92), day)
    low = mix((22, 14, 48), ORANGE, day)
    middle = mix(top, low, 0.42)
    split = int(horizon * 0.6)
    rl.draw_rectangle_gradient_v(0, 0, int(w), split, color(top), color(middle))
    rl.draw_rectangle_gradient_v(0, split, int(w), int(horizon) - split + 1, color(middle), color(low))

    draw_stars(self._stars, self._time, 1 - day * 1.4)

    sun = rl.Vector2(w / 2, horizon + SUN_RADIUS * (0.9 - day * 1.75))
    glow = 0.20 + 0.45 * day + 0.02 * math.sin(self._time * 3)
    rl.draw_circle_gradient(sun, SUN_RADIUS * 4.2, color(ORANGE, glow), color(ORANGE, 0))
    rl.draw_circle_gradient(sun, SUN_RADIUS * 1.9, color(GOLD, glow), color(ORANGE, 0))
    rl.draw_circle_v(sun, SUN_RADIUS, color(mix(ORANGE, PALE_SUN, day)))

    far, near = self._hills
    far_tints, near_tints = (SNOWY_FAR_HILLS, SNOWY_NEAR_HILLS) if self._snowy else (FAR_HILLS, NEAR_HILLS)
    rl.draw_triangle_strip(far, len(far), color(mix(*far_tints, day)))
    rl.draw_triangle_strip(near, len(near), color(mix(*near_tints, day)))

  def _draw_road(self, w: float, h: float, day: float) -> None:
    horizon, cx = h * HORIZON, w / 2
    depth, half = h - horizon, w * ROAD_HALF_WIDTH
    vanishing = rl.Vector2(cx, horizon)

    rl.draw_rectangle_gradient_v(0, int(horizon), int(w), int(depth) + 1, color(mix((8, 7, 18), (40, 15, 40), day)), color(NIGHT_GROUND))
    fill([vanishing, rl.Vector2(cx - half, h), rl.Vector2(cx + half, h)], color(mix((13, 12, 22), (24, 14, 26), day)))
    for spread in (0.62, 0.46, 0.30, 0.16):  # sunlight on the road
      fill([vanishing, rl.Vector2(cx - half * spread, h), rl.Vector2(cx + half * spread, h)], color(ORANGE, 0.045 * day))
    edge_tint = color(mix((120, 120, 150), GOLD, day), 0.35 + 0.45 * day)
    for side in (-1, 1):
      edge = cx + side * half * ROAD_EDGE
      fill([vanishing, rl.Vector2(edge - 3, h), rl.Vector2(edge + 3, h)], edge_tint)

    # the dashes of the center line keep coming towards you, so the screen never looks frozen
    draw_dashes(cx, horizon, depth, mix((190, 190, 210), (255, 232, 190), day), self._time * SPEED)

    if self._snowy:  # on both sides of the road, up to just outside its lines
      snow, side = color(mix(*SNOWY_GROUND, day)), half * 0.955
      fill([rl.Vector2(0, horizon), vanishing, rl.Vector2(cx - side, h), rl.Vector2(0, h)], snow)
      fill([vanishing, rl.Vector2(w, horizon), rl.Vector2(w, h), rl.Vector2(cx + side, h)], snow)

  def _draw_horizon(self, w: float, h: float) -> None:
    """The progress bar: light spreading from the sun to both edges of the screen."""
    cx, y = int(w / 2), int(h * HORIZON) - 1
    reach = int(max(2.0, self._progress * w / 2))
    rl.draw_rectangle_gradient_h(cx - reach, y, reach + 1, 3, color(ORANGE, 0), color(HORIZON_LIGHT))
    rl.draw_rectangle_gradient_h(cx, y, reach, 3, color(HORIZON_LIGHT), color(ORANGE, 0))

  def _fit_message(self, w: float, h: float) -> tuple[int, list[str]]:
    size, lines = MESSAGE_SIZES[-1], [self._message]
    for size in MESSAGE_SIZES:
      lines = wrap_text(self._message, size, w - MESSAGE_MARGIN * 2)
      if len(lines) * size * 1.1 <= h - MESSAGE_MARGIN * 2:
        break
    return size, lines

  def _draw_message(self, w: float, h: float) -> None:
    if self._message_lines is None:
      self._message_lines = self._fit_message(w, h)
    size, lines = self._message_lines
    font = gui_app.font(FontWeight.MEDIUM)

    rl.draw_rectangle(0, 0, int(w), int(h), color((0, 0, 0), 0.62))
    top = (h - len(lines) * size * 1.1) / 2
    for i, line in enumerate(lines):
      width = measure_text_cached(font, line, size).x
      rl.draw_text_ex(font, line, rl.Vector2((w - width) / 2, top + i * size * 1.1), size, 0, color(WHITE, 0.92))
