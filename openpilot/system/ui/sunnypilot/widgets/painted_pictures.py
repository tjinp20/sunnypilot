"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Pictures that are painted with numpy instead of loaded from a file: painted on the side, then put on the screen.
"""
import threading
from collections.abc import Callable

import numpy as np
import raylib_nb as rl

from openpilot.common.swaglog import cloudlog
from openpilot.system.ui.lib.application import gui_app


def screen_scale() -> int:
  """How many of the screen's own pixels there are for one of ours, each way."""
  return max(1, rl.cpu.screen().shape[1] // gui_app.width)


def load_picture(pixels: np.ndarray) -> rl.Texture:
  h, w = pixels.shape[:2]
  texture = rl.load_texture_from_image(rl.Image(None, w, h, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8))
  rl.update_texture(texture, np.ascontiguousarray(pixels))
  rl.set_texture_filter(texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
  return texture


class PaintedPictures:
  """Some pictures that belong together. They are there once the thread is done, and gone after clear()."""

  def __init__(self, paint: Callable[[int], list[np.ndarray]]):
    self._paint = paint
    self._round = 0  # what an earlier round paints is of no use
    self._started = False
    self._pixels: list[np.ndarray] | None = None
    self._textures: list[rl.Texture] = []

  def start(self) -> None:
    if not self._started:
      self._started = True
      threading.Thread(target=self._work, args=(self._round, screen_scale()), daemon=True).start()

  def _work(self, this_round: int, scale: int) -> None:
    try:
      pixels = self._paint(scale)
    except Exception:
      cloudlog.exception("could not paint a picture")
      return
    if this_round == self._round:
      self._pixels = pixels

  def textures(self) -> list[rl.Texture]:
    """Empty until they are ready."""
    self.start()
    if self._pixels is not None:
      self._textures, self._pixels = [load_picture(pixels) for pixels in self._pixels], None
    return self._textures

  def clear(self) -> None:
    for texture in self._textures:
      rl.unload_texture(texture)
    self._round += 1
    self._textures, self._pixels, self._started = [], None, False


def draw_picture(texture: rl.Texture, place: rl.Rectangle, tint: rl.Color) -> None:
  rl.draw_texture_pro(texture, rl.Rectangle(0, 0, texture.width, texture.height), place, rl.Vector2(0, 0), 0, tint)
