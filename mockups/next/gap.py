"""
The gap meter: a line behind the car ahead, and how many seconds you are behind it once that is less than 1.8.

  gapcrv      the car's own cruise has the gas and brake, so the line is the gap meter's
  gapcorolla  sunnypilot has them, and the stock white line behind the car ahead only gets the color

This is the real one from the fork. Only the road and the cars on it are painted, and the distance shakes a little like
the camera's does.
"""
import math
from dataclasses import replace

from openpilot.selfdrive.controls.radard import RADAR_TO_CAMERA

import scene
from clips import CRUISING
from five import MPH, Driving, JamView, track


class GapOnRoad(Driving):
  """The car ahead slows, comes close, and pulls away again. Then the lane is clear."""
  title = "Gap meter on the CR-V"
  seconds = 12.0
  leaves = 11.2

  def make(self):
    return JamView(replace(CRUISING, lead_m=70.0))

  def before(self, t):
    gap = track(t, (0, 2.4), (1.6, 2.4), (3.4, 1.6), (4.6, 1.5), (5.8, 0.9), (6.8, 0.9), (9.0, 2.3), (10.2, 2.4), (11.6, 5.0))
    speed = track(t, (1.6, 65), (4.0, 61), (6.4, 56), (9.0, 60), (11.0, 65))
    ahead = gap * speed * MPH + RADAR_TO_CAMERA
    self.view.cars = ((round(ahead * 4) / 4, 0, (176, 180, 186)), (78.0, 1, (46, 50, 58)))

    def lead(radar_state) -> None:
      radar_state.leadOne.present = t < self.leaves
      radar_state.leadOne.dRel = ahead - RADAR_TO_CAMERA + 0.6 * math.sin(t * 23) + 0.4 * math.sin(t * 41)
      radar_state.leadOne.yRel = -float(scene.center(self.view.drive, ahead))
    self.pm.change = {"radarState": lead}
    self.show(speed, 65, 65)


class GapCorolla(GapOnRoad):
  title = "Gap meter on the Corolla"
  own_gas_and_brake = True


CLIPS = {"gapcrv": GapOnRoad, "gapcorolla": GapCorolla}
