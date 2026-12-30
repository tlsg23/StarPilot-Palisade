"""Authenticated saved startup policy. This owner cannot enable or cycle driving services."""

from pathlib import Path

from openpilot.starpilot.drive_state.dashcam_startup import ENABLE, read_preference_state, write_preference
from openpilot.starpilot.saved_source import read_saved
from openpilot.starpilot.ui.feature_settings_state import FeatureRow, FeatureSettingsState


PAGE = "startup"
KEY = "startup:dashcam"  # Galaxy row ID, not a registered native parameter.
DESCRIPTION = ("Starts the device in dashcam mode after each ignition cycle or reboot. "
               "Enable openpilot manually on the device. Turning this preference off leaves the current enable setting unchanged.")


class StartupSettingsOwner:
  def __init__(self, params, root: Path, authorized):
    self.params, self.root, self.authorized = params, root, authorized

  def snapshot(self) -> FeatureSettingsState:
    saved = read_preference_state(self.root)
    parked = self.authorized()
    reason = ("Invalid or unreadable saved preference; passive startup is used. Review it on the Comma."
              if not saved.valid else "Confirmed Park, connected ignition-off, or a confirmed disconnected and offroad device is required."
              if not parked else "")
    try:
      enabled, readable = read_saved(self.params, ENABLE, 8)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
      enabled, readable = None, False
    status = ("Enabled" if enabled == b"1" else "Disabled") if readable and enabled in (b"0", b"1") else "Unavailable"
    rows = (
      FeatureRow(KEY, "Start in Dashcam Mode", "On" if saved.enabled else "Off", source=saved.source,
                 choices=("Off", "On"), available=parked and saved.valid, reason=reason, default_value="Off"),
      FeatureRow("", "Current openpilot setting", status, status=True,
                 reason="Saved enable state, not cruise engagement. Change this only on the Comma touchscreen."),
    )
    return FeatureSettingsState(PAGE, "Startup preferences", "Choose how each drive starts.", rows, parked)

  def apply(self, request) -> bool:
    if (request.key != KEY or not request.confirmation or request.value not in ("On", "Off") or
        request.expected not in (None, b"0\n", b"1\n")):
      return False
    return write_preference(self.root, request.value == "On", authorized=self.authorized, expected=request.expected)
