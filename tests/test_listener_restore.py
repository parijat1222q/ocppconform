"""A listener a case took down comes back before the next case runs.

``MockCSMS.close_listener`` without ``release`` keeps the socket and sets a flag, so the port
still accepts and every connection on it is closed at once. A case uses that to make the CSMS
disappear. What it must not do is leave it that way: the station cannot tell a listener that
drops everything from a CSMS that is gone, so every later case ends as "the station went away
and did not come back". Run 52115265334 lost 21 cases to exactly that, all of them after
TC_B_49_CS, and the station's own log shows the reconnect attempts it kept making against a
port that answered nothing.
"""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from ocppconform.csms import MockCSMS


class ListenerRestoreTest(unittest.TestCase):
    def test_a_listener_a_case_took_down_comes_back_up(self) -> None:
        async def run() -> None:
            csms = await MockCSMS().start()
            try:
                primary = csms.listeners[0]
                second = await csms.add_listener()
                await csms.close_listener(primary)
                await csms.close_listener(second)
                self.assertTrue(primary.down and second.down)
                failures = await csms.restore_listeners()
                self.assertEqual(failures, [])
                self.assertFalse(primary.down)
                self.assertFalse(second.down)
            finally:
                await csms.stop()

        asyncio.run(run())

    def test_a_released_listener_is_bound_again_on_the_same_port(self) -> None:
        async def run() -> None:
            csms = await MockCSMS().start()
            try:
                second = await csms.add_listener()
                port = second.port
                await csms.close_listener(second, release=True)
                self.assertIsNone(second.server)
                failures = await csms.restore_listeners()
                self.assertEqual(failures, [])
                self.assertIsNotNone(second.server)
                self.assertEqual(second.port, port)
            finally:
                await csms.stop()

        asyncio.run(run())

    def test_a_listener_that_will_not_come_back_is_named(self) -> None:
        async def run() -> None:
            csms = await MockCSMS().start()
            try:
                second = await csms.add_listener()
                port = second.port
                await csms.close_listener(second, release=True)
                with mock.patch.object(
                    MockCSMS, "reopen_listener", side_effect=OSError("address already in use")
                ):
                    failures = await csms.restore_listeners()
                self.assertEqual(len(failures), 1)
                self.assertIn(str(port), failures[0])
                self.assertIn("address already in use", failures[0])
            finally:
                await csms.stop()

        asyncio.run(run())

    def test_a_legacy_listener_is_left_to_the_case_that_opened_it(self) -> None:
        async def run() -> None:
            csms = await MockCSMS().start()
            try:
                legacy = await csms.add_listener(legacy_protocols=True)
                self.assertTrue(legacy.legacy)
                await csms.close_listener(legacy)
                failures = await csms.restore_listeners()
                self.assertEqual(failures, [])
                self.assertTrue(legacy.down)
            finally:
                await csms.stop()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
