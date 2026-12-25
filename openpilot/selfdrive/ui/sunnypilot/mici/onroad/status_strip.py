"""
Status strip for the comma four driving screen.

A bar along the bottom of a full width camera view: your speed, the set speed, and
who is handling steering and speed right now.

  green  sunnypilot is doing it
  white  sunnypilot is on and you are overriding it, or the car's own cruise is doing it
  dim    nobody is

The second item reads "Speed" when sunnypilot controls gas and brake in this car, and
the car's brand when its own adaptive cruise does. That is the difference a driver who
moves one device between cars needs to see at a glance.

A light runs along its edge when steering turns on, and a car with its own look colors that edge: see strip_light.

Each of these has its own switch, and each only changes the strip:

  signaling       light runs to the side you signal. The strip then also stays under the lane change prompt
  a red light     how long you have been waiting, and a word when it turns green or the car ahead leaves
  after sunset    dimmer and warmer. Green stays green
  the road name   takes the place of the words next to the icons
  the speed sign  the limit where you are, between your speed and the set speed. Amber when you are well over it
  why it slowed   a word in place of the road name when sunnypilot slows down for a curve or a new limit
  traffic         how long you have been in stop and go traffic, in the same place
  a state line    the edge runs in the colors of the state you just drove into (the card is in state_welcome)

The strip stands in for the side panel's steering wheel and following distance icons.
The steering bar, the confidence dot and driver monitoring are not changed. While any other alert
shows, the driving screen goes back to the stock layout, side panel included.

The "status strip" switch on the comma four "my car" page (the StatusStrip param) turns it off
and brings the stock side panel back. STATUS_STRIP=0 in the environment does the same for a preview.
"""
import math
import os
from collections.abc import Callable
from enum import Enum
from itertools import pairwise
from typing import Any

import numpy as np
import raylib_nb as rl

from openpilot.cereal import log
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.mici.onroad import DIMMED_ICON_ALPHA
from openpilot.selfdrive.ui.mici.onroad.status import StatusFade, lerp_color
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.strip_light import (ACCENT_STRENGTH, ELECTRIC, ELECTRIC_HALO, STALE_SECONDS, EdgeLight, ElectricLight,
                                                                       SignalLight, SteeringLight, pulse)
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.common import Mode as SpeedLimitMode
from openpilot.sunnypilot.selfdrive.ui.car_looks import car_look
from openpilot.sunnypilot.selfdrive.ui.speed_notes import Why
from openpilot.sunnypilot.selfdrive.ui.states import STATES
from openpilot.sunnypilot.selfdrive.ui.stop_helper import Notice
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.road_scene import WHITE as WHITE_RGB, clamp01, color, fill, mix, smooth
from openpilot.system.ui.widgets import Widget

ENABLED = os.getenv("STATUS_STRIP", "1") != "0"

# Geometry, in the comma four's 536x240 pixels
HEIGHT = 54
INSET = 6  # gap between the strip and the edges of the camera view
PADDING = 24  # inside the strip, left and right
MIN_GAP = 16  # least space between the readouts on the left and the items on the right
DIVIDER_GAP = 15
DIVIDER_WIDTH = 2
SET_LABEL_GAP = 8
SIGN_W, SIGN_H, SIGN_GAP = 36, 42, 13
ITEM_GAP = 18
ICON_SIZE = 30
ICON_TEXT_GAP = 8

SPEED_FONT = 42
SET_SPEED_FONT = 32
SET_LABEL_FONT = 22
ITEM_FONT = 23
TIMER_FONT = 30
NOTICE_FONT = 27
ROAD_FONTS = (27, 24, 21)  # a long street name gets smaller before it gets cut
ROAD_GAP = 22
ROAD_MIN_WIDTH = 110
NOTE_FONTS = (25, 23, 21, 19)
NOTE_ICON, NOTE_ICON_GAP = 28, 9

GREEN = rl.Color(0, 255, 64, 255)  # the stock engaged green
WHITE = rl.Color(255, 255, 255, 230)
OFF = rl.Color(255, 255, 255, round(255 * DIMMED_ICON_ALPHA))
TEXT = rl.Color(255, 255, 255, 230)
TEXT_OFF = rl.Color(255, 255, 255, 115)
TEXT_SOFT = rl.Color(255, 255, 255, 166)
DIVIDER = rl.Color(255, 255, 255, 40)
FILL = (10, 10, 12, 205)
RIM = (255, 255, 255, 38)
RIM_WIDTH = 1.5
SIGN_PAPER, SIGN_INK, SIGN_AMBER = (246, 246, 242), (16, 16, 18), (255, 176, 46)
SIGN_OLD = 0.5  # what is left of the sign while nothing confirms the limit
CAR_GRAY, CAR_WINDOW, BRAKE_LIGHTS, CLEAR_LIGHTS = (190, 192, 198), (30, 34, 42), (255, 54, 44), (70, 226, 130)

