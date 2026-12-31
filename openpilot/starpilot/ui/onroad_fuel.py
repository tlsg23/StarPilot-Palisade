"""StarPort fuel card: level and miles to empty from the car's own cluster."""
from openpilot.starpilot.ui.fuel_geometry import FUEL_SIZE
from openpilot.starpilot.ui.onroad_state import OnroadState, slc_action_occludes
from openpilot.starpilot.ui.presentation import FontRole
from openpilot.starpilot.ui.raylib import rl

CARD = rl.Color(15, 13, 23, 204)
TEXT = rl.Color(245, 242, 252, 255)
MUTED = rl.Color(214, 210, 224, 255)
TRACK = rl.Color(255, 255, 255, 51)
GREEN = rl.Color(70, 200, 110, 255)
AMBER = rl.Color(255, 176, 60, 255)
RED = rl.Color(255, 84, 84, 255)
LOW_PERCENT, CRITICAL_PERCENT = 20, 10
BAR = (102, 82, 276, 12)


def fuel_color(percent: int) -> rl.Color:
  return RED if percent <= CRITICAL_PERCENT else AMBER if percent <= LOW_PERCENT else GREEN


def _pump(x: float, y: float, color: rl.Color) -> None:
  def line(*points):
    for start, end in zip(points, points[1:], strict=False):
      rl.draw_line_ex(rl.Vector2(x + start[0], y + start[1]), rl.Vector2(x + end[0], y + end[1]), 4, color)
      rl.draw_circle_v(rl.Vector2(x + end[0], y + end[1]), 2, color)
  rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(x + 33, y + 30, 28, 52), .3, 6, 4, color)
  rl.draw_rectangle_lines_ex(rl.Rectangle(x + 39, y + 38, 16, 14), 3, color)
  line((26, 84), (68, 84))
  line((63, 56), (69, 56), (69, 72), (72, 77), (77, 75), (79, 71), (79, 46), (71, 37))


def render_fuel(fonts, state: OnroadState) -> None:
  placed = state.customization['layouts']['large'].get('fuel')
  if not placed or not placed['enabled']:
    return
  x, y = placed['x'], placed['y']
  width, height = FUEL_SIZE
  if slc_action_occludes(fonts.profile, state, (x, y, x + width, y + height)):
    return
  rl.draw_rectangle_rounded(rl.Rectangle(x, y, width, height), .4, 12, CARD)
  percent, miles = state.fuel_percent, state.fuel_range_miles
  if percent is None:
    _pump(x, y, MUTED)
    fonts.draw('No fuel data', FontRole.MEDIUM, 34, x + 100, y + 38, MUTED)
    return
  color = fuel_color(percent)
  _pump(x, y, TEXT if percent > LOW_PERCENT else color)
  fonts.draw(f'{percent}%', FontRole.BOLD, 50, x + 100, y + 16, TEXT)
  if miles is not None:
    text = f'{miles} mi'
    fonts.draw(text, FontRole.SEMI_BOLD, 34, x + width - 22 - fonts.measure(text, FontRole.SEMI_BOLD, 34).width, y + 28, MUTED)
  bar_x, bar_y, bar_w, bar_h = BAR
  rl.draw_rectangle_rounded(rl.Rectangle(x + bar_x, y + bar_y, bar_w, bar_h), 1, 8, TRACK)
  if percent:
    rl.draw_rectangle_rounded(rl.Rectangle(x + bar_x, y + bar_y, max(bar_h, bar_w * percent / 100), bar_h), 1, 8, color)
