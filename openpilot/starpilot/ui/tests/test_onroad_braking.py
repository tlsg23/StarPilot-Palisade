import copy
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import pytest

from openpilot.starpilot.system.starport.projection_layout import default_layout_for_viewport, projection_customization, validate_layout_for_viewport
from openpilot.starpilot.ui import onroad_braking
from openpilot.starpilot.ui.braking_reason import HOLD_NS, BrakeReason, BrakingReasonTracker, classify, stop_episode
from openpilot.starpilot.ui.layout_preview_renderer import sample_state
from openpilot.starpilot.ui.onroad_customization import default_document
from openpilot.starpilot.ui.onroad_state import AlertSize

VIEWPORT = (1920, 1080)
STEP = 50_000_000
CAR = NS(vEgo=16., vCruise=72., brakePressed=False)  # 36 mph, set to 45 mph


def plan(source='cruise', accel=-1., stop=False):
  return NS(longitudinalPlanSource=source, aTarget=accel, shouldStop=stop, modelMonoTime=900)


def lead(distance=29., relative=-3., speed=13., accel=-1.5, radar=True, present=True):
  return NS(dRel=distance, vRel=relative, vLead=speed, aLeadK=accel, radar=radar, present=present)


def leads(one, two=None):
  return NS(leadOne=one, leadTwo=two or lead(present=False))


def slc(mps):
  return NS(hasCeiling=True, effectiveCap=mps)


@pytest.mark.parametrize('value,title,detail', (
  (lead(), 'Car ahead', '95 ft, slowing'),
  (lead(speed=0., relative=-16.), 'Car ahead', '95 ft, stopped'),
  (lead(accel=0.), 'Car ahead', '95 ft, closing 7 mph'),
  (lead(accel=0., relative=0., radar=False), 'Car ahead', '95 ft, camera only'),
  (lead(present=False), 'Car ahead', ''),
  (lead(distance=float('nan')), 'Car ahead', ''),
))
def test_lead(value, title, detail):
  reason = classify(plan('lead0'), car=CAR, radar=leads(value))
  assert (reason.title, reason.detail) == (title, detail)


def test_second_lead_and_metric():
  assert classify(plan('lead1'), car=CAR, radar=leads(lead(), lead(distance=50.)), metric=True).detail == '50 m, slowing'


def test_model_names_only_a_nearby_car():
  def detail(car_ahead, **kw):
    return classify(plan('e2e', **kw), car=CAR, radar=leads(car_ahead)).detail
  assert detail(lead()) == 'Car ahead 95 ft'
  assert detail(lead(distance=120.)) == detail(lead(present=False)) == 'No car ahead'
  assert detail(lead(present=False), stop=True) == 'Expects a stop'


def test_cruise_causes():
  def read(**kw):
    reason = classify(plan(), car=kw.pop('car', CAR), **kw)
    return reason.title, reason.detail
  assert read(stopping=True, sign_seen=True, slc=slc(10.)) == ('Enhanced Stops', 'Stop sign seen')
  assert read(stopping=True) == ('Enhanced Stops', 'Stop ahead')
  assert read(curve=NS(applied=True, controlling=True)) == ('Curve', '')
  assert read(slc=slc(13.4)) == ('Speed limit', 'Slowing to 30 mph')
  assert read(car=NS(vEgo=25., vCruise=72.)) == ('Set speed', 'Slowing to 45 mph')
  # A limit at or above our speed is never the cause.
  assert read(slc=slc(16.1), stops_enabled=True) == ('Enhanced Stops', 'Possible stop ahead')
  assert read(slc=slc(16.1)) == read(slc=slc(16.1), stops_enabled=True, navigating=True) == ('Speed control', '')


def test_stop_episode_needs_the_same_plan():
  stop = NS(version=1, driveStartMonoTime=100, forceStopEpisodeMonoTime=500, modelMonoTime=900)
  assert stop_episode(stop, plan(), drive_id=100)
  assert not stop_episode(stop, plan(), drive_id=101)
  assert not stop_episode(NS(**{**vars(stop), 'forceStopEpisodeMonoTime': 0}), plan(), drive_id=100)
  assert not stop_episode(NS(**{**vars(stop), 'modelMonoTime': 901}), plan(), drive_id=100)
  assert not stop_episode(None, plan(), drive_id=100)


class Drive:
  def __init__(self):
    self.tracker, self.now = BrakingReasonTracker(), 10_000_000_000

  def step(self, count=1, *, source='lead0', accel=-1., active=True, drive=1, car=CAR):
    for _ in range(count):
      self.now += STEP
      reason = self.tracker.update(self.now, drive=drive, active=active, plan=plan(source, accel), car=car, radar=leads(lead()))
    return reason


