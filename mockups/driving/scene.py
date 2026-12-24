"""
Sample drive data and a drawn road for the driving screen mockups.

There is no camera footage on the Mac, so the "camera" is a painted road scene. It is
projected with the same camera math the real UI uses, which keeps the painted lane
markings lined up with the lane lines and path that the real widgets draw on top.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import pairwise

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from openpilot.cereal import custom, log, messaging
from openpilot.selfdrive.modeld.constants import ModelConstants

MPH = 0.44704
CAMERA_HEIGHT = 1.22  # m, the UI's default until the device calibrates
LANE = 3.7  # m
RADAR_TO_CAMERA = 1.52

SERVICES = [
  "deviceState", "pandaStates", "carState", "selfdriveState", "modelV2", "extrinsicsCalibration", "radarState",
  "carOutput", "carControl", "controlsState", "driverMonitoringState", "driverStateV2", "longitudinalPlan",
  "narrowRoadCameraState", "carParams", "selfdriveStateSP",
]


@dataclass(frozen=True)
class Drive:
  """One moment of a drive. All sample values."""
  car: str = "Toyota Corolla"
  sp_controls_speed: bool = True  # False: the car's own adaptive cruise handles gas and brake
  cruise_brand: str = "Toyota"
  speed_mph: float = 68
  set_speed_mph: float = 70
  lead_m: float = 42.0  # distance to the car ahead
  curve: float = 0.00042  # road bends gently to the right
  accel: float = 0.25
  # what the driver and sunnypilot are doing
  engaged: bool = True
  overriding: bool = False  # hands or foot overriding while engaged
  steering_only: bool = False  # MADS: sunnypilot steers with cruise off
  cruise_set: bool = True
  alert: tuple[str, str, str, str, str] | None = None  # title, detail, size, status, event name
  navigation: bool = False  # the navigation panel takes the right side of the screen
  metric: bool = False


COROLLA = Drive()
CRV = Drive(car="Honda CR-V Hybrid", sp_controls_speed=False, cruise_brand="Honda")

DISENGAGED = replace(COROLLA, engaged=False, cruise_set=False)
OVERRIDING = replace(COROLLA, overriding=True)
CRV_STEERING_ONLY = replace(CRV, engaged=False, steering_only=True, cruise_set=False)
ALERT = replace(COROLLA, alert=("TAKE CONTROL IMMEDIATELY", "Steering Temporarily Unavailable", "full", "critical", "steerTempUnavailable"))
LANE_CHANGE = replace(COROLLA, alert=("Steer Left to Start Lane Change Once Safe", "", "small", "normal", "preLaneChangeLeft"))
NAVIGATION = replace(COROLLA, navigation=True)
METRIC = replace(CRV, metric=True)


def center(drive: Drive, x):
  """Lateral position of the lane center at x meters ahead (positive is right)."""
  return drive.curve * np.asarray(x, dtype=float) ** 2


def _msg(service: str, size: int | None = None):
  return messaging.new_message(service, size, valid=True)


def publish(pm: messaging.PubMaster, drive: Drive) -> None:
  """Send one frame of the messages the driving screen reads."""
  v = drive.speed_mph * MPH
  x = np.array(ModelConstants.X_IDXS, dtype=float)
  t = list(ModelConstants.T_IDXS)
  n = len(x)

  ds = _msg("deviceState")
  ds.deviceState.started = True
  ds.deviceState.deviceType = log.InitData.DeviceType.mici
  ds.deviceState.networkType = log.DeviceState.NetworkType.wifi
  pm.send("deviceState", ds)

  ps = _msg("pandaStates", 1)
  ps.pandaStates[0].pandaType = log.PandaState.PandaType.dos
  ps.pandaStates[0].ignitionLine = True
  pm.send("pandaStates", ps)

  cam = _msg("narrowRoadCameraState")
  cam.narrowRoadCameraState.sensor = log.FrameData.ImageSensor.os04c10
  pm.send("narrowRoadCameraState", cam)

  cs = _msg("carState")
  cs.carState.vEgo = v
  cs.carState.vEgoCluster = v
  set_speed_kph = drive.set_speed_mph * 1.609344 if drive.cruise_set else 255  # 255 is "not set"
  cs.carState.vCruise = set_speed_kph
  cs.carState.vCruiseCluster = set_speed_kph
  cs.carState.steeringAngleDeg = -6.0
  cs.carState.cruiseState.enabled = drive.engaged
  cs.carState.cruiseState.available = True
  pm.send("carState", cs)

  State = log.SelfdriveState.OpenpilotState
  ss = _msg("selfdriveState")
  ss.selfdriveState.enabled = drive.engaged
  ss.selfdriveState.active = drive.engaged
  ss.selfdriveState.engageable = True
  ss.selfdriveState.state = State.overriding if drive.overriding else State.enabled if drive.engaged else State.disabled
  ss.selfdriveState.personality = log.LongitudinalPersonality.standard
  if drive.alert is not None:
    text1, text2, size, status, event = drive.alert
    ss.selfdriveState.alertText1, ss.selfdriveState.alertText2 = text1, text2
    ss.selfdriveState.alertSize = getattr(log.SelfdriveState.AlertSize, size)
    ss.selfdriveState.alertStatus = getattr(log.SelfdriveState.AlertStatus, status)
    ss.selfdriveState.alertType = f"{event}/warning"
  pm.send("selfdriveState", ss)

  sp = _msg("selfdriveStateSP")
  if drive.steering_only:
    sp.selfdriveStateSP.mads.available = True
    sp.selfdriveStateSP.mads.enabled = True
    sp.selfdriveStateSP.mads.active = True
    sp.selfdriveStateSP.mads.state = custom.ModularAssistiveDrivingSystem.ModularAssistiveDrivingSystemState.enabled
  pm.send("selfdriveStateSP", sp)

  cp = _msg("carParams")
  cp.carParams.brand = drive.cruise_brand.lower()
  cp.carParams.carFingerprint = {"Honda": "HONDA_CRV_6G", "Toyota": "TOYOTA_COROLLA_TSS2"}[drive.cruise_brand]
  cp.carParams.openpilotLongitudinalControl = drive.sp_controls_speed
  pm.send("carParams", cp)

  cal = _msg("extrinsicsCalibration")
  cal.extrinsicsCalibration.rpyCalib = [0.0, 0.0, 0.0]
  cal.extrinsicsCalibration.calStatus = log.ExtrinsicsCalibration.Status.calibrated
  cal.extrinsicsCalibration.height = [CAMERA_HEIGHT]
  pm.send("extrinsicsCalibration", cal)

  m = _msg("modelV2")
  model = m.modelV2
  yc = center(drive, x)
  model.position.x, model.position.y, model.position.z, model.position.t = x.tolist(), yc.tolist(), [0.0] * n, t
  model.velocity.x, model.velocity.y, model.velocity.z, model.velocity.t = [v] * n, [0.0] * n, [0.0] * n, t
  model.acceleration.x, model.acceleration.y, model.acceleration.z, model.acceleration.t = [drive.accel] * n, [0.0] * n, [0.0] * n, t
  lane_lines = model.init("laneLines", 4)
  for line, offset in zip(lane_lines, (-1.5 * LANE, -0.5 * LANE, 0.5 * LANE, 1.5 * LANE), strict=True):
    line.x, line.y, line.z, line.t = x.tolist(), (yc + offset).tolist(), [CAMERA_HEIGHT] * n, t
  model.laneLineProbs = [0.3, 0.95, 0.95, 0.3]
  model.laneLineStds = [0.4, 0.1, 0.1, 0.4]
  road_edges = model.init("roadEdges", 2)
  for edge, offset in zip(road_edges, (-1.5 * LANE - 2.2, 1.5 * LANE + 2.2), strict=True):
    edge.x, edge.y, edge.z, edge.t = x.tolist(), (yc + offset).tolist(), [CAMERA_HEIGHT] * n, t
  model.roadEdgeStds = [0.75, 0.75]
  model.meta.disengagePredictions.brakeDisengageProbs = [0.04] * 5
  model.meta.disengagePredictions.steerOverrideProbs = [0.04] * 5
  pm.send("modelV2", m)

  rs = _msg("radarState")
  rs.radarState.leadOne.present = True
  rs.radarState.leadOne.dRel = drive.lead_m - RADAR_TO_CAMERA
  rs.radarState.leadOne.yRel = 0.0
  rs.radarState.leadOne.vRel = 0.0
  rs.radarState.leadOne.vLead = v
  pm.send("radarState", rs)

  co = _msg("carOutput")
  co.carOutput.actuatorsOutput.torque = -0.3
  pm.send("carOutput", co)

  cc = _msg("carControl")
  cc.carControl.latActive = drive.engaged or drive.steering_only
  cc.carControl.enabled = drive.engaged
  pm.send("carControl", cc)

  ctl = _msg("controlsState")
  ctl.controlsState.lateralControlState.init("torqueState")
  pm.send("controlsState", ctl)

  dm = _msg("driverMonitoringState")
  dm.driverMonitoringState.activePolicy = log.DriverMonitoringState.MonitoringPolicy.vision
  dm.driverMonitoringState.visionPolicyState.faceDetected = True
  dm.driverMonitoringState.visionPolicyState.awarenessPercent = 100.0
  pm.send("driverMonitoringState", dm)

  pm.send("driverStateV2", _msg("driverStateV2"))
  pm.send("longitudinalPlan", _msg("longitudinalPlan"))


# ---------------------------------------------------------------------------------------
# The painted road
# ---------------------------------------------------------------------------------------

SS = 3  # paint at 3x, then scale down for clean edges


class Projector:
  """Car space (x forward, y right, z down from the camera) to pixels, using the UI's own matrix."""
  def __init__(self, transform: np.ndarray, scale: float = SS):
    self.t = np.asarray(transform, dtype=float)
    self.scale = scale

  def __call__(self, x, y, z):
    pts = self.t @ np.vstack([np.broadcast_to(np.asarray(a, dtype=float), np.broadcast(x, y, z).shape) for a in (x, y, z)]).reshape(3, -1)
    return (pts[:2] / pts[2]).T * self.scale

  def ground(self, x, y):
    return self(x, y, CAMERA_HEIGHT)


