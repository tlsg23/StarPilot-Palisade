"""Explain the planner's current slowdown for display. Reads published plans only; nothing here reaches control."""
from dataclasses import dataclass, replace
import math

START_ACCEL = -.15
END_ACCEL = -.05
START_NS = 300_000_000
SWITCH_NS = 500_000_000
HOLD_NS = 4_000_000_000
SIGN_NS = 5_000_000_000
STOPPED_MPS = .3
# A farther car is not why the model slows, so do not blame it.
# A speed cap this close to, or above, the car's speed cannot explain real braking.
CAP_MARGIN_MPS = .5
# Settling onto a speed limit or set speed brakes this gently; anything harder needs another cause.
SETTLE_DECEL = .5
MODEL_LEAD_SECONDS, MODEL_LEAD_MARGIN_M = 4., 10.


@dataclass(frozen=True)
class BrakeReason:
  kind: str
  title: str
  detail: str = ''
  decel: float = 0.  # m/s^2, positive while braking
  active: bool = True


def _speed(mps: float, metric: bool) -> str:
  return f'{round(mps * 3.6)} km/h' if metric else f'{round(mps * 2.23694)} mph'


def _distance(meters: float, metric: bool) -> str:
  if metric:
    return f'{round(meters)} m'
  feet = meters * 3.28084
  return f'{round(feet / 5) * 5 if feet >= 30 else round(feet)} ft'


def _usable(lead) -> bool:
  return lead is not None and lead.present and all(map(math.isfinite, (lead.dRel, lead.vRel, lead.vLead, lead.aLeadK)))


def _lead_detail(lead, metric: bool) -> str:
  parts = [_distance(max(0., lead.dRel), metric)]
  if lead.vLead < 1.:
    parts.append('stopped')
  elif lead.aLeadK < -.7:
    parts.append('slowing')
  elif lead.vRel < -1.:
    parts.append(f'closing {_speed(-lead.vRel, metric)}')
  if not lead.radar:
    parts.append('camera only')
  return ', '.join(parts)


def stop_episode(stop, plan, *, drive_id: int) -> bool:
  """True only for an Enhanced Stops commitment paired with this exact plan."""
  return bool(stop is not None and plan is not None and stop.version == 1 and
              0 < drive_id == stop.driveStartMonoTime < stop.forceStopEpisodeMonoTime <=
              stop.modelMonoTime == plan.modelMonoTime)


def classify(plan, *, car, radar=None, stopping=False, sign_seen=False, curve=None, slc=None, metric=False,
             stops_enabled=False, navigating=False) -> BrakeReason | None:
  """Name the input that set the plan's acceleration, or None while it only trims speed to hold a cap."""
  source = str(plan.longitudinalPlanSource)
  decel = max(0., -float(plan.aTarget))
  if source in ('lead0', 'lead1', 'lead2'):
    lead = None if radar is None else radar.leadTwo if source == 'lead1' else radar.leadOne
    return BrakeReason('lead', 'Car ahead', _lead_detail(lead, metric) if _usable(lead) else '', decel)
  if source == 'e2e':
    lead = None if radar is None else radar.leadOne
    if _usable(lead) and lead.dRel < car.vEgo * MODEL_LEAD_SECONDS + MODEL_LEAD_MARGIN_M:
      detail = f'Car ahead {_distance(max(0., lead.dRel), metric)}'
    else:
      detail = 'Expects a stop' if plan.shouldStop or stopping else 'No car ahead'
    return BrakeReason('model', 'Driving model', detail, decel)
  if stopping:
    return BrakeReason('stop', 'Enhanced Stops', 'Stop sign seen' if sign_seen else 'Stop ahead', decel)
  if curve is not None and curve.applied and curve.controlling:
    return BrakeReason('curve', 'Curve', '', decel)
  set_mps = car.vCruise / 3.6 if 0 < car.vCruise < 250 else None
  if (slc is not None and slc.hasCeiling and (set_mps is None or slc.effectiveCap < set_mps) and
      0 < slc.effectiveCap < car.vEgo - CAP_MARGIN_MPS):
    return BrakeReason('limit', 'Speed limit', f'Slowing to {_speed(slc.effectiveCap, metric)}', decel)
  if set_mps is not None and car.vEgo > set_mps + CAP_MARGIN_MPS:
    return BrakeReason('set', 'Set speed', f'Slowing to {_speed(set_mps, metric)}', decel)
  caps = [cap for cap in (set_mps, slc.effectiveCap if slc is not None and slc.hasCeiling else None) if cap]
  if caps and decel < SETTLE_DECEL and car.vEgo > min(caps) - CAP_MARGIN_MPS:
    return None
  # Enhanced Stops lowers the target speed before it commits to a stop, and the plan does not name it.
  # With every published cap above our speed, and no route, it is the input left.
  if stops_enabled and not navigating:
    return BrakeReason('stop', 'Enhanced Stops', 'Possible stop ahead', decel)
  return BrakeReason('speed', 'Speed control', '', decel)


