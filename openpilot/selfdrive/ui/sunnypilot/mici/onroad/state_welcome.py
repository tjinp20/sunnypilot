"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The card that comes down for a few seconds when you drive into another state: its shape in its own colors, and its name.

Every alert goes before it. It waits for the alert to be over, and an alert that comes up takes it away at once.
"""
import time

import raylib_nb as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.state_pictures import flag_shape
from openpilot.sunnypilot.selfdrive.ui.states import STATES, load_outlines
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.painted_pictures import PaintedPictures, draw_picture
from openpilot.system.ui.sunnypilot.widgets.road_scene import WHITE, color, mix, smooth

SHAPE_W, SHAPE_H = 92, 44
HEIGHT, TOP, SIDE, GAP = 70, 12, 20, 14
MOVE_SECONDS, STAY_SECONDS = 0.45, 4.4
BACKGROUND = (10, 10, 14)


class StateWelcome:
  def __init__(self):
    self._code: str | None = None
    self._shape: PaintedPictures | None = None

  def _set_code(self, code: str | None) -> None:
    if code == self._code:
      return
    if self._shape is not None:
      self._shape.clear()
    self._code = code
    self._shape = PaintedPictures(lambda scale: [flag_shape(load_outlines(), code, SHAPE_W, SHAPE_H, scale)]) if code is not None else None

  def draw(self, rect: rl.Rectangle, has_room: bool) -> None:
    watch = ui_state.state_watch
    if has_room and ui_state.state_lines:
      watch.show_welcome(time.monotonic())
    self._set_code(watch.welcome if ui_state.state_lines else None)
    if self._code is None or self._shape is None or not has_room:
      return
    age = watch.welcome_age
    up = smooth(age / MOVE_SECONDS) * (1 - smooth((age - STAY_SECONDS) / MOVE_SECONDS))
    pictures = self._shape.textures()
    if up <= 0.01:
      return

    state = STATES[self._code]
    big, small, hello = gui_app.font(FontWeight.SEMI_BOLD), gui_app.font(FontWeight.MEDIUM), tr("Welcome to")
    words_w = max(measure_text_cached(big, state.name, 34).x, measure_text_cached(small, hello, 19).x)
    width = SIDE + SHAPE_W + GAP + words_w + SIDE + 4
    box = rl.Rectangle(rect.x + (rect.width - width) / 2, rect.y + TOP - 26 * (1 - up), width, HEIGHT)
    rl.draw_rectangle_rounded(box, 0.5, 16, color(BACKGROUND, 0.84 * up))
    rl.draw_rectangle_rounded_lines_ex(box, 0.5, 16, 1.5, color(mix(state.colors[0], WHITE, 0.25), 0.8 * up))
    for picture in pictures:
      draw_picture(picture, rl.Rectangle(box.x + SIDE, box.y + (HEIGHT - SHAPE_H) / 2, SHAPE_W, SHAPE_H), color(WHITE, up))
    left = round(box.x + SIDE + SHAPE_W + GAP)
    rl.draw_text_ex(small, hello, rl.Vector2(left, round(box.y + 9)), 19, 0, color(WHITE, 0.66 * up))
    rl.draw_text_ex(big, state.name, rl.Vector2(left, round(box.y + 27)), 34, 0, color(WHITE, up))
