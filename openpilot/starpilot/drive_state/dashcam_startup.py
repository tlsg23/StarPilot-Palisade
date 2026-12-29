"""Opt-in passive startup using StarPilot-owned storage, not a native Params key."""

import os
from pathlib import Path
import stat
import tempfile


ENABLE = "OpenpilotEnabledToggle"
PREFERENCE_FILE = "dashcam-startup"
# An identifier for the legacy settings list only. Never pass it to Params.
DASHCAM_STARTUP_ROW = "dashcamStartupPreference"


def read_preference(root: Path) -> bool:
  """Missing is opt-out. An unreadable or malformed preference fails passive."""
  try:
    fd = os.open(root / PREFERENCE_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
  except FileNotFoundError:
    return False
  except OSError:
    return True
  try:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
      return True
    return os.read(fd, 3) != b"0\n"
  except OSError:
    return True
  finally:
    os.close(fd)


def write_preference(root: Path, desired: bool, *, authorized) -> bool:
  """Persist a preference only after the current parked-state guard succeeds."""
  if not authorized():
    return False
  staged = None
  try:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
      return False
    with tempfile.NamedTemporaryFile(dir=root, prefix=".dashcam-startup-", delete=False) as f:
      staged = Path(f.name)
      f.write(b"1\n" if desired else b"0\n")
      f.flush()
      os.fsync(f.fileno())
    if not authorized():
      return False
    os.replace(staged, root / PREFERENCE_FILE)
    staged = None
    return True
  except OSError:
    return False
  finally:
    if staged is not None:
      try:
        staged.unlink(missing_ok=True)
      except OSError:
        pass


def reset_if_configured(params, root: Path) -> bool:
  """Clear only the existing enable preference, synchronously before startup."""
  if not read_preference(root) or not params.get_bool(ENABLE):
    return False
  params.put_bool(ENABLE, False, block=True)
  return True


def reset_for_ignition_off(params, root: Path, *, pipeline_started: bool, pandas, panda_valid: bool) -> bool:
  """A software cycle, missing Panda, or unknown physical state is not ignition off."""
  if pipeline_started or not panda_valid or len(pandas) == 0:
    return False
  if any(str(p.pandaType) == "unknown" or str(p.harnessStatus) == "notConnected" or p.ignitionLine or p.ignitionCan for p in pandas):
    return False
  return reset_if_configured(params, root)


def session_change_allowed(*, preference: bool, engaged: bool, started: bool, ignition: bool, parked) -> bool:
  """Mode switches for opted-in drivers require confirmed Park during this ignition."""
  if engaged:
    return False
  if not preference:
    return True
  return bool(started and ignition and parked())


class ManualEnableControl:
  """One guarded enable control for the compact Preferences and Settings shortcut."""

  def __init__(self, ui, root: Path, vehicle, confirmed_offroad):
    self.ui, self.root, self.vehicle = ui, root, vehicle
    self.confirmed_offroad = confirmed_offroad

  def parked(self) -> bool:
    ui = self.ui
    return bool(ui.started and ui.ignition and not ui.engaged and
                self.vehicle.status(require_park=True)["allowed"])

  def available(self, *, shortcut=False) -> bool:
    ui = self.ui
    if getattr(ui, "projection_read_only", False) or getattr(ui, "replay_clock", None) is not None:
      return False
    if ui.params.get_bool("OnroadCycleRequested"):
      return False
    preference = read_preference(self.root)
    if not session_change_allowed(preference=preference, engaged=ui.engaged, started=ui.started,
                                  ignition=ui.ignition, parked=self.parked):
      return False
    # The prominent shortcut is never a moving-vehicle mode switch, even
    # when automatic passive startup has not been selected.
    return (not shortcut or preference or self.parked() or
            (not ui.started and not ui.ignition and self.confirmed_offroad()))

  def snapshot(self, *, shortcut=False) -> tuple[bool, bool]:
    return bool(self.ui.params.get_bool(ENABLE)), self.available(shortcut=shortcut)

  def request(self, desired: bool, *, shortcut=False, expected=None) -> bool:
    current = self.snapshot(shortcut=shortcut)
    if not current[1] or expected is not None and current != expected:
      return False
    if current[0] == desired:
      return True
    self.ui.params.put_bool(ENABLE, desired, block=True)
    self.ui.params.put_bool("OnroadCycleRequested", True, block=True)
    return True
