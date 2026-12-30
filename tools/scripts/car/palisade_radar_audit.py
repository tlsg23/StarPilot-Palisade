#!/usr/bin/env python3
"""Offline Palisade HDA-II radar evidence audit for local rlogs.

This script reads recorded messages only. It never connects to a running car,
transmits CAN, changes ECU configuration, or publishes radar tracks.
"""

import argparse
from collections import Counter
from pathlib import Path
import json


FIRST, LAST, LENGTH = 0x210, 0x21F, 32
# hyundai_radar_210_21f.dbc: Motorola start bits 25/153 and 54/182.
# STATE_ALT=2/3 and STATE=3/4 describe measured/coasted in different dialects.
# These counts are evidence only; neither dialect is authorized for driving by this tool.
ALT = (2, 3)
DETAIL = (3, 4)
ZERO_BODY = bytes(LENGTH - 3)


def slot_states(data: bytes):
  if len(data) != LENGTH:
    raise ValueError("expected a 32-byte radar frame")
  return tuple((data[3 + offset] & 3, (data[6 + offset] >> 4) & 7) for offset in (0, 16))


def counter_dict(counter):
  return {str(key): value for key, value in sorted(counter.items())}


def audit(events):
  frame_counts = Counter()
  buses = {}
  params = Counter()
  track_counts = Counter()
  lead_counts = Counter()
  invalid_can_events = 0
  for evt in events:
    kind = evt.which()
    if kind == "can":
      if not evt.valid:
        invalid_can_events += 1
      for frame in evt.can:
        address, src, data = frame.address, frame.src, bytes(frame.dat)
        if not FIRST <= address <= LAST:
          continue
        frame_counts[f"src={src} len={len(data)} addr=0x{address:x}"] += 1
        # Panda transmit echoes (src >= 128), malformed frames, and invalid
        # events are counted for provenance, not treated as received objects.
        if not evt.valid or src >= 128 or len(data) != LENGTH:
          continue
        if src not in buses:
          buses[src] = {
            "frames": 0, "zero_object_body_frames": 0, "nonzero_object_body_frames": 0,
            "alt_measured_or_coasted_slots": 0, "detail_measured_or_coasted_slots": 0,
            "state_pairs": Counter(), "addresses": Counter(),
          }
        bus = buses[src]
        bus["frames"] += 1
        bus["addresses"][f"0x{address:x}"] += 1
        bus["zero_object_body_frames" if data[3:] == ZERO_BODY else "nonzero_object_body_frames"] += 1
        for alt, detail in slot_states(data):
          bus["state_pairs"][f"alt={alt} detail={detail}"] += 1
          bus["alt_measured_or_coasted_slots"] += alt in ALT
          bus["detail_measured_or_coasted_slots"] += detail in DETAIL
    elif kind == "carParams":
      cp = evt.carParams
      params[(str(cp.carFingerprint), bool(cp.radarUnavailable),
              bool(cp.openpilotLongitudinalControl), bool(cp.pcmCruise), bool(cp.passive))] += 1
    elif kind == "radarTracks":
      rd = evt.radarTracks
      track_counts["messages"] += 1
      track_counts["valid_messages"] += bool(evt.valid)
      track_counts["nonempty_messages"] += bool(len(rd.points))
      track_counts["valid_nonempty_messages"] += bool(evt.valid and len(rd.points))
      track_counts["total_points"] += len(rd.points)
      for error in ("canError", "radarFault", "wrongConfig", "radarUnavailableTemporary"):
        track_counts[error] += bool(getattr(rd.errors, error))
    elif kind == "radarState":
      lead_counts["messages"] += 1
      for field in ("leadOne", "leadTwo"):
        lead = getattr(evt.radarState, field)
        lead_counts[f"{field}_present"] += bool(evt.valid and lead.present)
        lead_counts[f"{field}_radar"] += bool(evt.valid and lead.present and lead.radar)
  for bus in buses.values():
    bus["all_16_addresses_seen"] = len(bus["addresses"]) == LAST - FIRST + 1
    bus["state_pairs"] = counter_dict(bus["state_pairs"])
    bus["addresses"] = counter_dict(bus["addresses"])
  return {
    "raw_frame_counts": counter_dict(frame_counts),
    "invalid_can_events": invalid_can_events,
    "received_buses": {str(key): bus for key, bus in sorted(buses.items())},
    "car_params": [{"fingerprint": key[0], "radar_unavailable": key[1], "openpilot_longitudinal": key[2],
                    "pcm_cruise": key[3], "passive": key[4], "messages": count}
                   for key, count in sorted(params.items())],
    "radar_tracks": counter_dict(track_counts),
    "radar_state": counter_dict(lead_counts),
  }


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("rlogs", nargs="+", type=Path, help="local rlog files (one report per segment)")
  args = parser.parse_args()
  for path in args.rlogs:
    if not path.is_file():
      parser.error(f"Not a local file: {path}")
  # Import lazily: the audit itself is independent of live messaging and
  # can also be exercised against synthetic events and local schema readers.
  from openpilot.tools.lib.logreader import LogReader
  for path in args.rlogs:
    print(json.dumps({"file": str(path), **audit(LogReader(str(path)))}, sort_keys=True))


if __name__ == "__main__":
  main()
