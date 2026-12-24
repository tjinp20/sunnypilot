#!/usr/bin/env python3
"""
Photographs the comma four "my car" settings page for each car, through the real UI code.

  python mockups/settings/render.py              every scene, saved to mockups/settings/out/
  python mockups/settings/render.py corolla crv  only these scenes

Each scene builds real CarParams for the car with opendbc's car interface, stores them where the
UI reads them, opens the page and saves one still per card, plus one sheet per scene. Scenes with a
group open one of the page's sub-pages (mads options, lane change, cruise steps) the same way.
WINDOWED=1 shows the window while it runs.
"""
import os
import sys
from dataclasses import dataclass, field

WINDOWED = os.getenv("WINDOWED", "0") == "1"
if not WINDOWED:
  os.environ["OFFSCREEN"] = "1"  # no FPS limit, must be set before gui_app is imported
# Skips the UI's throwaway 1x1 "measure the monitor" window. Opening a second window right after it
# crashes inside macOS now and then, and on a Mac the answer is always 1 anyway.
os.environ.setdefault("SCALE", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "out")

import raylib_nb as rl
from PIL import Image, ImageDraw

from openpilot.cereal import log, messaging
from openpilot.common.params import Params
from openpilot.common.prefix import OpenpilotPrefix
from openpilot.common.version import terms_version, training_version, terms_version_sp, sunnylink_consent_version

FPS = 60
SETTLE_FRAMES = 90  # a page slides in when it opens
SCROLL_FRAMES = 45

COROLLA = "TOYOTA_COROLLA_TSS2"
CRV = "HONDA_CRV_6G"

# every param the page can write, cleared between scenes
PAGE_PARAMS = ("Mads", "IntelligentCruiseButtonManagement", "SmartCruiseControlVision", "ToyotaEnforceStockLongitudinal",
               "ToyotaStopAndGoHack", "ToyotaEnhancedBsm", "ToyotaTSS2Smooth", "AlphaLongitudinalEnabled", "OnroadCycleRequested",
               "StatusStrip", "QuietMode", "GentleSounds", "EngageGlow", "CarLooks", "DriveRecap", "ScreenSaverEnabled",
               "MadsSteeringMode", "MadsUnifiedEngagementMode", "MadsMainCruiseAllowed", "AutoLaneChangeTimer", "AutoLaneChangeBsmDelay",
               "RoadEdgeLaneChangeEnabled", "BlinkerPauseLateralControl", "BlinkerMinLateralControlSpeed", "CustomAccIncrementsEnabled",
               "CustomAccShortPressIncrement", "CustomAccLongPressIncrement")

CARD_NAMES = {
  "Mads": "mads",
  "IntelligentCruiseButtonManagement": "icbm",
  "SmartCruiseControlVision": "smart-cruise-vision",
  "ToyotaEnforceStockLongitudinal": "toyota-cruise",
  "ToyotaStopAndGoHack": "stop-and-go",
  "ToyotaEnhancedBsm": "blind-spot",
  "ToyotaTSS2Smooth": "tss2-smooth",
  "StatusStrip": "status-strip",
  "QuietMode": "quiet-mode",
  "GentleSounds": "gentle-sounds",
  "EngageGlow": "engage-glow",
  "CarLooks": "car-looks",
  "DriveRecap": "drive-recap",
  "ScreenSaverEnabled": "night-road",
  "LaneChangeLight": "lane-change-light",
  "GreenLightAlert": "red-light-helper",
  "NightStrip": "night-strip",
  "RoadNameToggle": "road-name",
  "SpeedLimitSign": "limit-sign",
  "SlowdownNotes": "why-it-slows",
  "TrafficTimer": "traffic-timer",
  "GapMeter": "gap-meter",
  "DriveRecords": "records",
  "SmoothScore": "smooth-score",
  "DriveArt": "drive-art",
  "StateWelcome": "state-lines",
  "CarOnRoad": "your-car",
  "SeasonScenes": "seasons",
  # the cards that open a sub-page, by group
  "mads": "mads-options",
  "lane_change": "lane-change",
  "cruise_steps": "cruise-steps",
  "strip": "strip-extras",
  "looks": "looks",
  # the cards on the sub-pages
  "MadsSteeringMode": "when-braking",
  "MadsUnifiedEngagementMode": "engage-together",
  "MadsMainCruiseAllowed": "main-cruise-button",
  "AutoLaneChangeTimer": "auto-lane-change",
  "AutoLaneChangeBsmDelay": "blind-spot-wait",
  "RoadEdgeLaneChangeEnabled": "road-edge",
  "BlinkerPauseLateralControl": "pause-on-blinker",
  "BlinkerMinLateralControlSpeed": "pause-below",
  "CustomAccIncrementsEnabled": "custom-steps",
  "CustomAccShortPressIncrement": "short-press",
  "CustomAccLongPressIncrement": "long-press",
}


