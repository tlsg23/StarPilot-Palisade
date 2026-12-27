# Palisade HDA II dashboard speed-limit discovery

Scope: the StarPilot 2023–2025 mixed-bus Palisade platform, HDA II, and
US LX2 front-camera firmware for part numbers 99211-S8150, 99211-S8600,
or 99211-S8700. A retrieved North American VIN must also indicate 2023–2025.
If the VIN was not retrieved, platform and camera identity establish scope.
Telluride, other platforms, non-HDA II, non-US camera firmware, and unknown
or inconsistent hardware identities are excluded.

The four previously admitted exact firmware strings retain trusted SLC
eligibility. A new firmware version/date within one of the recognized
hardware families is a discovery candidate, **not a trusted SLC source**.
The optional decoder has the same bus, exact message length, mph-unit,
sample cadence and value checks as the existing dashboard reader. Discovery
does not contribute to required CAN health.

With Show Speed Limits and the speed-source readout enabled, an unfamiliar
camera's valid candidate appears in amber as **Dash test**. This is an
unverified display/logging value, not a posted-limit decision, cruise target,
or confirmation prompt. Map and Vision selection are unchanged. Invalid,
missing or expired samples clear the candidate. Existing supported firmware
continues to appear as Dash.

The discovery-only candidate is logged in
`starpilotCarState.dashboardSpeedLimit` (m/s; zero means unavailable) with
its paired CarState timestamp. `slcDashboardObservation` remains unknown
for discovery-only firmware. A tester can share a route and the model year,
equipment, and times where the Hyundai cluster and Dash test agree/disagree.
Review raw LKAS12 / CLU11 frames and displayed signs offline before adding
any new exact firmware identity to the trusted set. Do not deliberately
reproduce faults or rely on an unverified diagnostic reading while driving.

No general vehicle fingerprinting, Panda safety, or longitudinal-control
admission rules are changed.
