import math
from types import SimpleNamespace

from opendbc.can.parser import CANParser
from opendbc.car import structs
from opendbc.car.dashboard_speed_limit import Status, Tracker
from opendbc.car.hyundai.carstate import CarState, palisade_dashboard_qualified
from opendbc.car.hyundai.palisade_dashboard import DashboardProfile, dashboard_profile
from opendbc.car.hyundai.values import CAR, HyundaiFlags


def check_palisade_dashboard(*, diagnostic):
  cp = CANParser("hyundai_palisade_2023_generated", [("CLU11", 50), ("LKAS12", math.nan)], 1)
  cp.message_states[0x53E].require_exact_size = True
  car = SimpleNamespace(dashboard_limit=Tracker(), palisade_dashboard_enabled=not diagnostic,
                        palisade_dashboard_diagnostic=Tracker() if diagnostic else None)
  tracker = car.palisade_dashboard_diagnostic if diagnostic else car.dashboard_limit

  def sample(tick, speed, *, bus=1, length=8, unit=1):
    # The navigation-display byte is deliberately different.
    data = bytes([0, (tick % 16) << 4, 0, speed, 40, 3, 0, 0])[:length]
    packets = [(0x53E, data, bus)]
    if unit is not None:
      packets.insert(0, (0x4F1, bytes([0, 0, unit << 1, 0]), 1))
    cp.update([(tick * 100_000_000, packets)])
    CarState.update_palisade_dashboard_limit(car, cp)
    if diagnostic:
      assert car.dashboard_limit.observation.status == Status.UNKNOWN
      assert car.dashboard_limit.observation.speed_mps == 0.0
    return tracker.observation

  for tick in range(1, 15):
    obs = sample(tick, 45)
  assert obs.status == Status.VALID and math.isclose(obs.speed_mps, 45 * 0.44704)
  assert sample(15, 70, bus=2) == obs
  assert sample(16, 70, length=6) == obs
  assert sample(17, 0).status == Status.UNKNOWN
  assert sample(18, 255).status == Status.UNKNOWN
  assert sample(19, 35, unit=0).status == Status.UNKNOWN
  assert sample(20, 35).status == Status.VALID
  assert sample(23, 35, unit=None).status == Status.UNKNOWN
  assert sample(24, 37).status == Status.UNKNOWN
  obs = sample(25, 25)
  assert obs.status == Status.VALID and math.isclose(obs.speed_mps, 25 * 0.44704)
  for tick, speed in ((26, 35), (27, 45), (28, 70), (29, 80)):
    obs = sample(tick, speed)
    assert obs.status == Status.VALID and math.isclose(obs.speed_mps, speed * 0.44704)
  assert sample(49, 25, bus=0) == obs
  assert obs.valid_until_ns < 49 * 100_000_000


def test_palisade_dashboard():
  check_palisade_dashboard(diagnostic=False)


def test_palisade_dashboard_diagnostic_never_feeds_slc():
  check_palisade_dashboard(diagnostic=True)


