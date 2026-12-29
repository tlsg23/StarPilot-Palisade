"""Opt-in passive startup policy; never grants or enables driving controls."""

PREFERENCE = "StartInDashcamMode"
ENABLE = "OpenpilotEnabledToggle"


def reset_if_configured(params) -> bool:
  """Clear only the existing enable preference, synchronously before startup."""
  if not params.get_bool(PREFERENCE) or not params.get_bool(ENABLE):
    return False
  params.put_bool(ENABLE, False, block=True)
  return True


def reset_for_ignition_off(params, *, pipeline_started: bool, pandas, panda_valid: bool) -> bool:
  """A software cycle, missing Panda, or unknown physical state is not ignition off."""
  if pipeline_started or not panda_valid or len(pandas) == 0:
    return False
  if any(str(p.pandaType) == "unknown" or str(p.harnessStatus) == "notConnected" or p.ignitionLine or p.ignitionCan for p in pandas):
    return False
  return reset_if_configured(params)


def session_change_allowed(*, preference: bool, engaged: bool, started: bool, ignition: bool, parked) -> bool:
  """Mode switches for opted-in drivers require confirmed Park during this ignition."""
  if engaged:
    return False
  if not preference:
    return True
  return bool(started and ignition and parked())
