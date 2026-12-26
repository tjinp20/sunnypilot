"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Your own car on the home screen's road. It pulls up from behind you when the home screen greets you, brakes, and stays
there, with its lights on after dark. A car there is no picture of stays off the road, and the road looks as it always did.
"""
import threading

import numpy as np
import raylib_nb as rl

from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.car_pictures import BELOW, CAR_PICTURES, RED, TALL, WIDE, CarPicture, Painted, paint
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets.road_scene import HORIZON, WHITE, Look, RoadScene, clamp01, color, ellipse, fill, mix, smooth

ROAD_CENTER, ROAD_HALF_WIDTH = 0.735, 0.36  # leaves room for the car

# how close it is, as a share of the way from the horizon to the bottom of the screen. It starts out beside you, just out of view
PARKED, FAR_BACK = 0.80, 9.6
ARRIVE_SECONDS = 2.4
BRAKES_HELD, BRAKES_FADE = 0.5, 0.6  # seconds after that
LANE_METERS = 3.7
SIZE = 1.42  # a little larger than life

BRAKE_RED = (255, 92, 70)
HEADLIGHT = (255, 236, 196)
IN_THE_DARK = (158, 162, 184)  # what is left of white at night
BEAMS = 12


class CarOnRoad:
  def __init__(self):
    self.name = ""
    self._picture: CarPicture | None = None
    self._painting = False
    self._pixels: tuple[Painted, Painted] | None = None  # painted, not on the graphics side yet
    self._textures: list[tuple[rl.Texture, rl.Texture]] = []  # body and lights, as it is when parked and larger
    self._arrived_at: float | None = None

  @property
  def shown(self) -> bool:
    return self._picture is not None

  def set_car(self, name: str) -> None:
    """The platform openpilot detected, or nothing for an empty road."""
    if name == self.name:
      return
    self.name, self._picture, self._pixels, self._arrived_at = name, CAR_PICTURES.get(name), None, None
    for pair in self._textures:
      for texture in pair:
        rl.unload_texture(texture)
    self._textures, self._painting = [], False

  def _paint(self, name: str, picture: CarPicture, scale: int) -> None:
    try:
      pixels = paint(picture, scale)
    except Exception:
      cloudlog.exception("home screen: could not paint the car")
      return
    if name == self.name and not self._textures:  # not another car by now
      self._pixels = pixels

  def arrive(self) -> None:
    """Has it pull up again."""
    self._arrived_at = None

  def settled(self, now: float) -> bool:
    """Whether it looks the same from here on: parked and off the brakes, or no car at all."""
    if self._picture is None:
      return True
    if not self._textures or self._arrived_at is None:
      return False
    return now - self._arrived_at > ARRIVE_SECONDS + BRAKES_HELD + BRAKES_FADE

  @staticmethod
  def _meter(near: float) -> float:
    """Pixels per meter for a car this close."""
    return gui_app.width * ROAD_HALF_WIDTH * 0.93 / LANE_METERS * near * SIZE

  @staticmethod
  def _load(pixels: np.ndarray) -> rl.Texture:
    h, w = pixels.shape[:2]
    texture = rl.load_texture_from_image(rl.Image(None, w, h, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8))
    rl.update_texture(texture, pixels)
    rl.set_texture_filter(texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
    return texture

  def draw(self, scene: RoadScene, look: Look, now: float) -> None:
    if self._picture is None:
      return
    if not self._painting:  # takes a moment, so it is done on the side and the car comes when it is ready
      self._painting = True
      scale = round(self._meter(PARKED) * rl.cpu.screen().shape[1] / gui_app.width)
      threading.Thread(target=self._paint, args=(self.name, self._picture, scale), daemon=True).start()
    if self._pixels is not None:
      self._textures, self._pixels = [(self._load(size.body), self._load(size.lights)) for size in self._pixels], None
    if not self._textures:
      return
    if self._arrived_at is None:
      self._arrived_at = now
    since = now - self._arrived_at
    go = clamp01(since / ARRIVE_SECONDS)

    near = PARKED + (FAR_BACK - PARKED) * (1 - go) ** 3
    horizon = scene.h * HORIZON
    x, y = scene.cx + scene.half * 0.47 * near, horizon + (scene.h - horizon) * near
    meter = self._meter(near)
    if x - meter > scene.w:
      return
    dark = clamp01(look.stars * 1.2)
    braking = smooth((go - 0.45) / 0.2) * (1 - smooth((since - ARRIVE_SECONDS - BRAKES_HELD) / BRAKES_FADE))

    if dark > 0.05:
      self._draw_headlights(scene, x, y, meter, dark)
    for grow, alpha in ((1.0, 0.30), (0.86, 0.36)):  # shadow
      ellipse(x, y, 1.12 * meter * grow, 0.13 * meter * grow, color((0, 0, 0), alpha))

    body, lights = self._textures[0] if near < 1.3 * PARKED else self._textures[1]
    w, h = WIDE * meter, TALL * meter
    left, top = x - w / 2, y - (TALL - BELOW) * meter
    if go >= 1:  # sharpest when its pixels fall on the screen's
      left, top = round(left), round(top)
    source, place = rl.Rectangle(0, 0, body.width, body.height), rl.Rectangle(left, top, w, h)
    rl.draw_texture_pro(body, source, place, rl.Vector2(0, 0), 0.0, color(mix(WHITE, IN_THE_DARK, dark)))
    rl.draw_texture_pro(lights, source, place, rl.Vector2(0, 0), 0.0, rl.WHITE)

    lamp_x, lamp_y = self._picture.lamp
    glow = 0.30 * dark + 0.55 * braking
    if glow > 0.02:
      for side in (-1, 1):
        at = rl.Vector2(x + side * lamp_x * meter, y - lamp_y * meter)
        rl.draw_circle_gradient(at, meter * (0.55 + 0.35 * braking), color(mix(RED, BRAKE_RED, braking), glow), color(RED, 0))
        ellipse(at.x, y + 0.10 * meter, 0.42 * meter, 0.10 * meter, color(RED, 0.20 * glow))  # on the road behind it

  @staticmethod
  def _draw_headlights(scene: RoadScene, x: float, y: float, meter: float, dark: float) -> None:
    far = scene.h * HORIZON + 1
    middle, low = scene.cx + (x - scene.cx) * 0.10, y - 0.45 * meter
    for i in range(BEAMS):
      spread = 1.0 - 0.075 * i
      wide, narrow = 0.75 * meter * (0.6 + 0.4 * spread), 40 * spread
      fill([rl.Vector2(x - wide, low), rl.Vector2(x + wide, low), rl.Vector2(middle + narrow, far), rl.Vector2(middle - narrow, far)],
           color(HEADLIGHT, 0.029 * dark))
    rl.draw_circle_gradient(rl.Vector2(middle, far + 4), 62, color(HEADLIGHT, 0.20 * dark), color(HEADLIGHT, 0))
