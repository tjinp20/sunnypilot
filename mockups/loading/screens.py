"""
Loading screen directions for the comma four, shown while openpilot starts. The sunrise was picked and is the real one,
from openpilot/system/ui/sunnypilot/widgets/sunrise_spinner.py. The other two are only mockups.

Each one takes the same input as the stock spinner: a number from 0 to 100, or a message such as "finishing update".
They are drawn from plain shapes, with no video or picture files, and with few draw calls, because the comma is
busy compiling while this screen is up.
"""
import math
import random

import raylib_nb as rl

from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.sunrise_spinner import ORANGE, WHITE, SunriseSpinner, color, fill, mix, smooth
from openpilot.system.ui.text import wrap_text
from openpilot.system.ui.widgets import Widget

PURPLE = (120, 44, 150)
RED = (255, 48, 48)
BLUE = (70, 120, 255)

MESSAGE_SIZE = 40


class LoadingScreen(Widget):
  """Same interface as the stock Spinner, with the progress eased so that jumps in it look like motion."""

  def __init__(self):
    super().__init__()
    self._target = 0.0
    self._shown = 0.0
    self._time = 0.0
    self._message = ""

  def set_text(self, text: str) -> None:
    if text.isdigit():
      self._target = max(0, min(100, int(text))) / 100
      self._message = ""
    else:
      self._message = text

  def _render(self, rect: rl.Rectangle):
    dt = min(rl.get_frame_time(), 0.1)
    self._time += dt
    self._shown += (self._target - self._shown) * (1 - math.exp(-5 * dt))
    self._draw(rect.width, rect.height, self._shown, self._time)
    if self._message:
      self._draw_message(rect.width, rect.height)

  def _draw(self, w, h, p, t):
    raise NotImplementedError

  def _draw_message(self, w, h):
    rl.draw_rectangle(0, 0, int(w), int(h), color((0, 0, 0), 0.62))
    lines = wrap_text(self._message, MESSAGE_SIZE, w - 60)
    top = (h - len(lines) * (MESSAGE_SIZE + 4)) / 2
    for i, line in enumerate(lines):
      self._text(line, w / 2, top + i * (MESSAGE_SIZE + 4), MESSAGE_SIZE, FontWeight.MEDIUM, color(WHITE, 0.92), center=True)

  @staticmethod
  def _text(text, x, y, size, weight, tint, center=False):
    font = gui_app.font(weight)
    width = measure_text_cached(font, text, size).x
    rl.draw_text_ex(font, text, rl.Vector2(x - width / 2 if center else x, y), size, 0, tint)
    return width


class Gauge(LoadingScreen):
  """A dial that sweeps up and back when the screen appears, the way a car's gauges do, then fills as loading goes on."""

  TICKS = 57
  START, END = 198.0, 342.0  # degrees, clockwise from the right
  SWEEP_SECONDS = 1.1

  def _draw(self, w, h, p, t):
    rl.clear_background(rl.BLACK)
    cx, cy, radius = w / 2, h * 1.10, h * 0.98
    sweep = math.sin(math.pi * min(1.0, t / self.SWEEP_SECONDS)) if t < self.SWEEP_SECONDS else 0.0
    level = max(p, smooth(sweep))
    tip = self._tone(level)

    rl.draw_circle_gradient(rl.Vector2(cx, cy), radius * 1.02, color(tip, 0.05 + 0.20 * level), color(tip, 0.0))
    for i in range(self.TICKS):
      at = i / (self.TICKS - 1)
      angle = math.radians(self.START + (self.END - self.START) * at)
      dx, dy = math.cos(angle), math.sin(angle)
      major = i % 7 == 0
      lit = max(0.0, min(1.0, (level - at) * (self.TICKS - 1) + 1)) if level > 0.002 else 0.0
      shine = max(0.0, 1 - abs(((t * 0.55) % 1.35) - at) * 9) * lit  # a glint that keeps moving, so it never looks frozen
      inner = radius * (0.845 if major else 0.885)
      tint = mix(mix((46, 46, 52), self._tone(at), lit), WHITE, shine * 0.75)
      rl.draw_line_ex(rl.Vector2(cx + dx * inner, cy + dy * inner), rl.Vector2(cx + dx * radius * 0.975, cy + dy * radius * 0.975),
                      5.0 if major else 3.2, color(tint))

    # needle: a short bright marker riding the edge
    angle = math.radians(self.START + (self.END - self.START) * level)
    dx, dy = math.cos(angle), math.sin(angle)
    rl.draw_circle_gradient(rl.Vector2(cx + dx * radius * 0.92, cy + dy * radius * 0.92), 30, color(tip, 0.75), color(tip, 0))
    rl.draw_line_ex(rl.Vector2(cx + dx * radius * 0.77, cy + dy * radius * 0.77), rl.Vector2(cx + dx * radius, cy + dy * radius), 6, color(WHITE))

    number = str(round(p * 100))
    size = 104
    width = measure_text_cached(gui_app.font(FontWeight.DISPLAY), number, size).x
    self._text(number, cx - width / 2, h * 0.40, size, FontWeight.DISPLAY, color(WHITE, 0.95))
    self._text("starting up" if p < 0.985 else "almost there", cx, h * 0.83, 28, FontWeight.MEDIUM, color(WHITE, 0.55), center=True)

  @staticmethod
  def _tone(at):
    return mix(BLUE, (190, 60, 220), at * 2) if at < 0.5 else mix((190, 60, 220), ORANGE, at * 2 - 1)


