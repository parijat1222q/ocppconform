"""The second network profile slot is established, not assumed.

Part 6 gates every migrate-to-a-new-profile case on "At least two configuration slots for
networkConnectionProfiles must be supported", and tells the test system to check
ActiveNetworkProfile and avoid the active slot. Slot 20 is this suite's own reserved slot, and
the four cases used to write it unconditionally. A station with one slot answers Rejected, and
the case then failed on a prerequisite it never had - EVerest does exactly that: it refuses a
profile in a slot that is not already in NetworkConfigurationPriority, and refuses a priority
that names a slot with no profile, so a second profile cannot be installed at all.

Rejected is a skip that names the prerequisite. It is not the fault answer: the faults for
these cases are "accepts but does not migrate", "does not fall back", "validates with the old
root" and "stops retrying", none of which refuse the profile.
"""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace

from ocppconform.case import CaseSkipped
from ocppconform.netprofile import RESERVED_SLOT, require_second_slot


class _Ctx:
    def __init__(self, status: str | None, url: str | None = "ws://127.0.0.1:9101") -> None:
        self.status = status
        self.sent: list[tuple[str, dict]] = []
        self.csms = SimpleNamespace(
            session=SimpleNamespace(url=url, identity="CP001") if url else None,
            url=None,
        )
        self.cp = SimpleNamespace(cfg=SimpleNamespace(identity="CP001", security_profile=1))

    async def send(self, action: str, payload: dict) -> dict:
        self.sent.append((action, payload))
        return {"status": self.status}

    def skip(self, reason: str) -> None:
        raise CaseSkipped(reason)


class SecondSlotTest(unittest.TestCase):
    def test_an_accepted_profile_returns_the_reserved_slot(self) -> None:
        async def run() -> None:
            ctx = _Ctx("Accepted")
            slot = await require_second_slot(ctx, "TC_B_45_CS")
            self.assertEqual(slot, RESERVED_SLOT)
            action, payload = ctx.sent[0]
            self.assertEqual(action, "SetNetworkProfile")
            self.assertEqual(payload["configurationSlot"], RESERVED_SLOT)
            self.assertEqual(payload["connectionData"]["ocppCsmsUrl"], "ws://127.0.0.1:9101/CP001")

        asyncio.run(run())

    def test_a_rejected_profile_skips_naming_the_part_6_prerequisite(self) -> None:
        async def run() -> None:
            ctx = _Ctx("Rejected")
            with self.assertRaises(CaseSkipped) as raised:
                await require_second_slot(ctx, "TC_B_47_CS")
            reason = str(raised.exception)
            self.assertIn("TC_B_47_CS", reason)
            self.assertIn("at least two configuration slots", reason)
            self.assertIn("'Rejected'", reason)

        asyncio.run(run())

    def test_the_security_profile_the_case_asks_for_is_the_one_written(self) -> None:
        async def run() -> None:
            ctx = _Ctx("Accepted")
            await require_second_slot(ctx, "TC_B_47_CS", security_profile=2)
            self.assertEqual(ctx.sent[0][1]["connectionData"]["securityProfile"], 2)

        asyncio.run(run())

    def test_a_csms_with_no_url_of_its_own_skips_rather_than_writing_nothing(self) -> None:
        async def run() -> None:
            ctx = _Ctx("Accepted", url=None)
            with self.assertRaises(CaseSkipped) as raised:
                await require_second_slot(ctx, "TC_B_49_CS")
            self.assertIn("reports no URL", str(raised.exception))
            self.assertEqual(ctx.sent, [])

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
