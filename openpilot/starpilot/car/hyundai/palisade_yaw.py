"""Receive-only yaw diagnostics for the qualified US Palisade HDA-II.

No control input, CAN subscription, transmission, safety setting or CarState
field is changed. Status checks are conservative diagnostics, not an OEM
integrity/safety certification.
"""
from dataclasses import dataclass
import math

PRIMARY = 0x220  # ESP12
SECONDARY = 0x130  # YRS11
BUS = 1
MAX_AGE_NS = 100_000_000
PAIR_SKEW_NS = 15_000_000
LOG_PERIOD_NS = 1_000_000_000


def eligible(cp, parsed, bus):
  # The existing dashboard admission requires blended HDA-II topology and US
  # LX2 camera firmware (including diagnostic-only family matches). The
  # platform identifier alone is also shared with Telluride.
  return (cp.brand == "hyundai" and str(cp.carFingerprint) == "HYUNDAI_PALISADE_2023" and
          not cp.notCar and bus == BUS and
          (getattr(parsed, "palisade_dashboard_enabled", False) or
           getattr(parsed, "palisade_dashboard_diagnostic", None) is not None))


@dataclass(frozen=True)
class Sample:
  stamp_ns: int
  yaw_rad_s: float | None
  reason: str
  status: int | None = None
  diagnostic: int | None = None
  mcu_status: int | None = None


def decode(address, data, stamp_ns):
  """Decode a single exact-size observation in Comma's calibrated yaw convention."""
  if address not in (PRIMARY, SECONDARY):
    raise ValueError("not a Palisade yaw address")
  if len(data) != 8:
    return Sample(stamp_ns, None, "wrong_length")
  word = int.from_bytes(data, "little")
  if address == PRIMARY:
    deg_s = ((word >> 40) & 0x1FFF) * 0.01 - 40.95
    status, diagnostic = (word >> 53) & 1, (word >> 54) & 1
    return Sample(stamp_ns, -math.radians(deg_s) if not (status or diagnostic) else None,
                  "available" if not (status or diagnostic) else "status_or_diagnostic", status, diagnostic)
  deg_s = (word & 0xFFFF) * 0.005 - 163.84
  status, mcu_status = (word >> 32) & 0xF, (word >> 40) & 0xF
  # YRS MCU status semantics are not yet verified; retain the raw value for
  # the audit, rather than interpreting it as a safety predicate.
  return Sample(stamp_ns, -math.radians(deg_s) if status == 0 else None,
                "available" if status == 0 else "yaw_status", status, mcu_status=mcu_status)


def current(sample, now_ns):
  if sample is None:
    return {"valueRadS": None, "sourceBootNs": None, "ageMs": None, "reason": "missing"}
  age = now_ns - sample.stamp_ns
  reason = "future" if age < 0 else "stale" if age > MAX_AGE_NS else sample.reason
  return {"valueRadS": sample.yaw_rad_s if reason == "available" else None,
          "sourceBootNs": sample.stamp_ns, "ageMs": age / 1e6,
          "reason": reason, "status": sample.status, "diagnostic": sample.diagnostic,
          "mcuStatus": sample.mcu_status}


class PalisadeYawObserver:
  """Small independent state machine; timestamps are CAN Event CLOCK_BOOTTIME."""
  def __init__(self):
    self.samples = {}
    self.last_packet_ns = 0
    self.last_now_ns = None
    self.last_emit_ns = None

  def reset(self):
    self.samples.clear()
    self.last_packet_ns = 0

  def ingest(self, stamp_ns, frames, *, valid):
    # Reject out-of-order packets, and invalidate on bad transport events.
    if stamp_ns <= 0 or stamp_ns < self.last_packet_ns:
      return
    self.last_packet_ns = stamp_ns
    if not valid:
      self.samples.clear()
      return
    for address, data, src in frames:
      if src == BUS and address in (PRIMARY, SECONDARY):
        self.samples[address] = decode(address, data, stamp_ns)

  def observation(self, now_ns, *, can_healthy=True):
    if self.last_now_ns is not None and now_ns < self.last_now_ns:
      self.reset()
      self.last_emit_ns = None
    self.last_now_ns = now_ns
    if not can_healthy:
      self.samples.clear()
    primary = current(self.samples.get(PRIMARY), now_ns)
    secondary = current(self.samples.get(SECONDARY), now_ns)
    if self.last_packet_ns > now_ns:
      # A future-dated packet must not later become a valid observation.
      primary.update(valueRadS=None, reason="future")
      secondary.update(valueRadS=None, reason="future")
      self.reset()
    pair_delta = None
    if (primary["valueRadS"] is not None and secondary["valueRadS"] is not None and
        abs(primary["sourceBootNs"] - secondary["sourceBootNs"]) <= PAIR_SKEW_NS):
      pair_delta = primary["valueRadS"] - secondary["valueRadS"]
    return {"version": 1, "observationBootNs": now_ns, "canHealthy": bool(can_healthy),
            "esp12": primary, "yrs11": secondary, "pairDeltaRadS": pair_delta}

  def maybe_log(self, now_ns, *, can_healthy, log_event):
    # Always evaluate freshness; emit at most 1 Hz. Missing/invalid data are
    # represented by null, not a falsely valid zero. Full-rate CAN and device
    # motion are already retained in rlogs for offline correlation.
    obs = self.observation(now_ns, can_healthy=can_healthy)
    if self.last_emit_ns is None or now_ns - self.last_emit_ns >= LOG_PERIOD_NS:
      self.last_emit_ns = now_ns
      log_event("palisade_yaw_diagnostic", **obs)
