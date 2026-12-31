"""The two paths a clean close takes, forced rather than waited for.

TC_R_100_CS reproduced a clean close (code 1000) during a case's call about one
concurrency-4 batch in three, and the fix touched two error paths that a green run
almost never reaches: the station queues the frame on its outbox, and the CSMS
re-resolves the call to the session that replaced the closed one.

A green batch proves the race did not fire, not that either path works. It did not
catch a NameError in the CSMS path that sat there for two commits. These tests force
the paths: they fail if the helper is missing, if the re-resolve is skipped, if the
frame is not queued, and if a retry that also fails swallows its error.
"""

from __future__ import annotations

import asyncio
import unittest

from ocppconform import cp as cp_mod
from ocppconform import csms as csms_mod
from ocppconform import rpc, ws
from ocppconform.outbox import Outbox


class _StubPeer:
    """A peer whose call raises what it was told to raise, or answers what it was given."""

    def __init__(self, *, exc: BaseException | None = None, response: dict | None = None, close_code: int | None = None):
        self.closed = asyncio.Event()
        self.close_code = close_code
        self.exc = exc
        self.response = response if response is not None else {}
        self.calls: list[str] = []

    async def call(self, action, payload=None, *, timeout=None):
        self.calls.append(action)
        if self.exc is not None:
            raise self.exc
        return self.response


class _StubSession:
    def __init__(self, peer: _StubPeer) -> None:
        self.peer = peer

    async def call(self, action, payload=None, *, timeout=None):
        return await self.peer.call(action, payload, timeout=timeout)


def _bare_csms(old: _StubSession, new: _StubSession) -> csms_mod.MockCSMS:
    """A MockCSMS with just the state MockCSMS.call reads, so no socket is involved."""
    csms = object.__new__(csms_mod.MockCSMS)
    csms.session = old
    csms.sessions = [old, new]
    return csms


class CsmsCleanCloseRetryTest(unittest.TestCase):
    """MockCSMS.call re-resolves once when the session it used closed cleanly."""

    def test_a_clean_close_resolves_to_the_replacement_session(self) -> None:
        old_peer = _StubPeer(exc=ws.ConnectionClosed(1000), close_code=1000)
        new_peer = _StubPeer(response={"getVariableResult": [{"attributeStatus": "Accepted"}]})
        csms = _bare_csms(_StubSession(old_peer), _StubSession(new_peer))

        result = asyncio.run(csms.call("GetVariables", {"getVariableData": []}))

        self.assertEqual(old_peer.calls, ["GetVariables"], "the closed session was never tried")
        self.assertEqual(new_peer.calls, ["GetVariables"], "the call was not re-sent on the replacement")
        self.assertEqual(result, {"getVariableResult": [{"attributeStatus": "Accepted"}]})

    def test_a_clean_close_on_an_in_flight_call_is_retried_too(self) -> None:
        # The peer fails pending futures with an RpcError; the close code is what says it was clean.
        old_peer = _StubPeer(exc=rpc.RpcError("websocket closed (code=1000, reason='')"), close_code=1000)
        new_peer = _StubPeer(response={"status": "Accepted"})
        csms = _bare_csms(_StubSession(old_peer), _StubSession(new_peer))

        result = asyncio.run(csms.call("GetDERControl", {"requestId": 1}))

        self.assertEqual(new_peer.calls, ["GetDERControl"])
        self.assertEqual(result, {"status": "Accepted"})

    def test_an_unclean_close_still_raises(self) -> None:
        old_peer = _StubPeer(exc=ws.ConnectionClosed(1006), close_code=1006)
        new_peer = _StubPeer(response={"status": "Accepted"})
        csms = _bare_csms(_StubSession(old_peer), _StubSession(new_peer))

        with self.assertRaises(ws.ConnectionClosed):
            asyncio.run(csms.call("GetDERControl", {"requestId": 1}))
        self.assertEqual(new_peer.calls, [], "an unclean close must not be retried")

    def test_a_retry_that_also_fails_surfaces_its_error(self) -> None:
        old_peer = _StubPeer(exc=ws.ConnectionClosed(1000), close_code=1000)
        new_peer = _StubPeer(exc=ws.ConnectionClosed(1000), close_code=1000)
        csms = _bare_csms(_StubSession(old_peer), _StubSession(new_peer))

        with self.assertRaises(ws.ConnectionClosed):
            asyncio.run(csms.call("GetDERControl", {"requestId": 1}))
        self.assertEqual(len(new_peer.calls), 1, "the re-resolve is one attempt, not a loop")

    def test_no_replacement_session_raises_rather_than_hanging(self) -> None:
        old_peer = _StubPeer(exc=ws.ConnectionClosed(1000), close_code=1000)
        csms = object.__new__(csms_mod.MockCSMS)
        csms.session = _StubSession(old_peer)
        csms.sessions = [csms.session]

        with self.assertRaises(ws.ConnectionClosed):
            asyncio.run(csms.call("GetDERControl", {"requestId": 1}))


class _NoFaults:
    """Every switch off, and a payload that passes through unchanged."""

    def on(self, name: str) -> bool:
        return False

    def mutate(self, action: str, payload: dict) -> dict:
        return payload


def _bare_station(peer: _StubPeer) -> cp_mod.ReferenceChargePoint:
    """A station with just the state cp._call reads."""
    station = object.__new__(cp_mod.ReferenceChargePoint)
    station.peer = peer
    station._online = asyncio.Event()
    station._online.set()
    station.outbox = Outbox()
    station.errors = []
    station.messages_before_registration = []
    station.registration_status = "Accepted"
    station.faults = _NoFaults()
    return station


class StationCleanCloseQueueTest(unittest.TestCase):
    """cp._call queues a frame whose send hit a clean close, and only a clean one."""

    def test_a_clean_close_queues_the_frame(self) -> None:
        peer = _StubPeer(exc=ws.ConnectionClosed(1000), close_code=1000)
        station = _bare_station(peer)

        result = asyncio.run(station._call("BootNotification", {"reason": "RemoteReset"}))

        self.assertEqual(result, {})
        self.assertEqual(len(station.outbox), 1, "the frame was neither sent nor queued")
        self.assertEqual(station.outbox.peek().action, "BootNotification")

    def test_an_in_flight_call_whose_peer_closed_cleanly_is_queued(self) -> None:
        peer = _StubPeer(exc=rpc.RpcError("websocket closed (code=1000, reason='')"), close_code=1000)
        station = _bare_station(peer)

        result = asyncio.run(station._call("BootNotification", {"reason": "RemoteReset"}))

        self.assertEqual(result, {})
        self.assertEqual(len(station.outbox), 1)

    def test_an_unclean_close_still_raises_and_queues_nothing(self) -> None:
        peer = _StubPeer(exc=ws.ConnectionClosed(1006), close_code=1006)
        station = _bare_station(peer)

        with self.assertRaises(ws.ConnectionClosed):
            asyncio.run(station._call("BootNotification", {"reason": "RemoteReset"}))
        self.assertEqual(len(station.outbox), 0, "an unclean close must not be queued away")


if __name__ == "__main__":
    unittest.main()
