"""
Welcome home screen for the comma four.

In place of the sunnypilot wordmark and version, the home screen greets you, names the
car the device last drove, and says in plain words whether anything needs a look:

  green  ready to drive
  amber  something needs a look: offroad alerts, or always offroad is on
  grey   no car detected yet

Behind it is an empty road under the sky as it is outside right now, from the height of the sun
where the device last was, with tonight's moon. If there is a picture of your car, it pulls up on that road.

The status icons, the alerts pill, the taps and the wake animation are the stock ones.
The version and branch are still under settings, software.

The device keeps no time zone, so the time of day is worked out from its last GPS position.
Without a position, or before the clock is set, it says "Welcome back" under an evening sky.
"""
import datetime
from enum import Enum

import numpy as np
import raylib_nb as rl

from openpilot.common.time_helpers import system_time_valid
from openpilot.selfdrive.ui.mici.layouts.home import WAKE_TITLE, WAKE_VERSION
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import car_on_road, my_car_rules as rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.home import MiciHomeLayoutSP
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.still_picture import StillPicture, in_place
from openpilot.selfdrive.ui.onroad.alert_renderer import get_alert
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.sky import last_position, local_hour, moon_phase, sun_height
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.lib.multilang import tr, trn, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.road_scene import DUSK, NIGHT_HOUR, SUNRISE_HOUR, SUNSET_HOUR, Look, RoadScene, look_at

REFRESH_INTERVAL = 2.0  # seconds between looks at the clock, the car and the last position
LONGEST_GREETING = 9.0  # seconds. The first alert about a start that takes too long comes after ten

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

# the road runs off to the right, clear of the text
ROAD_CENTER = 0.82
ROAD_HALF_WIDTH = 0.34
ROAD_TRAVEL = 0.35  # you are parked, so the dashes stay where they are
SHADE = rl.Color(0, 0, 0, 133)  # over the left of the scene, so the text reads at midday too
SHADE_WIDTH = 0.72
FOOTER_HEIGHT = 64  # the bottom of the screen, where the status icons and the alerts pill are

# height of the sun in degrees, and the hour in the scene that looks like it. Below the first it is night, above the last it is day
MORNING_SUN = ((-12.0, 5.0), (2.0, SUNRISE_HOUR), (15.0, 9.0))
EVENING_SUN = ((-12.0, NIGHT_HOUR), (-3.0, 19.5), (2.0, SUNSET_HOUR), (15.0, 16.0))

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


def greeting(hour: float | None) -> str:
  if hour is None:
    return WELCOME_BACK
  if 4 <= hour < 12:
    return GOOD_MORNING
  if 12 <= hour < 17:
    return GOOD_AFTERNOON
  return GOOD_EVENING


def sky_look(now_utc: datetime.datetime | None, position: tuple[float, float] | None) -> Look:
  """The sky outside right now. An evening sky when the time or the place is not known."""
  if now_utc is None or position is None:
    return DUSK
  height, climbing = sun_height(now_utc, *position)
  heights, hours = zip(*(MORNING_SUN if climbing else EVENING_SUN), strict=True)
  return look_at(float(np.interp(height, heights, hours)))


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


def _faded(color: rl.Color, alpha: float) -> rl.Color:
  return rl.Color(color.r, color.g, color.b, round(color.a * alpha))


