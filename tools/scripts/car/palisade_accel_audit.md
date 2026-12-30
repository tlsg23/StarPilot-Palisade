# Palisade accelerator recognition — diagnostic phases 1 and 2

Scope: receive-only instrumentation for the existing qualified US LX2 HDA-II
dashboard profile (including diagnostic-only firmware-family matches) on
HYUNDAI_PALISADE_2023 ECAN bus 1. The fingerprint also covers other platforms;
the dashboard admission is required. No CAN subscriptions, transmissions,
CarState values, driver override behavior, safety configuration, planning or
control inputs are changed. The diagnostic is independent of Alpha Long.

The observer emits a structured `palisade_accel_diagnostic` log event at most
once per second with the existing CarState pedal flag, cruise enable state,
speed, acceleration, and fresh received values:

| CAN (classic, 8 bytes) | Signal | Logged as |
|---|---|---|
| 0x260 EMS16 | CF_Ems_AclAct | Raw activation code and 0/1 activation |
| 0x329 EMS12 | PV_AV_CAN | DBC accelerator demand percent, not physical pedal position |
| 0x329 EMS12 | TPS | DBC throttle position percent |
| 0x394 TCS13 | DriverOverride, ACC_REQ, DriverBraking | Raw override code, request and brake flags |
| 0x220 ESP12 | LONG_ACCEL, LONG_ACCEL_STAT/DIAG | Factory longitudinal acceleration (m/s²), status and diagnostic bits |

Only observed activation codes 0 and 1 are interpreted. Other codes remain raw
and unavailable as a boolean. DriverOverride codes are not used as a pedal
switch. DBC demand/throttle values are not clamped or labeled as physical
pedal position. ESP12 status/diagnostic failures are excluded. Values older
than 100 ms, on malformed or invalid CAN events, from other buses or TX
receipts, or with unhealthy transport, are not treated as valid zeroes.
Source timestamps, ages, raw status and reasons distinguish missing data from
zero. Full-rate raw CAN and CarState remain in the existing rlog streams.

Run in the repository's Python environment:

```sh
python -m unittest openpilot.starpilot.car.hyundai.tests.test_palisade_accel
python -m unittest tools.scripts.car.test_palisade_accel_audit
python tools/scripts/car/palisade_accel_audit.py /path/to/segment/rlog.zst /path/to/second/rlog.zst
```

The audit replays the production observer, sorting selected events by boot
timestamp within each segment. It matches recent causal CAN observations
within 50 ms to valid CarState, and recent recorded CarControl within 100 ms
to identify openpilot longitudinal activity. Segment boundaries reset state;
initial missing events are expected. It reports match counts, agreement with
the existing pedal flag, positive/zero demand segregated by pedal and cruise
states, override codes, and factory-versus-CarState acceleration agreement.
Moving acceleration metrics require speed >2 m/s.

Initial validation: 95 segments from one qualifying 2024 Palisade, 34 active
Alpha Long and 61 passive. 568,866 EMS16, 568,864 EMS12, 284,413 TCS13 and
568,831 ESP12 available RX frames. Among 566,938 time-aligned activation
samples, 566,936 agreed with CarState.gasPressed (two disagreements). This is
consistency against the decoder's existing source, not independent accuracy.
251,965 matched samples had positive demand when gasPressed was false;
251,532 of those occurred while cruise was enabled. Therefore demand cannot
be treated as a driver-only pedal position. Factory vs CarState acceleration
while moving: 366,843 matched samples, correlation 0.933, mean absolute
disagreement 0.155 m/s² (not independent ground truth).

The offline replay and unit tests do not establish physical pedal position,
OEM checksum/counter integrity, all override-code semantics, on-device
integration/timing, or compatibility across all model years. Verify log
events in passive/dashcam mode first. No control-use qualification is implied.
