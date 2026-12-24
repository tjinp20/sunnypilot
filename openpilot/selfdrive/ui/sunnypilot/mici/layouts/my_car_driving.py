"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The driving options behind the comma four "my car" page: one sub-page each for the MADS options,
lane changes, and cruise speed steps. All of them are sunnypilot's own settings, which the small
screen had no switch for. The rules are in my_car_driving_rules.py.
"""
from collections.abc import Callable
from dataclasses import dataclass

import raylib_nb as rl

from openpilot.selfdrive.ui.mici.widgets.button import BigButton, BigToggle
from openpilot.selfdrive.ui.mici.widgets.dialog import BigConfirmationDialog
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_driving_rules as rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_driving_rules import Group, Lock, Offer
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, MousePos
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.widgets.scroller import NavScroller

SYNC_INTERVAL = 1.0  # seconds between checks for a change made somewhere else, or the car starting


@dataclass(frozen=True)
class OptionText:
  title: str
  # under the title of a toggle. A card with a value shows the value there. A title of two lines leaves one
  # line of about 16 letters, and a one line title has to end before the switch light: 13 letters at most.
  hint: str
  description: tuple[str, ...]   # shown on a long press. The big screen's sentences, so their translations apply.


CAUTION = tr_noop("Please use caution when using this feature. Only use the blinker when traffic and road conditions permit.")
BLINKER_PAUSE_DESCRIPTION = tr_noop("Pause lateral control with blinker when traveling below the desired speed selected.")
ACC_STEPS_DESCRIPTION = tr_noop("Enable custom Short & Long press increments for cruise speed increase/decrease.")

TEXT = {
  rules.MADS_STEERING_MODE: OptionText(
    tr_noop("when braking"), "",
    (tr_noop("Choose how Automatic Lane Centering (ALC) behaves after the brake pedal is manually pressed in sunnypilot."),),
  ),
  rules.MADS_UNIFIED: OptionText(
    tr_noop("engage together"), tr_noop("with cruise"),
    (tr_noop("Engage lateral and longitudinal control with cruise control engagement."),
     tr_noop("Note: Once lateral control is engaged via UEM, it will remain engaged until it is manually disabled via the MADS button or car shut off.")),
  ),
  rules.MADS_MAIN_CRUISE: OptionText(
    tr_noop("main cruise button"), tr_noop("toggles mads"),
    (tr_noop("Note: For vehicles without LFA/LKAS button, disabling this will prevent lateral control engagement."),),
  ),
  rules.LANE_CHANGE_MODE: OptionText(
    tr_noop("auto lane change"), "",
    (tr_noop("Set a timer to delay the auto lane change operation when the blinker is used. " +
             "No nudge on the steering wheel is required to auto lane change if a timer is set. Default is Nudge."), CAUTION),
  ),
  rules.LANE_CHANGE_BSM: OptionText(
    tr_noop("blind spot wait"), tr_noop("holds for a clear lane"),
    (tr_noop("Toggle to enable a delay timer for seamless lane changes when blind spot monitoring " +
             "(BSM) detects a obstructing vehicle, ensuring safe maneuvering."),),
  ),
  rules.ROAD_EDGE: OptionText(
    tr_noop("road edge"), tr_noop("blocks the lane change"),
    (tr_noop("Blocks the lane change if the model sees a road edge on your signaled side."),),
  ),
  rules.BLINKER_PAUSE: OptionText(tr_noop("pause on blinker"), tr_noop("at low speed"), (BLINKER_PAUSE_DESCRIPTION,)),
  rules.BLINKER_SPEED: OptionText(tr_noop("pause below"), "", (BLINKER_PAUSE_DESCRIPTION,)),
  rules.ACC_STEPS: OptionText(tr_noop("custom steps"), tr_noop("for the speed buttons"), (ACC_STEPS_DESCRIPTION,)),
  rules.ACC_SHORT: OptionText(tr_noop("short press"), "", (ACC_STEPS_DESCRIPTION,)),
  rules.ACC_LONG: OptionText(tr_noop("long press"), "", (ACC_STEPS_DESCRIPTION,)),
}

# the card on the "my car" page that opens each sub-page: title, hint
GROUP_TEXT = {
  Group.MADS: (tr_noop("mads options"), tr_noop("brake and buttons")),
  Group.LANE_CHANGE: (tr_noop("lane change"), tr_noop("and blinker options")),
  Group.CRUISE_STEPS: (tr_noop("cruise steps"), tr_noop("speed button sizes")),
}

# A locked card takes no presses, so the reason has to sit on the card itself
LOCK_HINT = {
  Lock.CAR_ON: tr_noop("car must be off"),
  Lock.ENGAGED: tr_noop("disengage first"),
  Lock.MADS_OFF: tr_noop("turn on mads first"),
  Lock.NO_TIMER: tr_noop("not with nudge"),
}

# what a value is called, and one line on what it does
CHOICE_TEXT = {
  rules.MADS_STEERING_MODE: {
    rules.MadsSteeringModeOnBrake.REMAIN_ACTIVE: (tr_noop("remain active"), tr_noop("keeps steering")),
    rules.MadsSteeringModeOnBrake.PAUSE: (tr_noop("pause"), tr_noop("pauses while braking")),
    rules.MadsSteeringModeOnBrake.DISENGAGE: (tr_noop("disengage"), tr_noop("steering turns off")),
  },
  rules.LANE_CHANGE_MODE: {
    rules.AutoLaneChangeMode.OFF: (tr_noop("off"), tr_noop("no lane changes")),
    rules.AutoLaneChangeMode.NUDGE: (tr_noop("nudge"), tr_noop("you nudge the wheel")),
    rules.AutoLaneChangeMode.NUDGELESS: (tr_noop("nudgeless"), tr_noop("starts by itself")),
    rules.AutoLaneChangeMode.HALF_SECOND: ("0.5 s", tr_noop("waits, then starts")),
    rules.AutoLaneChangeMode.ONE_SECOND: ("1 s", tr_noop("waits, then starts")),
    rules.AutoLaneChangeMode.TWO_SECONDS: ("2 s", tr_noop("waits, then starts")),
    rules.AutoLaneChangeMode.THREE_SECONDS: ("3 s", tr_noop("waits, then starts")),
  },
}
SPEED_KEYS = (rules.BLINKER_SPEED, rules.ACC_SHORT, rules.ACC_LONG)
NO_NUDGE_CONFIRM = tr_noop("slide to skip the nudge")


def choice_label(key: str, value: int, is_metric: bool) -> str:
  if key in SPEED_KEYS:
    return f"{value} {'km/h' if is_metric else 'mph'}"
  if value in CHOICE_TEXT[key]:
    return tr(CHOICE_TEXT[key][value][0])
  return str(value)  # set somewhere else to a value this page does not offer


def choice_hint(key: str, value: int) -> str:
  return tr(CHOICE_TEXT[key][value][1]) if key in CHOICE_TEXT and value in CHOICE_TEXT[key] else ""


def describe(key: str) -> str:
  return " ".join(tr(part) for part in TEXT[key].description)


def current_groups() -> dict[Group, list[Offer]]:
  """The driving options for the detected car, as things are right now."""
  facts = rules.read_facts(ui_state.params, ui_state.CP, ui_state.CP_SP, has_long=ui_state.has_longitudinal_control,
                           has_icbm=ui_state.has_icbm, engaged=ui_state.engaged, offroad=ui_state.is_offroad())
  return rules.offered_options(ui_state.CP, facts)


def title_font_size(text: str, room: int = 12) -> int:
  # a title that takes two lines has to leave room for the line under it
  return 48 if len(text) <= room else 42


class TapCard(BigToggle):
  """A toggle that asks before it flips: the page decides what a tap does."""

  def __init__(self, title: str, hint: str, on_tap: Callable[[], None], description: str = ""):
    super().__init__(title, hint, description=description)
    self._on_tap = on_tap

  def _get_label_font_size(self):
    return title_font_size(self.text, room=11)  # the switch light takes the end of the first line

  def _handle_mouse_release(self, mouse_pos: MousePos):
    super(BigToggle, self)._handle_mouse_release(mouse_pos)  # the tap itself. BigToggle would flip the pill right away.
    self._on_tap()


class ValueCard(BigButton):
  """A title with the current value under it. A tap opens something."""

  def __init__(self, title: str, value: str, on_tap: Callable[[], None], description: str = ""):
    super().__init__(title, value, description=description)
    self.set_click_callback(on_tap)

  def _get_label_font_size(self):
    return title_font_size(self.text)


class ChoicePage(NavScroller):
  """One card for each value of a setting, the current one lit. A tap picks. Opens on the current value."""

  def __init__(self, key: str, values: tuple[int, ...], selected: int, is_metric: bool, on_pick: Callable[[int], None]):
    super().__init__()
    self._selected = selected
    self._open_on_selected = False
    self.cards = {}
    for value in values:
      card = TapCard(choice_label(key, value, is_metric), choice_hint(key, value), lambda v=value: on_pick(v))
      card.set_checked(value == selected)
      self.cards[value] = card
    self._scroller.add_widgets(list(self.cards.values()))

  def show_event(self):
    super().show_event()
    self._open_on_selected = True

  def _update_state(self):
    super()._update_state()
    if self._open_on_selected and self._rect.width > 0:
      self._open_on_selected = False
      card = self.cards.get(self._selected)
      if card is not None:
        # the page has its size now, the cards do not have their places yet
        self._scroller.set_rect(self._rect)
        self._scroller._layout()
        middle = card.rect.x + card.rect.width / 2 - (self._rect.x + self._rect.width / 2)
        self._scroller.scroll_to(max(0.0, min(middle, self._scroller._content_size - self._rect.width)))


class DrivingOptionsPage(NavScroller):
  """The settings of one group. Cards for settings the car does not get are hidden, locked ones say why."""

  def __init__(self, group: Group):
    super().__init__()
    self._group = group
    self._offers: dict[str, Offer] = {}
    self._last_sync = 0.0
    self._choice_page: ChoicePage | None = None
    self._slide_icon = gui_app.texture("icons_mici/settings/device/lkas.png", 110, 110)

    self._cards: dict[str, TapCard | ValueCard] = {}
    for key in rules.GROUP_KEYS[group]:
      text = TEXT[key]
      if key in rules.TOGGLE_KEYS:
        card = TapCard(tr(text.title), tr(text.hint), lambda k=key: self._on_toggle(k), describe(key))
      else:
        card = ValueCard(tr(text.title), " ", lambda k=key: self._on_choose(k), describe(key))
      card.set_visible(lambda k=key: k in self._offers)
      card.set_enabled(lambda k=key: k in self._offers and self._offers[k].enabled)
      self._cards[key] = card
    self._scroller.add_widgets(list(self._cards.values()))

    ui_state.add_offroad_transition_callback(self._sync)
    ui_state.add_engaged_transition_callback(self._sync)

  def show_event(self):
    super().show_event()
    ui_state.update_params()
    self._sync()

  def _update_state(self):
    super()._update_state()
    if rl.get_time() - self._last_sync > SYNC_INTERVAL:
      self._sync()

  def _sync(self):
    """Match the page to the car and the params."""
    self._last_sync = rl.get_time()
    self._offers = {offer.key: offer for offer in current_groups().get(self._group, [])}
    for key, offer in self._offers.items():
      card = self._cards[key]
      value = rules.current(ui_state.params, key)
      if key in rules.TOGGLE_KEYS:
        card.set_checked(bool(value))
        line = tr(TEXT[key].hint)
      else:
        line = choice_label(key, int(value), ui_state.is_metric)
      if not offer.enabled:
        line = tr(LOCK_HINT[offer.lock])
      if card.get_value() != line:
        card.set_value(line)

  def _open(self, key: str) -> bool:
    """True if the setting is on the page and may be changed, checked afresh."""
    ui_state.update_params()
    self._sync()
    offer = self._offers.get(key)
    return offer is not None and offer.enabled

  def _on_toggle(self, key: str):
    if self._open(key):
      rules.apply_toggle(ui_state.params, key, not rules.current(ui_state.params, key))
      self._sync()

  def _on_choose(self, key: str):
    if not self._open(key):
      return
    now = int(rules.current(ui_state.params, key))
    self._choice_page = ChoicePage(key, rules.choices(key, ui_state.is_metric), now, ui_state.is_metric,
                                   lambda value: self._on_pick(key, value))
    gui_app.push_widget(self._choice_page)

  def _on_pick(self, key: str, value: int):
    if rules.needs_confirm(key, value, int(rules.current(ui_state.params, key))):
      gui_app.push_widget(BigConfirmationDialog(tr(NO_NUDGE_CONFIRM), self._slide_icon,
                                                confirm_callback=lambda: self._apply_choice(key, value)))
    else:
      self._apply_choice(key, value)

  def _apply_choice(self, key: str, value: int):
    # the car may have started or engaged while the choices, or the slide to confirm, were open
    if self._open(key):
      rules.apply_choice(ui_state.params, key, value, ui_state.is_metric)
      self._sync()
    page, self._choice_page = self._choice_page, None
    if page is not None and gui_app.get_active_widget() is page:
      page.dismiss()
