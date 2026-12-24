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

The strip stands in for the side panel's steering wheel and following distance icons.
The steering bar, the confidence dot and driver monitoring are not changed. While an alert
shows, the driving screen goes back to the stock layout, side panel included.

The "status strip" switch on the comma four "my car" page (the StatusStrip param) turns it off
and brings the stock side panel back. STATUS_STRIP=0 in the environment does the same for a preview.
"""
import os

import numpy as np
import raylib_nb as rl

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.mici.onroad import DIMMED_ICON_ALPHA
from openpilot.selfdrive.ui.mici.onroad.status import StatusFade, lerp_color
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.strip_light import EdgeLight, SteeringLight
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.sunnypilot.selfdrive.ui.car_looks import car_look
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.text_measure import measure_text_cached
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


def enabled() -> bool:
  return ENABLED and gui_app.sunnypilot_ui() and ui_state.status_strip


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

    dt = 1 / gui_app.target_fps
    self._set_speed_alpha_filter = FirstOrderFilter(0.0, 0.1, dt)
    self._car_cruise_filter = FirstOrderFilter(0.0, 0.1, dt)
    self._status = StatusFade(0.1)

    self._speed_text = '0'
    self._set_speed_text = ''
    self._cruise_set = False

  def set_readout(self, speed: float, set_speed: float | None):
    """Your speed and the set speed, both already in the units the driver reads. None when cruise is not set."""
    self._speed_text = str(round(speed))
    self._cruise_set = set_speed is not None
    if set_speed is not None:
      self._set_speed_text = str(round(set_speed))

  def _update_state(self):
    live = ui_state.started and ui_state.received_since_started('carState')
    self._car_cruise_filter.update(float(live and ui_state.sm['carState'].cruiseState.enabled))

  def _background(self, width: int, height: int) -> rl.Texture:
    # one per size: the strip is narrower while the navigation panel shows
    key = (width, height)
    if key not in self._backgrounds:
      texture = rl.load_texture_from_image(rl.Image(None, width, height, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8))
      rl.update_texture(texture, pill_pixels(width, height))
      self._backgrounds[key] = texture
    return self._backgrounds[key]

  def _draw_edge_light(self, rect: rl.Rectangle) -> None:
    now = rl.get_time()
    self._steering_light.update(now, steering_on())
    tint, strength, sweep = self._steering_light.light(now, car_accent(), ui_state.engage_glow)
    if strength <= 0.01 and sweep is None:
      return
    key = (round(rect.width), round(rect.height))
    if key not in self._edges:
      self._edges[key] = EdgeLight(*key)
    self._edges[key].draw(rect.x, rect.y, tint, strength, sweep)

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
    set_speed_alpha = self._set_speed_alpha_filter.update(float(self._cruise_set))
    rl.draw_texture_ex(self._background(round(rect.width), round(rect.height)), rl.Vector2(rect.x, rect.y), 0.0, 1.0, rl.WHITE)
    self._draw_edge_light(rect)

    items = self._items()
    max_label = tr("MAX")
    speed_w = self._text_width(self._font_bold, self._speed_text, SPEED_FONT)
    max_label_w = self._text_width(self._font_semi_bold, max_label, SET_LABEL_FONT)
    set_speed_w = self._text_width(self._font_bold, self._set_speed_text, SET_SPEED_FONT)
    icons_w = sum(icon.width for icon, *_ in items) + ITEM_GAP * (len(items) - 1)
    words_w = sum(ICON_TEXT_GAP + self._text_width(self._font_semi_bold, word, ITEM_FONT) for _, word, *_ in items)
    # lay out for the widest numbers this driver will see and for a set speed, so nothing rearranges at 100 or on engaging
    widest = "188" if ui_state.is_metric else "88"
    show_label, show_words, show_set_speed = fit(rect.width, max(speed_w, self._text_width(self._font_bold, widest, SPEED_FONT)), max_label_w,
                                                 max(set_speed_w, self._text_width(self._font_bold, widest, SET_SPEED_FONT)), icons_w, words_w)

    mid = rect.y + rect.height / 2

    # left: your speed, then the set speed
    x = rect.x + PADDING
    rl.draw_text_ex(self._font_bold, self._speed_text, rl.Vector2(round(x), round(mid - 25)), SPEED_FONT, 0, TEXT)
    if show_set_speed and set_speed_alpha > 1e-2:
      a = set_speed_alpha
      x += speed_w + DIVIDER_GAP
      rl.draw_rectangle(round(x), round(mid - 14), DIVIDER_WIDTH, 28, _faded(DIVIDER, a))
      x += DIVIDER_WIDTH + DIVIDER_GAP
      if show_label:
        rl.draw_text_ex(self._font_semi_bold, max_label, rl.Vector2(round(x), round(mid - 6)), SET_LABEL_FONT, 0, _faded(TEXT_SOFT, a))
        x += max_label_w + SET_LABEL_GAP
      rl.draw_text_ex(self._font_bold, self._set_speed_text, rl.Vector2(round(x), round(mid - 19)), SET_SPEED_FONT, 0, _faded(TEXT, a))

    # right: who has steering and speed
    x = rect.x + rect.width - PADDING
    for icon, word, icon_color, word_color in reversed(items):
      if show_words:
        x -= self._text_width(self._font_semi_bold, word, ITEM_FONT)
        rl.draw_text_ex(self._font_semi_bold, word, rl.Vector2(round(x), round(mid - 14)), ITEM_FONT, 0, word_color)
        x -= ICON_TEXT_GAP
      x -= icon.width
      rl.draw_texture_ex(icon, rl.Vector2(round(x), round(mid - icon.height / 2)), 0.0, 1.0, icon_color)
      x -= ITEM_GAP