def _strip(draw: ImageDraw.ImageDraw, proj: Projector, drive: Drive, xs, left: float, right: float, near_color, far_color, far: float = 160.0):
  """Fill the ground between two lateral offsets, slice by slice, fading with distance."""
  near_color, far_color = np.array(near_color, dtype=float), np.array(far_color, dtype=float)
  for x0, x1 in pairwise(xs):
    f = min(1.0, ((x0 + x1) / 2) / far) ** 0.6
    color = tuple(int(c) for c in near_color + (far_color - near_color) * f)
    quad = proj.ground([x0, x0, x1, x1], [center(drive, x0) + left, center(drive, x0) + right, center(drive, x1) + right, center(drive, x1) + left])
    draw.polygon([tuple(p) for p in quad], fill=color)


def _car(img: Image.Image, proj: Projector, drive: Drive, dist: float, lane_offset: float, body, lights_on: bool = True):
  """Rear view of a car, simple but recognisable at mockup size."""
  draw = ImageDraw.Draw(img, "RGBA")
  yc = float(center(drive, dist)) + lane_offset

  def pt(dy, up):
    return tuple(proj(dist, yc + dy, CAMERA_HEIGHT - up)[0])

  def box(y0, y1, up0, up1):
    (xa, ya), (xb, yb) = pt(y0, up1), pt(y1, up0)
    return [min(xa, xb), min(ya, yb), max(xa, xb), max(ya, yb)]

  unit = abs(pt(0.5, 0)[0] - pt(-0.5, 0)[0])  # pixels per meter at this distance
  # shadow on the road
  sx0, sy0, sx1, sy1 = box(-1.05, 1.05, -0.06, 0.2)
  draw.ellipse([sx0, sy0, sx1, sy1 + unit * 0.12], fill=(8, 9, 10, 170))
  # wheels
  for side in (-1, 1):
    draw.rounded_rectangle(box(side * 0.92 - 0.14, side * 0.92 + 0.14, 0.0, 0.5), radius=unit * 0.06, fill=(14, 14, 16, 255))
  # lower body and cabin
  draw.rounded_rectangle(box(-0.93, 0.93, 0.2, 0.98), radius=unit * 0.16, fill=body + (255,))
  cabin = [pt(-0.86, 0.9), pt(-0.7, 1.46), pt(0.7, 1.46), pt(0.86, 0.9)]
  draw.polygon(cabin, fill=tuple(int(c * 0.86) for c in body) + (255,))
  window = [pt(-0.74, 0.98), pt(-0.62, 1.38), pt(0.62, 1.38), pt(0.74, 0.98)]
  draw.polygon(window, fill=(34, 40, 48, 255))
  # bumper line, plate, tail lights
  draw.rectangle(box(-0.93, 0.93, 0.2, 0.36), fill=tuple(int(c * 0.55) for c in body) + (255,))
  draw.rectangle(box(-0.24, 0.24, 0.5, 0.64), fill=(205, 205, 200, 255))
  light = (235, 48, 44, 255) if lights_on else (120, 30, 30, 255)
  for side in (-1, 1):
    draw.rounded_rectangle(box(side * 0.52, side * 0.9, 0.68, 0.84), radius=unit * 0.04, fill=light)


