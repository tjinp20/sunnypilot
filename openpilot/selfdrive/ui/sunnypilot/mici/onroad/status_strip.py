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

The strip stands in for the side panel's steering wheel and following distance icons.
The steering bar, the confidence dot and driver monitoring are not changed. While any other alert
shows, the driving screen goes back to the stock layout, side panel included.

The "status strip" switch on the comma four "my car" page (the StatusStrip param) turns it off
and brings the stock side panel back. STATUS_STRIP=0 in the environment does the same for a preview.
"""
import math
import os
from collections.abc import Callable
from typing import Any

import numpy as np
import raylib_nb as rl

from openpilot.cereal import log
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.mici.onroad import DIMMED_ICON_ALPHA
from openpilot.selfdrive.ui.mici.onroad.status import StatusFade, lerp_color
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.strip_light import ACCENT_STRENGTH, STALE_SECONDS, EdgeLight, SignalLight, SteeringLight, pulse
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.sunnypilot.selfdrive.ui.car_looks import car_look
from openpilot.sunnypilot.selfdrive.ui.stop_helper import Notice
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.road_scene import WHITE as WHITE_RGB, clamp01, color, mix, smooth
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

# after dark
WARM = (255, 208, 164)
NIGHT_WHITE, NIGHT_GREEN, NIGHT_ACCENT, NIGHT_EDGE = 0.66, 0.62, 0.75, 0.5  # what is left of each
NIGHT_FILL, NIGHT_FILL_STRENGTH = (6, 4, 3), 0.45

SWAP_SECONDS = 0.18  # to fade out, and as long again to fade in
ROAD_FOLD_SECONDS = 0.6
ROAD_HOLD_SECONDS = 5.0  # the name can go missing for a moment at a junction
WAIT_SHOWN_AFTER = 2.0  # seconds. A short stop is not a wait

NOTICE_TEXT = {Notice.GREEN_LIGHT: tr_noop("Green light"), Notice.CAR_MOVED: tr_noop("Car moved")}
LANE_CHANGE_PROMPTS = ('preLaneChangeLeft', 'preLaneChangeRight', 'laneChange')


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


def fit(width: float, speed_w: float, set_label_w: float, set_speed_w: float, icons_w: float, words_w: float) -> tuple[bool, bool, bool]:
  """
  What fits in a strip this wide, as (set speed label, item words, set speed).
  Your speed and the two status icons always show. The "MAX" label goes first, then the words, then the set speed.
  """
  for show_label, show_words in ((True, True), (False, True), (False, False)):
    need = 2 * PADDING + speed_w + MIN_GAP + icons_w
    need += 2 * DIVIDER_GAP + DIVIDER_WIDTH + set_speed_w + (set_label_w + SET_LABEL_GAP if show_label else 0)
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
  """The street name as the map gives it, once a second, without the moments it has none."""

  def __init__(self):
    self.swap = Swap()
    self.opened = 0.0  # how far the words next to the icons have made way, 0 to 1
    self._name = ""
    self._name_time = float("-inf")

  def update(self, now: float, name: str, dt: float, jump: bool) -> None:
    if name:
      self._name, self._name_time = name, now
    elif now - self._name_time > ROAD_HOLD_SECONDS:
      self._name = ""
    if jump:
      self.opened = 1.0 if self._name else 0.0
      self.swap.jump(self._name)
    else:
      self.opened = clamp01(self.opened + (dt if self._name else -dt) / ROAD_FOLD_SECONDS)
      self.swap.update(self._name, dt)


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

    self._signal = SignalLight()
    self._left = Swap()  # next to your speed: the set speed, the time you have been waiting, or a notice
    self._left.jump("set speed")
    self._road = RoadName()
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

    named = ui_state.road_name_toggle and ui_state.received_since_started('liveMapDataSP')
    self._road.update(now, str(ui_state.sm['liveMapDataSP'].roadName).strip() if named else "", self._dt, jump or not ui_state.road_name_toggle)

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
    tint, strength, sweep = self._steering_light.light(now, accent, ui_state.engage_glow)
    if night > 0:
      tint = mix(tint, tuple(c * NIGHT_ACCENT for c in tint), night)
      strength *= 1 - (1 - NIGHT_EDGE) * night
    beat = pulse(ui_state.stop_helper.notice_age) if ui_state.stop_helper.notice is not None else 0.0
    if beat > 0:
      tint, strength = mix(tint, WHITE_RGB, 0.55 * beat), max(strength, ACCENT_STRENGTH) + (1 - ACCENT_STRENGTH) * beat

    if strength > 0.01 or sweep is not None:
      self._edge(rect).draw(rect.x, rect.y, tint, min(strength, 1.0), sweep)
    if beat > 0.02:
      self._edge(rect).draw_pulse(rect.x, rect.y, accent or WHITE_RGB, beat)
    progress = self._signal.progress(now)
    if progress is not None and sweep is None:  # one light at a time
      self._edge(rect).draw_flow(rect.x, rect.y, accent or WHITE_RGB, self._signal.side, progress, 1 - 0.35 * night)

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
    show_label, show_words, show_set_speed = fit(rect.width, max(speed_w, self._text_width(bold, widest, SPEED_FONT)), max_label_w,
                                                 max(set_speed_w, self._text_width(bold, widest, SET_SPEED_FONT)), icons_w, words_w)

    mid = rect.y + rect.height / 2
    x = rect.x + PADDING
    icons_left = rect.x + rect.width - PADDING - icons_w

    def text(font: rl.Font, words: str, left: float, top: float, size: int, tint: rl.Color) -> None:
      rl.draw_text_ex(font, words, rl.Vector2(round(left), round(top)), size, 0, night_tone(tint, night))

    # left: your speed, then the set speed. While you wait at a light, for how long, and what sunnypilot noticed
    text(bold, self._speed_text, x, mid - 25, SPEED_FONT, TEXT)
    divider_x = x + speed_w + DIVIDER_GAP
    x = divider_x + DIVIDER_WIDTH + DIVIDER_GAP
    left, left_alpha = self._left.shown, smooth(self._left.alpha)
    if left == "set speed":
      alpha = set_speed_alpha * left_alpha if show_set_speed else 0.0
    else:
      width = 30 + self._text_width(bold, "00:00", TIMER_FONT) if left == "timer" else self._text_width(semi_bold, tr(NOTICE_TEXT[left]), NOTICE_FONT)
      alpha = left_alpha if x + width <= icons_left - MIN_GAP else 0.0
      show_words = show_words and x + width <= icons_left - words_w - MIN_GAP
    if alpha > 1e-2:
      rl.draw_rectangle(round(divider_x), round(mid - 14), DIVIDER_WIDTH, 28, night_tone(_faded(DIVIDER, alpha), night))

    if left == "set speed":
      # a long street name takes the room of the "MAX" label
      named = self._road.opened > 0 and bool(self._road.swap.shown)
      without = x + (set_speed_w if self._cruise_set else 0) + ROAD_GAP
      tight = named and self._text_width(semi_bold, self._road.swap.shown, ROAD_FONTS[0]) > icons_left - ROAD_GAP - without - max_label_w - SET_LABEL_GAP
      label = self._max_label_filter.update(0.0 if tight else 1.0) if show_label else 0.0
      if alpha > 1e-2:
        if label > 0.01:
          text(semi_bold, max_label, x, mid - 6, SET_LABEL_FONT, _faded(TEXT_SOFT, alpha * label))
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
      name, size = fit_road(road.shown, road_room, lambda words, size: self._text_width(semi_bold, words, size))
      a = smooth(road.alpha)
      slide = 16 * (1 - a) * (1 if road.arriving else -1)
      left_edge = icons_left - ROAD_GAP - road_room + (road_room - self._text_width(semi_bold, name, size)) / 2
      text(semi_bold, name, left_edge, mid - 0.6 * size + slide, size, _faded(TEXT, a * smooth((opened - 0.4) / 0.6)))

  def _draw_timer(self, x: float, mid: float, alpha: float, night: float) -> None:
    """A small clock whose hand goes round once a minute."""
    center, turn = rl.Vector2(x + 11, mid + 1), 2 * math.pi * (self._waited % 60) / 60
    rl.draw_ring(center, 8.6, 11, 0, 360, 40, night_tone(_faded(TEXT_SOFT, alpha), night))
    rl.draw_line_ex(center, rl.Vector2(center.x + 7 * math.sin(turn), center.y - 7 * math.cos(turn)), 2.4, night_tone(_faded(TEXT, alpha), night))
