from types import SimpleNamespace as NS

from opendbc.car import structs
from opendbc.car.hyundai.values import CAR, HyundaiFlags
from openpilot.starpilot.ui.runtime_snapshot import palisade_traffic_sign


def test_paired_factory_sign_is_display_only_and_current_drive():
  firmware = NS(ecu=structs.CarParams.Ecu.fwdCamera, address=0x7C4, brand='hyundai', subAddress=0,
                logging=False, fwVersion=b"\xf1\x00LX2 MFC  AT USA LHD 1.00 1.02 99211-S8600 231207")
  cp = NS(carFingerprint=CAR.HYUNDAI_PALISADE_2023, flags=HyundaiFlags.CANFD_LKA_STEER_MSG,
          carFw=[firmware])
  now = 10_000_000_000
  stamp = now - 100_000_000
  data = NS(palisadeTrafficSign=8, sourceCarStateMonoTime=stamp)
  def read(*, car=cp, msg=data, event=stamp, car_stamp=stamp, drive=now-1_000_000_000):
    return palisade_traffic_sign(car, msg, stamp=event, car_stamp=car_stamp, now_ns=now, drive_id=drive)
  for sign in (1, 8, 9, 16, 26, 27, 28, 29, 0, 2, 17, 25, 30, 31, 48, 60, 61):
    data.palisadeTrafficSign = sign
    assert read() == (sign if sign in (1, 8, 9, 16, 26, 27, 28, 29) else 0)
  data.palisadeTrafficSign = 8
  assert read(drive=stamp) == 0
  assert read(event=stamp+1) == 0
  assert read(car_stamp=stamp-21_000_000) == 0
  assert read(msg=None) == 0
  assert read(car=NS(carFingerprint=CAR.HYUNDAI_SONATA, flags=0, carFw=[])) == 0
  data.sourceCarStateMonoTime = now - 201_000_000
  assert read(event=data.sourceCarStateMonoTime, car_stamp=data.sourceCarStateMonoTime) == 0
