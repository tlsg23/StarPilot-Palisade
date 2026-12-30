#!/usr/bin/env python3
"""Offline Palisade HDA-II yaw correlation for local rlogs (read only).

Replay the production diagnostic decoder/observer, then compare the two CAN
sources and calibrated DeviceMotion in their common rad/s convention.
No connection to a device, CAN transmission, or control simulation.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import math
import numpy as np

from openpilot.starpilot.car.hyundai.palisade_yaw import (
  BUS, PRIMARY, SECONDARY, PAIR_SKEW_NS, PalisadeYawObserver, decode,
)


def rotation(rpy):
  # Same Rz(yaw) Ry(pitch) Rx(roll) convention as rot_from_euler.
  r, p, y = rpy
  cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
  return np.array([[cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr],
                   [sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr],
                   [-sp, cp*sr, cp*cr]])


def nearest(query, reference, max_delta_ns):
  if not len(query) or not len(reference):
    return np.zeros(len(query), dtype=int), np.zeros(len(query), dtype=bool)
  idx = np.searchsorted(reference, query)
  prev = np.clip(idx-1, 0, len(reference)-1)
  idx = np.clip(idx, 0, len(reference)-1)
  idx = np.where(np.abs(reference[prev]-query) <= np.abs(reference[idx]-query), prev, idx)
  return idx, np.abs(reference[idx]-query) <= max_delta_ns


def audit_events(events):
  """Return replay counters and per-segment aligned arrays for aggregation."""
  observer = PalisadeYawObserver()
  counts = Counter()
  primary, cross, motion, speed = [], [], [], []
  calibration = None
  can_healthy = False

  def record(name, **observation):
    assert name == "palisade_yaw_diagnostic"
    counts["diagnostic_events"] += 1
    for source in ("esp12", "yrs11"):
      counts[f"{source}_event_{observation[source]['reason']}"] += 1
    if observation["pairDeltaRadS"] is not None:
      counts["paired_diagnostic_events"] += 1

  for event in events:
    stamp = int(event.logMonoTime)
    kind = event.which()
    if kind == "carState":
      can_healthy = bool(event.valid and event.carState.canValid and not event.carState.canTimeout)
      if event.valid:
        speed.append((stamp, event.carState.vEgo))
    elif kind == "can":
      frames = [(f.address, bytes(f.dat), f.src) for f in event.can if f.address in (PRIMARY, SECONDARY)]
      observer.ingest(stamp, frames, valid=bool(event.valid))
      observer.maybe_log(stamp, can_healthy=can_healthy and bool(event.valid), log_event=record)
      if not event.valid:
        counts["invalid_can_events"] += 1
        continue
      for address, dat, src in frames:
        if src != BUS:
          counts["other_source_frames"] += 1
          continue
        sample = decode(address, dat, stamp)
        name = "esp12" if address == PRIMARY else "yrs11"
        counts[f"{name}_frames_{sample.reason}"] += 1
        if sample.yaw_rad_s is not None:
          (primary if address == PRIMARY else cross).append((stamp, sample.yaw_rad_s))
    elif kind == "extrinsicsCalibration" and event.valid:
      cal = event.extrinsicsCalibration
      calibration = (rotation(cal.rpyCalib).T if str(cal.calStatus) == "calibrated" and len(cal.rpyCalib) == 3 else None)
    elif kind == "deviceMotion" and event.valid and calibration is not None:
      msg = event.deviceMotion
      angular = msg.angularVelocityDevice
      if angular.valid and msg.inputsOK and msg.posenetOK and msg.sensorsOK:
        yaw = (calibration @ np.array([angular.x, angular.y, angular.z]))[2]
        if math.isfinite(yaw):
          motion.append((stamp, yaw))

  def array(rows):
    if not rows:
      return np.empty((0, 2))
    arr = np.array(rows)
    # Preserve original ordering of duplicate timestamps.
    return arr[np.argsort(arr[:, 0], kind="stable")]

  pri, sec, mot, vel = map(array, (primary, cross, motion, speed))
  idx, ok = nearest(pri[:, 0], sec[:, 0], PAIR_SKEW_NS)
  pairs = np.column_stack((pri[ok, 1], sec[idx[ok], 1]))
  idx, ok = nearest(mot[:, 0], pri[:, 0], 25_000_000)
  vi, vok = nearest(mot[:, 0], vel[:, 0], 50_000_000)
  ok &= vok
  device = np.column_stack((pri[idx[ok], 1], mot[ok, 1], vel[vi[ok], 1]))
  return counts, pairs, device


def summary(pairs):
  if not len(pairs):
    return {"samples": 0}
  # Present the measured disagreement in deg/s, using the same rad/s decoder.
  a, b = np.degrees(pairs[:, 0]), np.degrees(pairs[:, 1])
  delta = a-b
  r = float(np.corrcoef(a, b)[0, 1]) if len(a) > 1 and np.std(a) > 0 and np.std(b) > 0 else None
  return {"samples": len(a), "correlation": r, "mean_absolute_error_deg_s": float(np.mean(np.abs(delta))),
          "bias_deg_s": float(np.mean(delta)), "p95_absolute_error_deg_s": float(np.quantile(np.abs(delta), .95)),
          "within_0_5_deg_s_percent": float(np.mean(np.abs(delta) <= .5)*100)}


def report(counts, factory, motion):
  moving = motion[:, 2] > 2
  turning = moving & (np.abs(motion[:, 0]) >= math.radians(3))
  return {"counts": dict(counts), "factory_pair": summary(factory),
          "device_all": summary(motion), "device_moving": summary(motion[moving]),
          "device_turning": summary(motion[turning])}


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("rlogs", nargs="+", type=Path, help="local rlog files")
  args = parser.parse_args()
  from openpilot.tools.lib.logreader import LogReader
  counts, all_factory, all_motion = Counter(), [], []
  for path in args.rlogs:
    if not path.is_file():
      parser.error(f"not a local file: {path}")
    c, f, m = audit_events(LogReader(str(path)))
    counts.update(c)
    all_factory.append(f)
    all_motion.append(m)
  print(json.dumps(report(counts, np.concatenate(all_factory), np.concatenate(all_motion)), indent=2, allow_nan=False))


if __name__ == "__main__":
  main()