def paint_road(transform: np.ndarray, width: int, height: int, drive: Drive, out_scale: int) -> np.ndarray:
  """A dusk highway as RGBA, sized width*out_scale by height*out_scale."""
  proj = Projector(transform)
  w, h = width * SS, height * SS
  horizon = float(proj.ground(4000.0, 0.0)[0][1])
  rng = np.random.default_rng(7)

  # sky and far ground as vertical gradients
  rows = np.arange(h, dtype=float)[:, None]
  sky_t = np.clip(rows / max(horizon, 1.0), 0, 1) ** 1.5
  sky = np.array([74, 84, 108]) + (np.array([214, 196, 176]) - np.array([74, 84, 108])) * sky_t
  ground_t = np.clip((rows - horizon) / max(h - horizon, 1.0), 0, 1) ** 0.6
  ground = np.array([118, 122, 112]) + (np.array([52, 60, 50]) - np.array([118, 122, 112])) * ground_t
  canvas = np.where(rows < horizon, sky, ground)
  img = Image.fromarray(np.broadcast_to(canvas[:, None, :], (h, w, 3)).astype(np.uint8).copy())
  draw = ImageDraw.Draw(img)

  # far hills and a tree line along the horizon
  for base, amp, color, seed in ((30, 16, (128, 132, 138), 3), (13, 9, (58, 68, 62), 11)):
    r = np.random.default_rng(seed)
    knots = np.linspace(0, w, 26)
    tops = horizon - (base + r.random(len(knots)) * amp) * SS * 0.5
    xs_px = np.linspace(0, w, 240)
    ys_px = np.interp(xs_px, knots, tops) - (r.random(len(xs_px)) * 2.0 * SS if seed == 11 else 0)
    draw.polygon([(0, horizon + SS)] + list(zip(xs_px, ys_px, strict=True)) + [(w, horizon + SS)], fill=color)

  xs = np.concatenate([np.linspace(6.0, 40.0, 60), np.geomspace(40.0, 900.0, 70)[1:]])
  half = 1.5 * LANE
  _strip(draw, proj, drive, xs, -half - 3.0, half + 3.0, (66, 68, 72), (140, 140, 138))  # asphalt and shoulders
  _strip(draw, proj, drive, xs, -half - 0.09, -half + 0.09, (214, 180, 70), (190, 176, 130))  # left edge, yellow
  _strip(draw, proj, drive, xs, half - 0.09, half + 0.09, (226, 226, 222), (190, 190, 188))  # right edge, white
  # dashed lane markings: 3 m of paint every 12 m
  for offset in (-0.5 * LANE, 0.5 * LANE):
    for start in np.arange(4.0, 420.0, 12.0):
      dash = np.linspace(start, start + 3.0, 5)
      _strip(draw, proj, drive, dash, offset - 0.08, offset + 0.08, (232, 232, 228), (186, 186, 184))

  _car(img, proj, drive, 78.0, LANE, (46, 50, 58))  # traffic in the next lane
  _car(img, proj, drive, drive.lead_m, 0.0, (176, 180, 186))  # the car ahead

  img = img.filter(ImageFilter.GaussianBlur(SS * 0.42))
  arr = np.asarray(img, dtype=float)
  arr += rng.normal(0, 3.2, arr.shape[:2])[..., None]  # sensor grain
  yy, xx = np.mgrid[:h, :w]
  vignette = 1 - 0.22 * (((xx / w - 0.5) * 2) ** 2 + ((yy / h - 0.5) * 2) ** 2) / 2
  arr = np.clip(arr * vignette[..., None], 0, 255) / 255

  # the comma four's own look while engaged: more contrast, display gamma, 20% saturation
  arr = np.clip((arr - 0.5) * 1.2 + 0.5, 0, 1) ** (1 / 1.28)
  luma = (arr * np.array([0.299, 0.587, 0.114])).sum(axis=-1, keepdims=True)
  arr = luma + 0.2 * (arr - luma)

  out = Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8)).resize((width * out_scale, height * out_scale), Image.LANCZOS)
  return np.dstack([np.asarray(out), np.full((height * out_scale, width * out_scale), 255, dtype=np.uint8)])


