"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Drive art: the line of the drive draws itself in light, stays for a moment, and goes up in sparks. Then it is gone for good.

There is no map under it, no street names, and it is turned until it lies flat. The places behind it are forgotten as soon
as it is painted (see route_line.py).
"""
import math
import random

import numpy as np
import raylib_nb as rl

from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.route_line import Place, flat_line
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets.painted_pictures import PaintedPictures, draw_picture
from openpilot.system.ui.sunnypilot.widgets.road_scene import GOLD, ORANGE, WHITE, RGB, clamp01, color, mix, smooth

COLORS = (ORANGE, GOLD, (255, 96, 128), (168, 116, 255), (92, 190, 255))  # from the start of the drive to its end
AREA = (30, 24, 476, 192)  # left, top, width and height
POINTS = 420
LINE_WIDTH = 2.6
GLOWS = ((4, 2, 0.55), (13, 4, 0.42))  # how wide, painted this much coarser, and how bright

BEGIN, DRAW, HOLD, FADE = 0.3, 4.4, 7.6, 2.2  # seconds: it draws itself until about 4.7, fades from HOLD on
SECONDS = HOLD + FADE + 0.6
SPARKS = 200


def color_at(share: float) -> RGB:
  at = clamp01(share) * (len(COLORS) - 1)
  i = min(int(at), len(COLORS) - 2)
  return mix(COLORS[i], COLORS[i + 1], at - i)


def on_screen(places: list[Place]) -> np.ndarray | None:
  """The line in the middle of the screen, as large as it can be. None when there is not enough of it."""
  line = flat_line(places, POINTS)
  if line is None:
    return None
  left, top, width, height = AREA
  low, size = line.min(axis=0), np.maximum(np.ptp(line, axis=0), 1.0)
  k = min(width / size[0], height / size[1])
  return (line - low - size / 2) * k + (left + width / 2, top + height / 2)


def _wider(picture: np.ndarray, by: int, height: int, width: int) -> np.ndarray:
  """A coarse picture at its real size, without steps in it."""
  def ends(size: int, count: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    at = np.clip((np.arange(size) + 0.5) / by - 0.5, 0, count - 1)
    low = np.minimum(at.astype(int), max(count - 2, 0))
    return low, np.minimum(low + 1, count - 1), (at - low).astype(np.float32)
  a, b, t = ends(height, picture.shape[0])
  rows = picture[a] * (1 - t)[:, None, None] + picture[b] * t[:, None, None]
  a, b, t = ends(width, picture.shape[1])
  return rows[:, a] * (1 - t)[None, :, None] + rows[:, b] * t[None, :, None]


def paint_line(line: np.ndarray, width: int, height: int, scale: int) -> tuple[np.ndarray, np.ndarray]:
  """The whole line as RGBA, and for each pixel which point of the line lights it up first."""
  w, h = width * scale, height * scale
  tints = np.array([color_at(i / (len(line) - 1)) for i in range(len(line))], np.float32)
  light = np.zeros((h, w, 3), np.float32)
  first = np.zeros((h, w), np.float32)
  for spread, coarse, strength in GLOWS:
    # each point adds its own color. Seen from the side the line is one long lamp, so it is as bright as the points are close
    step = coarse * scale
    rows, columns = -(-h // step), -(-w // step)
    y, x = ((np.arange(n, dtype=np.float32) + 0.5) * coarse for n in (rows, columns))
    near_y = np.exp(-((y[:, None] - line[:, 1].astype(np.float32)) ** 2) / (2 * spread ** 2))
    near_x = np.exp(-((x[:, None] - line[:, 0].astype(np.float32)) ** 2) / (2 * spread ** 2))
    glow = np.einsum("yi,xi,ic->yxc", near_y, near_x, tints, optimize=True)
    total = np.einsum("yi,xi->yx", near_y, near_x, optimize=True)[..., None]
    peak = np.max(near_y[:, None, :] * near_x[None, :, :], axis=2)[..., None]
    light += _wider(strength * peak * glow / np.maximum(total, 1e-6), step, h, w)
    if spread == GLOWS[-1][0]:  # the light gets ahead of the line a little, and fades out in front of it
      order = np.einsum("yi,xi,i->yx", near_y, near_x, np.arange(len(line), dtype=np.float32), optimize=True)[..., None]
      first = _wider(order / np.maximum(total, 1e-6), step, h, w)[..., 0]

  # the line itself, one small dot next to the other
  length = np.r_[0, np.cumsum(np.hypot(*np.diff(line, axis=0).T))]
  dots = max(2, int(length[-1] * scale * 2))
  at = np.interp(np.linspace(0, length[-1], dots), length, np.arange(len(line)))
  spots = np.stack([np.interp(at, np.arange(len(line)), line[:, i]) for i in (0, 1)], axis=1) * scale
  reach = math.ceil(LINE_WIDTH * scale / 2 + 1)
  dy, dx = (part.ravel() for part in np.mgrid[-reach:reach + 1, -reach:reach + 1])
  px, py = np.floor(spots[:, 0]).astype(int)[:, None] + dx, np.floor(spots[:, 1]).astype(int)[:, None] + dy
  core = np.clip(LINE_WIDTH * scale / 2 + 0.5 - np.hypot(px + 0.5 - spots[:, :1], py + 0.5 - spots[:, 1:]), 0, 1).astype(np.float32)
  seen = (core > 0) & (px >= 0) & (px < w) & (py >= 0) & (py < h)
  strength, order = np.zeros((h, w), np.float32), np.full((h, w), np.inf, np.float32)
  np.maximum.at(strength, (py[seen], px[seen]), core[seen])
  np.minimum.at(order, (py[seen], px[seen]), np.broadcast_to(at[:, None], px.shape)[seen].astype(np.float32))
  on = strength > 0
  first[on] = order[on]
  solid = tints[np.clip(order, 0, len(line) - 1).astype(int)]
  light = light * (1 - strength[..., None]) + solid * strength[..., None]

  alpha = light.max(axis=2, keepdims=True).clip(1, 255)
  return np.dstack([(light / alpha * 255).clip(0, 255), alpha]).astype(np.uint8), first


class DriveArt:
  SOFT = 16.0  # points over which a pixel comes up

  def __init__(self, places: list[Place]):
    self._line = on_screen(places)
    self._whole: tuple[np.ndarray, np.ndarray] | None = None
    self._shown = -1
    self._picture = PaintedPictures(self._paint)
    rng = random.Random()
    self._sparks = [(rng.randrange(POINTS), rng.uniform(-9, 9), rng.uniform(18, 74), rng.uniform(0, 0.6), rng.uniform(1.0, 2.2)) for _ in range(SPARKS)]

  @property
  def ready_to_show(self) -> bool:
    return self._line is not None

  def start(self) -> None:
    self._picture.start()

  def clear(self) -> None:
    self._picture.clear()
    self._line = self._whole = None

  def _paint(self, scale: int) -> list[np.ndarray]:
    line = self._line
    if line is None:
      return []
    self._whole = paint_line(line, gui_app.width, gui_app.height, scale)
    return [np.zeros_like(self._whole[0])]

  def _reveal(self, texture: rl.Texture, shown: int) -> None:
    if shown == self._shown or self._whole is None:
      return
    self._shown = shown
    whole, first = self._whole
    if shown >= POINTS - 1:
      rl.update_texture(texture, whole)
      return
    part = whole.copy()
    part[..., 3] = (whole[..., 3] * np.clip((shown - first) / self.SOFT + 1, 0, 1)).astype(np.uint8)
    rl.update_texture(texture, part)

  def draw(self, rect: rl.Rectangle, t: float) -> None:
    line = self._line
    if line is None or t > SECONDS:
      return
    count = smooth((t - BEGIN) / DRAW)
    shown = int((POINTS - 1) * count)
    try:
      textures = self._picture.textures()
      if textures and t < HOLD + FADE:
        self._reveal(textures[0], shown)
        breath = 1 - 0.1 * (0.5 - 0.5 * math.cos(3 * max(0.0, t - BEGIN - DRAW)))
        draw_picture(textures[0], rl.Rectangle(0, 0, rect.width, rect.height), color(WHITE, breath * (1 - smooth((t - HOLD) / (0.55 * FADE)))))
    except Exception:
      cloudlog.exception("drive art: could not draw")
      self.clear()
      return
    if 0 < count < 1:
      for radius, alpha in ((13, 0.12), (8, 0.25), (4, 1.0)):
        rl.draw_circle_v(rl.Vector2(*line[shown]), radius, color(WHITE, alpha))
    if t > HOLD:
      for i, dx, up, late, size in self._sparks:
        p = clamp01((t - HOLD - late) / (FADE + 0.4 - late))
        if 0 < p < 1:
          x, y = line[i]
          tint = mix(color_at(i / (POINTS - 1)), WHITE, 0.35 * p)
          rl.draw_circle_v(rl.Vector2(x + dx * p, y - up * smooth(p)), size, color(tint, smooth(p / 0.12) * (1 - p) ** 1.3))
