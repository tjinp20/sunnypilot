"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import datetime
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import drive_goodbye, shots_page, welcome_home
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.drive_goodbye import DriveEnd, DriveGoodbye, alerts_text, electric_text, stats, worth_showing
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.welcome_home import OPENING, WelcomeHome
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui import home_picture
from openpilot.sunnypilot.selfdrive.ui.car_pictures import CAR_PICTURES
from openpilot.sunnypilot.selfdrive.ui.drive_log import PARAM, Best, DriveLog, Record, Saved
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import Drive
from openpilot.sunnypilot.selfdrive.ui.drive_shot import Album, Shot
from openpilot.sunnypilot.selfdrive.ui.home_place import Whereabouts
from openpilot.sunnypilot.selfdrive.ui.route_line import METERS_PER_DEGREE

HOME = (39.7392, -104.9903)
PLACES = [(39.74 + 0.002 * i, -104.99 + 0.0005 * (i % 7)) for i in range(40)]
# a sample drive: 2.5 miles in 9 minutes, up to 37 mph
FIRST = Drive(duration=540, distance=4023, top_speed=16.54, moving=400, steered=348, alerts=2)


class TestDriveGoodbye(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.main, self.stack = mock.Mock(), []
    self.stack.append(self.main)
    self.end, self.alert = DriveEnd(self.main), None
    self.clock = 100.0
    self.kept: list[tuple[Shot | None, bool]] = []
    self.saved = {"LastGPSPositionFused": '{"latitude": 39.74, "longitude": -104.99}'}
    patchers = (
      mock.patch.object(drive_goodbye.gui_app, "get_active_widget", lambda: self.stack[-1]),
      mock.patch.object(drive_goodbye.gui_app, "push_widget", self.stack.append),
      mock.patch.object(drive_goodbye.gui_app, "pop_widget", lambda: self.stack.pop()),
      mock.patch.object(drive_goodbye.rl, "get_time", lambda: self.clock),
      mock.patch.object(ui_state, "drive_recap", True),
      mock.patch.object(ui_state, "is_body", False),
      mock.patch.object(ui_state, "ignition", False),
      mock.patch.object(ui_state, "parked", False),
      mock.patch.object(drive_goodbye, "get_alert", lambda sm: self.alert),
      mock.patch.object(ui_state, "CP", SimpleNamespace(carFingerprint="HONDA_CRV_6G", brand="honda", notCar=False)),
      mock.patch.object(ui_state, "params", mock.Mock(get=lambda key: self.saved.get(key), put=lambda key, value, **kwargs: self.saved.update({key: value}))),
      mock.patch.object(ui_state, "drive_records", False),
      mock.patch.object(ui_state, "smooth_score", False),
      mock.patch.object(ui_state, "drive_art", False),
      mock.patch.object(ui_state, "drive_shots", True),
      mock.patch.object(ui_state.shot_watch, "_best", None),
      mock.patch.object(Album, "keep", lambda album, shot, again: self.kept.append((shot, again))),
      mock.patch.object(drive_goodbye.StatesMap, "start", lambda self: None),
      mock.patch.object(drive_goodbye.drive_art.DriveArt, "start", lambda self: None),
      mock.patch.object(drive_goodbye, "system_time_valid", lambda: True),
    )
    for patcher in patchers:
      patcher.start()
      self.addCleanup(patcher.stop)

  def end_drive(self, drive: Drive | None = FIRST):
    with mock.patch.object(ui_state, "drive_tracker", mock.Mock(take_finished=lambda: drive)):
      self.end.update()

  def test_numbers(self):
    assert stats(FIRST, is_metric=False) == [("2.5", "miles"), ("9", "minutes"), ("37", "top mph")]
    assert stats(FIRST, is_metric=True) == [("4.0", "km"), ("9", "minutes"), ("60", "top km/h")]
    assert [value for value, _ in stats(FIRST, False, count=0.0)] == ["0.0", "0", "0"]

  def test_numbers_of_a_long_drive(self):
    long = Drive(duration=3 * 3600 + 5 * 60, distance=322_000, top_speed=33.5)
    assert stats(long, is_metric=False) == [("200", "miles"), ("3:05", "hours"), ("75", "top mph")]

  def test_numbers_of_a_short_drive(self):
    assert stats(Drive(duration=62, distance=500, top_speed=8), False)[1] == ("1", "minute")
    assert stats(Drive(duration=10, distance=500, top_speed=8), False)[1] == ("1", "minute")

  def test_alerts(self):
    assert [alerts_text(n) for n in (0, 1, 2)] == ["no alerts", "1 alert", "2 alerts"]

  def test_comes_up_after_a_drive(self):
    self.end_drive()
    assert isinstance(self.stack[-1], DriveGoodbye)
    assert self.stack[-1]._car == "Honda CR-V"

  def test_not_without_a_real_drive(self):
    assert not worth_showing(Drive(duration=60, distance=50))
    for drive in (None, Drive(duration=60, distance=50)):
      self.end_drive(drive)
      assert self.stack == [self.main]

  def test_not_when_turned_off(self):
    with mock.patch.object(ui_state, "drive_recap", False):
      self.end_drive()
    assert self.stack == [self.main]

  def test_not_over_anything_else_that_is_open(self):
    settings = object()
    self.stack.append(settings)
    self.end_drive()
    assert self.stack == [self.main, settings]

  def test_unknown_car_has_no_name(self):
    with mock.patch.object(ui_state, "CP", None):
      self.end_drive()
    assert self.stack[-1]._car == ""

  def test_starting_the_car_takes_it_away(self):
    self.end_drive()
    self.stack[-1]._update_state()
    assert len(self.stack) == 2
    with mock.patch.object(ui_state, "ignition", True):
      self.stack[-1]._update_state()
    assert self.stack == [self.main]

  def in_park(self, drive: Drive | None = FIRST, parked: bool = True):
    with mock.patch.object(ui_state, "ignition", True), mock.patch.object(ui_state, "parked", parked):
      self.end_drive(drive)
      if self.stack[-1] is not self.main:
        self.stack[-1]._update_state()

  def test_comes_up_in_park_and_leaves_with_it(self):
    self.in_park()
    screen = self.stack[-1]
    assert isinstance(screen, DriveGoodbye)
    for _ in range(100):
      self.clock += 1
      self.in_park(None)
    assert self.stack[-1] is screen  # as long as you sit there
    self.in_park(None, parked=False)
    assert self.stack == [self.main]

  def test_stays_when_the_car_goes_off(self):
    self.in_park()
    screen = self.stack[-1]
    self.end_drive(None)
    screen._update_state()
    assert self.stack == [self.main, screen]

  def test_never_covers_an_alert(self):
    self.alert = object()
    self.in_park()
    assert self.stack == [self.main]
    self.alert = None
    self.in_park(None)  # it waited
    assert isinstance(self.stack[-1], DriveGoodbye)
    self.alert = object()
    self.in_park(None)
    assert self.stack == [self.main]
    self.alert = None
    self.in_park(None)  # and does not come back
    assert self.stack == [self.main]

  def test_drops_it_when_you_drive_off_during_an_alert(self):
    self.alert = object()
    self.in_park()
    self.in_park(None, parked=False)
    self.alert = None
    self.in_park(None)
    assert self.stack == [self.main]

  def test_waits_through_an_alert_until_the_car_is_off(self):
    self.alert = object()
    self.in_park()
    self.end_drive(None)  # nothing on the driving screen counts anymore
    assert isinstance(self.stack[-1], DriveGoodbye)

  def live_at(self, meters: float, home: bool = True):
    """The drive ended this far from home."""
    whereabouts = Whereabouts()
    whereabouts.add(self.clock, FIRST.distance, HOME[0] + meters / METERS_PER_DEGREE, HOME[1], 5.0)
    for name, value in {"whereabouts": whereabouts, "home": HOME if home else None, "home_welcome": True, "season_scenes": True}.items():
      patcher = mock.patch.object(ui_state, name, value)
      patcher.start()
      self.addCleanup(patcher.stop)

  def test_welcome_home(self):
    for meters, home, welcome in ((20, True, True), (3000, True, False), (20, False, False)):
      self.live_at(meters, home)
      self.in_park()
      assert isinstance(self.stack.pop(), WelcomeHome) == welcome, (meters, home)
      self.end = DriveEnd(self.main)

  def test_welcome_home_switched_off(self):
    self.live_at(20)
    with mock.patch.object(ui_state, "home_welcome", False):
      self.in_park()
    assert type(self.stack[-1]) is DriveGoodbye

  def test_welcome_home_is_the_same_recap(self):
    self.live_at(20)
    self.turn_on("drive_records", "smooth_score")
    self.in_park()
    screen = self.stack[-1]
    assert isinstance(screen, WelcomeHome) and len(screen._pages) == 3 and screen._car == "Honda CR-V"
    assert screen._picture is CAR_PICTURES["HONDA_CRV_6G"]
    self.clock += OPENING - 0.1
    assert screen._elapsed < drive_goodbye.SUNSET_SECONDS
    self.clock += 0.2
    assert screen._elapsed > drive_goodbye.SUNSET_SECONDS
    self.in_park(None, parked=False)
    assert self.stack == [self.main]

  def test_welcome_home_never_covers_an_alert(self):
    self.live_at(20)
    self.in_park()
    self.alert = object()
    self.in_park(None)
    assert self.stack == [self.main]

  def test_a_tap_skips_the_house(self):
    self.live_at(20)
    self.in_park()
    screen = self.stack[-1]
    screen._handle_mouse_release(None)
    self.clock += 0.02
    assert screen._elapsed > drive_goodbye.SUNSET_SECONDS and self.stack[-1] is screen

  def test_the_house_is_there_without_a_picture_of_the_car(self):
    self.live_at(20)
    with mock.patch.object(ui_state, "CP", None):
      self.in_park()
    assert isinstance(self.stack[-1], WelcomeHome) and self.stack[-1]._picture is None

  def test_your_own_house_when_there_is_a_picture_of_it(self):
    self.live_at(20)
    with mock.patch.object(home_picture, "find", lambda december: Path("home.npz")):
      self.in_park()
      screen = self.stack.pop()
      assert screen._home_pictures is not None
    self.end = DriveEnd(self.main)
    with mock.patch.object(home_picture, "find", lambda december: None):
      self.in_park()
    assert self.stack[-1]._home_pictures is None

  def test_the_drawn_house_when_the_picture_is_no_good(self):
    self.live_at(20)
    with mock.patch.object(home_picture, "find", lambda december: Path("home.npz")):
      self.in_park()
    screen, drawn = self.stack[-1], []
    screen._home_pictures.textures = list  # it never gets there
    screen._draw_car = lambda *args: drawn.append("car")
    with mock.patch.object(welcome_home, "House", lambda *args: SimpleNamespace(draw=lambda: drawn.append("house"))), \
         mock.patch.object(welcome_home, "rl", mock.MagicMock(get_time=lambda: self.clock)), \
         mock.patch.object(screen, "_scene", mock.MagicMock(cx=300.0, h=240.0, half=200.0)), mock.patch.object(screen, "_snow", None), \
         mock.patch.object(screen, "_text"):
      screen._render_opening(SimpleNamespace(x=0, y=0, width=536, height=240), 0.1)
      assert drawn == []  # it may still come
      self.clock += welcome_home.PICTURE_WAIT + 0.1
      screen._render_opening(SimpleNamespace(x=0, y=0, width=536, height=240), 1.0)
    assert drawn == ["house", "car"]

  def test_snow_only_in_december_and_with_the_seasons_on(self):
    self.live_at(20)
    for december, seasons, holiday in ((True, True, True), (False, True, False), (True, False, False)):
      with mock.patch.object(drive_goodbye, "is_snow_season", lambda december=december: december), mock.patch.object(ui_state, "season_scenes", seasons):
        self.in_park()
      assert self.stack.pop()._holiday == holiday
      self.end = DriveEnd(self.main)

  def test_electric_miles_text(self):
    assert electric_text(replace(FIRST, electric=3000), False) == "1.9 mi electric"
    assert electric_text(replace(FIRST, electric=3000), True) == "3.0 km electric"

  def test_faster_in_park(self):
    self.in_park()
    screen = self.stack[-1]
    self.assertAlmostEqual(screen._opening, drive_goodbye.SUNSET_SECONDS / drive_goodbye.PARK_PACE)
    seen = []
    for _ in range(80):
      self.clock += 0.05
      seen.append(screen._elapsed)
    steps = [b - a for a, b in pairwise(seen)]
    assert min(steps) > 0.049 and max(steps) < 0.101  # no jump where it goes over to the recap
    self.assertAlmostEqual(seen[-1], drive_goodbye.SUNSET_SECONDS + 4.0 - screen._opening)

  def test_driving_on_after_park_is_saved_as_one_drive(self):
    self.turn_on("drive_records", "smooth_score")
    self.in_park()
    self.stack[:] = [self.main]
    self.in_park(replace(FIRST, distance=FIRST.distance + 1000, again=True))
    screen = self.stack[-1]
    log = DriveLog.load(self.saved[PARAM])
    (day,) = log.days.values()
    assert log.drives == 1 and day.drives == 1 and day.distance == FIRST.distance + 1000
    assert screen._saved.week.drives == 1 and screen._saved.smooth_before is None
    self.stack[:] = [self.main]
    self.in_park(replace(FIRST, distance=700))  # the next one adds up
    log = DriveLog.load(self.saved[PARAM])
    (day,) = log.days.values()
    assert log.drives == 2 and day.distance == FIRST.distance + 1700

  def test_another_spot_is_saved_but_not_shown(self):
    self.turn_on("drive_records")
    self.in_park()
    self.stack[:] = [self.main]
    self.in_park(replace(FIRST, distance=FIRST.distance + 200, again=True))
    assert self.stack == [self.main]
    (day,) = DriveLog.load(self.saved[PARAM]).days.values()
    assert day.distance == FIRST.distance + 200 and day.drives == 1

  def test_a_real_drive_after_moving_the_car_is_shown(self):
    self.turn_on("drive_records")
    self.in_park(Drive(duration=60, distance=50))
    assert self.stack == [self.main] and PARAM not in self.saved
    self.in_park(replace(FIRST, again=True))
    assert isinstance(self.stack[-1], DriveGoodbye) and DriveLog.load(self.saved[PARAM]).drives == 1

  def test_tap_skips_to_the_recap_and_another_one_closes(self):
    self.end_drive()
    screen = self.stack[-1]
    self.clock += 1
    screen._handle_mouse_release(None)
    assert self.stack[-1] is screen
    self.assertAlmostEqual(screen._elapsed, drive_goodbye.SUNSET_SECONDS)
    self.clock += 1
    screen._handle_mouse_release(None)
    assert self.stack == [self.main]

  def test_home_slides_into_place_underneath_first(self):
    self.end_drive()
    screen = self.stack[-1]
    assert not screen.covers_screen
    self.clock += drive_goodbye.COVER_SECONDS + 0.1
    assert screen.covers_screen

  def turn_on(self, *names: str):
    for name in names:
      patcher = mock.patch.object(ui_state, name, True)
      patcher.start()
      self.addCleanup(patcher.stop)

  def test_pages_follow_the_switches(self):
    for names, pages in (((), 1), (("drive_records",), 2), (("smooth_score",), 3)):
      self.turn_on(*names)
      self.end_drive()
      assert len(self.stack.pop()._pages) == pages

  def test_order_of_all_the_pages(self):
    self.turn_on("drive_records", "smooth_score", "drive_art")
    with mock.patch.object(ui_state.state_watch, "visited", ["CO", "WY"]):
      self.end_drive(replace(FIRST, places=list(PLACES), new_states=["WY"]))
    screen = self.stack[-1]
    assert len(screen._pages) == 5 and screen._art_page == 1 and screen._map.new == ["WY"]
    assert screen._pages[:3] == [screen._render_recap, screen._render_art, screen._render_states]

  def test_no_page_for_states_you_know(self):
    with mock.patch.object(ui_state.state_watch, "visited", ["CO"]):
      self.end_drive()
      assert len(self.stack.pop()._pages) == 1
      with mock.patch.object(ui_state, "state_lines", False):
        self.end_drive(replace(FIRST, new_states=["CO"]))
    assert len(self.stack[-1]._pages) == 1

  def test_where_you_went_is_forgotten(self):
    for art in (True, False):
      drive = replace(FIRST, places=list(PLACES))
      with mock.patch.object(ui_state, "drive_art", art):
        self.end_drive(drive)
      assert drive.places == []
      screen = self.stack.pop()
      screen.hide_event()
      assert screen._art is None or screen._art._line is None
    assert "39.7" not in str(self.saved.get(PARAM)) and "places" not in repr(replace(FIRST, places=list(PLACES)))

  def test_drive_art_is_never_the_page_that_stays(self):
    self.turn_on("drive_art")
    self.end_drive(replace(FIRST, places=list(PLACES)))
    screen, seen = self.stack[-1], []
    while self.stack[-1] is screen and len(seen) < 600:
      self.clock += 0.1
      screen._update_state()
      seen.append(screen._page)
    assert self.stack == [self.main] and seen.count(1) * 0.1 > drive_goodbye.drive_art.SECONDS - 0.5

  def with_shot(self, ready: bool = True) -> Shot:
    shot = object.__new__(Shot)
    shot.distance = 8000.0
    for patcher in (mock.patch.object(ui_state.shot_watch, "_best", shot),
                    mock.patch.object(shots_page.ShotView, "start", lambda view: None),
                    mock.patch.object(shots_page.ShotView, "ready", ready)):
      patcher.start()
      self.addCleanup(patcher.stop)
    return shot

  def turn_pages(self, seconds: float) -> list[int]:
    screen, seen = self.stack[-1], []
    for _ in range(round(seconds * 10)):
      self.clock += 0.1
      screen._update_state()
      seen.append(screen._page)
      if self.stack[-1] is not screen:
        break
    return seen

  def test_shot_of_the_day_is_after_the_numbers(self):
    shot = self.with_shot()
    self.turn_on("drive_records", "drive_art")
    self.end_drive(replace(FIRST, places=list(PLACES)))
    screen = self.stack[-1]
    assert self.kept == [(shot, False)]
    assert screen._pages[:3] == [screen._render_recap, screen._render_shot, screen._render_art] and len(screen._pages) == 4
    seen = self.turn_pages(60)
    assert set(seen) == {0, 1, 2, 3} and abs(seen.count(1) * 0.1 - shots_page.SECONDS) < 0.2

  def test_drive_art_is_still_done_before_you_turn_the_car_off(self):
    self.with_shot()
    self.turn_on("drive_art")
    with mock.patch.object(ui_state, "ignition", True), mock.patch.object(ui_state, "parked", True):
      self.end_drive(replace(FIRST, places=list(PLACES)))
      seen = self.turn_pages(30)
      drawn = 1.0 + seen.index(2) * 0.1 + drive_goodbye.drive_art.BEGIN + drive_goodbye.drive_art.DRAW  # it takes a second in park to come up
    assert drawn < 17.5

  def test_a_shot_that_is_the_last_page_stays(self):
    self.with_shot()
    self.end_drive()
    screen = self.stack[-1]
    assert self.turn_pages(60)[-1] == 1 and self.stack[-1] is screen

  def test_without_the_picture_its_page_is_left_out(self):
    self.with_shot(ready=False)
    self.end_drive()
    screen = self.stack[-1]
    assert set(self.turn_pages(60)) == {0} and self.stack[-1] is screen  # the numbers stay, as they would without a shot
    self.stack.pop()
    self.turn_on("drive_records")
    self.end_drive()
    assert set(self.turn_pages(60)) == {0, 2} and self.stack[-1]._page_before == 0

  def test_no_shot_no_page(self):
    self.end_drive()
    assert len(self.stack.pop()._pages) == 1 and self.kept == [(None, False)]
    self.with_shot()
    with mock.patch.object(ui_state, "drive_shots", False):
      self.end_drive()
    assert len(self.stack[-1]._pages) == 1 and self.kept[-1] == (None, False)

  def test_shot_is_saved_with_the_recap_off_but_not_without_a_real_drive(self):
    shot = self.with_shot()
    with mock.patch.object(ui_state, "drive_recap", False):
      self.end_drive(replace(FIRST, again=True))
      self.end_drive(Drive(duration=60, distance=50))
    assert self.stack == [self.main] and self.kept == [(shot, True)]

  def test_line_on_the_shot(self):
    shot = self.with_shot()
    assert [drive_goodbye.into_drive_text(shot, metric) for metric in (False, True)] == ["5.0 miles in", "8.0 km in"]

  def test_line_under_the_drive_art(self):
    assert drive_goodbye.line_text(FIRST, False) == "2.5 miles, 9 minutes"

  def test_nothing_is_saved_when_both_are_off(self):
    self.end_drive()
    assert PARAM not in self.saved

  def test_saved_with_the_recap_off(self):
    self.turn_on("drive_records")
    with mock.patch.object(ui_state, "drive_recap", False):
      self.end_drive()
    assert self.stack == [self.main] and DriveLog.load(self.saved[PARAM]).drives == 1

  def test_too_short_to_save(self):
    self.turn_on("drive_records", "smooth_score")
    self.end_drive(Drive(duration=60, distance=50))
    assert PARAM not in self.saved

  def test_the_recap_comes_up_even_if_saving_fails(self):
    self.turn_on("drive_records", "smooth_score")
    with mock.patch.object(DriveLog, "load", side_effect=RuntimeError), mock.patch.object(drive_goodbye.cloudlog, "exception") as report:
      self.end_drive()
    assert isinstance(self.stack[-1], DriveGoodbye)
    report.assert_called_once()

  def test_no_places_or_times_are_saved(self):
    self.turn_on("drive_records", "smooth_score")
    self.end_drive()
    log = self.saved[PARAM]
    assert set(log) == {"days", "bests", "drives"} and set(log["bests"]) <= {str(best) for best in Best}
    (day, totals), = log["days"].items()
    assert datetime.date.fromisoformat(day) and len(totals) == 4

  def test_pages_turn_by_themselves_and_the_last_one_stays(self):
    self.turn_on("drive_records", "smooth_score")
    self.end_drive()
    screen, seen = self.stack[-1], []
    for _ in range(60 * 10):
      self.clock += 0.1
      screen._update_state()
      seen.append(screen._page)
    assert seen == sorted(seen) and set(seen) == {0, 1, 2} and self.stack[-1] is screen
    assert seen.index(1) * 0.1 > drive_goodbye.SUNSET_SECONDS + 5

  def test_taps_turn_the_pages_and_the_last_one_closes(self):
    self.turn_on("drive_records", "smooth_score")
    self.end_drive()
    screen = self.stack[-1]
    for page in (0, 1, 2):
      self.clock += 1
      screen._handle_mouse_release(None)
      assert self.stack[-1] is screen and screen._page == page
    self.clock += 1
    screen._handle_mouse_release(None)
    assert self.stack == [self.main]

  def test_record_texts(self):
    assert drive_goodbye.record_text(Record(Best.STEERED, 16 * 60), False) == ("Longest steered stretch", "16 min")
    assert drive_goodbye.record_text(Record(Best.STEERED, 75 * 60), False) == ("Longest steered stretch", "1 h 15 min")
    assert drive_goodbye.record_text(Record(Best.DISTANCE, 80_467), False) == ("Longest drive", "50.0 miles")
    assert drive_goodbye.record_text(Record(Best.DISTANCE, 80_467), True) == ("Longest drive", "80.5 km")

  def test_score_texts(self):
    assert [drive_goodbye.brakes_text(n) for n in (0, 1, 3)] == ["No hard brakes", "1 hard brake", "3 hard brakes"]
    assert [drive_goodbye.against_best_text(90, before) for before in (None, 80, 90, 91, 95)] == \
           ["Your first score", "A new best", "Same as your best", "1 point from your best", "5 points from your best"]

  def test_first_drive_has_no_record_to_tell(self):
    assert Saved().record is None and drive_goodbye.DriveGoodbye(FIRST, "")._saved == Saved()
