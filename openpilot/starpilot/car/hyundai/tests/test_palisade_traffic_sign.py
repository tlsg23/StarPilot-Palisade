from types import SimpleNamespace as NS
from unittest.mock import patch

from openpilot.cereal import messaging
from opendbc.car.hyundai.palisade_dashboard import TrafficSign
from openpilot.starpilot.car.hyundai.dashboard import write_palisade_traffic_sign


def test_display_sign_never_grants_enhanced_stop_or_slc():
  stamp = 10_000_000_000
  state = NS(canValid=True, canTimeout=False)
  parsed = NS(palisade_dashboard_enabled=True, palisade_dashboard_diagnostic=None)
  for sign in TrafficSign:
    parsed.palisade_traffic_sign = (sign, stamp - 100_000_000, stamp + 100_000_000)
    message = messaging.new_message('starpilotCarState', valid=True, logMonoTime=stamp)
    message.starpilotCarState.sourceCarStateMonoTime = stamp
    message.starpilotCarState.dashboardSpeedLimit = 15.
    with patch('openpilot.starpilot.car.hyundai.dashboard.time.monotonic_ns', return_value=stamp), \
         patch('openpilot.starpilot.car.hyundai.dashboard.time.clock_gettime_ns', return_value=stamp):
      output = write_palisade_traffic_sign(parsed, state, message, car_state_stamp=stamp)
    assert output.starpilotCarState.palisadeTrafficSign == int(sign)
    assert output.starpilotCarState.dashboardStopSign == 0
    assert output.starpilotCarState.dashboardSpeedLimit == 15.


def test_sign_invalid_stale_and_out_of_scope():
  stamp = 10_000_000_000
  parsed = NS(palisade_dashboard_enabled=True, palisade_dashboard_diagnostic=None,
              palisade_traffic_sign=(TrafficSign.STOP, stamp - 500_000_000, stamp - 100_000_000))
  good = NS(canValid=True, canTimeout=False)
  with patch('openpilot.starpilot.car.hyundai.dashboard.time.monotonic_ns', return_value=stamp), \
       patch('openpilot.starpilot.car.hyundai.dashboard.time.clock_gettime_ns', return_value=stamp):
    assert write_palisade_traffic_sign(parsed, good, None, car_state_stamp=stamp).starpilotCarState.palisadeTrafficSign == 0
    parsed.palisade_traffic_sign = (TrafficSign.YIELD, stamp - 100_000_000, stamp + 100_000_000)
    for state in (NS(canValid=False, canTimeout=False), NS(canValid=True, canTimeout=True)):
      output = write_palisade_traffic_sign(parsed, state, None, car_state_stamp=stamp)
      assert output.starpilotCarState.palisadeTrafficSign == 0
    parsed.palisade_dashboard_enabled = False
    assert write_palisade_traffic_sign(parsed, good, None, car_state_stamp=stamp) is None
    parsed.palisade_dashboard_diagnostic = object()
    output = write_palisade_traffic_sign(parsed, good, None, car_state_stamp=stamp)
    assert output.starpilotCarState.palisadeTrafficSign == int(TrafficSign.YIELD)
    assert output.starpilotCarState.dashboardStopSign == 0