class MiciHomeWelcome(MiciHomeLayoutSP):
  def __init__(self):
    super().__init__()
    self._font_greeting = gui_app.font(FontWeight.SEMI_BOLD)
    self._font_car = gui_app.font(FontWeight.ROMAN)
    self._font_chip = gui_app.font(FontWeight.MEDIUM)

    self._empty_road = RoadScene(gui_app.width, gui_app.height, ROAD_CENTER, ROAD_HALF_WIDTH)
    self._car_road = RoadScene(gui_app.width, gui_app.height, car_on_road.ROAD_CENTER, car_on_road.ROAD_HALF_WIDTH)
    self._car_picture = car_on_road.CarOnRoad()
    self._look = DUSK
    self._moon_phase: float | None = None
    self._road_picture, self._parked_picture = StillPicture(), StillPicture()  # without the car, for while it drives, and with it
    self._footer: rl.Texture | None = None  # the scene behind the status icons, while they fade in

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
    now = datetime.datetime.now(datetime.UTC) if system_time_valid() else None
    position = last_position(params.get("LastGPSPositionFused"))
    self._greeting = tr(greeting(local_hour(now, position[1]) if now and position else None))
    self._look = sky_look(now, position)
    self._moon_phase = round(moon_phase(now), 3) if now and ui_state.season_scenes else None  # a new picture every 40 minutes is enough

    CP = ui_state.CP
    self._car_known = rules.car_known(CP)
    if self._car_known:
      self._car = rules.car_name(CP.carFingerprint, CP.brand, self._platforms, params.get("CarPlatformBundle"))
    else:
      self._car = tr(NO_CAR)
    self._car_picture.set_car(CP.carFingerprint if self._car_known and ui_state.car_on_road else "")

  def play_wake_animation(self):
    super().play_wake_animation()
    self._car_picture.arrive()

  def _greeting_plays(self) -> bool:
    """The words and icons come in and your car pulls up, until it is off the brakes."""
    return self._wake_pending or self._wake_start is not None or not self._car_picture.settled(rl.get_time())

  def keeps_the_screen(self, since: float) -> bool:
    """
    Whether the driving screen waits for the greeting to end. since is how many seconds ago the car was turned on.
    It never waits while the car moves, once sunnypilot is on, or when there is an alert to show.
    """
    if since > LONGEST_GREETING or abs(self.rect.x) >= self.rect.width / 2:
      return False
    moving = ui_state.received_since_started("carState") and not ui_state.sm["carState"].standstill
    if moving or ui_state.engaged or get_alert(ui_state.sm) is not None:
      return False
    return self._greeting_plays()

  def _alert_count(self) -> int:
    return self._alert_count_callback() if self._alert_count_callback else 0

  def _handle_mouse_release(self, mouse_pos: MousePos):
    # the chip says something needs a look, so a tap on it opens the alerts.
    # a long press belongs to the home screen underneath (it switches experimental mode), so it opens nothing here either
    on_chip = rl.check_collision_point_rec(rl.Vector2(mouse_pos.x, mouse_pos.y), self._chip_rect)
    if on_chip and not self._did_long_press and self._alert_count() > 0 and self._on_alerts_click:
      self._on_alerts_click()
    else:
      super()._handle_mouse_release(mouse_pos)

  def _save_footer(self):
    """Keep a picture of the scene where the status icons go, before they are drawn over it."""
    rl.cpu.target_raylib()
    screen = rl.cpu.screen()  # rows from the bottom up, at the screen's own resolution
    rows = round(FOOTER_HEIGHT * screen.shape[0] / gui_app.height)
    pixels = np.ascontiguousarray(screen[:rows][::-1])
    if self._footer is None:
      image = rl.Image(None, pixels.shape[1], rows, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8)
      self._footer = rl.load_texture_from_image(image)
    rl.update_texture(self._footer, pixels)

  def _fade_in(self, rect: rl.Rectangle, progress: float):
    # the stock footer fades its icons in by drawing the black background over them. Here the background is the scene.
    if progress >= 1.0 or self._footer is None:
      return
    k = self._footer.width / gui_app.width  # the picture is of the screen, so home may have slid since but the icons are where they are
    source = rl.Rectangle(rect.x * k, (rect.y - (gui_app.height - FOOTER_HEIGHT)) * k, rect.width * k, rect.height * k)
    rl.draw_texture_pro(self._footer, source, rect, rl.Vector2(0, 0), 0.0, rl.Color(255, 255, 255, int(255 * (1.0 - progress))))

  def _render_scene(self):
    r, now, look, car = self.rect, rl.get_time(), self._look, self._car_picture
    scene = self._car_road if car.shown else self._empty_road

    def road(steady: float | None = None):
      scene.draw(look, now, ROAD_TRAVEL, moon=True, phase=self._moon_phase, steady=steady)

    def car_and_shade():
      car.draw(scene, look, now)
      rl.draw_rectangle_gradient_h(0, 0, int(r.width * SHADE_WIDTH), int(r.height), SHADE, rl.BLANK)

    def everything(steady: float | None = None):
      road(steady)
      car_and_shade()

    if in_place(r):
      shows = (scene, look, self._moon_phase, car.name)
      if car.settled(now):
        self._parked_picture.draw(shows, everything, scene.stars, scene.star_strengths(look, now))
      else:
        self._road_picture.draw(shows, road, scene.stars, scene.star_strengths(look, now))
        car_and_shade()
      return

    # home slides sideways when the driving screen comes in, and the scene slides with it
    rl.rl_push_matrix()
    rl.rl_translatef(r.x, r.y, 0)
    everything()
    rl.rl_pop_matrix()

  def _render_header(self):
    r = self.rect
    self._render_scene()
    if self._wake_start is not None:
      self._save_footer()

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
