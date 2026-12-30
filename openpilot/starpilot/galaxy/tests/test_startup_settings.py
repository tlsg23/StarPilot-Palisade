"""File-backed Galaxy startup policy; no use of unregistered native keys."""

import fcntl
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest

from openpilot.starpilot.drive_state.dashcam_startup import (
  ENABLE, PREFERENCE_FILE, PREFERENCE_LOCK, read_preference, read_preference_state, write_preference,
)
from openpilot.starpilot.drive_state.evidence import PhysicalSource
from openpilot.starpilot.galaxy.startup_settings import KEY, StartupSettingsOwner
from openpilot.starpilot.ui.feature_settings_state import FeatureSettingsRequest


class ReadOnlyParams:
  def __init__(self, root):
    self.root = root
    self.root.mkdir()
    (self.root / ENABLE).write_bytes(b"1")

  def get_param_path(self, key):
    if key not in (ENABLE, "SettingsAdvanced", "IsOffroad"):
      raise KeyError(key)
    return str(self.root / key)

  def put_bool(self, *args, **kwargs):
    raise AssertionError("Remote startup preferences must not write native parameters")


class TestStartupSettingsOwner(unittest.TestCase):
  def setUp(self):
    self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
    self.root = self.base / "drive-state"
    self.params = ReadOnlyParams(self.base / "params")
    self.parked = True
    self.owner = StartupSettingsOwner(self.params, self.root, lambda: self.parked)

  def request(self, value, source=None, *, key=KEY, confirmation=True):
    return FeatureSettingsRequest(key, source, value, confirmation=confirmation)

  def test_initial_state_and_native_status_are_separate(self):
    page = self.owner.snapshot()
    self.assertEqual(page.rows[0].value, "Off")
    self.assertTrue(page.rows[0].available)
    self.assertEqual(page.rows[1].value, "Enabled")
    self.assertTrue(page.rows[1].status)
    self.assertFalse(page.rows[1].available)
    self.assertFalse(page.rows[1].choices)
    self.assertTrue(self.owner.apply(self.request("On")))
    self.assertTrue(read_preference(self.root))
    self.assertEqual(self.owner.snapshot().rows[0].value, "On")
    self.assertEqual(self.owner.snapshot().rows[1].value, "Enabled")
    self.assertEqual((self.params.root / ENABLE).read_bytes(), b"1")
    self.assertTrue(self.owner.apply(self.request("Off", b"1\n")))
    self.assertFalse(read_preference(self.root))

  def test_local_change_makes_pending_remote_write_stale(self):
    source = self.owner.snapshot().rows[0].source
    self.assertTrue(write_preference(self.root, True, authorized=lambda: True))
    self.assertFalse(self.owner.apply(self.request("Off", source)))
    self.assertTrue(read_preference(self.root))

  def test_remote_write_cannot_enable_openpilot_or_cycle(self):
    for key in (ENABLE, "OnroadCycleRequested", "", "StartInDashcamMode"):
      self.assertFalse(self.owner.apply(self.request("On", key=key)))
    self.assertFalse(self.owner.apply(self.request("On", confirmation=False)))
    self.assertFalse(self.owner.apply(self.request("other")))
    self.assertFalse(self.root.exists())

  def test_locked_when_park_not_confirmed(self):
    self.parked = False
    self.assertFalse(self.owner.snapshot().rows[0].available)
    self.assertFalse(self.owner.apply(self.request("On")))
    self.assertFalse(self.root.exists())

  def test_invalid_file_fails_passive_and_remote_cannot_overwrite(self):
    self.root.mkdir()
    (self.root / PREFERENCE_FILE).write_bytes(b"invalid")
    saved = read_preference_state(self.root)
    self.assertTrue(saved.enabled)
    self.assertFalse(saved.valid)
    self.assertFalse(self.owner.snapshot().rows[0].available)
    self.assertFalse(self.owner.apply(self.request("Off", saved.source)))
    self.assertEqual((self.root / PREFERENCE_FILE).read_bytes(), b"invalid")
    # The existing local parked UI can still repair a malformed saved choice.
    self.assertTrue(write_preference(self.root, False, authorized=lambda: True))
    self.assertTrue(read_preference_state(self.root).valid)

  def test_writers_share_lock(self):
    self.assertTrue(write_preference(self.root, False, authorized=lambda: True))
    with (self.root / PREFERENCE_LOCK).open("rb") as lock:
      fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
      self.assertFalse(self.owner.apply(self.request("On", b"0\n")))
      self.assertFalse(write_preference(self.root, True, authorized=lambda: True))
    self.assertTrue(self.owner.apply(self.request("On", b"0\n")))

  def test_authority_rechecked_at_commit(self):
    checks = iter((True, False))
    owner = StartupSettingsOwner(self.params, self.root, lambda: next(checks))
    self.assertFalse(owner.apply(self.request("On")))
    self.assertFalse(read_preference(self.root))


