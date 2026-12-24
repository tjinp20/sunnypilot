"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The states you have driven in, on a map: a page after a drive that added one, and a page of its own on my car.
"""
import math

import raylib_nb as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.state_pictures import map_layers
from openpilot.sunnypilot.selfdrive.ui.states import STATES, load_outlines
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.multilang import tr, trn
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.painted_pictures import PaintedPictures, draw_picture
from openpilot.system.ui.sunnypilot.widgets.road_scene import GOLD, WHITE, RGB, color, fill, smooth
from openpilot.system.ui.widgets.nav_widget import NavWidget

MAP_W, MAP_H = 300, 232
LEFT = 24
NAME_FONTS = (30, 26, 22, 19)


def star(x: float, y: float, radius: float, tint: rl.Color) -> None:
  points = [rl.Vector2(x + r * math.sin(math.pi * i / 5), y - r * math.cos(math.pi * i / 5))
            for i in range(10) for r in (radius if i % 2 == 0 else radius * 0.45,)]
  for a, b in zip(points, points[1:] + points[:1], strict=True):
    fill([rl.Vector2(x, y), a, b], tint)


def count_text(count: int) -> str:
  return trn("{n} state so far", "{n} states so far", count).format(n=count) if count else tr("none yet")


class StatesMap:
  """visited is everything until now, new is what the last drive added to it."""
  FIRST_NEW, NEXT_NEW = 1.4, 0.7  # seconds

  def __init__(self, visited: list[str], new: list[str]):
    self.visited, self.new = list(visited), [code for code in new if code in visited]
    self._ready_at: float | None = None
    self._pictures = PaintedPictures(lambda scale: map_layers(load_outlines(), self.visited, self.new, MAP_W, MAP_H, scale))

  def start(self) -> None:
    self._pictures.start()

  def clear(self) -> None:
    self._pictures.clear()

  @staticmethod
  def _text(words: str, x: float, y: float, size: int, weight: FontWeight, alpha: float, tint: RGB = WHITE) -> None:
    rl.draw_text_ex(gui_app.font(weight), words, rl.Vector2(round(x), round(y)), size, 0, color(tint, alpha))

  def draw(self, rect: rl.Rectangle, t: float, title: str) -> None:
    lit = [smooth((t - self.FIRST_NEW - self.NEXT_NEW * i) / 0.5) for i in range(len(self.new))]
    place = rl.Rectangle(rect.x + rect.width - MAP_W - 8, rect.y + (rect.height - MAP_H) / 2, MAP_W, MAP_H)
    layers = self._pictures.textures()
    if layers:
      if self._ready_at is None:
        self._ready_at = t
      draw_picture(layers[0], place, color(WHITE, smooth((t - self._ready_at) / 0.3 + (1.0 if self._ready_at <= 0 else 0.0))))
      draw_picture(layers[1], place, color(WHITE, (0.62 if self.new else 0.85) * smooth((t - 0.2) / 0.5)))
      breath = 1 - 0.18 * (0.5 - 0.5 * math.cos(3.2 * max(0.0, t - self.FIRST_NEW - 0.5)))
      for layer, up in zip(layers[2:], lit, strict=False):
        draw_picture(layer, place, color(WHITE, up * breath))

    left, top = rect.x + LEFT, rect.y
    count = len(self.visited) - sum(1 for up in lit if up < 0.5)
    self._text(title, left, top + 12, 38, FontWeight.SEMI_BOLD, 1.0)
    self._text(str(count), left, top + 60, 88, FontWeight.DISPLAY, 1.0)
    self._text(trn("state so far", "states so far", count), left + 2, top + 148, 26, FontWeight.MEDIUM, 0.6)
    if self.new:
      last = max((i for i, up in enumerate(lit) if up > 0), default=0)
      name, font = STATES[self.new[last]].name, gui_app.font(FontWeight.SEMI_BOLD)
      room = place.x - left - 34
      size = next((size for size in NAME_FONTS if measure_text_cached(font, name, size).x <= room), NAME_FONTS[-1])
      star(left + 13, top + 205, 12 * lit[last], color(GOLD, lit[last]))
      self._text(name, left + 34, top + 204 - size / 2, size, FontWeight.SEMI_BOLD, lit[last], GOLD)


class StatesPage(NavWidget):
  """The map on its own. Swipe down to go back."""

  def __init__(self):
    super().__init__()
    self._map: StatesMap | None = None
    self._since = 0.0

  def show_event(self):
    super().show_event()
    self._map, self._since = StatesMap(ui_state.state_watch.visited, []), rl.get_time()

  def hide_event(self):
    super().hide_event()
    if self._map is not None:
      self._map.clear()
      self._map = None

  def _render(self, rect: rl.Rectangle):
    if self._map is not None:
      self._map.draw(rect, rl.get_time() - self._since, tr("Your states"))
