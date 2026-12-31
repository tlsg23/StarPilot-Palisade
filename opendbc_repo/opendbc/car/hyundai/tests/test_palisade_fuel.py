import math

from opendbc.can.parser import CANParser
from opendbc.car.hyundai.palisade_dashboard import FuelGauge, fresh_fuel

TICK_NS = 200_000_000


def feed(levels, *, miles=286, unit=1, gauge=None, start=1):
  cp = CANParser("hyundai_palisade_2023_generated", [("CLU11", 50), ("CLU15", 5), ("CLU13", math.nan)], 1)
  gauge = gauge or FuelGauge()
  out = []
  for tick, level in enumerate(levels, start):
    packets = [(0x4F1, bytes([0, 0, unit << 1, 0]), 1)]
    if level is not None:
      # Bit 56 is unrelated to the level and must not change it.
      packets.append((0x52A, bytes([0] * 7 + [level << 1 | tick & 1]), 1))
    packets.append((0x50C, bytes([0, 0, 0, miles & 0xFF, miles >> 8, 0, 0, 0]), 1))
    cp.update([(tick * TICK_NS, packets)])
    out.append(gauge.update(cp))
  return out


def test_level_and_miles_match_the_logged_bytes():
  reading = feed([100] * 20, miles=411)[-1]
  assert (reading.percent, reading.range_miles) == (100, 411)
  reading = feed([3] * 20, miles=22)[-1]
  assert (reading.percent, reading.range_miles) == (3, 22)
  assert feed([0] * 20)[-1].percent == 0


def test_slosh_does_not_flicker():
  shown = {r.percent for r in feed([50, 53, 48, 52, 47, 51] * 100) if r}
  assert max(shown) - min(shown) <= 1


def test_slow_use_is_followed_and_fill_up_is_quick():
  used = feed([60] * 50 + [54] * 1500)
  assert used[-1].percent == 54
  filled = feed([10] * 50 + [100] * 40)
  assert filled[55].percent <= 40 and filled[-1].percent == 100


def test_unavailable_values_are_hidden():
  assert feed([120] * 20)[-1] is None
  assert feed([50] * 20, unit=0)[-1].range_miles is None
  assert feed([50] * 20, miles=1023)[-1].range_miles is None
  lost = feed([50] * 20 + [None] * 100)[-1]
  assert fresh_fuel(lost, now_boot_ns=120 * TICK_NS) is None


def test_old_reading_is_dropped():
  reading = feed([50] * 20)[-1]
  assert fresh_fuel(reading, now_boot_ns=reading.stamp + 100_000_000) is reading
  assert fresh_fuel(reading, now_boot_ns=reading.stamp + 60_000_000_000) is None
  assert fresh_fuel(reading, now_boot_ns=reading.stamp - 1) is None
  assert fresh_fuel(None, now_boot_ns=1) is None