def test_only_real_braking_shows_then_lingers():
  drive = Drive()
  assert drive.step(40, accel=-.1) is None
  assert drive.step(5, accel=-.2) is None
  assert drive.step(3, accel=-.2).active
  assert drive.step(20, accel=-.1).active  # Easing off keeps the same card.
  held = drive.step(accel=.1)
  assert held.title == 'Car ahead' and not held.active
  assert drive.step(HOLD_NS // STEP - 2, active=False) is not None
  assert drive.step(2, active=False) is None


def test_cause_changes_without_flicker():
  drive = Drive()
  drive.step(10)
  assert drive.step(5, source='e2e').kind == 'lead'
  drive.step()
  assert drive.step(9, source='e2e').kind == 'lead'
  assert drive.step(2, source='e2e').kind == 'model'


def test_settling_onto_the_limit_keeps_naming_the_limit():
  drive = Drive()

  def step(count, speed, accel, **kw):
    for _ in range(count):
      drive.now += STEP
      reason = drive.tracker.update(drive.now, drive=1, active=True, plan=plan('cruise', accel), car=NS(vEgo=speed, vCruise=137., brakePressed=False),
                                    slc=slc(16.), stops_enabled=True, **kw)
    return reason
  assert step(10, 18., -.6).detail == 'Slowing to 36 mph'
  assert step(40, 16.3, -.25).title == 'Speed limit'
  assert step(1, 16.1, -.05).title == 'Speed limit'
  step(HOLD_NS // STEP + 10, 16., 0.)
  assert step(40, 16.2, -.3) is None  # Only holding the limit, as on a downhill.
  step(10, 18., -.6)
  # Harder braking at the limit, or a committed stop, is a new cause.
  step(10, 18., -.6)
  assert step(12, 16.2, -1.2).detail == 'Possible stop ahead'
  step(HOLD_NS // STEP + 10, 16., 0.)
  step(10, 18., -.6)
  assert step(12, 16.2, -.3, stopping=True).title == 'Enhanced Stops'


def test_new_drive_and_standstill_clear_it():
  drive = Drive()
  assert drive.step(10) is not None
  assert drive.step(drive=2, active=False) is None
  drive.step(10, drive=2)
  assert drive.step(HOLD_NS // STEP + 10, drive=2, car=NS(vEgo=0., vCruise=72., brakePressed=True)) is None


def test_card_starts_off_and_joins_older_layouts_only_on_starport():
  document = default_layout_for_viewport(VIEWPORT)
  assert document['widgets']['braking']['enabled'] is False
  old = copy.deepcopy(document)
  del old['widgets']['braking']
  assert validate_layout_for_viewport(old, VIEWPORT)['widgets']['braking'] == document['widgets']['braking']
  assert all('braking' not in layout for layout in default_document()['layouts'].values())


@pytest.mark.parametrize('reason,texts', (
  (BrakeReason('lead', 'Car ahead', '95 ft, slowing', 1.), ['Car ahead', '95 ft, slowing']),
  (BrakeReason('curve', 'Curve', active=False), ['Curve']), (None, [])))
def test_card_text(reason, texts):
  document = default_layout_for_viewport(VIEWPORT)
  fonts = Mock()
  fonts.measure.return_value = NS(width=100)
  with patch.object(onroad_braking, 'rl', Mock(wraps=onroad_braking.rl, draw_rectangle_rounded=Mock())):
    for enabled in (False, True):
      document['widgets']['braking']['enabled'] = enabled
      customization = projection_customization(document, default_document())
      onroad_braking.render_braking(fonts, replace(sample_state('general', customization), brake_reason=reason))
      if not enabled:
        fonts.draw.assert_not_called()
  assert [call.args[0] for call in fonts.draw.call_args_list] == texts


@pytest.mark.parametrize('size,y,visible', (
  (AlertSize.SMALL, 500, True), (AlertSize.MID, 500, True), (AlertSize.FULL, 500, False),
  (AlertSize.SMALL, 720, False), (AlertSize.MID, 560, False), (AlertSize.NONE, 940, True)))
def test_card_stays_beside_small_alerts(size, y, visible):
  document = default_layout_for_viewport(VIEWPORT)
  document['widgets']['braking'].update(enabled=True, y=y)
  state = sample_state('general', projection_customization(document, default_document()))
  state = replace(state, brake_reason=BrakeReason('curve', 'Curve'), alert=replace(state.alert, size=size))
  fonts = Mock()
  fonts.measure.return_value = NS(width=100)
  with patch.object(onroad_braking, 'rl', Mock(wraps=onroad_braking.rl, draw_rectangle_rounded=Mock())):
    onroad_braking.render_braking(fonts, state)
  assert fonts.draw.called is visible


def test_driver_braking_takes_over_at_once_engaged_or_not():
  pressed = NS(vEgo=16., vCruise=72., brakePressed=True)
  drive = Drive()
  reason = drive.step(active=False, car=pressed)
  assert (reason.title, reason.detail, reason.active) == ("You're braking", '', True)
  drive = Drive()
  assert drive.step(10).kind == 'lead'
  assert drive.step(active=False, car=pressed).kind == 'driver'
  released = drive.step(active=False)
  assert released.kind == 'driver' and not released.active
  assert drive.step(8).kind == 'lead'  # StarPilot's own braking replaces the lingering card.
  assert Drive().step(10, active=False, car=NS(vEgo=0., vCruise=72., brakePressed=True)) is None