def test_palisade_dashboard_qualification():
  def camera(version, *, logging=False):
    return SimpleNamespace(ecu=structs.CarParams.Ecu.fwdCamera, address=0x7C4, brand="hyundai",
                           subAddress=0, logging=logging, fwVersion=version)

  lx2 = camera(b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.01 99211-S8600 230817")
  telluride = camera(b"\xf1\x00ON  MFC  AT USA LHD 1.00 1.01 99211-S9160 230802")
  unknown = camera(b"\xf1\x00LX2 MFC  AT USA LHD unknown")
  def qualified(fw, *, model=CAR.HYUNDAI_PALISADE_2023, flags=HyundaiFlags.CANFD_LKA_STEER_MSG):
    return palisade_dashboard_qualified(SimpleNamespace(carFingerprint=model, flags=flags, carFw=fw))

  # Exact US LX2 HDA II front-camera firmware observed in the test drive.
  recorded_lx2 = camera(b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.02 99211-S8600 231207")
  unverified_lx2 = camera(b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.02 99211-S8600 231208")
  assert qualified([lx2])
  assert qualified([recorded_lx2])
  assert qualified([lx2, recorded_lx2])
  assert not qualified([unverified_lx2])
  assert not qualified([recorded_lx2, unverified_lx2])
  assert not qualified([recorded_lx2, telluride])
  assert not qualified([recorded_lx2], flags=0)
  assert not qualified([recorded_lx2], model=CAR.HYUNDAI_SONATA)
  assert not qualified([camera(recorded_lx2.fwVersion, logging=True)])
  assert not qualified([telluride])
  assert not qualified([])
  assert not qualified([unknown])
  assert not qualified([lx2, telluride])
  assert not qualified([lx2], flags=0)
  assert not qualified([lx2], model=CAR.HYUNDAI_SONATA)
  assert not qualified([camera(lx2.fwVersion, logging=True)])


def test_palisade_dashboard_discovery_scope():
  def camera(part, *, release=b"1.00 1.03", build=b"251101", prefix=b"LX2 MFC  AT USA LHD ", **overrides):
    attrs = dict(ecu=structs.CarParams.Ecu.fwdCamera, address=0x7C4, brand="hyundai",
                 subAddress=0, logging=False,
                 fwVersion=b"\xf1\x00" + prefix + release + b" " + part + b" " + build)
    return SimpleNamespace(**(attrs | overrides))

  def profile(*cameras, model=CAR.HYUNDAI_PALISADE_2023, flags=HyundaiFlags.CANFD_LKA_STEER_MSG, vin="0" * 17):
    return dashboard_profile(SimpleNamespace(carFingerprint=model, flags=flags, carFw=cameras, carVin=vin))

  for part in (b"99211-S8150", b"99211-S8600", b"99211-S8700"):
    assert profile(camera(part)) is DashboardProfile.DIAGNOSTIC
    for year in "PRS":
      assert profile(camera(part), vin="KM8R74GE0" + year + "U000001") is DashboardProfile.DIAGNOSTIC
  exact = ((b"99211-S8150", b"1.00 1.04", b"220622"),
           (b"99211-S8600", b"1.00 1.01", b"230817"),
           (b"99211-S8700", b"1.00 1.00", b"240221"),
           (b"99211-S8600", b"1.00 1.02", b"231207"))
  for part, release, build in exact:
    assert profile(camera(part, release=release, build=build)) is DashboardProfile.TRUSTED
  candidate = camera(b"99211-S8600")
  assert profile() is DashboardProfile.DISABLED
  assert profile(candidate, flags=0) is DashboardProfile.DISABLED
  assert profile(candidate, model=CAR.HYUNDAI_SONATA) is DashboardProfile.DISABLED
  for year in "LMNTVWXY":
    assert profile(candidate, vin="KM8R74GE0" + year + "U000001") is DashboardProfile.DISABLED
  assert profile(candidate, vin="not-a-vin") is DashboardProfile.DISABLED
  assert profile(candidate, camera(b"99211-S8700")) is DashboardProfile.DISABLED
  assert profile(candidate, camera(b"99211-S8600", build=b"250101")) is DashboardProfile.DIAGNOSTIC
  for rejected in (camera(b"99211-S9999"), camera(b"99211-S9160", prefix=b"ON  MFC  AT USA LHD "),
                   camera(b"99211-S8600", prefix=b"LX2 MFC  AT RUS LHD "), camera(b"99211-S8600", build=b"bad"),
                   camera(b"99211-S8600", release=b"unknown"), camera(b"99211-S8600", address=0x7C5),
                   camera(b"99211-S8600", logging=True), camera(b"99211-S8600", brand="kia"),
                   camera(b"99211-S8600", subAddress=1)):
    assert profile(rejected) is DashboardProfile.DISABLED
  assert profile(candidate, camera(b"99211-S9160", prefix=b"ON  MFC  AT USA LHD ")) is DashboardProfile.DISABLED


def test_palisade_traffic_sign_parser():
  from opendbc.car.hyundai.palisade_dashboard import TrafficSign, read_traffic_sign, fresh_traffic_sign
  cp = CANParser("hyundai_palisade_2023_generated", [("CLU11", 50), ("LKAS12", math.nan)], 1)
  cp.message_states[0x53E].require_exact_size = True
  car = SimpleNamespace(dashboard_limit=Tracker(), palisade_dashboard_enabled=True, palisade_dashboard_diagnostic=None)

  def sample(tick, raw, *, speed=25, bus=1, length=8):
    data = bytes([0, (tick % 16) << 4, 0, speed, 40, 3, 0, raw])[:length]
    stamp = tick * 100_000_000
    cp.update([(stamp, [(0x4F1, bytes([0, 0, 2, 0]), 1), (0x53E, data, bus)])])
    CarState.update_palisade_dashboard_limit(car, cp)
    return read_traffic_sign(cp)

  for tick in range(1, 15):
    sample(tick, 0)
  for tick, raw, expected in ((15, 1, TrafficSign.SCHOOL_CROSSING), (16, 8, TrafficSign.STOP),
                              (17, 9, TrafficSign.YIELD), (18, 31, TrafficSign.NONE), (19, 0, TrafficSign.NONE)):
    sign, stamp, expiry = sample(tick, raw)
    assert sign is expected and 0 < stamp < expiry
    # The school-zone numerical limit follows the original qualified
    # dashboard tracker, regardless of the separate sign classification.
    assert car.dashboard_limit.observation.status is Status.VALID
    assert math.isclose(car.dashboard_limit.observation.speed_mps, 25 * 0.44704)
  stop = sample(20, 8)
  assert sample(21, 9, bus=2) == stop
  assert sample(22, 9, length=7) == stop
  assert fresh_traffic_sign(stop, now_boot_ns=2_100_000_000, now_mono_ns=2_100_000_000,
                            car_state_stamp=2_100_000_000) is TrafficSign.STOP
  assert fresh_traffic_sign(stop, now_boot_ns=2_300_000_000, now_mono_ns=2_300_000_000,
                            car_state_stamp=2_300_000_000) is TrafficSign.NONE


def test_palisade_traffic_sign_freshness():
  from opendbc.car.hyundai.palisade_dashboard import TrafficSign, fresh_traffic_sign
  observation = (TrafficSign.STOP, 2_000_000_000, 2_500_000_000)
  def fresh(sample, *, boot=2_100_000_000, mono=1_100_000_000, car=1_100_000_000):
    return fresh_traffic_sign(sample, now_boot_ns=boot, now_mono_ns=mono, car_state_stamp=car)
  assert fresh(observation) is TrafficSign.STOP
  assert fresh(None) is TrafficSign.NONE
  assert fresh((8, observation[1], observation[2])) is TrafficSign.NONE
  assert fresh(observation, boot=1_999_999_999) is TrafficSign.NONE
  assert fresh(observation, boot=2_300_000_000) is TrafficSign.NONE
  assert fresh((TrafficSign.STOP, 2_000_000_000, 2_050_000_000)) is TrafficSign.NONE
  assert fresh(observation, car=999_999_999) is TrafficSign.NONE
  assert fresh(observation, car=1_100_000_001) is TrafficSign.NONE


def test_palisade_reverse_curve_codes_are_display_only():
  from opendbc.car.hyundai.palisade_dashboard import TrafficSign, read_traffic_sign, fresh_traffic_sign
  cp = CANParser("hyundai_palisade_2023_generated", [("CLU11", 50), ("LKAS12", math.nan)], 1)
  cp.message_states[0x53E].require_exact_size = True
  car = SimpleNamespace(dashboard_limit=Tracker(), palisade_dashboard_enabled=True, palisade_dashboard_diagnostic=None)

  def sample(tick, raw, *, bus=1, length=8):
    # Actual recorded byte 7 values 0x3C and 0x3D include the independent SLA bit.
    # The unchanged speed-limit field is regulatory 55, not an advisory curve speed.
    data = bytes([0, (tick % 16) << 4, 0, 55, 55, 3, 0, raw])[:length]
    stamp = tick * 100_000_000
    cp.update([(stamp, [(0x4F1, bytes([0, 0, 2, 0]), 1), (0x53E, data, bus)])])
    CarState.update_palisade_dashboard_limit(car, cp)
    return read_traffic_sign(cp)

  for tick in range(1, 15):
    sample(tick, 0)
  known = {1: TrafficSign.SCHOOL_CROSSING, 8: TrafficSign.STOP, 9: TrafficSign.YIELD, 16: TrafficSign.DO_NOT_PASS,
           26: TrafficSign.CURVE_RIGHT, 27: TrafficSign.CURVE_LEFT,
           28: TrafficSign.REVERSE_CURVE_RIGHT, 29: TrafficSign.REVERSE_CURVE_LEFT}
  for tick, raw in enumerate(range(64), 15):
    observation = sample(tick, raw)
    assert observation[0] is known.get(raw & 31, TrafficSign.NONE)
    assert car.dashboard_limit.observation.status is Status.VALID
    assert math.isclose(car.dashboard_limit.observation.speed_mps, 55 * 0.44704)

  curve = sample(79, 0x3C)
  assert sample(80, 0x3D, bus=2) == curve
  assert sample(81, 0x3D, length=7) == curve
  assert fresh_traffic_sign(curve, now_boot_ns=8_000_000_000, now_mono_ns=8_000_000_000,
                            car_state_stamp=8_000_000_000) is TrafficSign.REVERSE_CURVE_RIGHT
  assert fresh_traffic_sign(curve, now_boot_ns=8_200_000_000, now_mono_ns=8_200_000_000,
                            car_state_stamp=8_200_000_000) is TrafficSign.NONE


def test_palisade_do_not_pass_is_display_only():
  from opendbc.car.hyundai.palisade_dashboard import TrafficSign, read_traffic_sign, fresh_traffic_sign
  cp = CANParser("hyundai_palisade_2023_generated", [("CLU11", 50), ("LKAS12", math.nan)], 1)
  cp.message_states[0x53E].require_exact_size = True
  car = SimpleNamespace(dashboard_limit=Tracker(), palisade_dashboard_enabled=True, palisade_dashboard_diagnostic=None)

  def sample(tick, raw, *, bus=1, length=8):
    # Route 00000005--a756c003fe at 20:31: byte 7 = 0x30, sign 0x10 plus SLA bit.
    data = bytes([0x47, ((tick % 16) << 4) | 3, 0, 45, 45, 3, 0, raw])[:length]
    stamp = tick * 100_000_000
    cp.update([(stamp, [(0x4F1, bytes([0, 0, 2, 0]), 1), (0x53E, data, bus)])])
    CarState.update_palisade_dashboard_limit(car, cp)
    return read_traffic_sign(cp)

  for tick in range(1, 15):
    sample(tick, 0x20)
  assert sample(15, 0x10)[0] is TrafficSign.DO_NOT_PASS
  observation = sample(16, 0x30)
  assert observation[0] is TrafficSign.DO_NOT_PASS
  assert car.dashboard_limit.observation.status is Status.VALID
  assert math.isclose(car.dashboard_limit.observation.speed_mps, 45 * 0.44704)
  assert sample(17, 0x20, bus=2) == observation
  assert sample(18, 0x20, length=7) == observation
  assert fresh_traffic_sign(observation, now_boot_ns=1_800_000_000, now_mono_ns=1_800_000_000,
                            car_state_stamp=1_800_000_000) is TrafficSign.DO_NOT_PASS
  assert fresh_traffic_sign(observation, now_boot_ns=1_900_000_000, now_mono_ns=1_900_000_000,
                            car_state_stamp=1_900_000_000) is TrafficSign.NONE
  assert sample(20, 0x20)[0] is TrafficSign.NONE
  assert sample(21, 0x31)[0] is TrafficSign.NONE


def test_palisade_single_curve_recorded_frames():
  from opendbc.car.hyundai.palisade_dashboard import TrafficSign, read_traffic_sign
  cp = CANParser("hyundai_palisade_2023_generated", [("CLU11", 50), ("LKAS12", math.nan)], 1)
  cp.message_states[0x53E].require_exact_size = True
  # Route 00000008--ce7b6f1031, W1-2 signs at 103:14 (right) and 104:13 (left).
  recorded = (("173300373703001a", TrafficSign.CURVE_RIGHT), ("1ad300373703001b", TrafficSign.CURVE_LEFT))
  for tick, (frame, expected) in enumerate((("0000003737030000", None),) * 14 + recorded, 1):
    stamp = tick * 100_000_000
    cp.update([(stamp, [(0x4F1, bytes([0, 0, 2, 0]), 1), (0x53E, bytes.fromhex(frame), 1)])])
    if expected is not None:
      assert read_traffic_sign(cp)[0] is expected
