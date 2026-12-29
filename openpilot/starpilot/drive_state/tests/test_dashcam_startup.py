from types import SimpleNamespace
import unittest

from openpilot.starpilot.drive_state.dashcam_startup import ENABLE, PREFERENCE, reset_for_ignition_off, reset_if_configured, session_change_allowed


class FakeParams:
  def __init__(self, preference, enabled=True):
    self.values = {PREFERENCE: preference, ENABLE: enabled}
    self.writes = []

  def get_bool(self, key):
    return self.values.get(key, False)

  def put_bool(self, key, value, *, block):
    self.writes.append((key, value, block))
    self.values[key] = value


def panda(*, ignition_line=False, ignition_can=False, kind="mici", harness="normal"):
  return SimpleNamespace(pandaType=kind, harnessStatus=harness, ignitionLine=ignition_line, ignitionCan=ignition_can)


class TestDashcamStartup(unittest.TestCase):
  def test_boot_resets_only_opted_in_enabled_mode(self):
    for preference, enabled, reset in (
      (False, False, False), (False, True, False), (True, False, False), (True, True, True),
    ):
      with self.subTest(preference=preference, enabled=enabled):
        params = FakeParams(preference, enabled)
        self.assertEqual(reset_if_configured(params), reset)
        self.assertEqual(params.get_bool(ENABLE), enabled and not reset)
        self.assertEqual(params.get_bool(PREFERENCE), preference)
        self.assertEqual(params.writes, [(ENABLE, False, True)] if reset else [])

  def test_confirmed_physical_off_only(self):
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
        params = FakeParams(True)
        self.assertEqual(reset_for_ignition_off(params, pipeline_started=started, pandas=pandas, panda_valid=valid), reset)
        self.assertEqual(params.get_bool(ENABLE), not reset)

  def test_manual_enable_survives_software_restart_but_not_ignition_off(self):
    params = FakeParams(True)
    self.assertTrue(reset_if_configured(params))
    # Manual enable in Park followed by the normal software-only started cycle.
    params.put_bool(ENABLE, True, block=True)
    self.assertFalse(reset_for_ignition_off(params, pipeline_started=False, pandas=[panda(ignition_line=True)], panda_valid=True))
    self.assertTrue(params.get_bool(ENABLE))
    self.assertTrue(reset_for_ignition_off(params, pipeline_started=False, pandas=[panda()], panda_valid=True))
    self.assertFalse(params.get_bool(ENABLE))
    self.assertFalse(reset_for_ignition_off(params, pipeline_started=False, pandas=[panda()], panda_valid=True))

  def test_opt_out_preserves_enable_preference(self):
    params = FakeParams(False)
    self.assertFalse(reset_for_ignition_off(params, pipeline_started=False, pandas=[panda()], panda_valid=True))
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


if __name__ == "__main__":
  unittest.main()
