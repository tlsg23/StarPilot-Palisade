import copy
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import pytest

from opendbc.car import structs
from opendbc.car.hyundai.values import CAR, HyundaiFlags
from openpilot.starpilot.system.starport.projection_layout import default_layout_for_viewport, projection_customization, validate_layout_for_viewport
from openpilot.starpilot.ui import onroad_fuel
from openpilot.starpilot.ui.layout_preview_renderer import sample_state
from openpilot.starpilot.ui.onroad_customization import default_document
from openpilot.starpilot.ui.runtime_snapshot import palisade_fuel

VIEWPORT = (1920, 1080)


def palisade():
  firmware = NS(ecu=structs.CarParams.Ecu.fwdCamera, address=0x7C4, brand='hyundai', subAddress=0,
                logging=False, fwVersion=b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.02 99211-S8600 231207")
  return NS(carFingerprint=CAR.HYUNDAI_PALISADE_2023, flags=HyundaiFlags.CANFD_LKA_STEER_MSG, carFw=[firmware])


def test_snapshot_values():
  now = 10_000_000_000
  def read(percent=72, miles=286, *, cp=None, stamp=now - 50_000_000, drive=1_000_000_000):
    return palisade_fuel(cp or palisade(), NS(palisadeFuelPercent=percent, palisadeRangeMiles=miles), stamp=stamp, now_ns=now, drive_id=drive)
  assert read() == (72, 286)
  assert read(0, 0) == (0, 0)
  assert read(miles=-1) == (72, None)
  assert read(-1) == (None, None)
  assert read(stamp=now - 2_000_000_000) == (None, None)
  assert read(drive=now) == (None, None)
  assert read(cp=NS(carFingerprint=CAR.HYUNDAI_SONATA, flags=0, carFw=[])) == (None, None)
  assert palisade_fuel(None, None, stamp=0, now_ns=now, drive_id=1) == (None, None)


def test_card_starts_off_and_joins_older_layouts_only_on_starport():
  document = default_layout_for_viewport(VIEWPORT)
  assert document['widgets']['fuel']['enabled'] is False
  old = copy.deepcopy(document)
  del old['widgets']['fuel']
  assert validate_layout_for_viewport(old, VIEWPORT)['widgets']['fuel'] == document['widgets']['fuel']
  assert all('fuel' not in layout for layout in default_document()['layouts'].values())


@pytest.mark.parametrize('percent,miles,texts', ((72, 286, ['72%', '286 mi']), (0, None, ['0%']), (None, None, ['No fuel data'])))
def test_card_text(percent, miles, texts):
  document = default_layout_for_viewport(VIEWPORT)
  fonts = Mock()
  fonts.measure.return_value = NS(width=100)
  with patch.object(onroad_fuel, 'rl', Mock(wraps=onroad_fuel.rl)) as rl:
    for name in ('draw_line_ex', 'draw_circle_v', 'draw_rectangle_rounded', 'draw_rectangle_rounded_lines_ex', 'draw_rectangle_lines_ex'):
      setattr(rl, name, Mock())
    def draw():
      customization = projection_customization(document, default_document())
      onroad_fuel.render_fuel(fonts, replace(sample_state('general', customization), fuel_percent=percent, fuel_range_miles=miles))
    draw()
    fonts.draw.assert_not_called()
    document['widgets']['fuel']['enabled'] = True
    draw()
  assert [call.args[0] for call in fonts.draw.call_args_list] == texts


def test_low_fuel_colors():
  assert [onroad_fuel.fuel_color(p) for p in (21, 20, 11, 10, 0)] == [
    onroad_fuel.GREEN, onroad_fuel.AMBER, onroad_fuel.AMBER, onroad_fuel.RED, onroad_fuel.RED]
