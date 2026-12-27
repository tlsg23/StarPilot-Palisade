"""Dashboard-only eligibility for the 2023-25 US Palisade HDA II.

Never use a diagnostic profile for speed-limit control, firmware matching,
or control authority. The shared platform also contains Kia Telluride.
"""
from enum import Enum
import re

from opendbc.car import structs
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
