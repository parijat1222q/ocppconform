"""A pack that exists only to prove the loader works.

Its one case is invented: no title, requirement or assertion text from any standard, and an
id no document uses. A fixture that carried real case text would put that text in this
repository, which is the one thing a pack is for avoiding.
"""

from __future__ import annotations

from ocppconform.cases21 import case21
from ocppconform.faults import FaultSpec


@case21(
    id="TC_DEMO_01_CS",
    title="A pack case that only proves packs load",
    purpose="Nothing about a charge point: this case exists so the loader has something to load.",
    block="X",
    assertions=("the pack case ran",),
    # A pack may own faults of its own: the run has to resolve fault names after the packs
    # are loaded, or a pack's fault is "unknown" before it was ever registered.
    fault=FaultSpec(
        name="pack_demo_fault",
        description="A fault that exists only to prove a pack can declare one.",
        expected_case="TC_DEMO_01_CS",
        expected_check="the pack case ran",
        station_switch="available_not_reported",
    ),
)
async def tc_demo_01_cs(ctx) -> None:
    await ctx.cp.boot()
    ctx.check("the pack case ran", True)
