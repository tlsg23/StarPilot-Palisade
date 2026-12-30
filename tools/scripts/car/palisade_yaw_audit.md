# Palisade factory yaw: diagnostic phases 1 and 2

This is **receive-only** instrumentation for the existing qualified US LX2
Palisade HDA-II dashboard profile (including diagnostic-only firmware-family
matches), on the HYUNDAI_PALISADE_2023 fingerprint and ECAN bus 1. It does
not add CAN parser requirements, transmit CAN, change safety configuration,
populate CarState.yawRate, or change steering/braking/planning behavior.

The independent observer emits a `palisade_yaw_diagnostic` structured log
event at most once per second. It reports ESP12 (0x220) and YRS11 (0x130)
yaw in calibrated vehicle rad/s, raw status bits, source boot timestamps,
age and availability reason. The sign is reversed relative to the factory
DBC convention. Missing, stale (>100 ms), malformed, unhealthy-transport
or invalid-status readings are not presented as zero. The pair difference
is reported only for available readings within 15 ms of one another.
Full-rate raw CAN and deviceMotion remain in the existing rlog streams.

Run the unit tests and the offline audit in the repository's Python environment:

```sh
python -m unittest openpilot.starpilot.car.hyundai.tests.test_palisade_yaw
python tools/scripts/car/palisade_yaw_audit.py /path/to/segment/rlog.zst /path/to/another/rlog.zst
```

The audit replays the same observer and decoder using each segment's recorded
CAN, carState, calibrated extrinsics, and deviceMotion. It reports status counts,
paired factory agreement, and factory-versus-Comma agreement (degrees/s).
Pairs are aligned within 15 ms for factory sources and 25 ms for device motion;
velocity is aligned within 50 ms. The moving subset is >2 m/s and the turning
subset is moving with absolute primary yaw >=3 degrees/s. Segment boundaries
reset the observer/calibration, so some initial diagnostic events are missing.

Initial offline validation on one qualified 2024 Palisade, across 95 captured
segments (34 active Alpha Long and 61 passive), found 568,831 available ESP12
frames and 568,843 available YRS11 frames. Per-route correlations were
0.9996–0.9998 between factory sources, with mean absolute disagreements
0.046–0.055 degrees/s. Across 111,236 matched calibrated Comma motion samples,
per-route correlations were 0.9993–0.9998 and mean absolute disagreements
0.079–0.098 degrees/s. These are agreement metrics, not independent ground-truth
accuracy. The offline replay does not emulate the whole Card process.

The OEM checksum/counter integrity and YRS MCU status semantics have not been
fully established. No control-use qualification is implied. First verify the
new events on a passive/dashcam recording; live integration and broader
model-year coverage remain unverified. Do not use these signals as inputs
to vehicle control based on this initial audit alone.