# after dark
WARM = (255, 208, 164)
NIGHT_WHITE, NIGHT_GREEN, NIGHT_ACCENT, NIGHT_EDGE = 0.66, 0.62, 0.75, 0.5  # what is left of each
NIGHT_FILL, NIGHT_FILL_STRENGTH = (6, 4, 3), 0.45

SWAP_SECONDS = 0.18  # to fade out, and as long again to fade in
SIGN_FLIP_SECONDS, SIGN_TINT_SECONDS = 0.16, 0.35
WELCOME_FLOWS = ((0.1, 0), (1.0, 1))  # seconds after the state line, and which of its two colors
WELCOME_FLOW_SECONDS = 0.9
ROAD_FOLD_SECONDS = 0.6
ROAD_HOLD_SECONDS = 5.0  # the name can go missing for a moment at a junction
WAIT_SHOWN_AFTER = 2.0  # seconds. A short stop is not a wait

NOTICE_TEXT = {Notice.GREEN_LIGHT: tr_noop("Green light"), Notice.CAR_MOVED: tr_noop("Car moved")}
LANE_CHANGE_PROMPTS = ('preLaneChangeLeft', 'preLaneChangeRight', 'laneChange')


class Note(Enum):
  """What can take the place of the road name for a while."""
  CURVE = "curve"
  LIMIT = "limit"
  TRAFFIC = "traffic"
  CLEAR = "clear"


def enabled() -> bool:
  return ENABLED and gui_app.sunnypilot_ui() and ui_state.status_strip


def stays_under(alert) -> bool:
  """The strip makes way for alerts, except for the lane change prompt while the light shows the way."""
  return ui_state.lane_change_light and alert.status == log.SelfdriveState.AlertStatus.normal and alert.alert_type.split('/')[0] in LANE_CHANGE_PROMPTS


def strip_rect(content: rl.Rectangle) -> rl.Rectangle:
  """Where the strip goes inside the camera view."""
  return rl.Rectangle(content.x + INSET, content.y + content.height - HEIGHT - INSET, content.width - 2 * INSET, HEIGHT)


def area_above(content: rl.Rectangle) -> rl.Rectangle:
  """The camera view above the strip, for the steering bar and the confidence dot."""
  return rl.Rectangle(content.x, content.y, content.width, content.height - HEIGHT - INSET + 4)


def fit(width: float, speed_w: float, set_label_w: float, set_speed_w: float, icons_w: float, words_w: float,
        middle_w: float = 2 * DIVIDER_GAP + DIVIDER_WIDTH) -> tuple[bool, bool, bool]:
  """
  What fits in a strip this wide, as (set speed label, item words, set speed).
  Your speed and the two status icons always show. The "MAX" label goes first, then the words, then the set speed.
  """
  for show_label, show_words in ((True, True), (False, True), (False, False)):
    need = 2 * PADDING + speed_w + MIN_GAP + icons_w
    need += middle_w + set_speed_w + (set_label_w + SET_LABEL_GAP if show_label else 0)
    need += words_w if show_words else 0
    if need <= width:
      return show_label, show_words, True
  return False, False, False


def detected_car():
  """The car params of this drive, or of the last one until they are in."""
  return ui_state.sm['carParams'] if ui_state.received_since_started('carParams') else ui_state.CP


def car_accent() -> tuple[int, int, int] | None:
  look = car_look(detected_car()) if ui_state.car_looks else None
  return look.accent if look is not None else None


def steering_on() -> bool:
  """Overriding counts as on: it comes and goes with every nudge of the wheel, and that is no reason to light up."""
  return ui_state.status not in (UIStatus.DISENGAGED, UIStatus.LONG_ONLY)


def car_cruise_label() -> str:
  """Whose cruise control keeps the speed when sunnypilot does not: the car's brand."""
  car_params = detected_car()
  brand = str(car_params.brand) if car_params is not None else ''
  if not brand or brand == 'mock':
    return tr("Car")
  return brand.upper() if len(brand) <= 3 else brand.capitalize()