@dataclass(frozen=True)
class Scene:
  platform: str | None                 # the detected car, or None for a device that has never seen one
  settings: dict[str, bool | int] = field(default_factory=dict)  # params set before the page opens, on top of Mads
  driving: bool = False                # car on and sunnypilot engaged
  has_bsm: bool = False                # the car's CAN fingerprint showed a blind spot monitor
  # cards: one still per card, or only the cards for `keys`. confirm, describe: open that for each of `keys`. menu: the settings menu.
  # With a group: cards are the sub-page's cards, choices is the list a tap on `keys[0]` opens, confirm is the slide
  # before a lane change mode that needs no nudge.
  action: str = "cards"
  keys: tuple[str, ...] = ()
  caption: str = ""
  group: str = ""                      # a sub-page of the page: mads, lane_change, cruise_steps, strip or looks


# "driving" has to stay last: once the UI has seen the car on, it keeps that state
SCENES = {
  "no-car": Scene(None, caption="before the device has seen a car"),
  "menu": Scene(COROLLA, action="menu", caption="settings menu, then a tap on my car"),
  "corolla": Scene(COROLLA, caption="2021 Corolla, parked"),
  "crv": Scene(CRV, caption="2023 CR-V Hybrid, parked"),
  "corolla-toyota-cruise": Scene(COROLLA, {"ToyotaEnforceStockLongitudinal": True}, caption="Corolla with use toyota cruise on"),
  "crv-icbm": Scene(CRV, {"IntelligentCruiseButtonManagement": True}, caption="CR-V with icbm on"),
  "corolla-has-bsm": Scene(COROLLA, has_bsm=True, keys=("ToyotaEnhancedBsm",), caption="a Corolla that already reports blind spots"),
  "corolla-confirm": Scene(COROLLA, action="confirm", caption="Corolla, the slide that each of these asks for before turning on",
                           keys=("ToyotaEnforceStockLongitudinal", "ToyotaStopAndGoHack", "ToyotaTSS2Smooth", "ToyotaEnhancedBsm")),
  "crv-confirm": Scene(CRV, action="confirm", keys=("IntelligentCruiseButtonManagement",), caption="CR-V, the slide before icbm turns on"),
  "describe": Scene(COROLLA, action="describe", keys=("ToyotaEnhancedBsm",), caption="long press on blind spot"),
  "quiet-mode-on": Scene(CRV, {"QuietMode": True}, keys=("QuietMode",), caption="the quiet mode switch, turned on"),
  "status-strip-off": Scene(CRV, {"StatusStrip": False}, keys=("StatusStrip",), caption="the status strip switch, turned off"),
  "mads-options": Scene(COROLLA, group="mads", caption="mads options, the same on both cars"),
  "when-braking": Scene(COROLLA, group="mads", action="choices", keys=("MadsSteeringMode",), caption="a tap on when braking"),
  "lane-change": Scene(CRV, group="lane_change", caption="lane change, as it starts out on both cars"),
  "lane-change-modes": Scene(CRV, group="lane_change", action="choices", keys=("AutoLaneChangeTimer",), caption="a tap on auto lane change"),
  "lane-change-confirm": Scene(CRV, group="lane_change", action="confirm", caption="the slide before a lane change that needs no nudge"),
  "lane-change-pause": Scene(CRV, {"BlinkerPauseLateralControl": True, "AutoLaneChangeTimer": 3}, group="lane_change",
                             caption="lane change with a 1 s wait and pause on blinker on"),
  "pause-below": Scene(CRV, {"BlinkerPauseLateralControl": True}, group="lane_change", action="choices",
                       keys=("BlinkerMinLateralControlSpeed",), caption="a tap on pause below"),
  "corolla-has-bsm-lane-change": Scene(COROLLA, {"AutoLaneChangeTimer": 3}, has_bsm=True, group="lane_change",
                                       keys=("AutoLaneChangeBsmDelay",), caption="a Corolla that reports blind spots gets blind spot wait"),
  "crv-icbm-cruise-steps": Scene(CRV, {"IntelligentCruiseButtonManagement": True, "CustomAccIncrementsEnabled": True},
                                 group="cruise_steps", caption="CR-V with icbm on: cruise steps"),
  "strip-extras": Scene(CRV, group="strip", caption="a tap on strip extras, the same on every car"),
  "looks": Scene(CRV, group="looks", caption="a tap on looks, the same on every car"),
  "mads-off": Scene(CRV, {"Mads": False}, keys=("Mads", "mads"), caption="mads off: its options wait"),
  "corolla-driving": Scene(COROLLA, driving=True, caption="Corolla, car on and engaged"),
  "corolla-driving-lane-change": Scene(COROLLA, driving=True, group="lane_change", caption="lane change while engaged"),
}


