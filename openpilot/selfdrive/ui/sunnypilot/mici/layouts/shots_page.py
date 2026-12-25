"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The shot of the day (see drive_shot.py): a page after a drive that had one, and all of the saved ones on my car.
"""
import datetime
from pathlib import Path

import numpy as np
import raylib_nb as rl

from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.ui.onroad.cameraview import FRAME_COLOR
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_shot import Shot, saved_shots, taken_at
from openpilot.sunnypilot.selfdrive.ui.sky import last_position, local_time
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.lib.multilang import tr, trn
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.painted_pictures import PaintedPictures, draw_picture
from openpilot.system.ui.sunnypilot.widgets.road_scene import WHITE, color, smooth
from openpilot.system.ui.widgets.nav_widget import NavWidget

SECONDS = 3.2  # short, because the car is often off about 16 seconds after you park and there is more to come
CLOSER = 0.05  # the view moves in by that much while it is up
LEFT, SHADE = 24, 96
SWIPE = 40  # pixels to the side


def count_text(count: int) -> str:
  return trn("{n} picture", "{n} pictures", count).format(n=count) if count else tr("none yet")


def for_screen(pixels: np.ndarray) -> np.ndarray:
  """As bright as the road is on the driving screen. The saved picture is not, because other screens do not need that."""
  curve, _ = FRAME_COLOR
  return np.dstack([curve[512:768][pixels], np.full(pixels.shape[:2], 255, np.uint8)])


def read_shot(path: Path) -> np.ndarray:
  """One that cannot be read is black, so you can still go on to the next one."""
  try:
    image = rl.load_image(str(path))
    try:
      height, width = image.height, image.width
      if image.format != rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8 or height * width == 0:
        raise ValueError("not one of ours")
      return for_screen(np.frombuffer(image.to_bytes(height * width * 3), np.uint8).reshape(height, width, 3))
    finally:
      rl.unload_image(image)
  except Exception:
    cloudlog.exception("shot of the day: could not read one")
  return for_screen(np.zeros((2, 2, 3), np.uint8))


def draw_shot(rect: rl.Rectangle, texture: rl.Texture, title: str, line: str, closer: float = 0.0, words: float = 1.0) -> None:
  zoom = 1 + closer
  place = rl.Rectangle(rect.x + rect.width * (1 - zoom) / 2, rect.y + rect.height * (1 - zoom) / 2, rect.width * zoom, rect.height * zoom)
  draw_picture(texture, place, rl.WHITE)
  if words <= 0.01:
    return
  bottom = rect.y + rect.height
  rl.draw_rectangle_gradient_v(int(rect.x), int(bottom - SHADE), int(rect.width), SHADE, color((0, 0, 0), 0), color((0, 0, 0), 0.72 * words))
  rl.draw_text_ex(gui_app.font(FontWeight.SEMI_BOLD), title, rl.Vector2(rect.x + LEFT, round(bottom - 46)), 32, 0, color(WHITE, words))
  font = gui_app.font(FontWeight.MEDIUM)
  width = measure_text_cached(font, line, 24).x
  rl.draw_text_ex(font, line, rl.Vector2(round(rect.x + rect.width - LEFT - width), round(bottom - 41)), 24, 0, color(WHITE, 0.8 * words))


class ShotView:
  """The one of this drive. It is there a moment after start()."""

  def __init__(self, shot: Shot):
    self._pictures = PaintedPictures(lambda _: [for_screen(shot.pixels())])

  def start(self) -> None:
    self._pictures.start()

  def clear(self) -> None:
    self._pictures.clear()

  @property
  def ready(self) -> bool:
    return bool(self._pictures.textures())

  def draw(self, rect: rl.Rectangle, t: float, line: str) -> None:
    if textures := self._pictures.textures():
      draw_shot(rect, textures[0], tr("Shot of the day"), line, CLOSER * smooth(t / (SECONDS + 1)), smooth(t / 0.5))


class ShotsPage(NavWidget):
  """All of them, newest first. Tap or swipe for the next one, and swipe down to go back."""

  def __init__(self):
    super().__init__()
    self._paths: list[Path] = []
    self._at = 0
    self._showing: PaintedPictures | None = None
    self._loading: PaintedPictures | None = None  # takes its place once it is there
    self._pressed_at: MousePos | None = None
    self._longitude: float | None = None

  def show_event(self):
    super().show_event()
    self._paths, self._at, self._pressed_at = saved_shots(), 0, None
    position = last_position(ui_state.params.get("LastGPSPositionFused"))
    self._longitude = position[1] if position is not None else None
    self._load()

  def hide_event(self):
    super().hide_event()
    for pictures in (self._showing, self._loading):
      if pictures is not None:
        pictures.clear()
    self._showing = self._loading = None

  def _load(self) -> None:
    if self._loading is not None:
      self._loading.clear()
      self._loading = None
    if self._paths:
      path = self._paths[self._at]
      self._loading = PaintedPictures(lambda _: [read_shot(path)])
      self._loading.start()

  def _handle_mouse_press(self, mouse_pos: MousePos):
    super()._handle_mouse_press(mouse_pos)
    self._pressed_at = mouse_pos

  def _handle_mouse_release(self, mouse_pos: MousePos):
    super()._handle_mouse_release(mouse_pos)
    pressed, self._pressed_at = self._pressed_at, None
    if pressed is None or len(self._paths) < 2 or abs(mouse_pos.y - pressed.y) > SWIPE:
      return
    self._at = (self._at + (-1 if mouse_pos.x - pressed.x > SWIPE else 1)) % len(self._paths)
    self._load()

  def _day(self) -> str:
    taken = taken_at(self._paths[self._at])
    day = (local_time(taken, self._longitude) or taken).date()
    return day.strftime("%b %-d" if day.year == datetime.date.today().year else "%b %-d, %Y")

  def _render(self, rect: rl.Rectangle):
    if self._loading is not None and self._loading.textures():
      if self._showing is not None:
        self._showing.clear()
      self._showing, self._loading = self._loading, None
    if self._showing is not None and (textures := self._showing.textures()):
      draw_shot(rect, textures[0], self._day(), tr("{n} of {all}").format(n=self._at + 1, all=len(self._paths)))
