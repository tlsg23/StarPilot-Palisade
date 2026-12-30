"""Receive-only accelerator diagnostics for the qualified US Palisade HDA-II.

The EMS12 values are DBC accelerator demand and throttle observations, not a
verified physical pedal position. No output, parser requirement, CarState,
driver-override behavior or safety configuration is modified.
"""
from dataclasses import dataclass
import math

BUS = 1
ACTIVATION = 0x260  # EMS16
DEMAND = 0x329  # EMS12
OVERRIDE = 0x394  # TCS13
ACCEL = 0x220  # ESP12
SOURCES = {ACTIVATION: "ems16", DEMAND: "ems12", OVERRIDE: "tcs13", ACCEL: "esp12"}
MAX_AGE_NS = 100_000_000
LOG_PERIOD_NS = 1_000_000_000


def eligible(cp, parsed, bus):
  # The existing dashboard profile distinguishes the US LX2 HDA-II from
  # other platforms sharing HYUNDAI_PALISADE_2023, including Telluride.
  return (cp.brand == "hyundai" and str(cp.carFingerprint) == "HYUNDAI_PALISADE_2023" and
          not cp.notCar and bus == BUS and
          (getattr(parsed, "palisade_dashboard_enabled", False) or
           getattr(parsed, "palisade_dashboard_diagnostic", None) is not None))


@dataclass(frozen=True)
class Sample:
  stamp_ns: int
  values: dict
  reason: str = "available"
  status: dict | None = None


def decode(address, data, stamp_ns):
  """Decode exact-size classic CAN frames, using the Palisade DBC."""
  if address not in SOURCES:
    raise ValueError("not a Palisade accelerator address")
  if len(data) != 8:
    return Sample(stamp_ns, {}, "wrong_length")
  word = int.from_bytes(data, "little")
  if address == ACTIVATION:
    code = (word >> 62) & 3
    # Only codes 0 and 1 were observed; do not infer semantics for 2/3.
    return Sample(stamp_ns, {"activated": bool(code)} if code in (0, 1) else {},
                  "available" if code in (0, 1) else "unknown_activation", {"activationCode": code})
  if address == DEMAND:
    pv_raw, tps_raw = data[6], data[5]
    return Sample(stamp_ns, {"acceleratorDemandPct": pv_raw * 0.3906,
                             "throttlePositionPct": tps_raw * 0.4694836 - 15.0234742},
                  status={"pvRaw": pv_raw, "tpsRaw": tps_raw})
  if address == OVERRIDE:
    # Preserve manufacturer codes; do not infer a driver-pedal flag from them.
    return Sample(stamp_ns, {"driverOverrideCode": (word >> 45) & 3,
                             "accRequested": bool((word >> 54) & 1),
                             "driverBraking": bool((word >> 55) & 1)})
  status, diagnostic = (word >> 24) & 1, (word >> 25) & 1
  accel = ((word >> 13) & 0x7FF) * 0.01 - 10.23
  return Sample(stamp_ns, {"factoryLongAccelMps2": accel} if not (status or diagnostic) else {},
                "available" if not (status or diagnostic) else "status_or_diagnostic",
                {"longAccelStatus": status, "longAccelDiagnostic": diagnostic})


def current(sample, now_ns):
  if sample is None:
    return {"values": None, "sourceBootNs": None, "ageMs": None, "reason": "missing", "status": None}
  age = now_ns - sample.stamp_ns
  reason = "future" if age < 0 else "stale" if age > MAX_AGE_NS else sample.reason
  return {"values": dict(sample.values) if reason == "available" else None,
          "sourceBootNs": sample.stamp_ns, "ageMs": age / 1e6, "reason": reason,
          "status": dict(sample.status) if sample.status is not None else None}


def finite_or_none(value):
  return float(value) if value is not None and math.isfinite(value) else None


class PalisadeAccelObserver:
  """Independent diagnostic state; CAN timestamps and now use CLOCK_BOOTTIME."""
  def __init__(self):
    self.samples = {}
    self.last_packet_ns = 0
    self.last_now_ns = None
    self.last_emit_ns = None

  def reset(self):
    self.samples.clear()
    self.last_packet_ns = 0

  def ingest(self, stamp_ns, frames, *, valid):
    if stamp_ns <= 0 or stamp_ns < self.last_packet_ns:
      return
    self.last_packet_ns = stamp_ns
    if not valid:
      self.samples.clear()
      return
    for address, data, src in frames:
      if src == BUS and address in SOURCES:
        self.samples[address] = decode(address, data, stamp_ns)

  def advance(self, now_ns, *, can_healthy):
    if self.last_now_ns is not None and now_ns < self.last_now_ns:
      self.reset()
      self.last_emit_ns = None
    self.last_now_ns = now_ns
    if not can_healthy:
      self.samples.clear()
    return self.last_packet_ns > now_ns

  def snapshot(self, now_ns, *, future, can_healthy=True, gas_pressed=None, cruise_enabled=None,
               a_ego=None, v_ego=None):
    observations = {name: current(self.samples.get(address), now_ns) for address, name in SOURCES.items()}
    if future:
      for value in observations.values():
        value.update(values=None, reason="future")
      self.reset()
    # CarState fields are observations only, not inputs to vehicle control.
    return {"version": 1, "observationBootNs": now_ns, "canHealthy": bool(can_healthy),
            "carStateGasPressed": None if not can_healthy or gas_pressed is None else bool(gas_pressed),
            "cruiseEnabled": None if not can_healthy or cruise_enabled is None else bool(cruise_enabled),
            "carStateAEgoMps2": finite_or_none(a_ego) if can_healthy else None,
            "carStateVEgoMps": finite_or_none(v_ego) if can_healthy else None,
            "sources": observations}

  def observation(self, now_ns, *, can_healthy=True, **state):
    future = self.advance(now_ns, can_healthy=can_healthy)
    return self.snapshot(now_ns, future=future, can_healthy=can_healthy, **state)

  def maybe_log(self, now_ns, *, log_event, can_healthy=True, **state):
    # Check transport/clock every update; construct the structured report only
    # when due so the diagnostic does not repeatedly allocate it at 100 Hz.
    future = self.advance(now_ns, can_healthy=can_healthy)
    if self.last_emit_ns is None or now_ns - self.last_emit_ns >= LOG_PERIOD_NS:
      obs = self.snapshot(now_ns, future=future, can_healthy=can_healthy, **state)
      self.emit_observation(obs, log_event=log_event)
    elif future:
      self.reset()

  def emit_observation(self, obs, *, log_event):
    # Full-rate raw CAN and CarState are already recorded. Limit new events to
    # one per second, keeping invalid and missing readings distinguishable.
    now_ns = obs["observationBootNs"]
    if self.last_emit_ns is None or now_ns - self.last_emit_ns >= LOG_PERIOD_NS:
      self.last_emit_ns = now_ns
      log_event("palisade_accel_diagnostic", **obs)
