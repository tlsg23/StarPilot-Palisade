"""Offline radar audit: invalid/echo/wrong-length frames cannot become evidence."""

from types import SimpleNamespace as NS
import unittest

from tools.scripts.car.palisade_radar_audit import audit, slot_states


def event(kind, valid=True, **fields):
  return NS(which=lambda: kind, valid=valid, **fields)


def frame(address=0x210, src=0, data=bytes(32)):
  return NS(address=address, src=src, dat=data)


class TestPalisadeRadarAudit(unittest.TestCase):
  def test_exact_state_bits_and_header_only_frames(self):
    raw = bytearray(32)
    raw[:3] = b"\x12\x34\x56"
    self.assertEqual(slot_states(raw), ((0, 0), (0, 0)))
    raw[3] = 0xFE  # alt=2, unrelated bits ignored
    raw[6] = 0xBF  # detail=3, unrelated bits ignored
    raw[19] = 0xFF  # alt=3
    raw[22] = 0xCF  # detail=4
    self.assertEqual(slot_states(raw), ((2, 3), (3, 4)))
    with self.assertRaises(ValueError):
      slot_states(raw[:-1])

  def test_separate_buses_echoes_invalid_and_malformed_frames(self):
    raw = bytearray(32)
    raw[3] = 2
    raw[6] = 3 << 4
    frames = [frame(a) for a in range(0x210, 0x220)]
    frames += [frame(src=2, data=raw), frame(src=130, data=raw), frame(data=raw[:-1]),
               frame(address=0x500, data=raw)]
    report = audit([event("can", can=frames), event("can", valid=False, can=[frame(data=raw)])])
    bus0, bus2 = report["received_buses"]["0"], report["received_buses"]["2"]
    self.assertEqual(bus0["frames"], 16)
    self.assertTrue(bus0["all_16_addresses_seen"])
    self.assertEqual(bus0["zero_object_body_frames"], 16)
    self.assertEqual(bus0["detail_measured_or_coasted_slots"], 0)
    self.assertEqual(bus2["detail_measured_or_coasted_slots"], 1)
    self.assertEqual(bus2["alt_measured_or_coasted_slots"], 1)
    self.assertEqual(bus2["nonzero_object_body_frames"], 1)
    self.assertFalse(bus2["all_16_addresses_seen"])
    self.assertNotIn("130", report["received_buses"])
    self.assertEqual(report["invalid_can_events"], 1)
    self.assertEqual(report["raw_frame_counts"]["src=130 len=32 addr=0x210"], 1)

  def test_parser_and_fused_lead_evidence_not_conflated(self):
    errors = NS(canError=False, radarFault=False, wrongConfig=False, radarUnavailableTemporary=False)
    cp = NS(carFingerprint="HYUNDAI_PALISADE_2023", radarUnavailable=False,
            openpilotLongitudinalControl=True, pcmCruise=False, passive=False)
    events = [
      event("carParams", carParams=cp),
      event("radarTracks", radarTracks=NS(points=[], errors=errors)),
      event("radarTracks", valid=False, radarTracks=NS(points=[1], errors=errors)),
      event("radarState", radarState=NS(leadOne=NS(present=True, radar=False),
                                       leadTwo=NS(present=True, radar=True))),
    ]
    report = audit(events)
    self.assertEqual(report["car_params"][0]["radar_unavailable"], False)
    self.assertEqual(report["radar_tracks"]["messages"], 2)
    self.assertEqual(report["radar_tracks"]["valid_nonempty_messages"], 0)
    self.assertEqual(report["radar_state"]["leadOne_present"], 1)
    self.assertEqual(report["radar_state"]["leadOne_radar"], 0)
    self.assertEqual(report["radar_state"]["leadTwo_radar"], 1)


if __name__ == "__main__":
  unittest.main()
