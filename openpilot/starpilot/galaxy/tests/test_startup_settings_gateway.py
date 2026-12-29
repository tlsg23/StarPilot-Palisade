"""Exercise the real authenticated settings gateway with a disposable preference root."""

from dataclasses import replace
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace as NS
import unittest

from openpilot.starpilot.drive_state.dashcam_startup import ENABLE, read_preference, write_preference
from openpilot.starpilot.galaxy.settings import AuthorityContext, LiveContextSource, SettingsChanged, SettingsGateway
from openpilot.starpilot.galaxy.startup_settings import KEY, PAGE
from openpilot.starpilot.galaxy.tests import test_startup_settings as fixtures
from openpilot.starpilot.galaxy.tests.test_startup_settings import ReadOnlyParams


class TestStartupSettingsGateway(unittest.TestCase):
  def setUp(self):
    self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
    self.root = self.base / "drive-state"
    self.params = ReadOnlyParams(self.base / "params")
    self.state = AuthorityContext(True, None, None)
    self.physical = True
    self.context = NS(sample=lambda: self.state, startup_preference_allowed=lambda: self.physical)
    self.gateway = SettingsGateway(self.params, self.context, startup_root=self.root)
    self.token, self.generation = "local-session", b"generation"

  def page(self):
    return self.gateway.page(PAGE, self.token, self.generation)

  def preview(self, page=None, value="On", index=0):
    page = self.page() if page is None else page
    return self.gateway.preview(page["view"], index, 0, self.token, self.generation, value=value)["intent"]

  def test_authenticated_preview_confirm_and_read_only_status(self):
    page = self.page()
    self.assertEqual(page["rows"][0]["id"], KEY)
    self.assertEqual(page["rows"][0]["value"], "Off")
    self.assertTrue(page["rows"][0]["available"])
    self.assertEqual(page["rows"][1]["value"], "Enabled")
    self.assertTrue(page["rows"][1]["status"])
    self.assertFalse(page["rows"][1]["action"])
    with self.assertRaises(SettingsChanged):
      self.preview(page, index=1)
    intent = self.preview(page)
    self.assertFalse(read_preference(self.root))
    self.assertTrue(self.gateway.confirm(intent, self.token, self.generation))
    self.assertTrue(read_preference(self.root))
    self.assertEqual(self.page()["rows"][0]["value"], "On")
    self.assertTrue(self.gateway.confirm(self.preview(value="Off"), self.token, self.generation))
    self.assertFalse(read_preference(self.root))
    self.assertEqual((self.params.root / ENABLE).read_bytes(), b"1")

  def test_stale_or_revoked_session_and_vehicle_are_rejected(self):
    intent = self.preview()
    with self.assertRaises(SettingsChanged):
      self.gateway.confirm(intent, "other-session", self.generation)
    with self.assertRaises(SettingsChanged):
      self.gateway.confirm(intent, self.token, self.generation, session_valid=lambda: False)
    self.assertFalse(read_preference(self.root))
    intent = self.preview()
    self.state = replace(self.state, cp_raw=b"new vehicle")
    with self.assertRaises(SettingsChanged):
      self.gateway.confirm(intent, self.token, self.generation)
    self.assertFalse(read_preference(self.root))

  def test_force_offroad_is_not_physical_park(self):
    self.physical = False
    page = self.page()
    self.assertFalse(page["rows"][0]["available"])
    with self.assertRaises(SettingsChanged):
      self.preview(page)
    self.physical = True
    intent = self.preview()
    self.physical = False
    self.assertFalse(self.gateway.confirm(intent, self.token, self.generation))
    self.assertFalse(read_preference(self.root))

  def test_verified_bench_edit_and_revocation(self):
    # Exercise the actual physical predicate and Galaxy context method together,
    # not only a mock authorization boolean.
    evidence = fixtures.TestPhysicalStartupEvidence()
    evidence.setUp()
    evidence.bench_fixture()
    offroad = self.params.root / "IsOffroad"
    offroad.write_bytes(b"1")
    live = NS(lock=threading.Lock(), closed=False, params=self.params, borrowed_messages=True,
              messages=evidence.sm, physical=evidence.physical, _messages=lambda: evidence.sm)
    self.context.startup_preference_allowed = lambda: LiveContextSource.startup_preference_allowed(live)
    self.assertTrue(self.page()["rows"][0]["available"])
    self.assertTrue(self.gateway.confirm(self.preview(), self.token, self.generation))
    self.assertTrue(read_preference(self.root))
    self.assertEqual((self.params.root / ENABLE).read_bytes(), b"1")
    intent = self.preview(value="Off")
    evidence.sm.valid["pandaStates"] = False
    self.assertFalse(self.gateway.confirm(intent, self.token, self.generation))
    self.assertTrue(read_preference(self.root))
    evidence.sm.valid["pandaStates"] = True
    offroad.write_bytes(b"0")
    self.assertFalse(self.page()["rows"][0]["available"])
    offroad.write_bytes(b"1")
    self.assertTrue(self.gateway.confirm(self.preview(value="Off"), self.token, self.generation))
    self.assertFalse(read_preference(self.root))

  def test_onroad_or_local_edit_blocks_pending_save(self):
    intent = self.preview()
    self.state = replace(self.state, parked=False)
    with self.assertRaises(SettingsChanged):
      self.gateway.confirm(intent, self.token, self.generation)
    self.state = replace(self.state, parked=True)
    intent = self.preview()
    self.assertTrue(write_preference(self.root, False, authorized=lambda: True))
    self.assertFalse(self.gateway.confirm(intent, self.token, self.generation))
    self.assertFalse(read_preference(self.root))


if __name__ == "__main__":
  unittest.main()
