"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Your car from behind, for the comma four's home screen and the drawn road: a white 2023 CR-V Hybrid and a white 2021 Corolla Nightshade.

The pictures are worked out here instead of loaded, so there is no image file that can go missing. The proportions and the parts are those
of the real cars, seen straight from behind. Where they have a badge or letters there is a small mark without a name. Shapes are in meters:
x from the middle of the car, y up from the road. Almost everything is mirrored.
"""
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

RGB = tuple[int, int, int]
Points = list[tuple[float, float]]

WIDE, TALL = 2.5, 2.0  # meters in the picture
BELOW = 0.08  # of those are below the road's surface

BODY, BODY_TOP = (204, 208, 217), (250, 251, 253)  # white, with the shade low on the car
SHADE, SEAM, SHINE = (134, 141, 158), (118, 124, 138), (255, 255, 255)
BLACK, GLASS, GLASS_TOP = (9, 9, 12), (14, 17, 24), (52, 62, 78)
TRIM, TRIM_TOP, RUBBER = (20, 21, 25), (44, 46, 52), (26, 27, 31)  # black plastic and tires, which are never quite black
RED, RED_TOP, LENS, REFLECTOR = (214, 22, 30), (232, 34, 38), (46, 8, 14), (176, 22, 30)
CLEAR, CHROME, PLATE = (168, 170, 180), (196, 200, 208), (226, 228, 232)


def _blur(mask: np.ndarray, sigma: float) -> np.ndarray:
  reach = max(1, round(3 * sigma))
  kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
  kernel /= kernel.sum()
  for axis in (0, 1):
    padded = np.pad(mask, [(reach, reach) if i == axis else (0, 0) for i in (0, 1)])
    total = np.zeros_like(mask)
    for i, weight in enumerate(kernel):
      total += weight * (padded[i:i + mask.shape[0]] if axis == 0 else padded[:, i:i + mask.shape[1]])
    mask = total
  return mask


class Pen:
  """Paints shapes on a transparent picture."""

  def __init__(self, scale: int):
    self.scale = scale  # pixels per meter
    self.h, self.w = round(TALL * scale), round(WIDE * scale)
    self._rgb = np.zeros((self.h, self.w, 3), np.float32)
    self._alpha = np.zeros((self.h, self.w), np.float32)

  def shape(self, half: Points, tint: RGB, soft: float = 0.02, both: bool = True, shade: RGB | None = None) -> None:
    """half is the right side. both joins it with its mirror image to one shape, otherwise it is drawn once on each side. soft rounds the corners."""
    mirror = [(-x, y) for x, y in half]
    for points in ([half + mirror[::-1]] if both else [half, mirror]):
      self.single(points, tint, soft, shade)

  def single(self, points: Points, tint: RGB, soft: float = 0.02, shade: RGB | None = None) -> None:
    """A shape that is only there once. shade is the color at its top."""
    xs, ys = (np.array(values, np.float32) for values in zip(*points, strict=True))
    px, py = (WIDE / 2 + xs) * self.scale, (TALL - BELOW - ys) * self.scale
    area, cols, rows = self._area(px, py, 3 + round(3 * soft * self.scale))

    inside = np.zeros((len(rows), len(cols)), bool)
    for x1, y1, x2, y2 in zip(px, py, np.roll(px, -1), np.roll(py, -1), strict=True):
      if y1 != y2:
        crossed = (rows >= min(y1, y2)) & (rows < max(y1, y2))
        inside[crossed] ^= cols > (x1 + (rows[crossed] - y1) * (x2 - x1) / (y2 - y1))[:, None]
    mask = inside.astype(np.float32)
    if soft * self.scale > 0.4:
      mask = np.clip((_blur(mask, soft * self.scale) - 0.46) * 12, 0, 1)

    up = np.clip(((TALL - BELOW - rows / self.scale) - ys.min()) / max(1e-3, ys.max() - ys.min()), 0, 1)[:, None, None]
    paint = np.array(tint, np.float32) + (np.array(shade or tint, np.float32) - np.array(tint, np.float32)) * up  # lighter towards the top
    self._rgb[area] += (paint - self._rgb[area]) * mask[..., None]  # already multiplied by alpha, so edges do not turn dark
    self._alpha[area] += (1 - self._alpha[area]) * mask

  def light(self, x: float, y: float, wide: float, tall: float, tint: RGB, strength: float) -> None:
    """Light or shade that fades out from the middle, on both sides and only on what is painted already. This is what makes a surface look round."""
    for side in ((-1, 1) if x else (1,)):
      px, py = (WIDE / 2 + side * x) * self.scale, (TALL - BELOW - y) * self.scale
      rx, ry = wide * self.scale, tall * self.scale
      area, cols, rows = self._area(np.array([px - rx, px + rx]), np.array([py - ry, py + ry]), 0)
      near = np.clip(1 - ((cols - px) / rx) ** 2 - (((rows - py) / ry) ** 2)[:, None], 0, 1)
      self._over(area, tint, strength * near * near)

  def line(self, points: Points, tint: RGB, width: float, strength: float = 1.0, both: bool = True) -> None:
    """A seam, a crease or a wiper: only on what is painted already."""
    for side in ((-1, 1) if both else (1,)):
      xs, ys = (np.array(values, np.float32) for values in zip(*points, strict=True))
      px, py = (WIDE / 2 + side * xs) * self.scale, (TALL - BELOW - ys) * self.scale
      half = width / 2 * self.scale
      area, cols, rows = self._area(px, py, 2 + round(half))
      away = np.full((len(rows), len(cols)), np.inf, np.float32)
      for x1, y1, x2, y2 in zip(px, py, px[1:], py[1:], strict=False):
        dx, dy = x2 - x1, y2 - y1
        along = np.clip(((cols - x1) * dx + ((rows - y1) * dy)[:, None]) / max(1e-6, dx * dx + dy * dy), 0, 1)
        away = np.minimum(away, np.hypot(cols - x1 - along * dx, rows[:, None] - y1 - along * dy))
      self._over(area, tint, strength * np.clip(half - away + 0.5, 0, 1) * min(1.0, 2 * half))

  def _area(self, px: np.ndarray, py: np.ndarray, margin: int) -> tuple[tuple[slice, slice], np.ndarray, np.ndarray]:
    left, right = max(0, int(px.min()) - margin), min(self.w, int(px.max()) + margin)
    top, bottom = max(0, int(py.min()) - margin), min(self.h, int(py.max()) + margin)
    return (slice(top, bottom), slice(left, right)), np.arange(left, right) + 0.5, np.arange(top, bottom) + 0.5

  def _over(self, area: tuple[slice, slice], tint: RGB, mask: np.ndarray) -> None:
    there = self._alpha[area][..., None]
    self._rgb[area] += (np.array(tint, np.float32) * there - self._rgb[area]) * mask[..., None]

  def pixels(self) -> np.ndarray:
    """The picture as floats with the color multiplied by alpha, so it can be made smaller by averaging."""
    return np.dstack([self._rgb, self._alpha])


def paint_crv(p: Pen) -> None:
  """The 2023 CR-V Hybrid: tall and upright, tail lights that climb beside the rear window, black cladding, and gray below."""
  p.shape([(0.64, 0.34), (0.635, 0.03), (0.66, 0.0), (0.88, 0.0), (0.91, 0.04), (0.925, 0.36)], RUBBER, 0.015, both=False, shade=BLACK)  # tires
  p.shape([(0.0, 0.24), (0.36, 0.24), (0.31, 0.15), (0.0, 0.15)], BLACK, 0.02)  # what is below it
  p.shape([(0.70, 1.195), (0.70, 1.285), (0.815, 1.285), (0.850, 1.262), (0.852, 1.212), (0.825, 1.190)], TRIM, 0.012, both=False, shade=TRIM_TOP)  # mirrors
  p.shape([(0.425, 1.57), (0.445, 1.622), (0.468, 1.640), (0.525, 1.640), (0.527, 1.622), (0.492, 1.612), (0.480, 1.57)],
          TRIM, 0.005, both=False, shade=TRIM_TOP)  # roof rails
  p.shape([(0.0, 1.69), (0.008, 1.68), (0.028, 1.60), (0.0, 1.59)], BODY, 0.004, shade=BODY_TOP)  # antenna
  p.shape([(0.0, 1.612), (0.30, 1.607), (0.47, 1.588), (0.575, 1.548), (0.645, 1.45), (0.70, 1.36), (0.775, 1.23), (0.84, 1.145), (0.89, 1.08),
           (0.90, 0.95), (0.925, 0.86), (0.94, 0.74), (0.942, 0.56), (0.935, 0.38), (0.90, 0.24), (0.80, 0.20), (0.0, 0.20)],
          BODY, 0.014, shade=BODY_TOP)
  p.light(0.98, 0.70, 0.34, 0.62, SHADE, 0.55)  # it turns away from you at the sides
  p.light(0.0, 0.925, 0.86, 0.085, SHADE, 0.42)  # the tailgate leans in below the glass
  p.light(0.0, 0.70, 0.74, 0.075, SHINE, 0.75)
  p.light(0.0, 0.575, 0.86, 0.10, SHADE, 0.34)
  p.line([(0.73, 0.94), (0.715, 0.80), (0.69, 0.62), (0.675, 0.49)], SEAM, 0.012, 0.75)  # the seam around the tailgate
  p.line([(0.0, 1.012), (0.40, 1.012)], SEAM, 0.012, 0.55)

  p.shape([(0.0, 0.50), (0.76, 0.50), (0.80, 0.475), (0.885, 0.455), (0.905, 0.56), (0.945, 0.60), (0.95, 0.30), (0.90, 0.19), (0.0, 0.20)],
          TRIM, 0.012, shade=TRIM_TOP)  # cladding
  p.shape([(0.0, 0.415), (0.75, 0.415), (0.795, 0.32), (0.78, 0.205), (0.52, 0.19), (0.43, 0.30), (0.0, 0.30)], (92, 95, 102), 0.008, shade=(136, 140, 148))
  p.shape([(0.0, 0.298), (0.42, 0.298), (0.47, 0.215), (0.0, 0.205)], TRIM, 0.008)
  p.shape([(0.515, 0.282), (0.785, 0.288), (0.768, 0.202), (0.55, 0.196)], CHROME, 0.012, both=False)  # exhausts
  p.shape([(0.538, 0.266), (0.764, 0.270), (0.752, 0.216), (0.563, 0.212)], BLACK, 0.010, both=False)
  p.shape([(0.51, 0.472), (0.735, 0.472), (0.735, 0.444), (0.51, 0.444)], REFLECTOR, 0.004, both=False)

  p.shape([(0.0, 1.562), (0.46, 1.562), (0.575, 1.532), (0.645, 1.435), (0.70, 1.28), (0.735, 1.145), (0.0, 1.138)], BLACK, 0.012)  # glass and spoiler
  p.shape([(0.0, 1.490), (0.49, 1.486), (0.52, 1.455), (0.565, 1.255), (0.53, 1.195), (0.30, 1.170), (0.0, 1.165)], GLASS, 0.022, shade=(92, 106, 126))
  p.shape([(0.20, 1.165), (0.20, 1.33), (0.225, 1.345), (0.25, 1.43), (0.40, 1.43), (0.425, 1.345), (0.45, 1.33), (0.45, 1.165)],
          (12, 14, 20), 0.02, both=False, shade=(34, 40, 52))  # the seats
  p.light(0.0, 1.545, 0.52, 0.03, (120, 128, 142), 0.6)  # light on the spoiler
  p.shape([(0.0, 1.552), (0.19, 1.552), (0.165, 1.532), (0.0, 1.532)], (128, 16, 24), 0.004)  # third brake light
  p.line([(0.02, 1.196), (-0.16, 1.212), (-0.38, 1.200)], BLACK, 0.026, both=False)  # wiper

  p.shape([(0.365, 1.022), (0.73, 1.050), (0.725, 1.15), (0.80, 1.165), (0.885, 1.092), (0.897, 0.940), (0.735, 0.936), (0.505, 0.942)],
          LENS, 0.006, both=False, shade=(20, 8, 12))
  p.shape([(0.752, 1.012), (0.822, 1.012), (0.838, 1.088), (0.765, 1.118)], (112, 104, 110), 0.008, both=False, shade=CLEAR)  # turn signals
  p.shape([(0.405, 1.012), (0.535, 1.020), (0.520, 0.990), (0.445, 0.990)], CLEAR, 0.004, both=False)  # reversing lights
  p.shape([(0.0, 1.125), (0.052, 1.125), (0.046, 1.045), (0.0, 1.045)], CHROME, 0.012)  # badge
  p.shape([(0.0, 1.110), (0.034, 1.110), (0.030, 1.060), (0.0, 1.060)], BODY, 0.008)
  p.single([(-0.67, 0.745), (-0.50, 0.745), (-0.50, 0.720), (-0.67, 0.720)], (168, 173, 184), 0.003)  # letters
  p.single([(0.51, 0.733), (0.66, 0.733), (0.66, 0.713), (0.51, 0.713)], (168, 173, 184), 0.003)
  p.shape([(0.0, 0.925), (0.172, 0.925), (0.172, 0.755), (0.0, 0.755)], (92, 96, 106), 0.010)  # plate
  p.shape([(0.0, 0.912), (0.153, 0.912), (0.153, 0.768), (0.0, 0.768)], PLATE, 0.006)
  p.shape([(0.0, 0.866), (0.112, 0.866), (0.112, 0.812), (0.0, 0.812)], (120, 128, 150), 0.004)


def light_crv(p: Pen) -> None:
  p.shape([(0.638, 1.435), (0.664, 1.425), (0.725, 1.315), (0.795, 1.205), (0.878, 1.108), (0.80, 1.122), (0.742, 1.150), (0.712, 1.235), (0.660, 1.365)],
          RED, 0.005, both=False, shade=RED_TOP)  # up beside the window
  p.shape([(0.745, 0.948), (0.889, 0.950), (0.876, 1.092), (0.846, 1.104), (0.832, 1.004), (0.745, 1.000)], RED, 0.006, both=False, shade=RED_TOP)
  p.shape([(0.522, 0.952), (0.727, 0.948), (0.727, 1.036), (0.655, 1.030), (0.640, 0.992), (0.553, 0.990)], RED, 0.006, both=False, shade=RED_TOP)


def paint_corolla(p: Pen) -> None:
  """The 2021 Corolla sedan in Nightshade trim: low and wide, with everything black that is chrome or white on the others: the lip on the
  trunk, the badges, the antenna, the mirrors and the whole lower bumper. Two exhausts, both on the right."""
  p.shape([(0.63, 0.30), (0.625, 0.03), (0.65, 0.0), (0.85, 0.0), (0.88, 0.04), (0.89, 0.30)], RUBBER, 0.015, both=False, shade=BLACK)  # tires
  p.shape([(0.0, 0.24), (0.50, 0.24), (0.44, 0.145), (0.0, 0.145)], BLACK, 0.02)
  p.shape([(0.63, 1.040), (0.63, 1.112), (0.755, 1.118), (0.800, 1.096), (0.806, 1.052), (0.780, 1.030)], TRIM, 0.012, both=False, shade=TRIM_TOP)  # mirrors
  p.shape([(0.0, 1.492), (0.009, 1.480), (0.032, 1.405), (0.0, 1.400)], BLACK, 0.004)  # antenna
  p.shape([(0.0, 1.425), (0.25, 1.418), (0.414, 1.398), (0.50, 1.355), (0.584, 1.265), (0.669, 1.135), (0.715, 1.040), (0.775, 0.940), (0.815, 0.836),
           (0.850, 0.737), (0.885, 0.637), (0.892, 0.500), (0.882, 0.184), (0.70, 0.176), (0.0, 0.180)],
          BODY, 0.014, shade=BODY_TOP)
  p.light(0.95, 0.50, 0.36, 0.62, SHADE, 0.55)  # it turns away from you at the sides
  p.light(0.0, 1.020, 0.70, 0.045, SHINE, 0.9)  # the top of the trunk
  p.light(0.0, 0.930, 0.62, 0.040, SHADE, 0.40)  # in the shadow of the lip
  p.light(0.0, 0.535, 0.72, 0.045, SHADE, 0.75)  # the trunk ends above the bumper
  p.light(0.0, 0.468, 0.80, 0.050, SHINE, 0.9)
  p.light(0.74, 0.66, 0.26, 0.10, SHINE, 0.45)  # the hips
  p.shape([(0.0, 0.775), (0.285, 0.775), (0.395, 0.580), (0.0, 0.575)], (206, 210, 219), 0.012, shade=(228, 231, 238))  # around the plate
  p.line([(0.626, 0.760), (0.605, 0.665), (0.565, 0.590), (0.41, 0.553), (0.0, 0.548)], SEAM, 0.012, 0.85)  # the seam around the trunk
  p.line([(0.42, 1.392), (0.505, 1.325)], SEAM, 0.012, 0.6)  # along the roof
  p.line([(0.690, 0.478), (0.768, 0.440), (0.792, 0.185)], SHADE, 0.014, 0.55)  # the corners of the bumper

  p.shape([(0.0, 0.392), (0.585, 0.392), (0.640, 0.345), (0.712, 0.178), (0.0, 0.180)], TRIM, 0.010, shade=(34, 36, 41))  # the lower bumper
  p.line([(0.0, 0.388), (0.585, 0.388), (0.638, 0.343)], (92, 96, 106), 0.010, 0.8)
  for row in range(4):  # honeycomb
    for i in range(16):
      p.light((i + 0.5 * (row % 2) + 0.35) * 0.0385, 0.366 - 0.026 * row, 0.016, 0.012, BLACK, 0.9)
  p.line([(0.0, 0.272), (0.655, 0.272)], (62, 65, 72), 0.010, 0.8)
  for x in (0.10, 0.25, 0.40):
    p.line([(x, 0.255), (x + 0.012, 0.185)], (54, 57, 64), 0.014, 0.8)
  for x in (0.553, 0.632):  # exhausts
    ring = [(x + 0.039 * np.cos(a), 0.186 + 0.039 * np.sin(a)) for a in np.linspace(0, 2 * np.pi, 20, endpoint=False)]
    p.single(ring, (150, 154, 162), 0.004, shade=(224, 227, 232))
    p.single([(x + (px - x) * 0.68, 0.186 + (py - 0.186) * 0.68) for px, py in ring], BLACK, 0.003)
  p.shape([(0.803, 0.425), (0.822, 0.425), (0.834, 0.245), (0.818, 0.240)], REFLECTOR, 0.003, both=False)

  p.shape([(0.0, 1.330), (0.47, 1.320), (0.520, 1.288), (0.600, 1.180), (0.668, 1.072), (0.0, 1.058)], BLACK, 0.012)  # glass
  p.shape([(0.0, 1.300), (0.430, 1.292), (0.470, 1.262), (0.540, 1.125), (0.510, 1.092), (0.0, 1.082)], GLASS, 0.020, shade=(96, 110, 130))
  p.shape([(0.235, 1.085), (0.235, 1.185), (0.255, 1.255), (0.40, 1.258), (0.425, 1.185), (0.43, 1.085)],
          (12, 14, 20), 0.02, both=False, shade=(34, 40, 52))  # the seats
  p.shape([(0.0, 1.104), (0.10, 1.104), (0.10, 1.086), (0.0, 1.086)], (104, 16, 22), 0.003)  # third brake light
  p.shape([(0.0, 1.002), (0.55, 0.996), (0.612, 0.982), (0.560, 0.968), (0.0, 0.974)], BLACK, 0.004, shade=(48, 50, 56))  # the lip

  p.shape([(0.0, 0.862), (0.42, 0.864), (0.617, 0.912), (0.770, 0.920), (0.806, 0.838), (0.780, 0.782), (0.635, 0.760), (0.513, 0.774),
           (0.40, 0.838), (0.0, 0.838)], LENS, 0.006, shade=(16, 8, 11))  # the lights and the bar between them
  p.shape([(0.0, 0.862), (0.42, 0.863), (0.42, 0.838), (0.0, 0.838)], BLACK, 0.003)
  p.shape([(0.480, 0.828), (0.628, 0.836), (0.628, 0.776), (0.530, 0.786)], (134, 136, 146), 0.006, both=False, shade=CLEAR)  # reversing lights
  p.shape([(0.648, 0.836), (0.780, 0.836), (0.762, 0.792), (0.648, 0.778)], (122, 112, 112), 0.006, both=False, shade=(174, 166, 166))  # turn signals
  badge = [(0.056 * np.cos(a), 0.918 + 0.038 * np.sin(a)) for a in np.linspace(0, 2 * np.pi, 24, endpoint=False)]
  p.single(badge, BLACK, 0.003)
  p.single([(x * 0.62, 0.918 + (y - 0.918) * 0.58) for x, y in badge], (206, 210, 219), 0.003)
  p.single([(-0.575, 0.700), (-0.40, 0.700), (-0.40, 0.676), (-0.575, 0.676)], (44, 46, 52), 0.003)  # letters
  p.single([(0.44, 0.704), (0.51, 0.704), (0.51, 0.676), (0.44, 0.676)], (44, 46, 52), 0.003)
  p.shape([(0.0, 0.752), (0.166, 0.752), (0.166, 0.596), (0.0, 0.596)], (92, 96, 106), 0.008)  # plate
  p.shape([(0.0, 0.744), (0.153, 0.744), (0.153, 0.604), (0.0, 0.604)], PLATE, 0.006)
  p.shape([(0.0, 0.700), (0.112, 0.700), (0.112, 0.648), (0.0, 0.648)], (120, 128, 150), 0.004)


def light_corolla(p: Pen) -> None:
  p.shape([(0.405, 0.850), (0.52, 0.878), (0.622, 0.902), (0.762, 0.911), (0.796, 0.842), (0.640, 0.838), (0.500, 0.832)],
          RED, 0.005, both=False, shade=RED_TOP)
  p.shape([(0.770, 0.850), (0.800, 0.842), (0.777, 0.790), (0.756, 0.788)], RED, 0.004, both=False)


@dataclass(frozen=True)
class CarPicture:
  body: Callable[[Pen], None]
  lights: Callable[[Pen], None]
  lamp: tuple[float, float]  # where the tail lights glow, in meters
  signal: tuple[float, float] = (0.75, 0.80)  # where the turn signals blink
  third: tuple[float, float] = (0.24, 1.32)  # the brake light in the middle: half of its width and how high it is


CAR_PICTURES = {
  "HONDA_CRV_6G": CarPicture(paint_crv, light_crv, (0.80, 1.03), (0.795, 1.06), (0.18, 1.542)),
  "TOYOTA_COROLLA_TSS2": CarPicture(paint_corolla, light_corolla, (0.66, 0.86), (0.71, 0.808), (0.10, 1.095)),
}


def _smaller(pixels: np.ndarray, by: int) -> np.ndarray:
  h, w = pixels.shape[0] // by, pixels.shape[1] // by
  return pixels[:h * by, :w * by].reshape(h, by, w, by, 4).mean(axis=(1, 3))


def _rgba(pixels: np.ndarray) -> np.ndarray:
  alpha = pixels[..., 3:]
  return np.ascontiguousarray(np.rint(np.dstack([pixels[..., :3] / np.maximum(alpha, 1e-3), 255 * alpha])).clip(0, 255).astype(np.uint8))


@dataclass(frozen=True)
class Painted:
  """RGBA pictures. The lights are apart, because they stay bright when the car goes dark."""
  body: np.ndarray
  lights: np.ndarray


def paint(picture: CarPicture, scale: int) -> tuple[Painted, Painted]:
  """The car at this many pixels per meter, with smooth edges, and again at three times the size for when it is closer."""
  layers = []
  for draw in (picture.body, picture.lights):
    pen = Pen(3 * scale)
    draw(pen)
    layers.append(pen.pixels())
  return Painted(*(_rgba(_smaller(layer, 3)) for layer in layers)), Painted(*(_rgba(layer) for layer in layers))
