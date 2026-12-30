#!/usr/bin/env python3
"""Offline audit of Palisade accelerator diagnostics from local rlogs.

The production observer is replayed against recorded RX CAN, CarState and
CarControl. Agreement with gasPressed is a consistency check, not independent
physical pedal ground truth. Nothing connects to or controls a vehicle.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

import numpy as np

from openpilot.starpilot.car.hyundai.palisade_accel import (
    BUS, SOURCES, PalisadeAccelObserver, decode,
)

# Stricter synchronization criteria for correlations than live diagnostics.
MATCH_AGE_MS = 50
CONTROL_AGE_NS = 100_000_000


def audit_events(events):
  """Replay one segment; sort selected observations by recorded boot timestamp.

  Logger delivery order may differ from the event timestamp. Sorting prevents
  comparing a CarState with a later CAN frame. Reset at segment boundaries.
  """
  records = []
  counts = Counter()
  for event in events:
    stamp = int(event.logMonoTime)
    kind = event.which()
    if kind == "can":
      frames = []
      for f in event.can:
        if f.address not in SOURCES:
          continue
        name = SOURCES[f.address]
        if f.src != BUS:
          counts[f"{name}_other_source_frames"] += 1
          continue
        data = bytes(f.dat)
        frames.append((f.address, data, f.src))
        if event.valid:
          s = decode(f.address, data, stamp)
          counts[f"{name}_frames_{s.reason}"] += 1
          if s.status and "activationCode" in s.status:
            counts[f"ems16_code_{s.status['activationCode']}"] += 1
        else:
          counts[f"{name}_invalid_transport_frames"] += 1
      if frames or not event.valid:
        records.append((stamp, 0, (bool(event.valid), frames)))
    elif kind == "carControl":
      records.append((stamp, 1, bool(event.carControl.longActive) if event.valid else None))
    elif kind == "carState":
      s = event.carState
      state = {"can_healthy": bool(event.valid and s.canValid and not s.canTimeout),
               "gas_pressed": bool(s.gasPressed), "cruise_enabled": bool(s.cruiseState.enabled),
               "a_ego": float(s.aEgo), "v_ego": float(s.vEgo)}
      records.append((stamp, 2, state))

  observer = PalisadeAccelObserver()
  groups = defaultdict(Counter)
  pairs = []
  previous_control = None

  def log_event(name, **obs):
    assert name == "palisade_accel_diagnostic"
    counts["diagnostic_events"] += 1
    for source, value in obs["sources"].items():
      counts[f"{source}_event_{value['reason']}"] += 1

  for stamp, kind, item in sorted(records, key=lambda r: (r[0], r[1])):
    if kind == 0:
      valid, frames = item
      observer.ingest(stamp, frames, valid=valid)
    elif kind == 1:
      previous_control = (stamp, item)
    else:
      obs = observer.observation(stamp, **item)
      observer.emit_observation(obs, log_event=log_event)
      counts["car_state_samples"] += 1
      if not obs["canHealthy"]:
        counts["unhealthy_state_samples"] += 1
        continue
      src = obs["sources"]

      def fresh(name):
        v = src[name]
        return v["values"] if v["reason"] == "available" and 0 <= v["ageMs"] <= MATCH_AGE_MS else None

      activation, demand, override, accel = map(fresh, ("ems16", "ems12", "tcs13", "esp12"))
      gas = obs["carStateGasPressed"]
      cruise = obs["cruiseEnabled"]
      active = (previous_control[1] if previous_control and
                0 <= stamp - previous_control[0] <= CONTROL_AGE_NS else None)
      if active is None:
        counts["unknown_long_active"] += 1
      labels = ["all", "cruise_enabled" if cruise else "cruise_disabled",
                "op_long_active" if active is True else "op_long_inactive" if active is False else "op_long_unknown"]
      if obs["carStateVEgoMps"] is not None and obs["carStateVEgoMps"] > 2:
        labels.append("moving")
      for label in labels:
        c = groups[label]
        c["healthy_state_samples"] += 1
        if activation is not None:
          c["activation_matched"] += 1
          c["activation_agrees" if activation["activated"] == gas else "activation_disagrees"] += 1
        if demand is not None:
          pv = demand["acceleratorDemandPct"]
          c["demand_matched"] += 1
          c[f"demand_{'positive' if pv > 0 else 'zero'}_gas_{'true' if gas else 'false'}"] += 1
        if activation is not None and demand is not None and override is not None:
          c["all_three_matched"] += 1
          c[f"override_code_{override['driverOverrideCode']}_gas_{'true' if gas else 'false'}"] += 1
      if accel is not None and obs["carStateAEgoMps2"] is not None and obs["carStateVEgoMps"] is not None:
        pairs.append((accel["factoryLongAccelMps2"], obs["carStateAEgoMps2"], obs["carStateVEgoMps"]))
  return counts, dict(groups), np.asarray(pairs, dtype=float).reshape((-1, 3))


def acceleration_metrics(pairs):
  if len(pairs) == 0:
    return {"matched": 0}
  a, b = pairs[:, 0], pairs[:, 1]
  delta = a - b
  correlation = float(np.corrcoef(a, b)[0, 1]) if len(a) > 1 and np.std(a) > 0 and np.std(b) > 0 else None
  return {"matched": len(a), "correlation": correlation,
          "mean_absolute_disagreement_mps2": float(np.mean(np.abs(delta))),
          "bias_mps2": float(np.mean(delta)),
          "p95_absolute_disagreement_mps2": float(np.quantile(np.abs(delta), .95))}


def report(counts, groups, pairs):
  return {"counts": dict(counts), "groups": {k: dict(v) for k, v in sorted(groups.items())},
          "factory_vs_carstate_acceleration": acceleration_metrics(pairs),
          "moving_factory_vs_carstate_acceleration": acceleration_metrics(pairs[pairs[:, 2] > 2])}


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("rlogs", nargs="+", type=Path, help="local rlog files")
  args = parser.parse_args()
  from openpilot.tools.lib.logreader import LogReader
  counts = Counter()
  groups = defaultdict(Counter)
  pairs = []
  for path in args.rlogs:
    if not path.is_file():
      parser.error(f"not a local file: {path}")
    c, g, p = audit_events(LogReader(str(path)))
    counts.update(c)
    for k, v in g.items():
      groups[k].update(v)
    pairs.append(p)
  print(json.dumps(report(counts, groups, np.concatenate(pairs)), indent=2, allow_nan=False))


if __name__ == "__main__":
  main()
