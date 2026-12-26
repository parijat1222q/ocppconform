import asyncio, unittest
from ocppconform.case import CaseSkipped
from ocppconform.cases import _common as common


class FakeCtx:
    def __init__(self, result):
        self.result = result
        self.sent = []

    async def send(self, action, payload):
        self.sent.append((action, payload))
        return {"getVariableResult": [self.result]}


class RequireCapabilityTest(unittest.TestCase):
    def test_supported_returns_the_value(self):
        ctx = FakeCtx({"attributeStatus": "Accepted", "attributeValue": "true"})
        self.assertEqual("true", asyncio.run(common.require_capability(ctx, "SmartChargingCtrlr", "SupportsFeature", "DynamicProfiles")))

    def test_false_skips_with_the_stations_own_answer(self):
        ctx = FakeCtx({"attributeStatus": "Accepted", "attributeValue": "false"})
        with self.assertRaises(CaseSkipped) as raised:
            asyncio.run(common.require_capability(ctx, "SmartChargingCtrlr", "SupportsFeature", "DynamicProfiles"))
        self.assertIn("does not support SmartChargingCtrlr.SupportsFeature[DynamicProfiles]", str(raised.exception))
        self.assertIn("value='false'", str(raised.exception))

    def test_not_implemented_skips(self):
        ctx = FakeCtx({"attributeStatus": "NotSupported", "attributeValue": None})
        with self.assertRaises(CaseSkipped):
            asyncio.run(common.require_capability(ctx, "BatterySwapCtrlr", "Available"))
