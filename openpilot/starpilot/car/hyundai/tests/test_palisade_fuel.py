from types import SimpleNamespace as NS
from unittest.mock import patch

from openpilot.cereal import messaging
from opendbc.car.hyundai.palisade_dashboard import FuelReading
from openpilot.starpilot.car.hyundai.dashboard import write_palisade_fuel

STAMP = 10_000_000_000


def write(reading, *, valid=True):
  message = messaging.new_message('starpilotCarState', valid=True, logMonoTime=STAMP)
  before = message.starpilotCarState.to_dict()
  with patch('openpilot.starpilot.car.hyundai.dashboard.time.clock_gettime_ns', return_value=STAMP):
    output = write_palisade_fuel(NS(palisade_fuel=reading), NS(canValid=valid, canTimeout=False), message)
  after = output.starpilotCarState.to_dict()
  changed = {key for key in after if after[key] != before.get(key)}
  assert changed <= {'palisadeFuelPercent', 'palisadeRangeMiles'}
  return output.starpilotCarState.palisadeFuelPercent, output.starpilotCarState.palisadeRangeMiles


def test_fuel_is_published_only_while_fresh_and_valid():
  good = FuelReading(72, 286, STAMP - 100_000_000, STAMP + 1_000_000_000)
  assert write(good) == (72, 286)
  assert write(FuelReading(0, None, STAMP, STAMP + 1)) == (0, -1)
  assert write(None) == (-1, -1)
  assert write(good, valid=False) == (-1, -1)
  assert write(FuelReading(72, 286, STAMP - 3_000_000_000, STAMP + 1)) == (-1, -1)


def test_other_cars_are_untouched():
  assert write_palisade_fuel(NS(), NS(canValid=True, canTimeout=False), None) is None
