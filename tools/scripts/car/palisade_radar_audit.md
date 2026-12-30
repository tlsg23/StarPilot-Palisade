# Palisade HDA II: read-only radar investigation

Scope: 2023–2025 Hyundai Palisade with HDA II, verified mixed classic powertrain / CAN-FD steering identity. This audit is for offline investigation; it does not change vehicle firmware, CAN transmission, Panda safety, runtime radar parsing, or longitudinal control.

## Existing support

The Hyundai radar interface already has a Palisade-specific blended radar path: 0x210–0x21F, 16 messages with two object slots each, 32 bytes per message. The factory availability check requires the full bank on bus 0, but message presence alone does not establish usable object data.

The shared DBC defines both detailed STATE and alternate STATE_ALT fields. The tool reports both independently, and excludes Panda transmit echoes from received-object evidence. It also separates raw frame presence, object-data bytes, published radar tracks, and fused lead attribution.

## Collect and compare

1. Record an ordinary drive using factory HDA II / stock adaptive cruise, with the Comma in its established passive/dashcam configuration. Do not change ECU configuration or diagnostic commands for the capture. Include normal traffic when naturally encountered; the driver should focus on the road.
2. Compare against a separately recorded drive on an already validated Starpilot configuration. Keep the vehicle, software versions and drive-mode settings documented.
3. Export local full-resolution rlog segments, not just video or qlogs. On a development checkout with normal LogReader dependencies, run:

```sh
python tools/scripts/car/palisade_radar_audit.py /path/to/segment0/rlog.zst /path/to/segment1/rlog.zst
```

The tool prints one JSON result per local segment. Review all selected segments, including startup. A complete address bank with zero object data indicates no usable tracks in that capture, not a decoder failure. Invalid, missing, or incomplete captures are inconclusive about the vehicle's hardware. A nonzero payload or lifecycle state is evidence for further offline validation, not permission to use a track for control.

Before proposing any runtime use, establish repeatable real-target observations with camera/stock lead comparisons, distance and relative-speed sign and scale, freshness, dropout and error behavior. Do not substitute tentative or empty objects, relax validity checks, or enable experimental radar effects on public roads based on this audit alone.

Tests (standard Python, no vehicle or native parser required):

```sh
python -m unittest discover -s tools/scripts/car/tests -p test_palisade_radar_audit.py
```