def car_params(platform: str, settings: dict[str, bool | int], has_bsm: bool = False):
  """CarParams and CarParamsSP the way card.py builds them, minus the CAN fingerprint a real car gives."""
  from opendbc.car.car_helpers import interfaces
  from opendbc.car.toyota.values import ToyotaFlags
  from opendbc.sunnypilot.car.interfaces import setup_interfaces

  CI = interfaces[platform]
  CP = CI.get_non_essential_params(platform)
  if has_bsm:
    CP.flags |= ToyotaFlags.HAS_BSM.value
  CP_SP = CI.get_non_essential_params_sp(CP, platform)
  setup_interfaces(CI, CP, CP_SP, [{key: "1" if on else "0"} for key, on in settings.items() if isinstance(on, bool)])
  return CP, CP_SP


def setup_state():
  """A device that has finished onboarding."""
  params = Params()
  params.put("HasAcceptedTerms", terms_version, block=True)
  params.put("CompletedTrainingVersion", training_version, block=True)
  params.put("HasAcceptedTermsSP", terms_version_sp, block=True)
  params.put("CompletedSunnylinkConsentVersion", sunnylink_consent_version, block=True)


def apply_scene(scene: Scene):
  from openpilot.selfdrive.car.helpers import convert_to_capnp
  from openpilot.selfdrive.ui.ui_state import ui_state

  params = Params()
  for key in PAGE_PARAMS:
    params.remove(key)
  params.put_bool("Mads", True, block=True)  # on by default on a device
  for key, value in scene.settings.items():
    if isinstance(value, bool):
      params.put_bool(key, value, block=True)
    else:
      params.put(key, value, block=True)

  if scene.platform is not None:
    CP, CP_SP = car_params(scene.platform, scene.settings, scene.has_bsm)
    params.put("CarParamsPersistent", CP.to_bytes(), block=True)
    params.put("CarParamsSPPersistent", convert_to_capnp(CP_SP).to_bytes(), block=True)
  ui_state.update_params()


def publish_driving(pm: messaging.PubMaster):
  ds = messaging.new_message("deviceState", valid=True)
  ds.deviceState.started = True
  ds.deviceState.deviceType = log.InitData.DeviceType.mici
  pm.send("deviceState", ds)

  ps = messaging.new_message("pandaStates", 1, valid=True)
  ps.pandaStates[0].pandaType = log.PandaState.PandaType.dos
  ps.pandaStates[0].ignitionLine = True
  pm.send("pandaStates", ps)

  ss = messaging.new_message("selfdriveState", valid=True)
  ss.selfdriveState.enabled = True
  ss.selfdriveState.active = True
  pm.send("selfdriveState", ss)