def pill_pixels(width: int, height: int) -> np.ndarray:
  """The strip's glass background as RGBA, with smooth edges at the screen's own resolution."""
  yy, xx = np.mgrid[:height, :width] + 0.5
  radius = height / 2
  # signed distance to the pill's edge, negative inside
  distance = np.hypot(xx - np.clip(xx, radius, width - radius), yy - radius) - radius
  fill_a = np.clip(0.5 - distance, 0, 1) * FILL[3] / 255
  rim_a = np.clip(RIM_WIDTH / 2 + 0.5 - np.abs(distance + RIM_WIDTH / 2), 0, 1) * RIM[3] / 255

  alpha = rim_a + fill_a * (1 - rim_a)
  rgb = (np.array(RIM[:3]) * rim_a[..., None] + np.array(FILL[:3]) * (fill_a * (1 - rim_a))[..., None]) / np.maximum(alpha, 1e-6)[..., None]
  return np.ascontiguousarray(np.dstack([np.rint(rgb), np.rint(255 * alpha)]).astype(np.uint8))


def _faded(color: rl.Color, alpha: float) -> rl.Color:
  return rl.Color(color.r, color.g, color.b, round(color.a * alpha))


def night_tone(tint: rl.Color, night: float) -> rl.Color:
  """After dark white turns to a dim amber. Green stays green, only dimmer: it says who is steering."""
  if night <= 0:
    return tint
  rgb = (tint.r, tint.g, tint.b)
  is_green = tint.g > 1.6 * max(tint.r, tint.b, 1)
  dark = tuple(c * NIGHT_GREEN for c in rgb) if is_green else tuple(c * NIGHT_WHITE * max(rgb) / 255 for c in WARM)
  r, g, b = mix(rgb, dark, night)
  return rl.Color(int(r), int(g), int(b), tint.a)


def timer_text(seconds: float) -> str:
  minutes, seconds = divmod(int(seconds), 60)
  return f"{minutes}:{seconds:02d}"


def fit_road(name: str, room: float, measure: Callable[[str, int], float]) -> tuple[str, int]:
  """The street name and its font size. Cut only when it is too long at the smallest size."""
  for size in ROAD_FONTS:
    if measure(name, size) <= room:
      return name, size
  while name and measure(name.rstrip() + "...", size) > room:
    name = name[:-1]
  return name.rstrip() + "...", size


