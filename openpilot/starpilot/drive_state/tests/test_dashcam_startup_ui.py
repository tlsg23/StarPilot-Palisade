"""Exercise the real settings constructors/callbacks without device UI dependencies."""

import ast
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest

from openpilot.starpilot.drive_state.dashcam_startup import (
  DASHCAM_STARTUP_ROW, ENABLE, ManualEnableControl, read_preference, session_change_allowed, write_preference,
)


class UnknownKeyName(KeyError):
  pass


class NativeParams:
  # Existing native keys used by these two settings pages; the file-backed row is absent.
  def __init__(self):
    self.values = dict.fromkeys((
      ENABLE, "OnroadCycleRequested", "IsMetric", "IsRhdDetected", "SafeMode",
      "DisengageOnAccelerator", "IsLdwEnabled", "AlwaysOnDM", "RecordFront", "RecordAudio",
      "ShowDebugInfo", "AlwaysOnDMLock", "RecordFrontLock", "IsReleaseBranch",
    ), False)
    self.values.update({ENABLE: True, "LongitudinalPersonality": 1})
    self.reads = []
    self.writes = []

  def get(self, key, **kwargs):
    self.reads.append(key)
    if key not in self.values:
      raise UnknownKeyName(key)
    return self.values[key]

  def get_bool(self, key):
    return bool(self.get(key))

  def put(self, key, value, **kwargs):
    if key not in self.values:
      raise UnknownKeyName(key)
    self.writes.append((key, value))
    self.values[key] = value

  put_bool = put


class Control:
  def __init__(self, *args, initial_state=False, toggle_callback=None, **kwargs):
    self.checked = initial_state
    self.enabled = True
    self.callback = toggle_callback

  def set_checked(self, value):
    self.checked = value

  set_state = set_checked

  def set_enabled(self, value):
    self.enabled = value

  def __getattr__(self, name):
    if name in ("set_visible", "set_value", "refresh", "set_selected_button"):
      return lambda *args, **kwargs: None
    raise AttributeError(name)


class Item:
  def __init__(self, *args, action_item=None, description="", **kwargs):
    self.action_item = action_item or Control()
    self.description = description

  def set_description(self, description):
    self.description = description

  def set_visible(self, value):
    pass


class Page:
  def __init__(self):
    self.controls = []
    self._scroller = NS(add_widgets=self.controls.extend)

  def show_event(self):
    pass