class LightTrails(LoadingScreen):
  """A long exposure of a road at night. More headlight and tail light trails join in as loading goes on."""

  TRAILS = 16
  POINTS = 30

  def __init__(self):
    super().__init__()
    rng = random.Random(11)
    self._trails = []
    for i in range(self.TRAILS):
      coming = i % 2 == 0  # headlights on the left, tail lights on the right
      lane = 0.16 + 0.84 * rng.random()
      self._trails.append((coming, lane, rng.random(), 0.22 + 0.25 * rng.random(), 0.7 + 0.6 * rng.random(), rng.random() * 0.05))

  def _draw(self, w, h, p, t):
    rl.clear_background(color((3, 3, 8)))
    vx, vy = w * 0.70, h * 0.27
    rl.draw_circle_gradient(rl.Vector2(vx, vy), h * 1.15, color(mix(PURPLE, ORANGE, p), 0.16 + 0.26 * p), color(PURPLE, 0))

    joined = 2 + p * (self.TRAILS - 2)
    for i, (coming, lane, offset, speed, thick, lift) in enumerate(self._trails):
      strength = max(0.0, min(1.0, joined - i))
      if strength <= 0:
        continue
      side = -1 if coming else 1
      tint = (255, 226, 178) if coming else RED
      head = (offset + t * speed) % 1.0
      if not coming:
        head = 1.0 - head  # drives away
      last = None
      for j in range(self.POINTS + 1):
        s = j / self.POINTS
        near = s ** 2.1
        x = vx + side * near * lane * w * (1.05 if coming else 0.62) - near * w * 0.10 + math.sin(s * 3.0) * 14 * (1 - s)
        y = vy + near * h * (0.98 - lift * 6 + (1 - lane) * 0.10)
        wide = 0.5 + near * 3.6 * thick
        behind = (head - s) if coming else (s - head)
        light = max(0.0, 1 - behind * 1.9) if behind >= 0 else max(0.0, 1 + behind * 14)
        bright = (0.10 + 0.90 * light) * strength * min(1.0, 0.25 + s * 1.6)
        # across the trail: far edges for the glow, near edges for the core
        glow = (rl.Vector2(x - wide * 2.8, y), rl.Vector2(x + wide * 2.8, y))
        core = (rl.Vector2(x - wide, y), rl.Vector2(x + wide, y))
        if last is not None:
          fill([last[0][0], last[0][1], glow[1], glow[0]], color(tint, bright * 0.15))
          fill([last[1][0], last[1][1], core[1], core[0]], color(mix(tint, WHITE, light * 0.35), bright * 0.85))
        last = (glow, core)

    number = str(round(p * 100))
    width = self._text(number, 26, 14, 88, FontWeight.DISPLAY, color(WHITE, 0.95))
    self._text("%", 26 + width + 6, 24, 38, FontWeight.MEDIUM, color(WHITE, 0.55))


SCREENS = {"sunrise": SunriseSpinner, "gauge": Gauge, "trails": LightTrails}