def minutes_text(seconds: float) -> str:
  minutes = max(1, int(seconds // 60))
  return tr("{n} min").format(n=minutes) if minutes < 60 else f"{minutes // 60}:{minutes % 60:02d} h"


def street_name() -> str:
  """Empty without GPS: the map then still has the street of where you were before."""
  known = ui_state.road_name_toggle and ui_state.received_since_started('liveMapDataSP') and ui_state.sm.valid['liveMapDataSP']
  return str(ui_state.sm['liveMapDataSP'].roadName).strip() if known else ""


def current_note() -> tuple[Note, str] | None:
  """The one worth telling right now, with its words. A reason for slowing down goes first."""
  slowdown, traffic = ui_state.slowdown, ui_state.drive_tracker.traffic
  if ui_state.slow_notes and slowdown.why == Why.CURVE:
    return Note.CURVE, tr("Curve ahead")
  if ui_state.slow_notes and slowdown.why == Why.LIMIT and ui_state.speed_sign.limit is not None:
    return Note.LIMIT, tr("New limit {n}").format(n=ui_state.speed_sign.limit)
  if ui_state.traffic_timer and traffic.cleared is not None:
    return Note.CLEAR, tr("Clear after {time}").format(time=minutes_text(traffic.cleared))
  if ui_state.traffic_timer and traffic.seconds is not None:
    return Note.TRAFFIC, tr("Traffic {time}").format(time=minutes_text(traffic.seconds))
  return None


class Swap:
  """One thing in one place: what is there fades out before the next one fades in."""

  def __init__(self):
    self.shown: Any = None
    self.alpha = 0.0
    self.arriving = True

  def update(self, wanted: Any, dt: float) -> None:
    step = dt / SWAP_SECONDS
    if wanted != self.shown:
      self.arriving = False
      self.alpha -= step
      if self.alpha > 0 and self.shown is not None:
        return
      self.shown, self.alpha = wanted, 0.0
    self.arriving = True
    self.alpha = min(self.alpha + step, 1.0)

  def jump(self, wanted: Any) -> None:
    self.shown, self.alpha, self.arriving = wanted, 1.0, True


class RoadName:
  """The street name as the map gives it, once a second, without the moments it has none. A note goes before the name."""

  def __init__(self):
    self.swap = Swap()
    self.opened = 0.0  # how far the words next to the icons have made way, 0 to 1
    self._name = ""
    self._name_time = float("-inf")

  def forget(self) -> None:
    self._name, self._name_time = "", float("-inf")

  def update(self, now: float, name: str, dt: float, jump: bool, note: Note | None = None) -> None:
    if name:
      self._name, self._name_time = name, now
    elif now - self._name_time > ROAD_HOLD_SECONDS:
      self._name = ""
    wanted = note or self._name
    if jump:
      self.opened = 1.0 if wanted else 0.0
      self.swap.jump(wanted)
    else:
      self.opened = clamp01(self.opened + (dt if wanted else -dt) / ROAD_FOLD_SECONDS)
      self.swap.update(wanted, dt)


class LimitSign:
  """The speed limit sign. It turns over when the number changes, and turns amber when you are well over."""

  def __init__(self):
    self.there = 0.0  # 0 to 1: how far the divider between the two speeds has made way for it
    self._limit: int | None = None
    self._face = 1.0  # 0 while it is edge on
    self._old = self._over = 0.0

  def update(self, limit: int | None, known_now: bool, over: bool, dt: float, jump: bool) -> None:
    fold = 1.0 if jump else dt / ROAD_FOLD_SECONDS
    self.there = clamp01(self.there + (fold if limit is not None else -fold))
    if limit is not None and limit != self._limit:
      self._face = 0.0 if jump or self._limit is None or self.there < 0.1 else self._face - dt / SIGN_FLIP_SECONDS
      if self._face <= 0:
        self._limit, self._face = limit, 0.0
    else:
      self._face += dt / SIGN_FLIP_SECONDS
    self._face = 1.0 if jump else clamp01(self._face)
    tint = 1.0 if jump else dt / SIGN_TINT_SECONDS
    self._over = clamp01(self._over + (tint if over else -tint))
    self._old = clamp01(self._old + (-tint if known_now else tint))

  def draw(self, font: rl.Font, x: float, mid: float, night: float) -> None:
    alpha = smooth((self.there - 0.4) / 0.6) * (1 - (1 - SIGN_OLD) * self._old)
    if alpha < 0.01 or self._limit is None:
      return
    ink = color(SIGN_INK, alpha)
    box = rl.Rectangle(-SIGN_W / 2, -SIGN_H / 2, SIGN_W, SIGN_H)
    rl.rl_push_matrix()
    rl.rl_translatef(x + SIGN_W / 2, mid, 0)
    rl.rl_scalef(max(0.06, math.sin(math.pi / 2 * self._face)), 1, 1)
    rl.draw_rectangle_rounded(box, 0.24, 8, night_tone(color(mix(SIGN_PAPER, SIGN_AMBER, smooth(self._over)), alpha), night))
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(box.x + 2.5, box.y + 2.5, SIGN_W - 5, SIGN_H - 5), 0.2, 8, 1.5, ink)
    number = str(self._limit)
    for words, top, size in ((tr("LIMIT"), 6, 9), (number, 14, 25) if len(number) < 3 else (number, 17, 19)):
      rl.draw_text_ex(font, words, rl.Vector2(-measure_text_cached(font, words, size).x / 2, box.y + top), size, 0, ink)
    rl.rl_pop_matrix()


def draw_note_icon(note: Note, x: float, mid: float, alpha: float, night: float) -> None:
  def tint(rgb: tuple[int, int, int]) -> rl.Color:
    return night_tone(color(rgb, alpha), night)

  if note == Note.CURVE:  # an arrow that turns right
    points = [rl.Vector2(x + 7, mid + 12), rl.Vector2(x + 7, mid + 4)]
    points += [rl.Vector2(x + 17 - 10 * math.cos(a), mid + 4 - 10 * math.sin(a)) for a in [math.pi / 2 * i / 8 for i in range(1, 9)]]
    for a, b in pairwise(points):
      rl.draw_line_ex(a, b, 4.5, tint(SIGN_AMBER))
    fill([rl.Vector2(x + 17, mid - 13), rl.Vector2(x + 17, mid + 1), rl.Vector2(x + 27, mid - 6)], tint(SIGN_AMBER))
  elif note == Note.LIMIT:  # a sign with an arrow down
    box = rl.Rectangle(x + 4, mid - 12, 20, 24)
    rl.draw_rectangle_rounded(box, 0.24, 8, tint(SIGN_PAPER))
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(box.x + 2, box.y + 2, 16, 20), 0.2, 8, 1.2, color(SIGN_INK, alpha))
    fill([rl.Vector2(x + 9, mid - 3), rl.Vector2(x + 14, mid + 6), rl.Vector2(x + 19, mid - 3)], color(SIGN_INK, alpha))
  else:  # the back of a car, with its brake lights on until the road is clear
    rl.draw_rectangle_rounded(rl.Rectangle(x + 5, mid - 11, 18, 14), 0.5, 8, tint(CAR_GRAY))
    rl.draw_rectangle_rounded(rl.Rectangle(x + 8, mid - 8, 12, 7), 0.4, 8, color(CAR_WINDOW, alpha))
    rl.draw_rectangle_rounded(rl.Rectangle(x + 1, mid - 2, 26, 11), 0.5, 8, tint(CAR_GRAY))
    for left in (x + 3, x + 20):
      rl.draw_rectangle_rounded(rl.Rectangle(left, mid + 1, 5, 4), 0.6, 6, tint(BRAKE_LIGHTS if note == Note.TRAFFIC else CLEAR_LIGHTS))


