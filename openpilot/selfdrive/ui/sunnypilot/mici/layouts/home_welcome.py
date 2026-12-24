"""
Welcome home screen for the comma four.

In place of the sunnypilot wordmark and version, the home screen greets you, names the
car the device last drove, and says in plain words whether anything needs a look:

  green  ready to drive
  amber  something needs a look: offroad alerts, or always offroad is on
  grey   no car detected yet

The status icons, the alerts pill, the taps and the wake animation are the stock ones.
The version and branch are still under settings, software.

The device keeps no time zone, so the time of day is worked out from the longitude of its
last GPS position. Without a position, or before the clock is set, it says "Welcome back".
"""
import datetime
import json
from enum import Enum

import numpy as np
import raylib_nb as rl

from openpilot.common.time_helpers import system_time_valid
from openpilot.selfdrive.ui.mici.layouts.home import WAKE_TITLE, WAKE_VERSION
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_rules as rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.home import MiciHomeLayoutSP
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.lib.multilang import tr, trn, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached

REFRESH_INTERVAL = 2.0  # seconds between looks at the clock, the car and the last position

LEFT = 16  # where the text starts, in the comma four's 536x240 pixels
GREETING_Y = 6
GREETING_FONT_SIZES = (62, 56, 50)  # the largest that fits
CAR_Y = 80
CAR_FONT_SIZE = 30
CHIP_Y = 128
CHIP_HEIGHT = 46
CHIP_FONT_SIZE = 26
CHIP_TEXT_X = 44
CHIP_PADDING_RIGHT = 18
DOT_X = 24
DOT_RADIUS = 8

WHITE = rl.Color(255, 255, 255, 255)
CAR_COLOR = rl.Color(255, 255, 255, 170)
CHIP_TEXT_COLOR = rl.Color(255, 255, 255, 230)
CHIP_COLOR = rl.Color(255, 255, 255, 28)
GREEN = rl.Color(48, 209, 88, 255)
AMBER = rl.Color(255, 159, 10, 255)
GREY = rl.Color(150, 150, 155, 255)

# warm glow in the two corners on the right: (center x past the right edge, center y, from the bottom edge instead of the top, radius, color, strength)
GLOWS = (
  (-40, -30, False, 330, (255, 94, 58), 120 / 255),
  (20, 10, True, 260, (190, 60, 200), 80 / 255),
)

GOOD_MORNING = tr_noop("Good morning")
GOOD_AFTERNOON = tr_noop("Good afternoon")
GOOD_EVENING = tr_noop("Good evening")
WELCOME_BACK = tr_noop("Welcome back")
NO_CAR = tr_noop("No car detected yet")


class Readiness(Enum):
  READY = "ready"
  ATTENTION = "attention"  # offroad alerts are waiting
  ALWAYS_OFFROAD = "always_offroad"  # sunnypilot will not start with the car
  NO_CAR = "no_car"


DOT_COLORS = {
  Readiness.READY: GREEN,
  Readiness.ATTENTION: AMBER,
  Readiness.ALWAYS_OFFROAD: AMBER,
  Readiness.NO_CAR: GREY,
}


def local_hour(now_utc: datetime.datetime, longitude: float | None) -> float | None:
  """
  The hour of the day where the device is, from the nominal time zone of its longitude.
  Daylight saving and zone borders can put this an hour off, which a greeting can live with.
  """
  if longitude is None or not -180.0 <= longitude <= 180.0:
    return None
  return (now_utc.hour + now_utc.minute / 60 + round(longitude / 15)) % 24


def greeting(hour: float | None) -> str:
  if hour is None:
    return WELCOME_BACK
  if 4 <= hour < 12:
    return GOOD_MORNING
  if 12 <= hour < 17:
    return GOOD_AFTERNOON
  return GOOD_EVENING


def last_longitude(position: str | None) -> float | None:
  """Longitude from the LastGPSPositionFused param, None when there is no usable position."""
  try:
    data = json.loads(position) if position else None
    latitude, longitude = float(data["latitude"]), float(data["longitude"])
  except (TypeError, ValueError, KeyError):
    return None
  if latitude == 0.0 and longitude == 0.0:  # never had a fix
    return None
  return longitude


def readiness(alert_count: int, car_known: bool, always_offroad: bool) -> Readiness:
  if alert_count > 0:
    return Readiness.ATTENTION
  if always_offroad:
    return Readiness.ALWAYS_OFFROAD
  if not car_known:
    return Readiness.NO_CAR
  return Readiness.READY


def always_offroad() -> bool:
  # ui_state only has this after its first read of the params, and home is drawn before that
  return bool(getattr(ui_state, "always_offroad", False))


def readiness_text(state: Readiness, alert_count: int) -> str:
  if state == Readiness.ATTENTION:
    return trn("{n} thing needs a look", "{n} things need a look", alert_count).format(n=alert_count)
  if state == Readiness.ALWAYS_OFFROAD:
    return tr("Always offroad is on")
  if state == Readiness.NO_CAR:
    return tr("Start your car to set up")
  return tr("Ready to drive")


def glow_pixels(width: int, height: int) -> np.ndarray:
  """The background as opaque RGBA: black with a warm glow in the top right and bottom right corners."""
  yy, xx = np.mgrid[:height, :width] + 0.5
  rgb = np.zeros((height, width, 3))
  for dx, dy, from_bottom, radius, color, strength in GLOWS:
    cx, cy = width + dx, (height + dy if from_bottom else dy)
    alpha = (np.clip(1.0 - np.hypot(xx - cx, yy - cy) / radius, 0.0, 1.0) * strength)[..., None]
    rgb = rgb * (1.0 - alpha) + np.array(color, dtype=float) * alpha
  # a little noise before rounding keeps the dark gradient from showing bands
  rgb += np.random.default_rng(0).uniform(-0.5, 0.5, rgb.shape)
  pixels = np.dstack([np.clip(np.rint(rgb), 0, 255), np.full((height, width), 255.0)])
  return np.ascontiguousarray(pixels.astype(np.uint8))


