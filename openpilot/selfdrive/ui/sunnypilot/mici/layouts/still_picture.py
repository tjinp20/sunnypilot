"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

A picture of a scene that stands still, for the home screen.

While you are parked only the stars move, so the rest of the road is painted once and put back on every frame, which
takes the comma four a fraction of the time. The stars are worked out from two pictures, one without them and one with
all of them at their brightest: every pixel of a star is somewhere in between, also where a hill or a shade is over it.
"""
from collections.abc import Callable, Hashable

import numpy as np
import raylib_nb as rl

from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets.road_scene import Star
from openpilot.system.ui.widgets.scroller import DO_ZOOM


def in_place(rect: rl.Rectangle) -> bool:
  """Whether this fills the screen. While it slides, or with a scroller that shrinks its pages, the picture would not fit."""
  return (rect.x, rect.y, rect.width, rect.height) == (0, 0, gui_app.width, gui_app.height) and not DO_ZOOM


class StillPicture:
  def __init__(self):
    self._shows: Hashable = None
    self._picture: np.ndarray | None = None
    self._next: tuple[Hashable, np.ndarray] | None = None  # the one that is being painted, so far without stars
    self._last_frame = -1
    self._at: tuple[np.ndarray, np.ndarray] = (np.empty(0, int), np.empty(0, int))  # the pixels of the stars
    self._star = np.empty(0, int)  # which star each of them belongs to
    self._dark = self._bright = np.empty((0, 3), np.float32)

  def draw(self, shows: Hashable, paint: Callable[[float], None], stars: list[Star], strengths: list[float]) -> None:
    """shows is everything the picture depends on. paint draws it to the screen, with all stars at the given strength."""
    picture = self._picture
    if picture is None or shows != self._shows:
      # the sky changes a little every now and then. The old picture stays for one more frame, so no frame has to paint two
      was_up = gui_app.frame - self._last_frame <= 1
      picture = self._paint(shows, paint, stars if any(strengths) else [], picture if was_up else None)
    self._last_frame = gui_app.frame

    rl.cpu.target_raylib()
    screen = rl.cpu.screen()
    screen[...] = picture
    if len(self._star):
      strength = np.array([int(255 * s) for s in strengths], dtype=np.float32)[self._star, None] / 255
      screen[*self._at, :3] = np.rint(self._dark + (self._bright - self._dark) * strength)

  @staticmethod
  def _painted(paint: Callable[[float], None], strength: float) -> np.ndarray:
    paint(strength)
    rl.cpu.target_raylib()
    return rl.cpu.screen().copy()

  def _paint(self, shows: Hashable, paint: Callable[[float], None], stars: list[Star], meanwhile: np.ndarray | None) -> np.ndarray:
    """Paints the new picture, or the first half of it if there is one to show meanwhile. Gives the one to show now."""
    if self._next is None or self._next[0] != shows:
      self._next = shows, self._painted(paint, 0.0)
      if stars and meanwhile is not None:
        return meanwhile
    (self._shows, dark), self._next = self._next, None
    self._picture, self._star = dark, np.empty(0, int)
    if stars:
      bright = self._painted(paint, 1.0)
      rows, columns = self._at = np.nonzero((bright != dark).any(axis=-1))
      height, width = bright.shape[:2]
      x, y = (columns + 0.5) * gui_app.width / width, (height - rows - 0.5) * gui_app.height / height  # the rows run from the bottom up
      self._star = np.argmin([(x - position.x) ** 2 + (y - position.y) ** 2 for position, *_ in stars], axis=0)
      self._dark, self._bright = (picture[rows, columns, :3].astype(np.float32) for picture in (dark, bright))
    return dark
