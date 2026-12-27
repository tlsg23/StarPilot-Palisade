import math
from types import SimpleNamespace

from opendbc.can.parser import CANParser
from opendbc.car import structs
from opendbc.car.dashboard_speed_limit import Status, Tracker
from opendbc.car.hyundai.carstate import CarState, palisade_dashboard_qualified
from opendbc.car.hyundai.values import CAR, HyundaiFlags


def test_palisade_dashboard():
  cp = CANParser("hyundai_palisade_2023_generated", [("CLU11", 50), ("LKAS12", math.nan)], 1)
  cp.message_states[0x53E].require_exact_size = True
  car = SimpleNamespace(dashboard_limit=Tracker())

  def sample(tick, speed, *, bus=1, length=8, unit=1):
    # The navigation-display byte is deliberately different.
    data = bytes([0, (tick % 16) << 4, 0, speed, 40, 3, 0, 0])[:length]
    packets = [(0x53E, data, bus)]
    if unit is not None:
      packets.insert(0, (0x4F1, bytes([0, 0, unit << 1, 0]), 1))
    cp.update([(tick * 100_000_000, packets)])
    CarState.update_palisade_dashboard_limit(car, cp)
    return car.dashboard_limit.observation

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