class BrakingReasonTracker:
  """Steady the reason: no blips, no flicker between equal causes, and a short hold so it can be read."""

  def __init__(self):
    self._reset(None)

  def _reset(self, drive):
    self._drive = drive
    self._shown: BrakeReason | None = None
    self._active_ns = 0
    self._candidate: tuple[str, int] | None = None
    self._sign_ns = 0

  def _release(self, now_ns: int) -> BrakeReason | None:
    self._candidate = None
    if self._shown is not None:
      self._shown = replace(self._shown, active=False, decel=0.) if now_ns - self._active_ns < HOLD_NS else None
    return self._shown

  def update(self, now_ns: int, *, drive, active: bool, plan, car, radar=None, stopping=False, sign_now=False,
             curve=None, slc=None, metric=False, stops_enabled=False, navigating=False) -> BrakeReason | None:
    if drive != self._drive or now_ns < self._active_ns:
      self._reset(drive)
    if sign_now:
      self._sign_ns = now_ns
    if car is not None and car.brakePressed and car.vEgo >= STOPPED_MPS:
      self._candidate = None
      self._shown, self._active_ns = BrakeReason('driver', "You're braking"), now_ns
      return self._shown
    if self._shown is not None and self._shown.kind == 'driver':
      self._shown = replace(self._shown, active=False)
    target = float(plan.aTarget) if active and plan is not None and car is not None else math.nan
    threshold = END_ACCEL if self._shown is not None and self._shown.active else START_ACCEL
    if not math.isfinite(target) or target > threshold or car.vEgo < STOPPED_MPS:
      return self._release(now_ns)
    reason = classify(plan, car=car, radar=radar, stopping=stopping, curve=curve, slc=slc, metric=metric,
                      stops_enabled=stops_enabled, navigating=navigating,
                      sign_seen=0 < self._sign_ns and now_ns - self._sign_ns < SIGN_NS)
    if reason is None:
      # The last of a slowdown to a cap happens inside its margin and is still that slowdown. Otherwise it is not worth a card.
      if self._shown is None or not self._shown.active or self._shown.kind not in ('limit', 'set'):
        return self._release(now_ns)
      reason = replace(self._shown, decel=-target)
    if self._shown is not None and self._shown.active and self._shown.kind == reason.kind:
      self._candidate = None
      self._shown, self._active_ns = reason, now_ns
      return self._shown
    if self._candidate is None or self._candidate[0] != reason.kind:
      # A brake that is only now starting keeps its first time, whatever its cause does.
      starting = self._candidate is not None and not (self._shown is not None and self._shown.active)
      self._candidate = reason.kind, self._candidate[1] if starting else now_ns
    if now_ns - self._candidate[1] >= (SWITCH_NS if self._shown is not None and self._shown.active else START_NS):
      self._candidate = None
      self._shown, self._active_ns = reason, now_ns
    elif self._shown is not None and self._shown.active:
      self._shown, self._active_ns = replace(self._shown, decel=reason.decel), now_ns
    elif self._shown is not None and now_ns - self._active_ns >= HOLD_NS:
      self._shown = None
    return self._shown
