import math
from types import SimpleNamespace

from opendbc.can.parser import CANParser
from opendbc.car.dashboard_speed_limit import Status, Tracker
from opendbc.car.hyundai.carstate import CarState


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
  assert sample(45, 25, bus=0) == obs
  assert obs.valid_until_ns < 45 * 100_000_000