def _faded(color: rl.Color, alpha: float) -> rl.Color:
  return rl.Color(color.r, color.g, color.b, round(color.a * alpha))


class MiciHomeWelcome(MiciHomeLayoutSP):
  def __init__(self):
    super().__init__()
    self._font_greeting = gui_app.font(FontWeight.SEMI_BOLD)
    self._font_car = gui_app.font(FontWeight.ROMAN)
    self._font_chip = gui_app.font(FontWeight.MEDIUM)

    width, height = gui_app.width, gui_app.height
    self._glow = rl.load_texture_from_image(rl.Image(None, width, height, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8))
    rl.update_texture(self._glow, glow_pixels(width, height))

    self._platforms = rules.load_platforms()
    self._last_refresh = float('-inf')
    self._greeting = tr(WELCOME_BACK)
    self._car = tr(NO_CAR)
    self._car_known = False
    self._chip_rect = rl.Rectangle(0, 0, 0, 0)

  def show_event(self):
    super().show_event()
    self._last_refresh = float('-inf')

  def _update_state(self):
    super()._update_state()
    if rl.get_time() - self._last_refresh > REFRESH_INTERVAL:
      self._last_refresh = rl.get_time()
      self._refresh()

  def _refresh(self):
    params = ui_state.params
    hour = None
    if system_time_valid():
      hour = local_hour(datetime.datetime.now(datetime.UTC), last_longitude(params.get("LastGPSPositionFused")))
    self._greeting = tr(greeting(hour))

    CP = ui_state.CP
    self._car_known = rules.car_known(CP)
    if self._car_known:
      self._car = rules.car_name(CP.carFingerprint, CP.brand, self._platforms, params.get("CarPlatformBundle"))
    else:
      self._car = tr(NO_CAR)

  def _alert_count(self) -> int:
    return self._alert_count_callback() if self._alert_count_callback else 0

  def _handle_mouse_release(self, mouse_pos: MousePos):
    # the chip says something needs a look, so a tap on it opens the alerts
    on_chip = rl.check_collision_point_rec(rl.Vector2(mouse_pos.x, mouse_pos.y), self._chip_rect)
    if on_chip and self._alert_count() > 0 and self._on_alerts_click:
      self._on_alerts_click()
    else:
      super()._handle_mouse_release(mouse_pos)

  def _fade_in(self, rect: rl.Rectangle, progress: float):
    # the stock footer fades its icons in by drawing black over them. Here the background is the glow.
    if progress < 1.0:
      source = rl.Rectangle(rect.x - self.rect.x, rect.y - self.rect.y, rect.width, rect.height)
      rl.draw_texture_pro(self._glow, source, rect, rl.Vector2(0, 0), 0.0, rl.Color(255, 255, 255, int(255 * (1.0 - progress))))

  def _render_header(self):
    r = self.rect
    rl.draw_texture_ex(self._glow, rl.Vector2(r.x, r.y), 0.0, 1.0, rl.WHITE)

    # the greeting comes in first, then the car and the status chip, like the stock title and version
    title_progress = self._wake_progress(*WAKE_TITLE[:2])
    title_dy = WAKE_TITLE[2] * (1.0 - title_progress) ** 3
    rest_progress = self._wake_progress(*WAKE_VERSION[:2])
    rest_dy = WAKE_VERSION[2] * (1.0 - rest_progress) ** 3

    x = r.x + LEFT
    room = r.width - 2 * LEFT
    size = next((s for s in GREETING_FONT_SIZES if measure_text_cached(self._font_greeting, self._greeting, s).x <= room), GREETING_FONT_SIZES[-1])
    rl.draw_text_ex(self._font_greeting, self._greeting, rl.Vector2(round(x), round(r.y + GREETING_Y + title_dy)), size, 0, _faded(WHITE, title_progress))

    rl.draw_text_ex(self._font_car, self._car, rl.Vector2(round(x + 2), round(r.y + CAR_Y + rest_dy)), CAR_FONT_SIZE, 0, _faded(CAR_COLOR, rest_progress))

    alert_count = self._alert_count()
    state = readiness(alert_count, self._car_known, always_offroad())
    text = readiness_text(state, alert_count)
    text_size = measure_text_cached(self._font_chip, text, CHIP_FONT_SIZE)
    chip = rl.Rectangle(x, r.y + CHIP_Y + rest_dy, CHIP_TEXT_X + text_size.x + CHIP_PADDING_RIGHT, CHIP_HEIGHT)
    self._chip_rect = chip
    rl.draw_rectangle_rounded(chip, 1.0, 16, _faded(CHIP_COLOR, rest_progress))
    rl.draw_circle_v(rl.Vector2(chip.x + DOT_X, chip.y + chip.height / 2), DOT_RADIUS, _faded(DOT_COLORS[state], rest_progress))
    rl.draw_text_ex(self._font_chip, text, rl.Vector2(round(chip.x + CHIP_TEXT_X), round(chip.y + (chip.height - text_size.y) / 2)),
                    CHIP_FONT_SIZE, 0, _faded(CHIP_TEXT_COLOR, rest_progress))
