"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Adds up one drive while it happens, for the recap on the comma four when you park. The line of the drive is part of that,
and like the rest of it, it is gone once the recap has been shown (see route_line.py).

A drive runs from the first time openpilot starts until the ignition goes off. A restart of the driving processes in
between, which some settings ask for, is part of the same drive. The numbers live in the UI process until the recap has
been shown. What is kept after that is in drive_log.py.

It is handed over as soon as the car is in park, because without constant power the device goes off together with the car.
Drive on from there and it is still the same drive: the next time it is handed over again, longer, and says so.
"""
import math
from dataclasses import dataclass, field, replace

from openpilot.cereal import log
from openpilot.sunnypilot.selfdrive.ui.route_line import Place, RouteRecorder
from openpilot.sunnypilot.selfdrive.ui.traffic import TrafficWatch

AlertStatus = log.SelfdriveState.AlertStatus

MAX_STEP = 1.0  # seconds. After a longer gap than this nobody knows what happened in between
MOVING_SPEED = 0.5  # m/s
ALERT_GAP = 2.0  # seconds. The same alert coming back sooner than this is still the same one
PARK_SECONDS = 1.0  # in park this long and you have arrived
MOVED = 20.0  # meters. Less than this since the last time and there is nothing new to tell

# how smooth the braking and pulling away were
COMFORT = 1.8  # m/s^2. Up to here nobody in the car notices
HARD_BRAKE, HARD_BRAKE_OVER = 3.0, 2.0  # m/s^2. About what makes a bag slide off the seat, and when it counts as let go
FELT = 0.16  # how fast the score drops with each bit of roughness in a minute
HARD_BRAKE_COST = 4  # points, on top
SHORTEST_SCORED = 5.0  # minutes. On a shorter drive one hard stop would count for too much
MAX_ACCEL = 8.0  # m/s^2. More than this is a glitch


@dataclass
class Drive:
  duration: float = 0.0  # seconds, standing still included
  distance: float = 0.0  # meters
  top_speed: float = 0.0  # m/s, as the car shows it
  moving: float = 0.0  # seconds
  steered: float = 0.0  # seconds of those with openpilot steering
  alerts: int = 0  # times it asked you for something
  longest_steered: float = 0.0  # seconds on the move without steering turning off
  hard_brakes: int = 0
  roughness: float = 0.0  # what went over the comfortable push, squared and added up
  line: list[tuple[float, float]] = field(default_factory=list)  # the drive as a line: speed, and the hardest braking at each point, m/s and m/s^2
  traffic: float = 0.0  # seconds in stop and go traffic
  places: list[Place] = field(default_factory=list, repr=False)  # where it went. Only in memory, and never printed
  new_states: list[str] = field(default_factory=list)  # the ones you had not driven in before
  electric: float = 0.0  # meters with the engine off, in a hybrid
  again: bool = False  # handed over before, when you were in park on the way

  @property
  def steered_share(self) -> float:
    return self.steered / self.moving if self.moving > 0 else 0.0

  @property
  def smoothness(self) -> int:
    """0 to 100. A drive without a push you would notice is 100, and it takes a really rough one to get below 50."""
    score = 100 * math.exp(-FELT * self.roughness / max(self.moving / 60, SHORTEST_SCORED))
    return max(0, round(score - HARD_BRAKE_COST * self.hard_brakes))


def asks_for_something(alert_type: str, alert_status: int) -> bool:
  """Orange and red alerts. The greeting at the start is orange on a development branch, and does not count."""
  return alert_status != AlertStatus.normal and not alert_type.startswith("startup")


class SpeedLine:
  """Keeps the shape of a drive in a fixed number of points, however long it gets."""
  MOST_POINTS = 120

  def __init__(self, points: list[tuple[float, float]]):
    self._points = points
    self._seconds = 1.0  # what one point stands for
    self._time = self._distance = self._brake = 0.0

  def add(self, step: float, speed: float, brake: float) -> None:
    self._time += step
    self._distance += speed * step
    self._brake = max(self._brake, brake)
    if self._time < self._seconds:
      return
    self._points.append((self._distance / self._time, self._brake))
    self._time = self._distance = self._brake = 0.0
    if len(self._points) >= self.MOST_POINTS:
      pairs = zip(self._points[::2], self._points[1::2], strict=True)
      self._points[:] = [((a[0] + b[0]) / 2, max(a[1], b[1])) for a, b in pairs]
      self._seconds *= 2


class DriveTracker:
  def __init__(self):
    self._drive: Drive | None = None
    self._finished: Drive | None = None
    self._last_update: float | None = None
    self._last_alert = ""
    self._last_alert_time = float("-inf")
    self._line = SpeedLine([])
    self._stretch = 0.0
    self._braking_hard = False
    self._route = RouteRecorder([])
    self._parked_since: float | None = None
    self._told: float | None = None  # how long the drive was when it was handed over, in meters
    self.traffic = TrafficWatch()

  def update(self, now: float, ignition: bool, started: bool, speed: float, shown_speed: float, steering: bool,
             alert_type: str = "", alert_status: int = AlertStatus.normal, accel: float = 0.0, car_ahead: bool = False,
             speed_limit: float = 0.0, parked: bool = False, electric: bool = False) -> None:
    """
    Call this often. speed is the car's real speed and shown_speed the one on its dashboard, both in m/s. accel is in m/s^2.
    speed_limit is the one that counts here, 0 when it is not known. electric is a hybrid with its engine off.
    """
    step = 0.0 if self._last_update is None else min(max(now - self._last_update, 0.0), MAX_STEP)
    self._last_update = now

    if not ignition:
      if self._drive is not None:
        if self._told is None or self._drive.distance >= self._told + MOVED:
          self._hand_over(self._drive)
        self._drive = None
        self._route = RouteRecorder([])  # and with it where you went
        self.traffic = TrafficWatch()
      return

    if self._drive is None:
      if not started:
        return
      self._drive = Drive()
      self._finished = None
      self._last_alert, self._last_alert_time = "", float("-inf")
      self._line = SpeedLine(self._drive.line)
      self._stretch, self._braking_hard = 0.0, False
      self._route = RouteRecorder(self._drive.places)
      self._parked_since = self._told = None
      self.traffic = TrafficWatch()
      step = 0.0

    drive = self._drive
    drive.duration += step
    if not started:
      self._parked_since = None
      return

    drive.distance += max(speed, 0.0) * step
    drive.electric += max(speed, 0.0) * step if electric else 0.0
    drive.top_speed = max(drive.top_speed, shown_speed)
    push = min(max(accel, -MAX_ACCEL), MAX_ACCEL) if speed > MOVING_SPEED else 0.0
    if speed > MOVING_SPEED:
      drive.moving += step
      if steering:
        drive.steered += step
        self._stretch += step  # a stop at a light does not end it
        drive.longest_steered = max(drive.longest_steered, self._stretch)
    if not steering:
      self._stretch = 0.0

    drive.roughness += max(abs(push) - COMFORT, 0.0) ** 2 * step
    if self._braking_hard:
      self._braking_hard = push < -HARD_BRAKE_OVER
    elif push < -HARD_BRAKE:
      self._braking_hard = True
      drive.hard_brakes += 1
    self._line.add(step, max(speed, 0.0), max(-push, 0.0))
    self.traffic.update(now, step, max(speed, 0.0), car_ahead, speed_limit)
    drive.traffic = self.traffic.total

    if asks_for_something(alert_type, alert_status):
      if alert_type != self._last_alert or now - self._last_alert_time > ALERT_GAP:
        drive.alerts += 1
      self._last_alert, self._last_alert_time = alert_type, now

    if not parked:
      self._parked_since = None
    elif self._parked_since is None:
      self._parked_since = now
    elif now - self._parked_since >= PARK_SECONDS and drive.distance >= (self._told or 0.0) + MOVED:
      self._hand_over(drive)

  def _hand_over(self, drive: Drive) -> None:
    """A copy, because the drive may go on from here."""
    self._finished = replace(drive, line=list(drive.line), places=list(drive.places), new_states=list(drive.new_states), again=self._told is not None)
    self._told = drive.distance

  @property
  def distance(self) -> float:
    """Of the drive you are on, in meters."""
    return self._drive.distance if self._drive is not None else 0.0

  def add_place(self, now: float, latitude: float, longitude: float, accuracy: float) -> None:
    """Where the car is, every second or so. For the picture of the line, and nothing else."""
    if self._drive is not None:
      self._route.add(now, latitude, longitude, accuracy)

  def add_new_state(self, code: str) -> None:
    if self._drive is not None:
      self._drive.new_states.append(code)

  def take_finished(self) -> Drive | None:
    """The drive until now, once each time you arrive: in park, or when the car goes off."""
    drive, self._finished = self._finished, None
    return drive
