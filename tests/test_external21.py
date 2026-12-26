"""2.1 external mode over a real socket.

The 2.1 path is not the 2.0.1 path with a different label: the subprotocol is negotiated in the
websocket handshake, so a 2.1 station and a 2.1 CSMS have to agree on `ocpp2.1` before a single
message moves. That agreement was unproven until 2026-12-26, when it was run by hand; this test is
what keeps it from rotting now that it works.
"""

from __future__ import annotations

import asyncio
import unittest

from ocppconform.cases21 import all_cases21
from ocppconform.cp21 import ChargePoint21Config, ReferenceChargePoint21
from ocppconform.csms21 import Csms21Config, MockCSMS21
from ocppconform.ports import free_port
from ocppconform.runner import SuiteRunner


class External21Test(unittest.TestCase):
    def test_a_21_station_dials_in_and_a_case_runs_against_it(self) -> None:
        async def scenario() -> None:
            port = free_port()
            runner = SuiteRunner(
                csms_config=Csms21Config(),
                cp_config=ChargePoint21Config(identity="CP001"),
                faults=None,
                case_timeout=30.0,
                part6_edition=4,
            )
            runner.csms_class = MockCSMS21
            case = next(c for c in all_cases21() if c.id == "TC_A_01_CS")
            run = asyncio.create_task(
                runner.run_external([case], f"ws://127.0.0.1:{port}/CP001", connect_timeout=20.0)
            )
            # The listener is up before the station dials, which is the order a lab uses.
            for _ in range(40):
                await asyncio.sleep(0.05)
                try:
                    station = ReferenceChargePoint21(ChargePoint21Config(identity="CP001"))
                    await station.connect(f"ws://127.0.0.1:{port}/CP001")
                    await station.boot()
                    break
                except OSError:
                    continue
            else:
                run.cancel()
                self.fail("the 2.1 station never connected to the suite's listener")
            try:
                result = await asyncio.wait_for(run, timeout=40.0)
            finally:
                await station.close()
            self.assertEqual(len(result.cases), 1)
            self.assertEqual(result.cases[0].status, "pass",
                             f"checks that failed: {[c.name for c in result.cases[0].failed_checks]}")

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
