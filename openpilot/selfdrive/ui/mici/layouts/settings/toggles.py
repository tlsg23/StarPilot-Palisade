from openpilot.cereal import log

from openpilot.selfdrive.ui.mici.widgets.button import BigParamControl, BigMultiParamToggle, BigToggle
from openpilot.system.ui.lib.application import gui_app
from openpilot.selfdrive.ui.layouts.settings.common import restart_needed_callback
from openpilot.selfdrive.ui.ui_state import ui_state, live_params
from openpilot.selfdrive.ui.mici.layouts.settings.initial_cruise_speed import InitialCruiseSpeedButton
from openpilot.starpilot.ui.slc_offset_feature import SlcOffsetOwner, native_parked
from openpilot.starpilot.galaxy.localization_settings import LocalizationSettingsOwner
from openpilot.starpilot.drive_state.dashcam_startup import read_preference, session_change_allowed, write_preference
from openpilot.starpilot.storage import starpilot_storage_root
from openpilot.starpilot.drive_state.evidence import PhysicalSource
from openpilot.starpilot.ui.feature_settings_state import FeatureSettingsRequest

PERSONALITY_TO_INT = log.LongitudinalPersonality.schema.enumerants




from openpilot.starpilot.ui.umbra.menu_deck import PagedActions

class TogglesLayoutMici(PagedActions):
  def __init__(self):
    super().__init__()
    self._dashcam_root = starpilot_storage_root() / "drive-state"
    self._dashcam_vehicle = PhysicalSource(ui_state.sm)
    self._slc_offsets = SlcOffsetOwner(ui_state.params, lambda: native_parked(ui_state), lambda: ui_state.CP)
    self._metric_source = self._slc_offsets._raw("IsMetric")
    self._localization = LocalizationSettingsOwner(ui_state.params, lambda: True, lambda: native_parked(ui_state))
    self._rhd_source = self._slc_offsets._raw("IsRhdDetected")
    self._rhd_toggle = BigToggle("right hand driving", initial_state=ui_state.params.get_bool("IsRhdDetected"),
                                 toggle_callback=self._on_rhd,
                                 description="On selects right-hand; Off selects left-hand for the next drive. Automatic side detection continues.")
    self._rhd_toggle.disabled_reason = lambda: self._localization.snapshot().rows[1].reason
    self._rhd_toggle.set_enabled(lambda: self._localization.snapshot().rows[1].available)

    self._personality_toggle = BigMultiParamToggle("driving personality", "LongitudinalPersonality", ["aggressive", "standard", "relaxed"],
                                                   description="Standard is recommended.\n" +
                                                               "Aggressive follows closer, with firmer gas and braking.\n" +
                                                               "Relaxed leaves more space.\n" +
                                                               "Use the steering wheel distance button on supported cars.")
    self._safe_mode_btn = BigParamControl("safe mode", "SafeMode", toggle_callback=restart_needed_callback)
    disengage_on_accelerator = BigParamControl("disengage on accelerator", "DisengageOnAccelerator",
                                              description="When enabled, pressing the accelerator pedal will disengage openpilot.")
    self._initial_cruise_speed = InitialCruiseSpeedButton()
    self._initial_cruise_speed.set_visible(lambda: ui_state.CP is not None and ui_state.has_longitudinal_control and not ui_state.CP.pcmCruise)
    is_metric_toggle = BigToggle("use metric units", initial_state=ui_state.params.get_bool("IsMetric"),
                                 toggle_callback=self._on_metric)
    self._metric_toggle = is_metric_toggle
    ldw_toggle = BigParamControl("lane departure warnings", "IsLdwEnabled",
                                 description="Warn when you drift across a detected lane line.\n" +
                                             "Only above 31 mph (50 km/h), with no turn signal.")
    always_on_dm_toggle = BigParamControl("always-on driver monitor", "AlwaysOnDM", description="Monitor the driver even when openpilot is not engaged.")
    record_front = BigParamControl("record & upload cabin camera", "RecordFront",
                                   description_icon=gui_app.texture("icons_mici/settings/device/cameras.png", 64, 64),
                                   toggle_callback=restart_needed_callback, description="Upload cabin camera data to help improve driver monitoring.")
    record_mic = BigToggle("record & upload mic audio", description_icon=gui_app.texture("icons_mici/microphone.png", 64, 64),
                                 initial_state=ui_state.params.get_bool("RecordAudio"), toggle_callback=self._on_record_audio,
                                 description="Record microphone audio while driving.\n" +
                                             "Audio is included in dashcam videos in comma connect.")
    self._enable_openpilot = BigToggle("enable openpilot", initial_state=ui_state.params.get_bool("OpenpilotEnabledToggle"),
                                       toggle_callback=self._on_enable_openpilot,
                                       description="Enable to use openpilot driver assistance. Disable to use your car's stock driver assistance. "
                                                   "With start in dashcam mode enabled, select this while in Park each drive.")
    self._dashcam_startup = BigToggle("start in dashcam mode", initial_state=read_preference(self._dashcam_root),
                                      toggle_callback=self._on_dashcam_startup,
                                      description="Start with stock driver assistance after each ignition cycle or reboot. "
                                                  "Enable openpilot manually while in Park after the car starts.")

    self._scroller.add_widgets([
      self._personality_toggle,
      self._safe_mode_btn,
      disengage_on_accelerator,
      self._initial_cruise_speed,
      is_metric_toggle,
      ldw_toggle,
      always_on_dm_toggle,
      self._rhd_toggle,
      record_front,
      record_mic,
      self._enable_openpilot,
      self._dashcam_startup,
    ])

    # Toggle lists
    self._refresh_toggles = (
      ("SafeMode", self._safe_mode_btn),
      ("DisengageOnAccelerator", disengage_on_accelerator),
      ("IsMetric", is_metric_toggle),
      ("IsLdwEnabled", ldw_toggle),
      ("AlwaysOnDM", always_on_dm_toggle),
      ("IsRhdDetected", self._rhd_toggle),
      ("RecordFront", record_front),
      ("RecordAudio", record_mic),
      ("OpenpilotEnabledToggle", self._enable_openpilot),
    )

    self._enable_openpilot.disabled_reason = lambda: ("Start the car and shift to Park before changing this drive's mode."
                                                       if read_preference(self._dashcam_root) else
                                                       "Disengage before changing this setting.")
    self._enable_openpilot.set_enabled(self._enable_change_allowed)
    self._dashcam_startup.disabled_reason = "Park the vehicle before changing this setting."
    self._dashcam_startup.set_enabled(self._dashcam_preference_allowed)
    always_on_dm_toggle.disabled_reason = "Driver monitoring is locked on this device."
    always_on_dm_toggle.set_enabled(not ui_state.params.get_bool("AlwaysOnDMLock"))
    record_front.disabled_reason = lambda: ("Driver camera recording is locked by policy." if ui_state.params.get_bool("RecordFrontLock") else
        "Disengage to change recording.")
    record_front.set_enabled(False if ui_state.params.get_bool("RecordFrontLock") else (lambda: not ui_state.engaged))
    record_mic.disabled_reason = "Disengage before changing this setting."
    record_mic.set_enabled(lambda: not ui_state.engaged)

    if ui_state.params.get_bool("ShowDebugInfo"):
      gui_app.set_show_touches(True)
      gui_app.set_show_fps(True)

    ui_state.add_engaged_transition_callback(self._update_toggles)

  def _update_state(self):
    super()._update_state()

    if ui_state.sm.updated["selfdriveState"]:
      personality = PERSONALITY_TO_INT[ui_state.sm["selfdriveState"].personality]
      if personality != ui_state.personality and ui_state.started:
        self._personality_toggle.set_value(self._personality_toggle._options[personality])
      ui_state.personality = personality

  def show_event(self):
    super().show_event()
    self._update_toggles()

  def _update_toggles(self):
    ui_state.update_params()
    self._initial_cruise_speed.refresh()

    safe_mode = ui_state.params.get_bool("SafeMode")
    self._personality_toggle.disabled_reason = "Personality selection is unavailable in Safe Mode."
    self._personality_toggle.set_enabled(not safe_mode)
    if safe_mode:
      if ui_state.params.get("LongitudinalPersonality", return_default=True) != int(log.LongitudinalPersonality.relaxed):
        live_params(ui_state.params).put("LongitudinalPersonality", int(log.LongitudinalPersonality.relaxed), block=True)
      self._personality_toggle.set_value("relaxed")

    # CP gating for End to End
    if ui_state.CP is not None:
      if ui_state.has_longitudinal_control:
        self._personality_toggle.set_visible(True)
      else:
        # Unavailable now, but retain the saved choice for a qualified drive.
        self._personality_toggle.set_visible(False)

    # Refresh toggles from params to mirror external changes
    for key, item in self._refresh_toggles:
      item.set_checked(ui_state.params.get_bool(key))
    self._dashcam_startup.set_checked(read_preference(self._dashcam_root))
    self._metric_source = self._slc_offsets._raw("IsMetric")
    self._rhd_source = self._slc_offsets._raw("IsRhdDetected")

  def _session_parked(self) -> bool:
    return bool(ui_state.started and ui_state.ignition and not ui_state.engaged and
                self._dashcam_vehicle.status(require_park=True)["allowed"])

  def _enable_change_allowed(self) -> bool:
    return session_change_allowed(preference=read_preference(self._dashcam_root),
                                  engaged=ui_state.engaged, started=ui_state.started, ignition=ui_state.ignition,
                                  parked=self._session_parked)

  def _dashcam_preference_allowed(self) -> bool:
    return not ui_state.engaged and (self._session_parked() or native_parked(ui_state))

  def _on_enable_openpilot(self, desired: bool) -> None:
    if self._enable_change_allowed():
      params = live_params(ui_state.params)
      params.put_bool("OpenpilotEnabledToggle", desired, block=True)
      params.put_bool("OnroadCycleRequested", True, block=True)
    self._enable_openpilot.set_checked(ui_state.params.get_bool("OpenpilotEnabledToggle"))

  def _on_dashcam_startup(self, desired: bool) -> None:
    write_preference(self._dashcam_root, desired, authorized=self._dashcam_preference_allowed)
    self._dashcam_startup.set_checked(read_preference(self._dashcam_root))

  def _on_metric(self, desired: bool) -> None:
    self._slc_offsets.change_units(desired, self._metric_source)
    self._metric_source = self._slc_offsets._raw("IsMetric")
    self._metric_toggle.set_checked(ui_state.params.get_bool("IsMetric"))
    self._update_toggles()

  def _on_rhd(self, desired: bool) -> None:
    self._localization.apply(FeatureSettingsRequest("IsRhdDetected", self._rhd_source, "On" if desired else "Off"))
    self._rhd_source = self._localization.snapshot().rows[1].source
    self._rhd_toggle.set_checked(ui_state.params.get_bool("IsRhdDetected"))

  def _on_record_audio(self, desired: bool) -> None:
    # Keep filesystem waits off the UI thread, and persist the preference before
    # publishing the restart request through the same Params writer queue.
    live_params(ui_state.params).put_bool("RecordAudio", desired)
    live_params(ui_state.params).put_bool("OnroadCycleRequested", True)


  def request_personality(self, index: int) -> bool:
    self._update_toggles()
    if ui_state.CP is None or not ui_state.has_longitudinal_control:
      return False
    return self._personality_toggle.request_index(index, block=True)

