import math
from types import SimpleNamespace
import unittest

from openpilot.starpilot.car.hyundai.palisade_yaw import (
  BUS, PRIMARY, SECONDARY, MAX_AGE_NS, LOG_PERIOD_NS, PalisadeYawObserver, decode, eligible,
)


def esp(deg_s, *, status=0, diagnostic=0):
  raw = round((deg_s + 40.95) / 0.01)
  return ((raw << 40) | (status << 53) | (diagnostic << 54)).to_bytes(8, "little")


def yrs(deg_s, *, status=0, mcu=0):
  raw = round((deg_s + 163.84) / 0.005)
  return (raw | (status << 32) | (mcu << 40)).to_bytes(8, "little")


class TestPalisadeYaw(unittest.TestCase):
  def test_units_sign_and_zero(self):
    for value in (-25.0, 0.0, 12.5):
      with self.subTest(value=value):
        self.assertAlmostEqual(decode(PRIMARY, esp(value), 100).yaw_rad_s, -math.radians(value))
        self.assertAlmostEqual(decode(SECONDARY, yrs(value), 100).yaw_rad_s, -math.radians(value))

  def test_status_and_size(self):
    self.assertIsNone(decode(PRIMARY, esp(5, status=1), 100).yaw_rad_s)
    self.assertIsNone(decode(PRIMARY, esp(5, diagnostic=1), 100).yaw_rad_s)
    self.assertIsNone(decode(SECONDARY, yrs(5, status=2), 100).yaw_rad_s)
    self.assertEqual(decode(SECONDARY, yrs(5, mcu=4), 100).mcu_status, 4)
    self.assertEqual(decode(PRIMARY, esp(5)[:7], 100).reason, "wrong_length")

  def test_missing_stale_and_invalid(self):
    o = PalisadeYawObserver()
    t = 1_000_000_000
    self.assertIsNone(o.observation(t)["esp12"]["valueRadS"])
    o.ingest(t, [(PRIMARY, esp(0), BUS)], valid=True)
    self.assertAlmostEqual(o.observation(t)["esp12"]["valueRadS"], 0.0)
    self.assertEqual(o.observation(t + MAX_AGE_NS + 1)["esp12"]["reason"], "stale")
    o.ingest(t + MAX_AGE_NS + 2, [(PRIMARY, esp(1), BUS)], valid=True)
    self.assertIsNone(o.observation(t + MAX_AGE_NS + 2, can_healthy=False)["esp12"]["valueRadS"])
    self.assertIsNone(o.observation(t + MAX_AGE_NS + 3)["esp12"]["valueRadS"])

  def test_wrong_bus_echo_bad_event(self):
    o = PalisadeYawObserver()
    o.ingest(100, [(PRIMARY, esp(5), 0), (PRIMARY, esp(5), BUS + 128)], valid=True)
    self.assertIsNone(o.observation(100)["esp12"]["valueRadS"])
    o.ingest(200, [(PRIMARY, esp(5), BUS)], valid=True)
    self.assertIsNotNone(o.observation(200)["esp12"]["valueRadS"])
    o.ingest(300, [(PRIMARY, esp(5), BUS)], valid=False)
    self.assertIsNone(o.observation(300)["esp12"]["valueRadS"])

  def test_malformed_invalidation_and_out_of_order(self):
    o = PalisadeYawObserver()
    o.ingest(1000, [(PRIMARY, esp(5), BUS)], valid=True)
    o.ingest(900, [(PRIMARY, esp(15), BUS)], valid=True)
    self.assertAlmostEqual(o.observation(1001)["esp12"]["valueRadS"], -math.radians(5))
    o.ingest(2000, [(PRIMARY, b"bad", BUS)], valid=True)
    self.assertEqual(o.observation(2000)["esp12"]["reason"], "wrong_length")

  def test_pair_skew_and_rate_limit(self):
    o = PalisadeYawObserver()
    t = 1_000_000_000
    o.ingest(t, [(PRIMARY, esp(5), BUS), (SECONDARY, yrs(5), BUS)], valid=True)
    self.assertAlmostEqual(o.observation(t)["pairDeltaRadS"], 0)
    o.ingest(t + 20_000_000, [(SECONDARY, yrs(5), BUS)], valid=True)
    self.assertIsNone(o.observation(t + 20_000_000)["pairDeltaRadS"])
    reports = []
    logger = lambda name, **kw: reports.append((name, kw))
    o.maybe_log(t + 20_000_000, can_healthy=True, log_event=logger)
    o.maybe_log(t + 21_000_000, can_healthy=True, log_event=logger)
    o.maybe_log(t + 20_000_000 + LOG_PERIOD_NS, can_healthy=True, log_event=logger)
    self.assertEqual(len(reports), 2)
    self.assertEqual(reports[0][0], "palisade_yaw_diagnostic")
    self.assertIsNone(reports[1][1]["esp12"]["valueRadS"])

  def test_qualification(self):
    cp = SimpleNamespace(brand="hyundai", carFingerprint="HYUNDAI_PALISADE_2023", notCar=False)
    parsed = SimpleNamespace(palisade_dashboard_enabled=True, palisade_dashboard_diagnostic=None)
    self.assertTrue(eligible(cp, parsed, BUS))
    self.assertFalse(eligible(cp, parsed, 0))
    parsed.palisade_dashboard_enabled = False
    self.assertFalse(eligible(cp, parsed, BUS))
    parsed.palisade_dashboard_diagnostic = object()
    self.assertTrue(eligible(cp, parsed, BUS))
    cp.carFingerprint = "HYUNDAI_PALISADE"
    self.assertFalse(eligible(cp, parsed, BUS))

  def test_future_and_clock_regression(self):
    o = PalisadeYawObserver()
    o.ingest(1000, [(PRIMARY, esp(5), BUS)], valid=True)
    self.assertEqual(o.observation(999)["esp12"]["reason"], "future")
    self.assertIsNone(o.observation(1001)["esp12"]["valueRadS"])
    o.ingest(2000, [(PRIMARY, esp(5), BUS)], valid=True)
    self.assertIsNotNone(o.observation(2000)["esp12"]["valueRadS"])
    self.assertIsNone(o.observation(100)["esp12"]["valueRadS"])
    o.ingest(2000, [(PRIMARY, esp(5), BUS)], valid=True)
    o.ingest(3000, [], valid=True)
    self.assertIsNone(o.observation(2500)["esp12"]["valueRadS"])
    self.assertEqual(o.observation(3000)["esp12"]["reason"], "missing")


if __name__ == "__main__":
  unittest.main()
