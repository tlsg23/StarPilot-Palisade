"""Check the actual Umbra shortcut rendering and gesture handlers with a strict Params fake."""

import ast
from pathlib import Path
import sys
import tempfile
from time import monotonic
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from openpilot.starpilot.drive_state.dashcam_startup import ENABLE, ManualEnableControl, write_preference
from openpilot.starpilot.drive_state.tests.test_dashcam_startup_ui import NativeParams


class TestEnableShortcut(unittest.TestCase):
  def setUp(self):
    self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "drive-state"
    self.params = NativeParams()
    self.params.values[ENABLE] = False
    self.ui = NS(params=self.params, started=True, ignition=True, engaged=False, parked=True, bench=False)
    self.vehicle = NS(status=lambda **kwargs: {"allowed": self.ui.bench if kwargs.get("require_bench") else self.ui.parked})
    self.owner = ManualEnableControl(self.ui, self.root, self.vehicle, lambda: not self.ui.ignition and self.ui.parked)

    path = Path(__file__).resolve().parents[3] / "starpilot/ui/umbra/settings.py"
    tree = ast.parse(path.read_text())
    group_node = next(n for n in tree.body if isinstance(n, ast.Assign) and
                      any(isinstance(t, ast.Name) and t.id == "GROUPS" for t in n.targets))
    install = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "install")
    names = {"location", "pages", "transition", "progress_at", "page", "render", "press", "release"}
    nodes = [n for n in install.body if isinstance(n, ast.FunctionDef) and n.name in names]

    self.fonts = NS(measure=lambda text, *args: NS(width=len(text) * 9), draw=Mock())
    self.state = NS(paired=False, destination=lambda dest: NS(available=True))
    self.session = NS(fonts=self.fonts, snapshot=lambda mode: NS(settings=self.state), notice=None,
                      _settings_press_snapshot=lambda: NS(settings=self.state),
                      _settings_gesture_snapshot=lambda: NS(settings=self.state))
    self.widget = NS(session=self.session, mode="settings", rect=NS(x=0, y=0, width=536, height=240), is_dismissing=False)
    raylib = NS(Rectangle=lambda x, y, width, height: NS(x=x, y=y, width=width, height=height),
                draw_rectangle_rounded=Mock(), draw_circle=Mock(), BLACK="black")
    self.push = Mock()
    self.namespace = {
      "__package__": "openpilot.starpilot.ui.umbra",
      "monotonic": monotonic, "DURATION": 0.22, "enable_control": lambda widget: self.owner,
      "SOURCE": {}, "MENU": {}, "visual_groups": (), "labels": {},
      "module": NS(gui_app=NS(push_widget=self.push)), "cls": lambda session: NS(session=session),
      "rl": raylib, "FontRole": NS(BOLD="bold", MEDIUM="medium"),
      "SECONDARY": "cyan", "ICON_PURPLE": "purple", "MUTED": "muted", "CARD": "card", "INK": "ink",
      "card": Mock(), "page_lines": Mock(), "metrics": lambda fonts, text: (26, len(text) * 9),
    }
    exec(compile(ast.Module(body=[group_node, *nodes], type_ignores=[]), str(path), "exec"), self.namespace)
    icons = ModuleType("openpilot.starpilot.ui.umbra.menu_icons")
    icons.draw_label = Mock()
    self.enterContext(patch.dict(sys.modules, {icons.__name__: icons}))

  def render(self):
    self.namespace["render"](self.widget, self.widget.rect)

  def press(self, x=128, y=100):
    self.namespace["press"](self.widget, NS(x=x, y=y))

  def release(self, x=128, y=100):
    self.namespace["release"](self.widget, NS(x=x, y=y))

  def tap(self, x=128, y=100):
    self.render()
    self.press(x, y)
    self.release(x, y)

  def test_first_page_placement_and_status(self):
    self.assertEqual(self.namespace["GROUPS"]["Settings"][:2], ("Enable openpilot", "Driving"))
    self.render()
    captions = [c.args[0] for c in self.fonts.draw.call_args_list]
    self.assertEqual(captions, ["Enable openpilot", "Off", "Driving"])
    self.tap()
    self.assertEqual(self.params.writes, [(ENABLE, True), ("OnroadCycleRequested", True)])
    self.params.values["OnroadCycleRequested"] = False
    self.render()
    self.assertIn("On", [c.args[0] for c in self.fonts.draw.call_args_list])
    self.tap()
    self.assertEqual(self.params.writes[-2:], [(ENABLE, False), ("OnroadCycleRequested", True)])

  def test_driving_tile_still_navigates_without_enabling(self):
    self.tap(400, 100)
    self.assertEqual(self.params.writes, [])
    self.assertEqual(self.push.call_args.args[0].folder, "Driving")

  def test_park_required_even_when_opted_out(self):
    for engaged, parked in ((False, False), (True, True)):
      self.ui.engaged, self.ui.parked = engaged, parked
      self.tap()
      self.assertEqual(self.params.writes, [])

  def test_opted_in_connected_ignition_required(self):
    self.assertTrue(write_preference(self.root, True, authorized=lambda: True))
    self.ui.started = self.ui.ignition = False
    self.tap()
    self.assertEqual(self.params.writes, [])
    self.ui.started = self.ui.ignition = True
    self.tap()
    self.assertEqual(self.params.writes, [(ENABLE, True), ("OnroadCycleRequested", True)])

  def test_verified_bench_toggle_without_pipeline_cycle(self):
    self.assertTrue(write_preference(self.root, True, authorized=lambda: True))
    self.ui.started = self.ui.ignition = False
    self.ui.bench = True
    self.render()
    self.assertIn("Off", [c.args[0] for c in self.fonts.draw.call_args_list])
    self.tap()
    self.assertEqual(self.params.writes, [(ENABLE, True)])
    self.tap()
    self.assertEqual(self.params.writes, [(ENABLE, True), (ENABLE, False)])
    self.assertFalse(self.params.values["OnroadCycleRequested"])

  def test_bench_authority_loss_between_press_and_release(self):
    self.assertTrue(write_preference(self.root, True, authorized=lambda: True))
    self.ui.started = self.ui.ignition = False
    self.ui.bench = True
    self.render()
    self.press()
    self.ui.bench = False
    self.release()
    self.assertEqual(self.params.writes, [])
    self.ui.bench = True
    self.ui.parked = False  # Manager/device offroad confirmation is missing.
    self.tap()
    self.assertEqual(self.params.writes, [])

  def test_bench_not_available_while_started_ignition_or_engaged(self):
    self.assertTrue(write_preference(self.root, True, authorized=lambda: True))
    self.ui.bench = True
    # The simulated Park check is false; none of these may use bench authority.
    self.ui.parked = False
    for started, ignition, engaged in ((True, False, False), (False, True, False), (False, False, True)):
      self.ui.started, self.ui.ignition, self.ui.engaged = started, ignition, engaged
      self.tap()
      self.assertEqual(self.params.writes, [])

  def test_replay_projection_and_pending_restart_block(self):
    for field, value in (("replay_clock", object()), ("projection_read_only", True)):
      setattr(self.ui, field, value)
      self.tap()
      self.assertEqual(self.params.writes, [])
      delattr(self.ui, field)
    self.params.values["OnroadCycleRequested"] = True
    self.tap()
    self.assertEqual(self.params.writes, [])

  def test_changed_value_between_press_and_release_is_rejected(self):
    self.render()
    self.press()
    self.params.values[ENABLE] = True
    self.release()
    self.assertEqual(self.params.writes, [])

  def test_changed_vehicle_state_between_press_and_release_is_rejected(self):
    self.render()
    self.press()
    self.ui.parked = False
    self.release()
    self.assertEqual(self.params.writes, [])

  def test_cancelled_gesture_and_swipe_do_not_toggle(self):
    self.render()
    self.press()
    self.session._settings_gesture_snapshot = lambda: None
    self.release()
    self.assertEqual(self.params.writes, [])
    self.session._settings_gesture_snapshot = lambda: NS(settings=self.state)
    self.render()
    self.press(128, 100)
    self.release(40, 100)
    self.assertEqual(self.widget.page_index, 1)
    self.assertEqual(self.params.writes, [])

  def test_changed_value_between_render_and_press_is_rejected(self):
    self.render()
    self.params.values[ENABLE] = True
    self.press()
    self.release()
    self.assertEqual(self.params.writes, [])


if __name__ == "__main__":
  unittest.main()
