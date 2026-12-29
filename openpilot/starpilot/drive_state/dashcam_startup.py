"""Opt-in passive startup using StarPilot-owned storage, not a native Params key."""

from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import stat
import tempfile


ENABLE = "OpenpilotEnabledToggle"
PREFERENCE_FILE = "dashcam-startup"
# An identifier for the legacy settings list only. Never pass it to Params.
DASHCAM_STARTUP_ROW = "dashcamStartupPreference"


_ANY_SOURCE = object()
PREFERENCE_LOCK = ".dashcam-startup.lock"


@dataclass(frozen=True)
class SavedDashcamPreference:
  source: bytes | None = None
  readable: bool = True

  @property
  def valid(self) -> bool:
    return self.readable and self.source in (None, b"0\n", b"1\n")

  @property
  def enabled(self) -> bool:
    # An unreadable or malformed existing preference fails passive.
    return not self.valid or self.source == b"1\n"


def read_preference_state(root: Path) -> SavedDashcamPreference:
  """Return the bounded saved source for an authenticated compare-and-save."""
  try:
    fd = os.open(root / PREFERENCE_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
  except FileNotFoundError:
    return SavedDashcamPreference()
  except OSError:
    return SavedDashcamPreference(readable=False)
  try:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
      return SavedDashcamPreference(readable=False)
    return SavedDashcamPreference(os.read(fd, 3))
  except OSError:
    return SavedDashcamPreference(readable=False)
  finally:
    os.close(fd)


def read_preference(root: Path) -> bool:
  """Missing is opt-out. An unreadable or malformed preference fails passive."""
  return read_preference_state(root).enabled


def write_preference(root: Path, desired: bool, *, authorized, expected=_ANY_SOURCE) -> bool:
  """Serialize native/phone writers; compare the displayed source before replacing it."""
  if type(desired) is not bool or not authorized():
    return False
  staged = None
  lock_fd = None

  def source_matches():
    if expected is _ANY_SOURCE:
      return True
    saved = read_preference_state(root)
    return saved.valid and saved.source == expected

  try:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
      return False
    lock_fd = os.open(root / PREFERENCE_LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(lock_fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
      return False
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if not source_matches():
      return False
    with tempfile.NamedTemporaryFile(dir=root, prefix=".dashcam-startup-", delete=False) as f:
      staged = Path(f.name)
      f.write(b"1\n" if desired else b"0\n")
      f.flush()
      os.fsync(f.fileno())
    if not source_matches() or not authorized():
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
    if lock_fd is not None:
      os.close(lock_fd)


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


class BenchStartupReset:
  """Keep the passive-start policy on a new drive even if USB power is uninterrupted."""

  def __init__(self):
    self.pending = False

  def observe(self, *, pipeline_started: bool, pandas, panda_valid: bool) -> None:
    # A fresh, positive bench report can authorize a native settings change.
    # Keep the latch through missing data and subsequent connection reports.
    if not pipeline_started and panda_valid:
      from openpilot.starpilot.drive_state.evidence import disconnected_passive_pandas
      if disconnected_passive_pandas(pandas):
        self.pending = True

  def before_start(self, params, root: Path, *, pipeline_started: bool, should_start: bool) -> bool:
    if not self.pending or pipeline_started or not should_start:
      return False
    reset = reset_if_configured(params, root)
    self.pending = False
    return reset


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

  def _change_mode(self, *, shortcut=False) -> str | None:
    ui = self.ui
    if getattr(ui, "projection_read_only", False) or getattr(ui, "replay_clock", None) is not None:
      return None
    if ui.engaged or ui.params.get_bool("OnroadCycleRequested"):
      return None
    # Only the local touchscreen may change the native enable preference.
    # A verified bench has no vehicle gear signal and no running drive services.
    if (not ui.started and not ui.ignition and self.confirmed_offroad() and
        self.vehicle.status(require_bench=True)["allowed"]):
      return "bench"
    preference = read_preference(self.root)
    if not session_change_allowed(preference=preference, engaged=ui.engaged, started=ui.started,
                                  ignition=ui.ignition, parked=self.parked):
      return None
    # The prominent shortcut is never a moving-vehicle mode switch, even
    # when automatic passive startup has not been selected.
    if (not shortcut or preference or self.parked() or
        (not ui.started and not ui.ignition and self.confirmed_offroad())):
      return "session"
    return None

  def available(self, *, shortcut=False) -> bool:
    return self._change_mode(shortcut=shortcut) is not None

  def snapshot(self, *, shortcut=False) -> tuple[bool, bool]:
    return bool(self.ui.params.get_bool(ENABLE)), self.available(shortcut=shortcut)

  def request(self, desired: bool, *, shortcut=False, expected=None) -> bool:
    mode = self._change_mode(shortcut=shortcut)
    current = (bool(self.ui.params.get_bool(ENABLE)), mode is not None)
    if not current[1] or expected is not None and current != expected:
      return False
    if current[0] == desired:
      return True
    self.ui.params.put_bool(ENABLE, desired, block=True)
    # On a disconnected bench there is no drive pipeline to cycle. Actual
    # driving still follows the normal manager and Panda safety checks.
    if mode != "bench":
      self.ui.params.put_bool("OnroadCycleRequested", True, block=True)
    return True
