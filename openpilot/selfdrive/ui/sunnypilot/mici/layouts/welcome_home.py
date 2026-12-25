"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

What comes before the recap when the place you park is home: the road turns into the driveway, your car pulls up to the
garage, and the lights of the house come on. With a picture of your own house on the device (see home_picture.py) it is that one
instead: the view goes up from the street to the house, and its lights come on. The pages after it are the same ones as anywhere
else.
"""
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.sunnypilot.mici.layouts.car_on_road import BRAKE_RED, IN_THE_DARK
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.drive_goodbye import SUNSET_SECONDS, DriveGoodbye
from openpilot.sunnypilot.selfdrive.ui import home_picture
from openpilot.sunnypilot.selfdrive.ui.car_pictures import BELOW, CAR_PICTURES, RED, TALL, WIDE, paint
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import Drive
from openpilot.sunnypilot.selfdrive.ui.home_picture import HomePicture
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.sunnypilot.widgets.house import House
from openpilot.system.ui.sunnypilot.widgets.painted_pictures import PaintedPictures, draw_picture
from openpilot.system.ui.sunnypilot.widgets.road_scene import (HORIZON, NIGHT_HOUR, SUNSET_HOUR, WHITE, Look, RoadScene, Snow, clamp01, color, ellipse,
                                                               look_at, mix, smooth)

OPENING = 4.6  # seconds until the recap comes up
CENTER = 0.60  # where the road and the garage are, so the house has room on its left
DRIVEWAY = 118  # half as wide as the road is at the bottom of the screen, once it is the driveway
ARRIVE = 1.9  # seconds until you are there
FAR = 9.0  # how much farther away the house starts out
DARK_AFTER = 2.5
SNOW_BY_DAY, SNOW_AT_NIGHT = (190, 176, 204), (92, 98, 138)  # on the ground

PICTURE_WAIT = 1.0  # seconds. When a picture is not there by then, or is no good, the drawn house has to do
PICTURE_FADE = 0.4
PICTURE_RISE = (0.45, 2.7)  # when the view starts and stops moving
PICTURE_WORDS = (2.35, 0.5)  # when they start to come up, and how long that takes
PICTURE_ALL_ON = 0.4  # seconds after the last light until one picture is enough
FLICKER = 0.35

CAR_FROM, CAR_SECONDS = 0.15, 2.15
CAR_STOPS, CAR_COMES_FROM = 0.62, 8.0  # share of the way from the horizon to the bottom of the screen, and how much closer it starts
CAR_METER = 47  # pixels at the bottom of the screen


def lamp(since: float) -> float:
  """How bright a light is this long after it was switched on, with a short dip like a real one."""
  return smooth(since / 0.2) * (1 - FLICKER * math.sin(math.pi * clamp01((since - 0.1) / 0.2)))


class WelcomeHome(DriveGoodbye):
  VEIL_STRENGTH = 0.80

  def __init__(self, drive: Drive, car: str, *args, platform: str = "", holiday: bool = False, **kwargs):
    """platform is the car openpilot detected. One there is no picture of is not in the driveway."""
    kwargs["pace"] = SUNSET_SECONDS / OPENING  # as long in park as with the car off
    super().__init__(drive, car, *args, **kwargs)
    self._scene = RoadScene(gui_app.width, gui_app.height, CENTER)
    self._road_half = self._scene.half
    self._holiday = holiday
    self._snow = Snow(gui_app.width, gui_app.height) if holiday else None
    self._picture = CAR_PICTURES.get(platform)
    self._car_pictures = PaintedPictures(self._paint_car)
    self._car_from: float | None = None

    self._platform = platform
    self._home_picture: HomePicture | None = None
    picture = home_picture.find(holiday)
    self._home_pictures = PaintedPictures(lambda _: self._load_home(picture)) if picture is not None else None
    self._home_from: float | None = None  # when it was there

  def _load_home(self, path: Path) -> list[np.ndarray]:
    self._home_picture = home = home_picture.load(path)
    return [home.picture, home.lit, *(part.pixels for part in (*home.lights, *home.bulbs))]

  def _paint_car(self, scale: int) -> list[np.ndarray]:
    assert self._picture is not None
    small, large = paint(self._picture, round(CAR_METER * CAR_STOPS * scale))
    return [small.body, small.lights, large.body, large.lights]

  def show_event(self):
    super().show_event()
    self._car_from = None
    if self._home_pictures is not None:
      self._home_pictures.start()
    elif self._picture is not None:
      self._car_pictures.start()

  def hide_event(self):
    super().hide_event()
    self._car_pictures.clear()
    if self._home_pictures is not None:
      self._home_pictures.clear()
      self._home_from = None

  def _render_opening(self, rect: rl.Rectangle, t: float):
    clock = rl.get_time() - self._start
    if self._home_pictures is not None:
      if textures := self._home_pictures.textures():
        self._render_home_picture(rect, clock, textures)
        return
      if clock < PICTURE_WAIT:
        rl.draw_rectangle_rec(rect, rl.BLACK)
        return
      self._home_pictures.clear()
      self._home_pictures = None
    go = clamp01(clock / ARRIVE)
    there = smooth((clock - ARRIVE * 0.45) / (ARRIVE * 0.5))
    near = 1 - (1 - go) ** 2.4

    look = look_at(SUNSET_HOUR + (NIGHT_HOUR - SUNSET_HOUR) * smooth(clock / DARK_AFTER))
    look = replace(look, dash=mix(look.dash, look.road, there), edge=mix(look.edge, mix(look.road, look.edge, 0.35), there))
    if self._holiday:
      look = replace(look, ground=mix(look.ground, mix(SNOW_BY_DAY, SNOW_AT_NIGHT, look.stars * 1.2), 0.62))
    scene = self._scene
    scene.half = self._road_half + (DRIVEWAY - self._road_half) * there
    scene.draw(look, clock, 3.4 * near)

    size = 1 / (1 + (FAR - 1) * (1 - near))
    House(scene.cx, scene.h * HORIZON + 36 * size, size, look, clock, self._holiday).draw()
    if self._picture is not None:
      self._draw_car(look, clock)
    if self._snow is not None:
      self._snow.draw(clock)

    words = smooth((clock - 1.0) / 0.6) * (1 - smooth((clock - OPENING + 0.5) / 0.5))
    if words > 0.01:
      self._text(tr("Welcome home"), rect.width / 2, 8, 50, FontWeight.SEMI_BOLD, words, align=0.5)

  def _render_home_picture(self, rect: rl.Rectangle, clock: float, textures: list[rl.Texture]) -> None:
    home = self._home_picture
    assert home is not None
    if self._home_from is None:  # after a tap everything is on already
      self._home_from = clock
    since = clock if clock > OPENING - 0.1 else clock - self._home_from

    begin, end = home.views[0 if home.car == self._platform else 1], home.views[2]
    up = smooth((since - PICTURE_RISE[0]) / (PICTURE_RISE[1] - PICTURE_RISE[0]))
    x, y, wide = (a + (b - a) * up for a, b in zip(begin, end, strict=True))
    zoom = rect.width / wide

    def draw(texture: rl.Texture, at: tuple[float, float], alpha: float) -> None:
      place = rl.Rectangle(rect.x + (at[0] - x) * zoom, rect.y + (at[1] - y) * zoom, texture.width * zoom, texture.height * zoom)
      draw_picture(texture, place, color(WHITE, alpha))

    lights, bulbs = textures[2:2 + len(home.lights)], textures[2 + len(home.lights):]
    all_on = max((part.when for part in home.lights), default=0.0) + PICTURE_ALL_ON
    if since > all_on:
      draw(textures[1], (0, 0), 1.0)
    else:
      draw(textures[0], (0, 0), 1.0)
      for part, texture in zip(home.lights, lights, strict=True):
        if (on := lamp(since - part.when)) > 0.01:
          draw(texture, part.at, on)
    for i, (part, texture) in enumerate(zip(home.bulbs, bulbs, strict=True)):
      on = smooth((since - all_on + 0.3 - 0.25 * i) / 0.3)
      if on > 0.01:
        draw(texture, part.at, on * (0.72 + 0.28 * math.sin(since * 2.6 + i * math.pi)))
    if self._snow is not None:
      self._snow.draw(clock)
    if since < PICTURE_FADE:
      rl.draw_rectangle_rec(rect, color((0, 0, 0), 1 - smooth(since / PICTURE_FADE)))

    words = smooth((since - PICTURE_WORDS[0]) / PICTURE_WORDS[1]) * (1 - smooth((clock - OPENING + 0.4) / 0.4))
    if words > 0.01:  # in the sky over the house
      self._text(tr("Welcome home"), rect.width - 14, 10, 38, FontWeight.SEMI_BOLD, words, align=1.0)

  def _draw_car(self, look: Look, clock: float) -> None:
    """It comes past you, brakes, and stops in front of the garage."""
    assert self._picture is not None
    textures = self._car_pictures.textures()
    if not textures:
      return
    if self._car_from is None:  # when painting it took longer it comes a little later. After a tap it is already there
      self._car_from = CAR_FROM if clock > OPENING - 0.1 else max(CAR_FROM, clock)
    since = clock - self._car_from
    scene, go = self._scene, clamp01(since / CAR_SECONDS)
    near = CAR_STOPS + CAR_COMES_FROM * (1 - go) ** 3.2
    horizon, meter = scene.h * HORIZON, CAR_METER * near
    x, y = scene.cx + 14 * (near - CAR_STOPS), horizon + (scene.h - horizon) * near
    if y - TALL * meter > scene.h:
      return

    dark, parked = clamp01(look.stars * 1.2), since - CAR_SECONDS
    for grow, alpha in ((1.0, 0.30), (0.86, 0.36)):  # shadow
      ellipse(x, y, 1.12 * meter * grow, 0.13 * meter * grow, color((0, 0, 0), alpha))
    body, lights = textures[:2] if near < 1.3 * CAR_STOPS else textures[2:]
    left, top = x - WIDE * meter / 2, y - (TALL - BELOW) * meter
    if parked >= 0:  # sharpest when its pixels fall on the screen's
      left, top = round(left), round(top)
    place = rl.Rectangle(left, top, WIDE * meter, TALL * meter)
    draw_picture(body, place, color(mix(WHITE, mix(IN_THE_DARK, WHITE, 0.3), dark)))  # the lamps at the garage shine on it
    draw_picture(lights, place, rl.WHITE)

    braking = smooth((go - 0.45) / 0.2) * (1 - smooth((parked - 0.5) / 0.5))
    glow = (0.30 * dark + 0.55 * braking) * (1 - smooth((parked - 1.0) / 0.3))  # out once it is parked
    lamp_x, lamp_y = self._picture.lamp
    if glow > 0.02:
      for side in (-1, 1):
        at = rl.Vector2(x + side * lamp_x * meter, y - lamp_y * meter)
        rl.draw_circle_gradient(at, meter * (0.55 + 0.35 * braking), color(mix(RED, BRAKE_RED, braking), glow), color(RED, 0))