class StatusStrip(Widget):
  def __init__(self):
    super().__init__()
    self._font_bold = gui_app.font(FontWeight.BOLD)
    self._font_semi_bold = gui_app.font(FontWeight.SEMI_BOLD)
    self._txt_wheel = gui_app.texture('icons_mici/wheel.png', ICON_SIZE, ICON_SIZE)
    self._txt_dial = gui_app.texture('icons_mici/longitudinal/speed_dial.png', round(ICON_SIZE * 56 / 48), ICON_SIZE, keep_aspect_ratio=False)
    self._backgrounds: dict[tuple[int, int], rl.Texture] = {}
    self._edges: dict[tuple[int, int], EdgeLight] = {}
    self._steering_light = SteeringLight()
    self._electric = ElectricLight()

    self._signal = SignalLight()
    self._left = Swap()  # next to your speed: the set speed, the time you have been waiting, or a notice
    self._left.jump("set speed")
    self._road = RoadName()
    self._note_words: dict[Note, str] = {}
    self._sign = LimitSign()
    self._sign_fits = True
    self._side_edges: dict[tuple[int, int, int], EdgeLight] = {}  # one for each way, so both can be lit at once
    self._waited = 0.0
    self._last_render = float("-inf")

    self._dt = dt = 1 / gui_app.target_fps
    self._max_label_filter = FirstOrderFilter(1.0, 0.1, dt)
    self._set_speed_alpha_filter = FirstOrderFilter(0.0, 0.1, dt)
    self._car_cruise_filter = FirstOrderFilter(0.0, 0.1, dt)
    self._status = StatusFade(0.1)

    self._speed_text = '0'
    self._set_speed_text = ''
    self._cruise_set = False
    self._changing_lanes = False

  def set_changing_lanes(self, changing_lanes: bool) -> None:
    """While openpilot moves over, also after the blinker goes off."""
    self._changing_lanes = changing_lanes

  def set_readout(self, speed: float, set_speed: float | None):
    """Your speed and the set speed, both already in the units the driver reads. None when cruise is not set."""
    self._speed_text = str(round(speed))
    self._cruise_set = set_speed is not None
    if set_speed is not None:
      self._set_speed_text = str(round(set_speed))

  def _update_state(self):
    live = ui_state.started and ui_state.received_since_started('carState')
    car_state = ui_state.sm['carState']
    self._car_cruise_filter.update(float(live and car_state.cruiseState.enabled))

    now = rl.get_time()
    jump = now - self._last_render > STALE_SECONDS  # nothing plays late after an alert
    self._last_render = now
    signal = live and ui_state.lane_change_light
    self._signal.update(now, signal and car_state.leftBlinker, signal and car_state.rightBlinker, signal and self._changing_lanes)

    left = self._left_wanted()
    self._left.jump(left) if jump else self._left.update(left, self._dt)
    helper = ui_state.stop_helper
    if helper.stopped is not None:
      self._waited = helper.stopped  # stays while the timer fades out

    if not ui_state.road_name_toggle:
      self._road.forget()
    note = current_note() if live else None
    if note is not None:
      self._note_words[note[0]] = note[1]  # stays while the note fades out
    self._road.update(now, street_name(), self._dt, jump, note[0] if note is not None else None)

    sign = ui_state.speed_sign
    shown = live and ui_state.speed_limit_sign and ui_state.speed_limit_mode != SpeedLimitMode.off
    self._sign.update(sign.limit if shown and self._sign_fits else None, sign.known_now, sign.over, self._dt, jump)

  @staticmethod
  def _left_wanted() -> Any:
    helper = ui_state.stop_helper
    if helper.notice is not None:
      return helper.notice
    waiting = helper.stopped is not None and helper.stopped >= WAIT_SHOWN_AFTER
    return "timer" if waiting and ui_state.standstill_timer else "set speed"

  def _background(self, width: int, height: int) -> rl.Texture:
    # one per size: the strip is narrower while the navigation panel shows
    key = (width, height)
    if key not in self._backgrounds:
      texture = rl.load_texture_from_image(rl.Image(None, width, height, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8))
      rl.update_texture(texture, pill_pixels(width, height))
      self._backgrounds[key] = texture
    return self._backgrounds[key]

  def _edge(self, rect: rl.Rectangle) -> EdgeLight:
    key = (round(rect.width), round(rect.height))
    if key not in self._edges:
      self._edges[key] = EdgeLight(*key)
    return self._edges[key]

  def _draw_edge_light(self, rect: rl.Rectangle, night: float) -> None:
    now, accent = rl.get_time(), car_accent()
    self._steering_light.update(now, steering_on())
    self._electric.update(now, ui_state.engine_watch.off if ui_state.electric_glow else None)
    edge_tint, edge_strength = self._electric.edge(accent)
    tint, strength, sweep = self._steering_light.light(now, edge_tint, ui_state.engage_glow, edge_strength)
    if night > 0:
      tint = mix(tint, tuple(c * NIGHT_ACCENT for c in tint), night)
      strength *= 1 - (1 - NIGHT_EDGE) * night
    beat = pulse(ui_state.stop_helper.notice_age) if ui_state.stop_helper.notice is not None else 0.0
    if beat > 0:
      tint, strength = mix(tint, WHITE_RGB, 0.55 * beat), max(strength, ACCENT_STRENGTH) + (1 - ACCENT_STRENGTH) * beat

    if strength > 0.01 or sweep is not None:
      self._edge(rect).draw(rect.x, rect.y, tint, min(strength, 1.0), sweep)
    halo = ELECTRIC_HALO * self._electric.level * (1 - 0.55 * night)
    if halo > 0.01:
      self._edge(rect).draw_pulse(rect.x, rect.y, ELECTRIC, halo)
    if beat > 0.02:
      self._edge(rect).draw_pulse(rect.x, rect.y, accent or WHITE_RGB, beat)
    slowdown = ui_state.slowdown
    if ui_state.slow_notes and slowdown.why is not None:
      self._edge(rect).draw_pulse(rect.x, rect.y, accent or WHITE_RGB, 0.8 * pulse(slowdown.age) * (1 - 0.35 * night))
    progress = self._signal.progress(now)
    if progress is not None and sweep is None:  # one light at a time
      self._edge(rect).draw_flow(rect.x, rect.y, accent or WHITE_RGB, self._signal.side, progress, 1 - 0.35 * night)
    elif self._signal.side == 0 and sweep is None:
      watch, flow = ui_state.state_watch, self._electric.flow(now)
      if ui_state.state_lines and watch.welcome is not None:
        self._draw_welcome(rect, STATES[watch.welcome].colors, watch.welcome_age, night)
      elif flow is not None:
        self._draw_outward(rect, ELECTRIC, flow, night)

  def _draw_welcome(self, rect: rl.Rectangle, colors: tuple[tuple[int, int, int], tuple[int, int, int]], age: float, night: float) -> None:
    """First in one of the state's colors and then in the other."""
    for begin, which in WELCOME_FLOWS:
      progress = (age - begin) / WELCOME_FLOW_SECONDS
      if 0 <= progress < 1:
        self._draw_outward(rect, colors[which], progress, night)

  def _draw_outward(self, rect: rl.Rectangle, tint: tuple[int, int, int], progress: float, night: float) -> None:
    """Light from the middle to both sides."""
    for side in (-1, 1):
      key = (round(rect.width), round(rect.height), side)
      if key not in self._side_edges:
        self._side_edges[key] = EdgeLight(*key[:2])
      self._side_edges[key].draw_flow(rect.x, rect.y, tint, side, progress, 1 - 0.35 * night)

  def _items(self) -> tuple[tuple[rl.Texture, str, rl.Color, rl.Color], ...]:
    """Steering and speed, each as (icon, word, icon color, word color)."""
    S = UIStatus
    steering = (self._txt_wheel, tr("Steering"),
                self._status.color({S.ENGAGED: GREEN, S.OVERRIDE: WHITE, S.DISENGAGED: OFF}),
                self._status.color({S.ENGAGED: TEXT, S.OVERRIDE: TEXT, S.DISENGAGED: TEXT_OFF}))
    if ui_state.has_longitudinal_control:
      # MADS can run steering and speed apart, so speed follows the longitudinal statuses
      speed = (self._txt_dial, tr("Speed"),
               self._status.color({S.ENGAGED: GREEN, S.OVERRIDE: WHITE, S.DISENGAGED: OFF, S.LAT_ONLY: OFF, S.LONG_ONLY: GREEN}),
               self._status.color({S.ENGAGED: TEXT, S.OVERRIDE: TEXT, S.DISENGAGED: TEXT_OFF, S.LAT_ONLY: TEXT_OFF, S.LONG_ONLY: TEXT}))
    else:
      # the car's own cruise has the pedals: never green, lit while it is on
      on = self._car_cruise_filter.x
      speed = (self._txt_dial, car_cruise_label(), lerp_color(OFF, WHITE, on), lerp_color(TEXT_OFF, TEXT, on))
    return steering, speed

  def _text_width(self, font: rl.Font, text: str, size: int) -> float:
    return measure_text_cached(font, text, size).x

  def _render(self, rect: rl.Rectangle) -> None:
    night = ui_state.darkness if ui_state.night_strip else 0.0
    set_speed_alpha = self._set_speed_alpha_filter.update(float(self._cruise_set))
    rl.draw_texture_ex(self._background(round(rect.width), round(rect.height)), rl.Vector2(rect.x, rect.y), 0.0, 1.0, rl.WHITE)
    if night > 0:
      rl.draw_rectangle_rounded(rect, 1.0, 24, color(NIGHT_FILL, NIGHT_FILL_STRENGTH * night))
    self._draw_edge_light(rect, night)

    bold, semi_bold = self._font_bold, self._font_semi_bold
    items = self._items()
    max_label = tr("MAX")
    speed_w = self._text_width(bold, self._speed_text, SPEED_FONT)
    max_label_w = self._text_width(semi_bold, max_label, SET_LABEL_FONT)
    set_speed_w = self._text_width(bold, self._set_speed_text, SET_SPEED_FONT)
    icons_w = sum(icon.width for icon, *_ in items) + ITEM_GAP * (len(items) - 1)
    words_w = sum(ICON_TEXT_GAP + self._text_width(semi_bold, word, ITEM_FONT) for _, word, *_ in items)
    # lay out for the widest numbers this driver will see and for a set speed, so nothing rearranges at 100 or on engaging
    widest = "188" if ui_state.is_metric else "88"
    sign = smooth(self._sign.there)
    middle_w = 2 * DIVIDER_GAP + DIVIDER_WIDTH
    signed_w = 2 * SIGN_GAP + SIGN_W

    def fits(words_w: float, middle_w: float) -> tuple[bool, bool, bool]:
      return fit(rect.width, max(speed_w, self._text_width(bold, widest, SPEED_FONT)), max_label_w,
                 max(set_speed_w, self._text_width(bold, widest, SET_SPEED_FONT)), icons_w, words_w, middle_w)
    self._sign_fits = fits(0, signed_w)[2]  # the set speed goes before the sign
    middle_w += (signed_w - middle_w) * sign
    show_label, show_words, show_set_speed = fits(words_w, middle_w)
    named = self._road.opened > 0 and bool(self._road.swap.shown)
    if named:  # the words are not there, so the label can be
      show_label = fits(0, middle_w)[0]

    mid = rect.y + rect.height / 2
    x = rect.x + PADDING
    icons_left = rect.x + rect.width - PADDING - icons_w

    def text(font: rl.Font, words: str, left: float, top: float, size: int, tint: rl.Color) -> None:
      rl.draw_text_ex(font, words, rl.Vector2(round(left), round(top)), size, 0, night_tone(tint, night))

    # left: your speed, then the set speed. While you wait at a light, for how long, and what sunnypilot noticed
    text(bold, self._speed_text, x, mid - 25, SPEED_FONT, TEXT)
    divider_x = x + speed_w + DIVIDER_GAP
    self._sign.draw(bold, x + speed_w + SIGN_GAP, mid, night)
    x += speed_w + middle_w
    left, left_alpha = self._left.shown, smooth(self._left.alpha)
    if left == "set speed":
      alpha = set_speed_alpha * left_alpha if show_set_speed else 0.0
    else:
      width = 30 + self._text_width(bold, "00:00", TIMER_FONT) if left == "timer" else self._text_width(semi_bold, tr(NOTICE_TEXT[left]), NOTICE_FONT)
      alpha = left_alpha if x + width <= icons_left - MIN_GAP else 0.0
      show_words = show_words and x + width <= icons_left - words_w - MIN_GAP
    if alpha > 1e-2:
      rl.draw_rectangle(round(divider_x), round(mid - 14), DIVIDER_WIDTH, 28, night_tone(_faded(DIVIDER, alpha * (1 - sign)), night))

    if left == "set speed":
      # a long street name takes the room of the "MAX" label
      without = x + (set_speed_w if self._cruise_set else 0) + ROAD_GAP
      tight = named and self._middle_width() > icons_left - ROAD_GAP - without - max_label_w - SET_LABEL_GAP
      label = self._max_label_filter.update(0.0 if tight or not show_label else 1.0)
      if alpha > 1e-2:
        if label > 0.01:
          text(semi_bold, max_label, x, mid - 6, SET_LABEL_FONT, _faded(TEXT_SOFT, alpha * smooth(2 * label - 1)))
          x += (max_label_w + SET_LABEL_GAP) * label
        text(bold, self._set_speed_text, x, mid - 19, SET_SPEED_FONT, _faded(TEXT, alpha))
        x += set_speed_w
    elif alpha > 1e-2:
      if left == "timer":
        self._draw_timer(x, mid, alpha, night)
        text(bold, timer_text(self._waited), x + 30, mid - 17, TIMER_FONT, _faded(TEXT, alpha))
      else:
        text(semi_bold, tr(NOTICE_TEXT[left]), x, mid - 16 + 8 * (1 - alpha), NOTICE_FONT, _faded(TEXT, alpha))
      x += width

    # right: who has steering and speed. The words fold away while the road name shows
    road_room = icons_left - ROAD_GAP - (x + ROAD_GAP)
    opened = self._road.opened if road_room >= ROAD_MIN_WIDTH else 0.0
    words = 1 - smooth(opened) if show_words else 0.0
    x = rect.x + rect.width - PADDING
    for icon, word, icon_color, word_color in reversed(items):
      if words > 0:
        x -= (self._text_width(semi_bold, word, ITEM_FONT) + ICON_TEXT_GAP) * words
        if words > 0.3:
          text(semi_bold, word, x + ICON_TEXT_GAP, mid - 14, ITEM_FONT, _faded(word_color, smooth((words - 0.3) / 0.7)))
      x -= icon.width
      rl.draw_texture_ex(icon, rl.Vector2(round(x), round(mid - icon.height / 2)), 0.0, 1.0, night_tone(icon_color, night))
      x -= ITEM_GAP

    road = self._road.swap
    if road.shown and opened > 0.4:
      a = smooth(road.alpha)
      slide = 16 * (1 - a) * (1 if road.arriving else -1)
      a *= smooth((opened - 0.4) / 0.6)
      left_edge = icons_left - ROAD_GAP - road_room
      if isinstance(road.shown, Note):
        name, extra = self._note_words.get(road.shown, ""), NOTE_ICON + NOTE_ICON_GAP
        size = next((size for size in NOTE_FONTS if extra + self._text_width(semi_bold, name, size) <= road_room), NOTE_FONTS[-1])
        left_edge += max(0.0, road_room - extra - self._text_width(semi_bold, name, size)) / 2
        draw_note_icon(road.shown, left_edge, mid + slide, a, night)
        left_edge += extra
      else:
        name, size = fit_road(road.shown, road_room, lambda words, size: self._text_width(semi_bold, words, size))
        left_edge += (road_room - self._text_width(semi_bold, name, size)) / 2
      text(semi_bold, name, left_edge, mid - 0.6 * size + slide, size, _faded(TEXT, a))

  def _middle_width(self) -> float:
    """What the road name or the note would like to have."""
    shown = self._road.swap.shown
    if isinstance(shown, Note):
      return NOTE_ICON + NOTE_ICON_GAP + self._text_width(self._font_semi_bold, self._note_words.get(shown, ""), NOTE_FONTS[0])
    return self._text_width(self._font_semi_bold, shown, ROAD_FONTS[0])

  def _draw_timer(self, x: float, mid: float, alpha: float, night: float) -> None:
    """A small clock whose hand goes round once a minute."""
    center, turn = rl.Vector2(x + 11, mid + 1), 2 * math.pi * (self._waited % 60) / 60
    rl.draw_ring(center, 8.6, 11, 0, 360, 40, night_tone(_faded(TEXT_SOFT, alpha), night))
    rl.draw_line_ex(center, rl.Vector2(center.x + 7 * math.sin(turn), center.y - 7 * math.cos(turn)), 2.4, night_tone(_faded(TEXT, alpha), night))
