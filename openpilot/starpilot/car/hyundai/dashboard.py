"""Optional Hyundai dashboard observations; never a longitudinal control grant."""
import time

from opendbc.car.dashboard_speed_limit import Status
from opendbc.car.hyundai.values import HyundaiFlags
from opendbc.car.hyundai.palisade_dashboard import TrafficSign, fresh_fuel, fresh_traffic_sign
from openpilot.cereal import messaging
from openpilot.starpilot.car.mazda.dashboard import write_stop_sign

DRIVE_MODE_MAX_AGE_NS = 2_000_000_000
DRIVE_MODE_ECO = 4
DRIVE_MODE_SPORT = 5


def capable(cp):
  return cp.brand == 'hyundai' and bool(int(cp.flags) & HyundaiFlags.CANFD) and not cp.notCar


def compose(cp, parsed, state, message, *, car_state_stamp):
  message = write_palisade_diagnostic(parsed, state, message, car_state_stamp=car_state_stamp)
  message = write_palisade_traffic_sign(parsed, state, message, car_state_stamp=car_state_stamp)
  message = write_palisade_fuel(parsed, state, message)
  if not capable(cp):
    return message
  message = write_stop_sign(parsed, state, message, car_state_stamp=car_state_stamp)
  return write_drive_mode(parsed, state, message)


def write_palisade_traffic_sign(parsed, state, message, *, car_state_stamp):
  if not (getattr(parsed, 'palisade_dashboard_enabled', False) or
          getattr(parsed, 'palisade_dashboard_diagnostic', None) is not None):
    return message
  if message is None:
    message = messaging.new_message('starpilotCarState', valid=bool(state.canValid), logMonoTime=car_state_stamp)
    message.starpilotCarState.sourceCarStateMonoTime = car_state_stamp
  # The numeric school-zone limit continues through the qualified SLC source,
  # including confirmation and arbitration. This companion is not authority.
  sign = TrafficSign.NONE
  if state.canValid and not state.canTimeout:
    before = time.monotonic_ns()
    boot = time.clock_gettime_ns(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC))
    after = time.monotonic_ns()
    if 0 <= after - before <= 1_000_000:
      sign = fresh_traffic_sign(getattr(parsed, 'palisade_traffic_sign', None),
                                now_boot_ns=boot, now_mono_ns=before, car_state_stamp=car_state_stamp)
  message.starpilotCarState.palisadeTrafficSign = int(sign)
  return message


def write_palisade_fuel(parsed, state, message):
  """Display and logging only; nothing in the driving path reads fuel."""
  if message is None or not state.canValid or state.canTimeout:
    return message
  boot = time.clock_gettime_ns(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC))
  fuel = fresh_fuel(getattr(parsed, 'palisade_fuel', None), now_boot_ns=boot)
  if fuel is not None:
    message.starpilotCarState.palisadeFuelPercent = fuel.percent
    if fuel.range_miles is not None:
      message.starpilotCarState.palisadeRangeMiles = fuel.range_miles
  return message


def write_palisade_diagnostic(parsed, state, message, *, car_state_stamp):
  tracker = getattr(parsed, 'palisade_dashboard_diagnostic', None)
  if tracker is None:
    return message
  if message is None:
    message = messaging.new_message('starpilotCarState', valid=bool(state.canValid), logMonoTime=car_state_stamp)
    message.starpilotCarState.sourceCarStateMonoTime = car_state_stamp
  # Legacy companion field is display/logging only. Never populate the
  # qualified slcDashboardObservation or alter the SLC dashboard tracker.
  observation = tracker.observation
  message.starpilotCarState.dashboardSpeedLimit = 0.0
  if (state.canValid and not state.canTimeout and observation.status is Status.VALID and
      0 < observation.observed_ns <= car_state_stamp <= observation.valid_until_ns):
    message.starpilotCarState.dashboardSpeedLimit = observation.speed_mps
  return message


def write_drive_mode(parsed, state, message):
  observation = getattr(parsed, 'drive_mode', None)
  if type(observation) is not tuple or len(observation) != 2 or not state.canValid or state.canTimeout:
    return message
  mode, stamp = observation
  age = time.clock_gettime_ns(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC)) - stamp
  if 0 <= age <= DRIVE_MODE_MAX_AGE_NS:
    message.starpilotCarState.ecoGear = mode == DRIVE_MODE_ECO
    message.starpilotCarState.sportGear = mode == DRIVE_MODE_SPORT
  return message
