"""Ephemeral vision and factory sign display beside the speed sign on both profiles."""
import math
import time

from opendbc.car.hyundai.palisade_dashboard import TrafficSign
from openpilot.starpilot.speed_limits.vision.stop_observation import STOP_MAX_AGE_NS
from openpilot.starpilot.ui.large_speed_geometry import LARGE_SIGN_SCALE, LIMIT_RECTS
from openpilot.starpilot.ui.onroad_customization import offset, placement
from openpilot.starpilot.ui.onroad_state import AlertSize, horizon_card, slc_action_occludes
from openpilot.starpilot.ui.appearance_preferences import CameraViewChoice
from openpilot.starpilot.ui.presentation import FontRole, Profile
from openpilot.starpilot.ui.raylib import rl
from openpilot.starpilot.ui.speed_limit_widget import draw_line, draw_text, sign_text_scale


def stop_sign_bounds(profile: Profile, state):
  widget = 'speed_limit' if profile == Profile.COMPACT else 'cruise_limits'
  saved = placement(state.customization, profile, widget)
  if not saved['enabled']:
    return None
  if profile == Profile.LARGE:
    # Beside the card's sign, on the side facing the middle of the road.
    card = horizon_card(state)
    x, y, width, height = card.rect
    scale = LARGE_SIGN_SCALE * card.scale
    middle = (card.slot[1] + card.slot[3]) / 2 if card.slot else y + height / 2
    left = x - 24 * card.scale - 100 * scale if x + width / 2 > state.viewport_width / 2 else x + width + 24 * card.scale
    top = middle - 50 * scale
  else:
    x, y, _, _ = LIMIT_RECTS[profile]
    dx, dy = offset(state.customization, profile, widget)
    scale = .7
    left = x + dx - 94
    top = y + dy + 8
  if slc_action_occludes(profile, state, (left, top, left + 100 * scale, top + 100 * scale)):
    return None
  return left, top, 100 * scale, scale


def render_stop_sign(fonts, state) -> None:
  if (state.alert.size != AlertSize.NONE or state.reverse_driver_camera or state.reversing or
      state.appearance.camera_view == CameraViewChoice.DRIVER):
    return
  now = state.observed_ns or time.monotonic_ns()
  vision_stop = 0 < state.stop_sign_observed_ns <= now and now - state.stop_sign_observed_ns < STOP_MAX_AGE_NS
  try:
    factory_sign = TrafficSign(state.palisade_traffic_sign)
  except (AttributeError, ValueError, TypeError):
    factory_sign = TrafficSign.NONE
  factory_stamp = getattr(state, 'palisade_traffic_sign_observed_ns', 0)
  if not 0 < factory_stamp <= now or now - factory_stamp >= 200_000_000:
    factory_sign = TrafficSign.NONE
  if not vision_stop and factory_sign is TrafficSign.NONE:
    return
  bounds = stop_sign_bounds(fonts.profile, state)
  if bounds is None:
    return
  # Never obscure an existing vision STOP with a lower-priority factory warning.
  if factory_sign is TrafficSign.STOP or not vision_stop:
    draw_factory_sign(fonts, bounds[0], bounds[1], factory_sign, scale=bounds[3])
  else:
    draw_stop_sign(fonts, bounds[0], bounds[1], scale=bounds[3])


def draw_stop_sign(fonts, x: float, y: float, *, scale: float = 1) -> None:
  white = rl.Color(244, 247, 245, 255)
  center = rl.Vector2(x + 50 * scale, y + 50 * scale)
  radius = 50 * scale / math.cos(math.pi / 8)
  if fonts.profile == Profile.LARGE:
    rl.draw_poly(center, 8, radius, 22.5, rl.Color(10, 17, 19, 230))
  vertices = [rl.Vector2(center.x + radius * math.cos(math.radians(22.5 + i * 45)),
                         center.y + radius * math.sin(math.radians(22.5 + i * 45))) for i in range(8)]
  for i, point in enumerate(vertices):
    draw_line(fonts.profile, point, vertices[(i + 1) % 8], 2 * scale, white)
  size = 28 * sign_text_scale(fonts.profile, scale)
  left, right = fonts.horizontal_ink('STOP', FontRole.BOLD, size)
  top, bottom = fonts.vertical_ink('STOP', FontRole.BOLD, size)
  draw_text(fonts, 'STOP', FontRole.BOLD, size, center.x - (left + right) / 2, center.y - (top + bottom) / 2, white)