def paint_night(transform: np.ndarray, width: int, height: int, drive: Drive, out_scale: int) -> np.ndarray:
  """No camera: a dark road surface, a soft horizon, and an outline for the car ahead."""
  proj = Projector(transform)
  w, h = width * SS, height * SS
  horizon = float(proj.ground(4000.0, 0.0)[0][1])

  img = Image.new("RGB", (w, h), (0, 0, 0))
  draw = ImageDraw.Draw(img)
  xs = np.concatenate([np.linspace(6.0, 40.0, 60), np.geomspace(40.0, 900.0, 70)[1:]])
  half = 1.5 * LANE
  _strip(draw, proj, drive, xs, -half, half, (26, 27, 31), (6, 6, 8), far=120.0)
  _strip(draw, proj, drive, xs, -0.5 * LANE, 0.5 * LANE, (36, 38, 44), (8, 8, 10), far=120.0)  # your lane, a touch lighter
  img = img.filter(ImageFilter.GaussianBlur(SS * 0.6))

  # horizon glow
  glow = Image.new("RGB", (w, h), (0, 0, 0))
  gdraw = ImageDraw.Draw(glow)
  cx = float(proj.ground(400.0, center(drive, 150.0))[0][0])
  gdraw.ellipse([cx - w * 0.42, horizon - 10 * SS, cx + w * 0.42, horizon + 10 * SS], fill=(40, 58, 86))
  glow = glow.filter(ImageFilter.GaussianBlur(SS * 14))
  arr = np.clip(np.asarray(img, dtype=float) + np.asarray(glow, dtype=float), 0, 255)
  arr[: int(horizon)] *= np.linspace(0.25, 1.0, int(horizon))[:, None, None]  # nothing above the horizon but the fade
  img = Image.fromarray(arr.astype(np.uint8))

  # the car ahead as a glyph
  layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
  ldraw = ImageDraw.Draw(layer)
  d = drive.lead_m
  yc = float(center(drive, d))

  def pt(dy, up):
    return tuple(proj(d, yc + dy, CAMERA_HEIGHT - up)[0])

  (x0, y1), (x1, y0) = pt(-0.95, 0.12), pt(0.95, 1.42)
  unit = (x1 - x0) / 1.9
  ldraw.rounded_rectangle([x0, y0, x1, y1], radius=unit * 0.34, fill=(18, 19, 22, 255), outline=(235, 238, 245, 235), width=max(2, int(SS * 1.5)))
  (wx0, wy1), (wx1, wy0) = pt(-0.62, 0.88), pt(0.62, 1.26)
  ldraw.rounded_rectangle([wx0, wy0, wx1, wy1], radius=unit * 0.14, outline=(235, 238, 245, 120), width=max(1, int(SS * 0.9)))
  for side in (-1, 1):
    (ax, ay), (bx, by) = pt(side * 0.42, 0.5), pt(side * 0.78, 0.66)
    ldraw.rounded_rectangle([min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)], radius=unit * 0.05, fill=(255, 69, 58, 255))
  halo = layer.filter(ImageFilter.GaussianBlur(SS * 3.5))
  img = Image.alpha_composite(img.convert("RGBA"), Image.eval(halo, lambda v: int(v * 0.55)))
  img = Image.alpha_composite(img, layer).convert("RGB")

  out = img.resize((width * out_scale, height * out_scale), Image.LANCZOS)
  return np.dstack([np.asarray(out), np.full((height * out_scale, width * out_scale), 255, dtype=np.uint8)])
