from types import SimpleNamespace as NS
import unittest

from tools.scripts.car.palisade_accel_audit import audit_events, report


def event(t, kind, payload, valid=True):
  return NS(logMonoTime=t, valid=valid, which=lambda: kind, **{kind: payload})


def can(t, address, data, bus=1, valid=True):
  return event(t, "can", [NS(address=address, dat=data, src=bus)], valid)


def state(t, gas, cruise, valid=True):
  return event(t, "carState", NS(canValid=True, canTimeout=False, gasPressed=gas,
                                 cruiseState=NS(enabled=cruise), aEgo=0., vEgo=10.), valid)


class TestPalisadeAccelAudit(unittest.TestCase):
  def test_timestamp_sort_and_demand_not_physical_pedal(self):
    t = 1_000_000_000
    # Delivery order is intentionally scrambled, with a future pedal press.
    events = [state(t+10_000_000, False, True),
              can(t+30_000_000, 0x260, (1 << 62).to_bytes(8, "little")),
              can(t, 0x260, bytes(8)),
              can(t, 0x329, bytes([0, 0, 0, 0, 0, 32, 100, 0])),
              can(t, 0x394, bytes(8)),
              can(t, 0x220, (1023 << 13).to_bytes(8, "little")),
              state(t+31_000_000, True, True),
              state(t+200_000_000, False, True)]
    counts, groups, pairs = audit_events(events)
    all_group = groups["all"]
    self.assertEqual(all_group["activation_matched"], 2)
    self.assertEqual(all_group["activation_agrees"], 2)
    self.assertEqual(all_group["demand_positive_gas_false"], 1)
    self.assertEqual(all_group["demand_positive_gas_true"], 1)
    self.assertEqual(counts["car_state_samples"], 3)
    self.assertEqual(report(counts, groups, pairs)["factory_vs_carstate_acceleration"]["matched"], 2)

  def test_invalid_packet_and_tx_do_not_supply_values(self):
    t = 1_000_000_000
    events = [can(t, 0x260, bytes(8)), can(t+1, 0x260, bytes(8), valid=False),
              can(t+2, 0x260, bytes(8), bus=129), state(t+3, False, False)]
    counts, groups, _ = audit_events(events)
    self.assertEqual(groups["all"]["activation_matched"], 0)
    self.assertEqual(counts["ems16_other_source_frames"], 1)
    self.assertEqual(counts["ems16_invalid_transport_frames"], 1)


if __name__ == "__main__":
  unittest.main()
