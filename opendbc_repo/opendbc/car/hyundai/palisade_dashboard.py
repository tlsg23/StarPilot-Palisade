"""Dashboard-only eligibility for the 2023-25 US Palisade HDA II.

Never use a diagnostic profile for speed-limit control, firmware matching,
or control authority. The shared platform also contains Kia Telluride.
"""
from dataclasses import dataclass
from enum import Enum, IntEnum
import math
import re

from opendbc.car import structs
from opendbc.car.dashboard_speed_limit import parser_expiry
from opendbc.car.hyundai.values import HyundaiFlags, is_blended


class DashboardProfile(Enum):
  DISABLED = "disabled"
  TRUSTED = "trusted"
  DIAGNOSTIC = "diagnostic"


# Only hardware families already present in the US LX2 platform firmware
# table. Software version/build date may vary, but arbitrary prefixes,
# other markets, missing hardware IDs and unknown part numbers are rejected.
_CAMERA_FAMILY = re.compile(rb"\xf1\x00LX2 MFC  AT USA LHD [0-9]\.[0-9]{2} [0-9]\.[0-9]{2} (99211-S(?:8150|8600|8700)) [0-9]{6}")
# Preserve exactly the four US versions admitted by the preceding dev gate.
# New additions to the general firmware table must not silently gain SLC trust.
_TRUSTED_CAMERAS = frozenset({
  b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.04 99211-S8150 220622",
  b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.01 99211-S8600 230817",
  b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.00 99211-S8700 240221",
  b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.02 99211-S8600 231207",
})


def dashboard_profile(CP) -> DashboardProfile:
  if not is_blended(CP) or not CP.flags & HyundaiFlags.CANFD_LKA_STEER_MSG:
    return DashboardProfile.DISABLED
  vin = str(getattr(CP, "carVin", ""))
  # A North American VIN, when retrieved, supplies an additional model-year
  # check. Empty/all-zero is the normal unavailable VIN; retain the platform
  # and camera checks in that case. VIN position 7 distinguishes 2010-2039.
  if vin not in ("", "0" * 17) and (not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin) or
                                   not vin[6].isalpha() or vin[9] not in "PRS"):
    return DashboardProfile.DISABLED
  ecu = structs.CarParams.Ecu.fwdCamera
  observed = {bytes(fw.fwVersion) for fw in CP.carFw
              if fw.ecu == ecu and fw.address == 0x7C4 and fw.brand == "hyundai" and not fw.subAddress and not fw.logging}
  if not observed:
    return DashboardProfile.DISABLED
  if observed <= _TRUSTED_CAMERAS:
    return DashboardProfile.TRUSTED
  families = [_CAMERA_FAMILY.fullmatch(version) for version in observed]
  # Mixed hardware identities or an unrecognized firmware string fail closed.
  if all(families) and len({match[1] for match in families}) == 1:
    return DashboardProfile.DIAGNOSTIC
  return DashboardProfile.DISABLED

class TrafficSign(IntEnum):
  NONE = 0
  SCHOOL_CROSSING = 1  # Video-correlated S1-1 sign; not proof that a school-zone limit is active.
  STOP = 8
  YIELD = 9
  DO_NOT_PASS = 16  # Video-correlated regulatory sign; observation only, not a passing-zone state.
  # Video-correlated W1-2 single curves; advisory only, not numeric limits.
  CURVE_RIGHT = 26
  CURVE_LEFT = 27
  # Video-correlated W1-4 signs on 2024 US LX2: both orange and yellow.
  # Direction is the first curve; these are warnings, not numeric limits.
  REVERSE_CURVE_RIGHT = 28
  REVERSE_CURVE_LEFT = 29


TRAFFIC_SIGN_MAX_AGE_NS = 250_000_000


def read_traffic_sign(parser):
  """Read the already-qualified, exact-size LKAS12 receive-only signal."""
  stamp, expiry = parser_expiry(parser, "LKAS12", "Sign_detected")
  if not 0 < stamp < expiry:
    return None
  try:
    raw = parser.vl["LKAS12"]["Sign_detected"]
    sign = TrafficSign(raw)
  except (KeyError, TypeError, ValueError):
    sign = TrafficSign.NONE
  return sign, stamp, expiry