class TestPhysicalStartupEvidence(unittest.TestCase):
  def setUp(self):
    self.now = 5_000_000_000
    self.panda = NS(pandaType="mici", harnessStatus="normal", ignitionLine=True, ignitionCan=False,
                    safetyModel="noOutput", controlsAllowed=False)
    self.car = NS(canValid=True, canTimeout=False, standstill=True, gearShifter="park")
    self.selfdrive = NS(enabled=False, active=False)
    values = {"pandaStates": [self.panda], "carState": self.car, "selfdriveState": self.selfdrive,
              "deviceState": NS(started=False)}
    class Messages(dict):
      pass
    self.sm = Messages(values)
    self.sm.after_mono_ns = self.now - 200_000_000
    self.sm.seen = dict.fromkeys(values, True)
    self.sm.valid = dict.fromkeys(values, True)
    self.sm.alive = dict.fromkeys(values, True)
    self.sm.logMonoTime = dict.fromkeys(values, self.now - 20_000_000)
    self.sm.recv_time = dict.fromkeys(values, (self.now - 20_000_000) / 1e9)
    self.physical = PhysicalSource(self.sm, mono=lambda: self.now, boot=lambda: self.now)

  def allowed(self):
    return (self.physical.status(require_park=True, require_connected_harness=True)["allowed"] or
            self.physical.status(require_ignition_off=True, require_connected_harness=True)["allowed"])

  def test_park_and_ignition_off_with_harness(self):
    self.assertTrue(self.allowed())
    self.car.gearShifter = "drive"
    self.assertFalse(self.allowed())
    self.panda.ignitionLine = False
    self.sm.valid["carState"] = False
    self.assertTrue(self.allowed())
    self.panda.controlsAllowed = True
    self.assertFalse(self.allowed())

  def test_disconnected_unknown_and_stale_blocked(self):
    for harness in ("notConnected", "unknown"):
      self.panda.harnessStatus = harness
      self.assertFalse(self.allowed())
    self.panda.harnessStatus = "flipped"
    self.assertTrue(self.allowed())
    self.panda.pandaType = "unknown"
    self.assertFalse(self.allowed())
    self.panda.pandaType = "mici"
    self.sm.valid["pandaStates"] = False
    self.assertFalse(self.allowed())
    self.sm.valid["pandaStates"] = True
    self.now += 1_000_000_000
    self.assertFalse(self.allowed())

  def bench_fixture(self):
    self.panda.harnessStatus = "notConnected"
    self.panda.ignitionLine = False
    self.sm.valid["carState"] = self.sm.valid["selfdriveState"] = False

  def bench_allowed(self):
    return self.physical.status(require_bench=True)["allowed"]

  def test_disconnected_bench_without_vehicle_gear(self):
    self.bench_fixture()
    self.assertTrue(self.bench_allowed())
    self.assertFalse(self.allowed())  # Existing connected-only path stays locked.

  def test_bench_requires_confirmed_disconnection(self):
    self.bench_fixture()
    for harness in ("normal", "flipped", "unknown"):
      self.panda.harnessStatus = harness
      self.assertFalse(self.bench_allowed())
    self.panda.harnessStatus = "notConnected"
    self.panda.pandaType = "unknown"
    self.assertFalse(self.bench_allowed())
    self.sm["pandaStates"] = []
    self.assertFalse(self.bench_allowed())

  def test_bench_requires_fresh_offroad_and_passive_panda(self):
    self.bench_fixture()
    for field, value in (("ignitionLine", True), ("ignitionCan", True),
                         ("controlsAllowed", True), ("safetyModel", "hyundaiCanfd")):
      before = getattr(self.panda, field)
      setattr(self.panda, field, value)
      self.assertFalse(self.bench_allowed())
      setattr(self.panda, field, before)
    self.sm["deviceState"].started = True
    self.assertFalse(self.bench_allowed())
    self.sm["deviceState"].started = False
    for service in ("pandaStates", "deviceState"):
      for metadata in (self.sm.seen, self.sm.alive, self.sm.valid):
        metadata[service] = False
        self.assertFalse(self.bench_allowed())
        metadata[service] = True
      stamp = self.sm.logMonoTime[service]
      self.sm.logMonoTime[service] = self.now - 2_000_000_000
      self.assertFalse(self.bench_allowed())
      self.sm.logMonoTime[service] = stamp
    self.assertTrue(self.bench_allowed())

  def test_engagement_and_missing_car_evidence_block_ignition_on(self):
    self.selfdrive.enabled = True
    self.assertFalse(self.allowed())
    self.selfdrive.enabled = False
    self.car.standstill = False
    self.assertFalse(self.allowed())
    self.car.standstill = True
    self.sm.valid["carState"] = False
    self.assertFalse(self.allowed())


if __name__ == "__main__":
  unittest.main()