def save_sheet(name: str, caption: str, stills: list[tuple[str, Image.Image]]):
  """All of a scene's stills on one image, at the screen's own 536x240, two to a row."""
  if len(stills) < 2:
    return
  tile_w, tile_h, gap, head = 536, 240, 16, 44
  cols = min(2, len(stills))
  rows = (len(stills) + cols - 1) // cols
  sheet = Image.new("RGB", (gap + cols * (tile_w + gap), head + rows * (tile_h + 24 + gap)), (24, 24, 24))
  draw = ImageDraw.Draw(sheet)
  draw.text((gap, 14), f"{name}: {caption}", fill=(235, 235, 235))
  for i, (label, image) in enumerate(stills):
    x = gap + (i % cols) * (tile_w + gap)
    y = head + (i // cols) * (tile_h + 24 + gap)
    draw.text((x, y), label, fill=(160, 160, 160))
    sheet.paste(image.resize((tile_w, tile_h), Image.LANCZOS), (x, y + 18))
  path = os.path.join(OUT_DIR, f"sheet-{name}.png")
  sheet.save(path)
  print(f"saved {path} {sheet.width}x{sheet.height}", flush=True)


def main():
  os.makedirs(OUT_DIR, exist_ok=True)
  names = sys.argv[1:] or list(SCENES)
  for name in names:
    if name not in SCENES:
      sys.exit(f"unknown scene: {name}. choose from {', '.join(SCENES)}")
  names.sort(key=lambda n: SCENES[n].driving)  # driving scenes last

  if not WINDOWED:
    rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)

  with OpenpilotPrefix():
    setup_state()
    from openpilot.selfdrive.ui.ui_state import ui_state
    from openpilot.system.ui.lib.application import gui_app
    from openpilot.system.ui.widgets import Widget

    gui_app.init_window("my car settings", fps=FPS)

    from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car import MyCarLayoutMici

    class Backdrop(Widget):
      """The bottom of the stack. Pages are pushed on top of it, like on the device."""
      def _render(self, rect):
        rl.draw_rectangle_rec(rect, rl.BLACK)

    backdrop = Backdrop()
    gui_app.push_widget(backdrop)
    pm = messaging.PubMaster(["deviceState", "pandaStates", "selfdriveState"])
    state = {"driving": False}
    stills: list[tuple[str, Image.Image]] = []

    def snap(scene_name: str, label: str):
      screen = rl.cpu.screen()  # RGBA, rows are bottom up
      image = Image.fromarray(screen[::-1, :, :3].copy())
      path = os.path.join(OUT_DIR, f"{scene_name}-{label}.png")
      image.save(path)
      stills.append((f"{scene_name}-{label}.png", image))
      print(f"saved {path} {image.width}x{image.height}", flush=True)

    def show_card(scroller, item):
      # put the card at the left edge, or as close as the end of the page allows
      scroller.scroll_to(item.rect.x - scroller._pad)

    def card_key(page, card) -> str:
      """The param behind a card, or the group it opens."""
      for param, toggle in page._device_toggles.items():
        if toggle is card:
          return param
      for group, group_card in page._group_cards.items():
        if group_card is card:
          return group.value
      if card is page._looks_card:
        return "looks"
      if card is page._strip_card:
        return "strip"
      return getattr(card, "key", "")

    def group_script(name: str, scene: Scene, page):
      """Open one of the page's sub-pages the way a tap does, and photograph it."""
      from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_driving import Group
      from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeMode

      group = Group(scene.group)
      page._group_cards[group]._click_callback()
      yield SETTLE_FRAMES
      sub = page._group_pages[group]
      print(f"{name}: {group.value} offers {[(o.key, o.lock.value) for o in sub._offers.values()]}", flush=True)

      if scene.action == "cards":
        cards = [(key, card) for key, card in sub._cards.items() if card.is_visible]
        for i, (key, card) in enumerate(cards):
          if scene.keys and key not in scene.keys:
            continue
          show_card(sub._scroller, card)
          yield SCROLL_FRAMES
          snap(name, f"{i + 1}-{CARD_NAMES[key]}")
      elif scene.action == "choices":
        sub._cards[scene.keys[0]]._click_callback()
        yield SETTLE_FRAMES
        choices = gui_app.get_active_widget()
        snap(name, "0-as-opened")  # on the current value
        choices._scroller.scroll_panel.set_offset(0.0)
        yield SCROLL_FRAMES
        for i, card in enumerate(choices.cards.values()):
          show_card(choices._scroller, card)
          yield SCROLL_FRAMES
          snap(name, f"{i + 1}")
      elif scene.action == "confirm":
        sub._cards["AutoLaneChangeTimer"]._click_callback()
        yield SETTLE_FRAMES
        gui_app.get_active_widget().cards[AutoLaneChangeMode.NUDGELESS]._on_tap()  # what a tap on nudgeless does
        yield SETTLE_FRAMES
        snap(name, "slide")

    def script():
      """Yields how many frames to wait before the next step."""
      for name in names:
        scene = SCENES[name]
        stills.clear()
        state["driving"] = scene.driving
        if scene.driving:
          yield 30  # let the UI see the car on before the page opens
        apply_scene(scene)

        if scene.action == "menu":
          from openpilot.selfdrive.ui.sunnypilot.mici.layouts.settings import SettingsLayoutSP
          menu = SettingsLayoutSP()
          gui_app.push_widget(menu)
          yield SETTLE_FRAMES
          button = next(item for item in menu._scroller.items if getattr(item, "text", "") == "my car")
          show_card(menu._scroller, button)
          yield SCROLL_FRAMES
          snap(name, "1-settings")
          button._click_callback()  # what a tap does
          yield SETTLE_FRAMES
          snap(name, "2-my-car-opened")
        else:
          page = MyCarLayoutMici()
          gui_app.push_widget(page)
          yield SETTLE_FRAMES
          print(f"{name}: offers {[(o.key, o.lock.value) for o in page._offers.values()]}", flush=True)

          if scene.group in ("strip", "looks"):
            card, sub = (page._looks_card, page._looks_page) if scene.group == "looks" else (page._strip_card, page._strip_page)
            card._click_callback()
            yield SETTLE_FRAMES
            for i, (key, card) in enumerate(sub._toggles.items()):
              show_card(sub._scroller, card)
              yield SCROLL_FRAMES
              snap(name, f"{i + 1}-{CARD_NAMES[key]}")
          elif scene.group:
            yield from group_script(name, scene, page)
          elif scene.action == "cards":
            cards = [item for item in page._scroller.items if item.is_visible]
            for i, card in enumerate(cards):
              key = card_key(page, card)
              if scene.keys and key not in scene.keys:
                continue
              show_card(page._scroller, card)
              yield SCROLL_FRAMES
              snap(name, f"{i + 1}-{CARD_NAMES.get(key, 'car')}")
          elif scene.action == "confirm":
            for key in scene.keys:
              page._on_request(key, True)  # what a tap on the toggle does
              yield SETTLE_FRAMES
              snap(name, CARD_NAMES[key])
              gui_app.pop_widgets_to(page, instant=True)
              yield 5
          elif scene.action == "describe":
            for key in scene.keys:
              page._toggles[key]._long_press_callback()  # what a long press does
              yield SETTLE_FRAMES
              dialog = gui_app.get_active_widget()
              for i, card in enumerate(dialog._scroller.items):
                show_card(dialog._scroller, card)
                yield SCROLL_FRAMES
                snap(name, f"{CARD_NAMES[key]}-{i + 1}")
              gui_app.pop_widgets_to(page, instant=True)
              yield 5

        save_sheet(name, scene.caption, stills)
        gui_app.pop_widgets_to(backdrop, instant=True)
        yield 5

    frame = 0
    if not WINDOWED:
      vars(rl).update(get_frame_time=lambda: 1.0 / FPS, get_time=lambda: frame / FPS)

    steps = script()
    wait = 1
    for _ in gui_app.render():
      if state["driving"]:
        publish_driving(pm)
      ui_state.update()
      frame += 1
      wait -= 1
      if wait > 0:
        continue
      try:
        wait = next(steps)
      except StopIteration:
        if not WINDOWED:
          break
        wait = 10 ** 9  # keep the last page on screen

    gui_app.close()


if __name__ == "__main__":
  main()