class TestDashcamSettings(unittest.TestCase):
  def make_page(self, compact):
    self.params = NativeParams()
    self.ui = NS(params=self.params, CP=None, engaged=False, started=False, ignition=False,
                 has_longitudinal_control=False, parked=True, bench=False, sm=NS(updated={"selfdriveState": False}),
                 add_engaged_transition_callback=lambda cb: None, update_params=lambda: None)
    self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
    namespace = dict(
      Widget=Page, PagedActions=Page, Params=lambda: self.params, UnknownKeyName=UnknownKeyName,
      ui_state=self.ui, live_params=lambda params: params, tr=lambda s: s, tr_noop=lambda s: s,
      PhysicalSource=lambda sm: NS(status=lambda **kwargs: {"allowed": self.ui.bench if kwargs.get("require_bench") else self.ui.parked}),
      starpilot_storage_root=lambda: self.root, DASHCAM_STARTUP_ROW=DASHCAM_STARTUP_ROW,
      read_preference=read_preference, write_preference=write_preference, session_change_allowed=session_change_allowed,
      ManualEnableControl=ManualEnableControl,
      native_parked=lambda ui: not ui.ignition and ui.parked,
      SlcOffsetOwner=lambda *args: NS(_raw=lambda key: b"0"),
      LocalizationSettingsOwner=lambda *args: NS(snapshot=lambda: NS(rows=[None, NS(source=b"0", available=True, reason="")])),
      BigParamControl=Control, BigMultiParamToggle=Control, BigToggle=Control, InitialCruiseSpeedButton=Control,
      gui_app=NS(texture=lambda *args: None), restart_needed_callback=lambda *args: None,
      ToggleAction=Control, ListItem=Item, InitialCruiseSpeedControl=Control,
      Scroller=lambda *args, **kwargs: NS(show_event=lambda: None),
      multiple_button_item=lambda *args, **kwargs: Item(),
      toggle_item=lambda title, desc, state, **kwargs: Item(action_item=Control(initial_state=state), description=desc),
    )
    root = Path(__file__).resolve().parents[3]
    path = root / ("selfdrive/ui/mici/layouts/settings/toggles.py" if compact else "selfdrive/ui/layouts/settings/toggles.py")
    tree = ast.parse(path.read_text())
    # Use the actual production class and description map. Device-only imports and
    # enum setup are not needed for these settings-path tests.
    tree.body = [node for node in tree.body if isinstance(node, ast.ClassDef) or
                 isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "DESCRIPTIONS" for t in node.targets)]
    exec(compile(tree, str(path), "exec"), namespace)
    return namespace["TogglesLayoutMici" if compact else "TogglesLayout"]()

  def exercise(self, compact):
    page = self.make_page(compact)
    root = self.root / "drive-state"
    if compact:
      preference = page._on_dashcam_startup
      enable = page._on_enable_openpilot
    else:
      preference = lambda value: page.request_toggle(DASHCAM_STARTUP_ROW, value)
      enable = lambda value: page.request_toggle(ENABLE, value)
    page._update_toggles()
    self.assertFalse(read_preference(root))
    self.assertTrue(self.params.get_bool(ENABLE))
    preference(True)
    self.assertTrue(read_preference(root))
    self.assertTrue(self.params.get_bool(ENABLE))
    self.params.put_bool(ENABLE, False)
    self.params.writes.clear()
    enable(True)
    self.assertEqual(self.params.writes, [])
    self.ui.started, self.ui.ignition, self.ui.parked = True, True, False
    enable(True)
    preference(False)
    self.assertEqual(self.params.writes, [])
    self.assertTrue(read_preference(root))
    self.ui.parked = True
    enable(True)
    self.assertEqual(self.params.writes, [(ENABLE, True), ("OnroadCycleRequested", True)])
    self.ui.engaged = True
    preference(False)
    enable(False)
    self.assertTrue(read_preference(root))
    self.assertTrue(self.params.get_bool(ENABLE))
    self.ui.engaged = False
    preference(False)
    self.assertFalse(read_preference(root))
    page._update_toggles()
    self.assertNotIn(DASHCAM_STARTUP_ROW, self.params.reads)
    self.assertNotIn(DASHCAM_STARTUP_ROW + "Lock", self.params.reads)
    self.assertNotIn("StartInDashcamMode", self.params.reads)
    self.assertNotIn(DASHCAM_STARTUP_ROW, [key for key, _ in self.params.writes])

  def test_comma4_constructor_and_callbacks(self):
    self.exercise(True)

  def test_comma4_preferences_bench_change_is_local_and_does_not_cycle(self):
    page = self.make_page(True)
    page._on_dashcam_startup(True)
    self.params.values[ENABLE] = False
    self.assertFalse(page._enable_change_allowed())
    self.ui.bench = True
    self.assertTrue(page._enable_change_allowed())
    page._on_enable_openpilot(True)
    self.assertEqual(self.params.writes, [(ENABLE, True)])
    self.assertTrue(page._enable_openpilot.checked)
    self.ui.bench = False
    page._on_enable_openpilot(False)
    self.assertTrue(page._enable_openpilot.checked)
    self.assertEqual(self.params.writes, [(ENABLE, True)])
    self.ui.bench = True
    page._on_enable_openpilot(False)
    self.assertEqual(self.params.writes, [(ENABLE, True), (ENABLE, False)])

  def test_legacy_constructor_and_callbacks(self):
    self.exercise(False)


if __name__ == "__main__":
  unittest.main()
