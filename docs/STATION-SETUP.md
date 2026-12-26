# What a case may assume about the station it runs against

A case that runs against the reference station can assume anything: the station is ours, and its
device model is whatever the case's `configure` hook says. A case that runs against a manufacturer's
station, or against a real implementation like EVerest, can assume almost nothing. The first real
station these cases ran against proved the difference: `TC_B_06_CS` asserted that
`OCPPCommCtrlr.OfflineThreshold` is 300, which is what our reference station is configured with and
was written into the case as a precondition. libocpp ships 60, so the case failed a station that
answered correctly.

The rule that follows has two halves, and the difference between them is what the case is about.

## A value the case asserts, the case sets

If a case's verdict depends on a variable having a particular value, the case establishes that
value: `SetVariables`, assert `Accepted`, then read it back with `GetVariables`. That is what a lab
does before it runs the case, and it is what `TC_B_06_CS` now does. It also puts the station's own
value back afterwards, because a pre-certification run must not leave a station configured the way
a test wanted it.

A case can declare the values it needs instead of setting them itself. The `configure` hook names
them, and against an external station the runner asks the station to set them before the case
starts. A station that refuses gets a named skip, not a failure: refusing to be reconfigured is a
statement about the station, and the report should say so rather than call the case red.

## A capability the case needs, the case asks about

If a case needs the station to support something - `SmartChargingCtrlr.SupportsFeature[DynamicProfiles]`,
`BatterySwapCtrlr.Available` - the case asks the station and skips with the answer when the answer
is no. A station that does not implement a feature is not failing the requirement; it is a station
that the requirement does not reach, and the report has to say which of the two happened.

## Where this stands

38 cases in the 2.1 list pin a configured value in their `preconditions`. Eleven of them already
declare those values through `configure`, so the external path asks the station for them. The
remaining twenty-seven are the work: each needs its precondition moved into either a value the case
sets or a capability the case asks about, and each needs a run against a real station to prove the
distinction holds.

Until that is done, a pre-certification report over these cases will contain failures that belong
to us and not to the station. That is the one kind of wrong a report of this sort cannot afford.
