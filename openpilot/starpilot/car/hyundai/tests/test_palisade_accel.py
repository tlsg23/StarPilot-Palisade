from types import SimpleNamespace
import unittest

from openpilot.starpilot.car.hyundai.palisade_accel import (
  ACTIVATION, ACCEL, BUS, DEMAND, OVERRIDE, MAX_AGE_NS, LOG_PERIOD_NS,
  PalisadeAccelObserver, decode, eligible,
)


def act(code):
  return (code << 62).to_bytes(8, "little")


def demand(pv, tps):
  return bytes([0, 0, 0, 0, 0, tps, pv, 0])


def override(code, requested=0, braking=0):
  return ((code << 45) | (requested << 54) | (braking << 55)).to_bytes(8, "little")


def accel(value, status=0, diagnostic=0):
  raw = round((value + 10.23) / .01)
  return ((raw << 13) | (status << 24) | (diagnostic << 25)).to_bytes(8, "little")


class TestPalisadeAccel(unittest.TestCase):
  def test_activation_codes_are_not_pedal_position(self):
    self.assertFalse(decode(ACTIVATION, act(0), 100).values["activated"])
    self.assertTrue(decode(ACTIVATION, act(1), 100).values["activated"])
    for code in (2, 3):
      s = decode(ACTIVATION, act(code), 100)
      self.assertEqual(s.reason, "unknown_activation")
      self.assertEqual(s.values, {})
      self.assertEqual(s.status["activationCode"], code)

  def test_demand_and_throttle_scaling(self):
    s = decode(DEMAND, demand(100, 32), 100)
    self.assertAlmostEqual(s.values["acceleratorDemandPct"], 39.06)
    self.assertAlmostEqual(s.values["throttlePositionPct"], 0, places=5)
    self.assertEqual(s.status, {"pvRaw": 100, "tpsRaw": 32})

  def test_override_codes_are_preserved(self):
    for code in range(4):
      s = decode(OVERRIDE, override(code, 1, 1), 100)
      self.assertEqual(s.values, {"driverOverrideCode": code, "accRequested": True, "driverBraking": True})

  def test_acceleration_sign_units_and_status(self):
    for val in (-3.2, 0, 2.5):
      self.assertAlmostEqual(decode(ACCEL, accel(val), 100).values["factoryLongAccelMps2"], val)
    for stat, diag in ((1, 0), (0, 1)):
      s = decode(ACCEL, accel(2, stat, diag), 100)
      self.assertEqual(s.reason, "status_or_diagnostic")
      self.assertEqual(s.values, {})

  def test_missing_stale_exact_size_and_zero(self):
    o = PalisadeAccelObserver()
    t = 1_000_000_000
    self.assertIsNone(o.observation(t)["sources"]["ems12"]["values"])
    o.ingest(t, [(DEMAND, demand(0, 32), BUS)], valid=True)
    self.assertEqual(o.observation(t)["sources"]["ems12"]["values"]["acceleratorDemandPct"], 0)
    self.assertEqual(o.observation(t + MAX_AGE_NS + 1)["sources"]["ems12"]["reason"], "stale")
    o.ingest(t + MAX_AGE_NS + 2, [(DEMAND, b"bad", BUS)], valid=True)
    self.assertEqual(o.observation(t + MAX_AGE_NS + 2)["sources"]["ems12"]["reason"], "wrong_length")

  def test_suppress_other_bus_tx_and_bad_transport(self):
    o = PalisadeAccelObserver()
    o.ingest(100, [(ACTIVATION, act(1), 0), (ACTIVATION, act(1), 129)], valid=True)
    self.assertIsNone(o.observation(100)["sources"]["ems16"]["values"])
    o.ingest(200, [(ACTIVATION, act(1), BUS)], valid=True)
    self.assertTrue(o.observation(200)["sources"]["ems16"]["values"]["activated"])
    o.ingest(300, [(ACTIVATION, act(0), BUS)], valid=False)
    self.assertIsNone(o.observation(300)["sources"]["ems16"]["values"])

  def test_unhealthy_state_clears_and_cannot_label_demand_as_pedal(self):
    o = PalisadeAccelObserver()
    o.ingest(100, [(DEMAND, demand(80, 80), BUS), (ACTIVATION, act(0), BUS)], valid=True)
    obs = o.observation(100, gas_pressed=False, cruise_enabled=True)
    self.assertFalse(obs["carStateGasPressed"])
    self.assertGreater(obs["sources"]["ems12"]["values"]["acceleratorDemandPct"], 0)
    self.assertFalse(obs["sources"]["ems16"]["values"]["activated"])
    obs = o.observation(101, can_healthy=False, gas_pressed=False, a_ego=float("nan"))
    self.assertIsNone(obs["carStateGasPressed"])
    self.assertIsNone(obs["carStateAEgoMps2"])
    self.assertIsNone(obs["sources"]["ems12"]["values"])
    self.assertIsNone(o.observation(102)["sources"]["ems12"]["values"])

  def test_out_of_order_future_and_clock_regression(self):
    o = PalisadeAccelObserver()
    o.ingest(1000, [(ACTIVATION, act(1), BUS)], valid=True)
    o.ingest(900, [(ACTIVATION, act(0), BUS)], valid=True)
    self.assertTrue(o.observation(1000)["sources"]["ems16"]["values"]["activated"])
    o.ingest(2000, [], valid=True)
    self.assertEqual(o.observation(1500)["sources"]["ems16"]["reason"], "future")
    self.assertIsNone(o.observation(2000)["sources"]["ems16"]["values"])
    o.ingest(3000, [(ACTIVATION, act(1), BUS)], valid=True)
    o.observation(3000)
    self.assertIsNone(o.observation(100)["sources"]["ems16"]["values"])

  def test_rate_limit_and_scope(self):
    o = PalisadeAccelObserver()
    t = 1_000_000_000
    records = []

    def logger(name, **obs):
      records.append((name, obs))

    o.maybe_log(t, log_event=logger)
    o.maybe_log(t+1, log_event=logger)
    o.maybe_log(t+LOG_PERIOD_NS, log_event=logger)
    self.assertEqual(len(records), 2)
    self.assertEqual(records[0][0], "palisade_accel_diagnostic")
    cp = SimpleNamespace(brand="hyundai", carFingerprint="HYUNDAI_PALISADE_2023", notCar=False)
    parsed = SimpleNamespace(palisade_dashboard_enabled=True, palisade_dashboard_diagnostic=None)
    self.assertTrue(eligible(cp, parsed, BUS))
    self.assertFalse(eligible(cp, parsed, 0))
    parsed.palisade_dashboard_enabled = False
    self.assertFalse(eligible(cp, parsed, BUS))
    parsed.palisade_dashboard_diagnostic = object()
    self.assertTrue(eligible(cp, parsed, BUS))
    cp.notCar = True
    self.assertFalse(eligible(cp, parsed, BUS))


if __name__ == "__main__":
  unittest.main()