def fresh_traffic_sign(observation, *, now_boot_ns, now_mono_ns, car_state_stamp):
  """Fail closed on stale/unknown evidence; bridge the same clocks as Mazda."""
  if type(observation) is not tuple or len(observation) != 3:
    return TrafficSign.NONE
  sign, stamp, expiry = observation
  if not isinstance(sign, TrafficSign) or not all(type(v) is int for v in (stamp, expiry, now_boot_ns, now_mono_ns, car_state_stamp)):
    return TrafficSign.NONE
  age = now_boot_ns - stamp
  source_mono_ns = now_mono_ns - age
  if (0 < stamp <= now_boot_ns <= expiry and 0 <= age <= TRAFFIC_SIGN_MAX_AGE_NS and
      0 < source_mono_ns <= car_state_stamp <= now_mono_ns):
    return sign
  return TrafficSign.NONE


@dataclass(frozen=True)
class FuelReading:
  percent: int
  range_miles: int | None
  stamp: int
  expiry: int


FUEL_SMOOTHING_S = 30.
FUEL_MAX_AGE_NS = 2_000_000_000
# A fill-up is a real step, not slosh. Follow it at once after it has held this long.
FUEL_STEP_PERCENT = 10
FUEL_STEP_HOLD_NS = 5_000_000_000


class FuelGauge:
  """Receive-only cluster fuel level and distance to empty, for display.

  The level moves a few percent with slosh and slope, so it is smoothed and the
  shown whole percent changes only once the smoothed level has clearly moved.
  """

  def __init__(self):
    self._last_ns = 0
    self._level: float | None = None
    self._shown = 0
    self._step_ns = 0

  def update(self, parser) -> FuelReading | None:
    stamp, expiry = parser_expiry(parser, "CLU15", "CF_Clu_FuelLevelPct")
    if not 0 < stamp < expiry:
      return None
    try:
      raw = parser.vl["CLU15"]["CF_Clu_FuelLevelPct"]
    except KeyError:
      return None
    if not 0 <= raw <= 100:
      return None
    if stamp > self._last_ns:
      self._smooth(raw, stamp)
      self._last_ns = stamp
    return FuelReading(self._shown, self._range(parser), stamp, expiry)

  def _smooth(self, raw, stamp):
    if self._level is None:
      self._level, self._shown = float(raw), int(raw)
      return
    if abs(raw - self._level) < FUEL_STEP_PERCENT:
      self._step_ns = 0
    elif not self._step_ns:
      self._step_ns = stamp
    elif stamp - self._step_ns >= FUEL_STEP_HOLD_NS:
      self._level, self._shown, self._step_ns = float(raw), int(raw), 0
      return
    self._level += (raw - self._level) * (1 - math.exp(-(stamp - self._last_ns) / 1e9 / FUEL_SMOOTHING_S))
    if abs(self._level - self._shown) >= .75:
      self._shown = round(self._level)

  @staticmethod
  def _range(parser) -> int | None:
    # Logged US cars report miles here. The unit with a km/h cluster is unknown, so show none.
    stamp, expiry = parser_expiry(parser, "CLU13", "CF_Clu_DTE")
    unit_stamp, unit_expiry = parser_expiry(parser, "CLU11", "CF_Clu_SPEED_UNIT")
    try:
      raw = parser.vl["CLU13"]["CF_Clu_DTE"]
      if 0 < stamp < expiry and 0 < unit_stamp < unit_expiry and parser.vl["CLU11"]["CF_Clu_SPEED_UNIT"] == 1 and 0 <= raw < 1000:
        return int(raw)
    except KeyError:
      pass
    return None


def fresh_fuel(reading, *, now_boot_ns) -> FuelReading | None:
  if isinstance(reading, FuelReading) and 0 <= now_boot_ns - reading.stamp <= FUEL_MAX_AGE_NS and now_boot_ns <= reading.expiry:
    return reading
  return None
