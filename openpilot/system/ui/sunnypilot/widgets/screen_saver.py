"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import datetime
import os
import random
import time

import raylib_nb as rl

from openpilot.common.hardware import HARDWARE
from openpilot.common.params import Params
from openpilot.common.time_helpers import system_time_valid
from openpilot.sunnypilot.selfdrive.ui.sky import moon_phase
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.road_scene import NIGHT, RoadScene
from openpilot.system.ui.sunnypilot.widgets.seasons import PARAM as SEASONS_PARAM, Season, season_now
from openpilot.system.ui.widgets import Widget


class ScreenSaverSP(Widget):
  def __init__(self, params: Params | None = None):
    super().__init__()
    self.set_rect(rl.Rectangle(0, 0, gui_app.width, gui_app.height))
    self._params = params or Params()
    self._is_mici = HARDWARE.get_device_type() == 'mici' or (HARDWARE.get_device_type() == "pc" and os.getenv("BIG") != "1")

    self.x = 0.0
    self.y = 100.0
    self.vx = 120.0 if self._is_mici else 300.0
    self.vy = 70.0 if self._is_mici else 200.0
    self._hue = 150
    self.color = rl.color_from_hsv(self._hue, 1, 1)

    self.text = "sunnypilot"
    self.font_size = 50 if self._is_mici else 200
    self._start_time = None
    self._dismiss = False
    self._screensaver_timeout = 300
    self._hit_last_frame = False

  @property
  def is_active(self) -> bool:
    return self._start_time is not None and not self._dismiss

  @property
  def was_dismissed(self) -> bool:
    return self._dismiss

  def initialize(self):
    self._screensaver_timeout = self._params.get("ScreenSaverTimeout", return_default=True)
    if self._start_time is None:
      self._start_time = time.monotonic()
    self._dismiss = False

  def hide_event(self):
    super().hide_event()
    self._dismiss = False
    self._start_time = None

  def _handle_mouse_release(self, mouse_pos):
    self._dismiss = True
    self._start_time = None
    gui_app.pop_widget()
    return super()._handle_mouse_release(mouse_pos)

  def _update_timeout(self):
    if self._start_time and time.monotonic() - self._start_time > self._screensaver_timeout:
      self._dismiss = True
      self._start_time = None

  def _update_state(self):
    super()._update_state()
    self._update_timeout()

    self.font = gui_app.font(FontWeight.AUDIOWIDE)
    text_size = measure_text_cached(self.font, self.text, self.font_size, 0)
    self.logo_width = text_size.x
    self.logo_height = text_size.y

    dt = rl.get_frame_time()

    self.x += self.vx * dt
    self.y += self.vy * dt

    hit_x = hit_y = False
    if self.x + self.logo_width > self.rect.width:
      self.vx *= -1
      self.x = self.rect.width - self.logo_width
      hit_x = True
    elif self.x < 0:
      self.vx *= -1
      self.x = 0
      hit_x = True

    if self.y + self.logo_height > self.rect.height:
      self.vy *= -1
      self.y = self.rect.height - self.logo_height
      hit_y = True
    elif self.y < 0:
      self.vy *= -1
      self.y = 0
      hit_y = True

    hit = hit_x or hit_y
    if hit and not self._hit_last_frame:
      while self._hue_dist((new_hue := random.randint(0, 360)), self._hue) < 120:
        pass
      self._hue = new_hue
      self.color = rl.color_from_hsv(self._hue, 1, 1)
    self._hit_last_frame = hit

  @staticmethod
  def _hue_dist(a, b):
    d = abs(a - b)
    return min(d, 360 - d)

  def _render(self, rect: rl.Rectangle):
    self.set_rect(rect)
    rl.clear_background(rl.BLACK)
    rl.draw_text_ex(self.font, self.text, rl.Vector2(int(self.x), int(self.y)), self.font_size, 0, self.color)
    return -1


class NightRoadScreenSaver(ScreenSaverSP):
  """The comma four's screensaver: driving down an empty road at night under tonight's moon, with a shooting star now and then.
  New Year's, summer and Halloween have a night of their own."""
  SPEED = 0.8  # dashes of the center line per second
  FIRST_STAR = 2.6  # seconds after it starts
  STAR_INTERVAL = 11.0
  STAR_SHIFTS = (0.0, 0.30, 0.12, 0.42)  # where each one shows up, as a share of the width

  def __init__(self, params: Params | None = None):
    super().__init__(params)
    self._scene: RoadScene | None = None
    self._season: Season | None = None
    self._phase: float | None = None
    self._time = 0.0

  def show_event(self):
    super().show_event()
    self._time = 0.0
    self._scene = None  # the date or the switch can have changed since last time

  def _new_scene(self, w: float, h: float) -> RoadScene:
    scene = RoadScene(w, h)
    self._scene, self._season, self._phase = scene, None, None
    if system_time_valid() and self._params.get(SEASONS_PARAM, return_default=True):
      season = season_now()
      self._season = season(scene) if season is not None and season.at_night else None
      self._phase = moon_phase(datetime.datetime.now(datetime.UTC))
    return scene

  def _update_state(self):
    self._update_timeout()
    self._time += min(rl.get_frame_time(), 0.1)

  def _render(self, rect: rl.Rectangle):
    self.set_rect(rect)
    scene = self._scene
    if scene is None or (scene.w, scene.h) != (rect.width, rect.height):
      scene = self._new_scene(rect.width, rect.height)
    travel = self._time * self.SPEED
    if self._season is not None:
      scene.draw(self._season.look, self._time, travel)
      self._season.draw(self._time, travel)
      return -1
    scene.draw(NIGHT, self._time, travel, moon=True, phase=self._phase)

    if self._time >= self.FIRST_STAR:
      count, since = divmod(self._time - self.FIRST_STAR, self.STAR_INTERVAL)
      scene.draw_shooting_star(since, self.STAR_SHIFTS[int(count) % len(self.STAR_SHIFTS)])
    return -1


def make_screen_saver(params: Params | None = None) -> ScreenSaverSP:
  return ScreenSaverSP(params) if gui_app.big_ui() else NightRoadScreenSaver(params)
