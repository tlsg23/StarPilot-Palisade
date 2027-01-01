"""StarPort card naming what is slowing the car. Hidden unless StarPilot or the driver is braking."""
from openpilot.starpilot.ui.braking_geometry import BRAKING_SIZE
from openpilot.starpilot.ui.onroad_state import AlertSize, OnroadState, slc_action_occludes
from openpilot.starpilot.ui.presentation import FontRole
from openpilot.starpilot.ui.raylib import rl

CARD = rl.Color(15, 13, 23, 204)
TEXT = rl.Color(245, 242, 252, 255)
MUTED = rl.Color(214, 210, 224, 255)
FADED = rl.Color(150, 146, 162, 255)
COLORS = {'lead': rl.Color(255, 176, 60, 255), 'stop': rl.Color(255, 84, 84, 255), 'model': rl.Color(96, 165, 250, 255),
          'curve': rl.Color(190, 130, 255, 255), 'driver': rl.Color(84, 214, 150, 255)}
OTHER = rl.Color(214, 210, 224, 255)
TITLE_SIZE, DETAIL_SIZE, MIN_SIZE = 46, 34, 24
LEFT, RIGHT = 44, 22
# Ordinary alerts cover only the bottom of the screen; AlertRenderer draws them from these heights down.
ALERT_TOP = {AlertSize.NONE: 1080, AlertSize.SMALL: 1080 - 271, AlertSize.MID: 1080 - 420, AlertSize.FULL: 0}


def _fit(fonts, text: str, role: FontRole, size: int, width: float) -> int:
  while size > MIN_SIZE and fonts.measure(text, role, size).width > width:
    size -= 2
  return size


def render_braking(fonts, state: OnroadState) -> None:
  placed = state.customization['layouts']['large'].get('braking')
  reason = state.brake_reason
  if not placed or not placed['enabled'] or reason is None:
    return
  x, y = placed['x'], placed['y']
  width, height = BRAKING_SIZE
  if y + height > ALERT_TOP[state.alert.size]:
    return
  if slc_action_occludes(fonts.profile, state, (x, y, x + width, y + height)):
    return
  rl.draw_rectangle_rounded(rl.Rectangle(x, y, width, height), .4, 12, CARD)
  rl.draw_rectangle_rounded(rl.Rectangle(x + 20, y + 22, 8, height - 44), 1, 6, COLORS.get(reason.kind, OTHER) if reason.active else FADED)
  room = width - LEFT - RIGHT
  size = _fit(fonts, reason.title, FontRole.BOLD, TITLE_SIZE, room)
  fonts.draw(reason.title, FontRole.BOLD, size, x + LEFT, y + (14 if reason.detail else 34), TEXT if reason.active else MUTED)
  if reason.detail:
    size = _fit(fonts, reason.detail, FontRole.MEDIUM, DETAIL_SIZE, room)
    fonts.draw(reason.detail, FontRole.MEDIUM, size, x + LEFT, y + 65, MUTED if reason.active else FADED)