def draw_factory_sign(fonts, x: float, y: float, sign: TrafficSign, *, scale: float = 1) -> None:
  """Use the existing reserved sign bounds; include source inside the bounds."""
  if sign is TrafficSign.NONE:
    return
  red = rl.Color(240, 96, 87, 255)
  yellow = rl.Color(245, 200, 75, 255)
  white = rl.Color(244, 247, 245, 255)
  if sign is TrafficSign.STOP:
    points = ((27, 2), (73, 2), (93, 22), (93, 57), (73, 77), (27, 77), (7, 57), (7, 22))
    label, color, size, label_y = 'STOP', red, 26, 40
  elif sign is TrafficSign.YIELD:
    points = ((5, 3), (95, 3), (50, 77))
    label, color, size, label_y = 'YIELD', red, 18, 24
  elif sign is TrafficSign.DO_NOT_PASS:
    points = ((13, 2), (87, 2), (87, 77), (13, 77))
    color = white
  elif sign is TrafficSign.SCHOOL_CROSSING:
    points = ((50, 1), (94, 29), (94, 77), (6, 77), (6, 29))
    label, color, size, label_y = 'SCHOOL', yellow, 16, 50
  else:
    points = ((50, 1), (96, 39), (50, 77), (4, 39))
    color = yellow
  vertices = [rl.Vector2(x + px * scale, y + py * scale) for px, py in points]
  for i, point in enumerate(vertices):
    draw_line(fonts.profile, point, vertices[(i + 1) % len(vertices)], 3 * scale, color)

  def centered(text, size, yy, ink):
    font_size = size * sign_text_scale(fonts.profile, scale)
    left, right = fonts.horizontal_ink(text, FontRole.BOLD, font_size)
    top, bottom = fonts.vertical_ink(text, FontRole.BOLD, font_size)
    draw_text(fonts, text, FontRole.BOLD, font_size, x + 50 * scale - (left + right) / 2,
              y + yy * scale - (top + bottom) / 2, ink)

  if sign in (TrafficSign.CURVE_RIGHT, TrafficSign.CURVE_LEFT, TrafficSign.REVERSE_CURVE_RIGHT, TrafficSign.REVERSE_CURVE_LEFT):
    # Mirrored curve and reverse-curve symbols inside the existing amber diamond.
    # Coordinates fit the same 100x100 reservation, including the DASH label.
    right = sign in (TrafficSign.CURVE_RIGHT, TrafficSign.REVERSE_CURVE_RIGHT)

    def curve_point(px, py):
      return rl.Vector2(x + (px if right else 100 - px) * scale, y + py * scale)

    if sign in (TrafficSign.CURVE_RIGHT, TrafficSign.CURVE_LEFT):
      shaft, heads = ((39, 61), (39, 50), (42, 41), (49, 34), (58, 30), (68, 28)), ((57, 20), (60, 39))
    else:
      shaft, heads = ((36, 61), (36, 53), (41, 47), (57, 37), (64, 30), (64, 20)), ((55, 29), (73, 29))
    for a, b in zip(shaft, shaft[1:]):
      draw_line(fonts.profile, curve_point(*a), curve_point(*b), 5 * scale, yellow)
    for head in heads:
      draw_line(fonts.profile, curve_point(*shaft[-1]), curve_point(*head), 5 * scale, yellow)
  elif sign is TrafficSign.DO_NOT_PASS:
    # White regulatory sign, with three legible lines in the existing reservation.
    for text, yy in (('DO', 16), ('NOT', 39), ('PASS', 62)):
      centered(text, 19, yy, white)
  else:
    centered(label, size, label_y, color)
  centered('DASH', 17, 90, white)
