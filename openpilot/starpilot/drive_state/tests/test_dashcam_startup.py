from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from openpilot.starpilot.drive_state.dashcam_startup import (
  BenchStartupReset, DASHCAM_STARTUP_ROW, ENABLE, PREFERENCE_FILE, PREFERENCE_LOCK, read_preference, reset_for_ignition_off,
  reset_if_configured, session_change_allowed, write_preference,
)


class StrictParams:
  """Only the already registered native keys may be accessed."""
  def __init__(self, enabled=True):
    self.values = {ENABLE: enabled, "OnroadCycleRequested": False}
    self.writes = []

  def get_bool(self, key):
    return self.values[key]

  def put_bool(self, key, value, *, block):
    if key not in self.values:
      raise KeyError(key)
    self.writes.append((key, value, block))
    self.values[key] = value


def panda(*, ignition_line=False, ignition_can=False, kind="mici", harness="normal"):
  return SimpleNamespace(pandaType=kind, harnessStatus=harness, ignitionLine=ignition_line, ignitionCan=ignition_can,
                         controlsAllowed=False, safetyModel="noOutput")


class TestDashcamStartup(unittest.TestCase):
  def setUp(self):
    self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "drive-state"

  def save(self, value):
    self.assertTrue(write_preference(self.root, value, authorized=lambda: True))

  def test_absence_is_opt_out_without_native_reads_or_writes(self):
    self.assertFalse(read_preference(self.root))
    self.assertFalse(reset_if_configured(object(), self.root))
    self.assertFalse(self.root.exists())

  def test_boot_resets_only_opted_in_enabled_mode(self):
    for preference, enabled, reset in (
      (False, False, False), (False, True, False), (True, False, False), (True, True, True),
    ):
      with self.subTest(preference=preference, enabled=enabled):
        self.save(preference)
        params = StrictParams(enabled)
        self.assertEqual(reset_if_configured(params, self.root), reset)
        self.assertEqual(params.get_bool(ENABLE), enabled and not reset)
        self.assertEqual(read_preference(self.root), preference)
        self.assertEqual(params.writes, [(ENABLE, False, True)] if reset else [])

  def test_confirmed_physical_off_only(self):
    self.save(True)
    for started, valid, pandas, reset in (
      (True, True, [panda()], False),
      (False, False, [panda()], False),
      (False, True, [], False),
      (False, True, [panda(kind="unknown")], False),
      (False, True, [panda(harness="notConnected")], False),
      (False, True, [panda(ignition_line=True)], False),
      (False, True, [panda(ignition_can=True)], False),
      (False, True, [panda(), panda(ignition_can=True)], False),
      (False, True, [panda()], True),
    ):
      with self.subTest(started=started, valid=valid, pandas=pandas):
        params = StrictParams()
        self.assertEqual(reset_for_ignition_off(params, self.root, pipeline_started=started, pandas=pandas, panda_valid=valid), reset)
        self.assertEqual(params.get_bool(ENABLE), not reset)

  def test_manual_enable_survives_software_restart_but_not_ignition_off(self):
    self.save(True)
    params = StrictParams()
    self.assertTrue(reset_if_configured(params, self.root))
    params.put_bool(ENABLE, True, block=True)
    self.assertFalse(reset_for_ignition_off(params, self.root, pipeline_started=False, pandas=[panda(ignition_line=True)], panda_valid=True))
    self.assertTrue(params.get_bool(ENABLE))
    self.assertTrue(reset_for_ignition_off(params, self.root, pipeline_started=False, pandas=[panda()], panda_valid=True))
    self.assertFalse(params.get_bool(ENABLE))
    self.assertFalse(reset_for_ignition_off(params, self.root, pipeline_started=False, pandas=[panda()], panda_valid=True))

  def test_bench_reconnection_keeps_opted_in_start_passive(self):
    self.save(True)
    params = StrictParams(enabled=False)
    reset = BenchStartupReset()
    reset.observe(pipeline_started=False, pandas=[panda(harness="notConnected")], panda_valid=True)
    self.assertTrue(reset.pending)
    params.put_bool(ENABLE, True, block=True)  # Local bench enable.
    self.assertFalse(reset.before_start(params, self.root, pipeline_started=False, should_start=False))
    self.assertTrue(params.get_bool(ENABLE))
    # Hot plug directly into an ignition-on vehicle without a power loss or
    # a connected ignition-off report, including a transient invalid message.
    reset.observe(pipeline_started=False, pandas=[], panda_valid=False)
    reset.observe(pipeline_started=False, pandas=[panda(ignition_line=True)], panda_valid=True)
    self.assertTrue(reset.before_start(params, self.root, pipeline_started=False, should_start=True))
    self.assertFalse(params.get_bool(ENABLE))
    self.assertFalse(reset.pending)
    # A later manual Park enable followed by its normal cycle is not reset.
    params.put_bool(ENABLE, True, block=True)
    self.assertFalse(reset.before_start(params, self.root, pipeline_started=False, should_start=True))
    self.assertTrue(params.get_bool(ENABLE))

  def test_bench_opt_out_preserves_enable_and_invalid_reports_do_not_latch(self):
    params = StrictParams()
    reset = BenchStartupReset()
    self.save(True)
    for started, valid, pandas in ((False, False, [panda(harness="notConnected")]),
                                    (False, True, []),
                                    (True, True, [panda(harness="notConnected")]),
                                    (False, True, [panda(harness="normal")]),
                                    (False, True, [panda(harness="notConnected", ignition_line=True)])):
      reset.observe(pipeline_started=started, pandas=pandas, panda_valid=valid)
      self.assertFalse(reset.pending)
    self.save(False)
    reset.observe(pipeline_started=False, pandas=[panda(harness="notConnected")], panda_valid=True)
    self.assertTrue(reset.pending)
    self.assertFalse(reset.before_start(params, self.root, pipeline_started=True, should_start=True))
    self.assertTrue(reset.pending)
    self.assertFalse(reset.before_start(params, self.root, pipeline_started=False, should_start=True))
    self.assertFalse(reset.pending)
    self.assertTrue(params.get_bool(ENABLE))
    self.assertEqual(params.writes, [])

  def test_opt_out_preserves_enable_preference(self):
    self.save(False)
    params = StrictParams()
    self.assertFalse(reset_for_ignition_off(params, self.root, pipeline_started=False, pandas=[panda()], panda_valid=True))
    self.assertTrue(params.get_bool(ENABLE))
    self.assertEqual(params.writes, [])

  def test_manual_mode_change_guard(self):
    for preference, engaged, started, ignition, parked, expected in (
      (False, False, False, False, False, True),
      (False, True, True, True, True, False),
      (True, True, True, True, True, False),
      (True, False, False, False, True, False),
      (True, False, True, False, True, False),
      (True, False, True, True, False, False),
      (True, False, True, True, True, True),
    ):
      with self.subTest(preference=preference, engaged=engaged, started=started, ignition=ignition, parked=parked):
        self.assertEqual(session_change_allowed(preference=preference, engaged=engaged, started=started, ignition=ignition,
                                               parked=lambda: parked), expected)

  def test_write_rechecks_park_before_commit(self):
    self.save(True)
    checks = iter([True, False])
    self.assertFalse(write_preference(self.root, False, authorized=lambda: next(checks)))
    self.assertTrue(read_preference(self.root))
    self.assertEqual(set(self.root.iterdir()), {self.root / PREFERENCE_FILE, self.root / PREFERENCE_LOCK})
    self.assertFalse(write_preference(self.root, False, authorized=lambda: False))
    self.assertTrue(read_preference(self.root))

  def test_invalid_file_fails_passive_without_crash(self):
    self.save(False)
    for invalid in (b"", b"0\nextra", b"garbage"):
      with self.subTest(invalid=invalid):
        (self.root / PREFERENCE_FILE).write_bytes(invalid)
        self.assertTrue(read_preference(self.root))
        params = StrictParams()
        self.assertTrue(reset_if_configured(params, self.root))
    (self.root / PREFERENCE_FILE).unlink()
    (self.root / PREFERENCE_FILE).symlink_to("/dev/null")
    self.assertTrue(read_preference(self.root))
    self.save(False)
    self.assertFalse(read_preference(self.root))

  def test_write_failure_retains_previous_preference(self):
    self.save(True)
    with patch("openpilot.starpilot.drive_state.dashcam_startup.os.replace", side_effect=OSError("failed")):
      self.assertFalse(write_preference(self.root, False, authorized=lambda: True))
    self.assertTrue(read_preference(self.root))
    self.assertEqual(set(self.root.iterdir()), {self.root / PREFERENCE_FILE, self.root / PREFERENCE_LOCK})

  def test_ui_identifier_is_not_native(self):
    with self.assertRaises(KeyError):
      StrictParams().get_bool(DASHCAM_STARTUP_ROW)


if __name__ == "__main__":
  unittest.main()
