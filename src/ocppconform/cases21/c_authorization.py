"""OCPP 2.1 block C - Authorization (charge-point side), first cases.

The local start and stop cases: the station sends the token it was given, the CSMS
answers with a status, and nothing but an accepted token may start a transaction. A
different token must not stop one either.

Each case owns its own fault name, and the fault points at the station switch it
reads, so the same station defect can be the subject of a 2.0.1 case and a 2.1 case
without either one borrowing the other's name.
"""

from __future__ import annotations

from dataclasses import replace

from ..authstore import AuthEntry
from ..cases import _common as common
from ..case import CaseAborted, CaseContext
from ..faults import FaultSpec, register
from . import case21
from ._schema_checks import check_station_payloads

BLOCK = "C"

INVALID_TOKEN = "BAD00000000001"
BLOCKED_TOKEN = "BAD00000000002"
EXPIRED_TOKEN = "BAD00000000003"
OTHER_TOKEN = "04A1B2C3D4E5F7"


#: The requirement each helper-built case cites in the OCA 2.1 Part 6 document. The helpers build
#: a family of cases from one call, so the citation cannot be a literal in the helper: it is looked
#: up by case id here. A case missing from this table keeps the helper's original citation.
_DOC_REQUIREMENTS = {
    "TC_C_22_CS": "C13.FR.02",
    "TC_C_23_CS": "C13.FR.02",
    "TC_C_24_CS": "C13.FR.02",
    "TC_C_27_CS": "C14.FR.02",
    "TC_C_28_CS": "C14.FR.03",
    "TC_C_29_CS": "C14.FR.03",
    "TC_C_30_CS": "C14.FR.03",
    "TC_C_31_CS": "C14.FR.03",
    "TC_C_58_CS": "C14.FR.03",
    "TC_C_106_CS": "C18.FR.01, C18.FR.02, C18.FR.03, C18.FR.06",
    "TC_C_107_CS": "C18.FR.01, C18.FR.02, C18.FR.04, C18.FR.05, C18.FR.06",
    "TC_C_129_CS": "C25.FR.01, C25.FR.03, C25.FR.06, C25.FR.58",
    "TC_C_130_CS": "C25.FR.01, C25.FR.03, C25.FR.05",
}


def _tokens(ctx: CaseContext, since: int = 0) -> list[dict]:
    return [((frame.payload or {}).get("idToken") or {}) for frame in ctx.cp_calls("Authorize")][since:]


def _started(ctx: CaseContext) -> bool:
    return any(p.get("eventType") == "Started" for p in ctx.payloads("TransactionEvent"))


async def _cable_in(ctx: CaseContext) -> None:
    """The EV is connected and nothing has started: the state these cases begin in."""
    await common.booted(ctx)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()


async def _refused_token(ctx: CaseContext, label: str, token: str, status: str) -> None:
    await _cable_in(ctx)
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": status}})
    seen = len(ctx.cp_calls("Authorize"))
    await ctx.cp.present_token(token)
    await ctx.wait_until(lambda: len(ctx.cp_calls("Authorize")) > seen, timeout=common.ABSENCE_WINDOW)
    sent = _tokens(ctx, seen)
    ctx.check(
        f"{label}: the station asks the CSMS about the token it was given",
        any(t.get("idToken") == token for t in sent),
        f"tokens {[t.get('idToken') for t in sent]}",
        fr="Part 6 TC_C_02_CS, step 1 tool validation (the AuthorizeRequest carries the configured "
        "invalid idToken and its type); C_05, C_06 and C_07 validate the same request with their own "
        "configured token",
    )
    # "No transaction starts" is read over its own window: a station that starts one at 0.6s
    # would be invisible to a check read at the moment the Authorize answer arrived.
    not_started = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    ctx.check(
        f"{label}: no transaction starts",
        not_started,
        "a TransactionEvent Started was sent",
        fr="Part 6 TC_C_02_CS, main scenario note (the Charging Station SHALL NOT send a "
        "TransactionEventRequest after the AuthorizeRequest of step 1); C_05, C_06 and C_07 assert "
        "the same with their own refusal status",
    )


# The deviation that proves the window in TC_C_04_CS: a different token ends the transaction, but
# 0.6s later. The case's own fault ends it at once.
register(
    FaultSpec(
        name="stops_on_other_token_late",
        description="Ends the transaction 0.6s after a different token is presented.",
        expected_case="TC_C_04_CS",
        expected_check="the station does not end the transaction",
        protocol="2.1",
    )
)


@case21(
    id="TC_C_04_CS",
    block=BLOCK,
    title="Local Stop Transaction - Different idToken",
    purpose="A different, accepted token does not stop a running transaction.",
    requirements="C01.FR.02, C01.FR.03",
    preconditions="a transaction is running and the other token is not the one that started it",
    assertions=(
        "the station does not end the transaction",
        "the transaction keeps its id",
    ),
    fault=FaultSpec(
        name="stops_on_other_token",
        description="Ends a running transaction when a different token is presented.",
        expected_case="TC_C_04_CS",
        expected_check="the station does not end the transaction",
        station_switch="stop_on_any_token",
    ),
)
async def tc_c_04_cs(ctx: CaseContext) -> None:
    await common.energy_transfer_started(ctx)
    before = ctx.payloads("TransactionEvent")
    transaction_id = (before[-1].get("transactionInfo") or {}).get("transactionId") if before else None
    # The other token is valid; it simply did not start this transaction.
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_token(OTHER_TOKEN)
    # Read over a window rather than at the moment the token was presented: a station that ends
    # the transaction a moment later is exactly the deviation this case is for.
    not_ended = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Ended"
    )
    events = ctx.payloads("TransactionEvent")
    ctx.check(
        "the station does not end the transaction",
        not_ended,
        "a TransactionEvent Ended was sent",
        fr="Part 6 TC_C_04_CS, post-scenario validation (the Charging Station has not sent a "
        "TransactionEventRequest with eventType Ended)",
    )
    ongoing = [p for p in events if p.get("eventType") in ("Started", "Updated")]
    last_id = ((ongoing[-1].get("transactionInfo") or {}).get("transactionId")) if ongoing else None
    ctx.check_equal(
        "the transaction keeps its id",
        last_id,
        transaction_id,
        fr="Part 6 TC_C_04_CS, main scenario note (a different idToken does not start a transaction "
        "of its own, so the one running keeps its id)",
    )
    check_station_payloads(ctx, "tc_c_04_cs")


# The deviation that proves the window in _refused_token: the CSMS refuses the token and the
# station starts a transaction anyway, 0.6s later. The case's own fault starts it at once.
register(
    FaultSpec(
        name="starts_on_refused_token_late",
        description="Starts a transaction 0.6s after the CSMS refused the token.",
        expected_case="TC_C_02_CS",
        expected_check="no transaction starts",
        protocol="2.1",
    )
)


@case21(
    id="TC_C_02_CS",
    block=BLOCK,
    title="Local start transaction - Authorization Invalid/Unknown",
    purpose="An unknown token is authorized at the CSMS and no transaction starts.",
    requirements="C01.FR.02 OR C06.FR.02",
    preconditions="the station has no cable lock and authorization is enabled",
    assertions=(
        "the station asks the CSMS about the token it was given",
        "no transaction starts",
    ),
    fault=FaultSpec(
        name="starts_on_invalid_token",
        description="Starts a transaction although the CSMS answered Invalid.",
        expected_case="TC_C_02_CS",
        expected_check="no transaction starts",
        station_switch="authorize_accepts_invalid",
    ),
)
async def tc_c_02_cs(ctx: CaseContext) -> None:
    await _refused_token(ctx, "C02", INVALID_TOKEN, "Invalid")
    check_station_payloads(ctx, "tc_c_02_cs")


@case21(
    id="TC_C_06_CS",
    block=BLOCK,
    title="Local start transaction - Authorization Blocked",
    purpose="A blocked token is authorized at the CSMS and no transaction starts.",
    requirements="C01.FR.02",
    preconditions="the station has no cable lock and authorization is enabled",
    assertions=(
        "the station asks the CSMS about the token it was given",
        "no transaction starts",
    ),
    fault=FaultSpec(
        name="starts_on_blocked_token",
        description="Starts a transaction although the CSMS answered Blocked.",
        expected_case="TC_C_06_CS",
        expected_check="no transaction starts",
        station_switch="authorize_accepts_blocked",
    ),
)
async def tc_c_06_cs(ctx: CaseContext) -> None:
    await _refused_token(ctx, "C06", BLOCKED_TOKEN, "Blocked")
    check_station_payloads(ctx, "tc_c_06_cs")


@case21(
    id="TC_C_07_CS",
    block=BLOCK,
    title="Local start transaction - Authorization Expired",
    purpose="An expired token is authorized at the CSMS and no transaction starts.",
    requirements="C01.FR.02",
    preconditions="the station has no cable lock and authorization is enabled",
    assertions=(
        "the station asks the CSMS about the token it was given",
        "no transaction starts",
    ),
    fault=FaultSpec(
        name="starts_on_expired_token",
        description="Starts a transaction although the CSMS answered Expired.",
        expected_case="TC_C_07_CS",
        expected_check="no transaction starts",
        station_switch="authorize_accepts_expired",
    ),
)
async def tc_c_07_cs(ctx: CaseContext) -> None:
    await _refused_token(ctx, "C07", EXPIRED_TOKEN, "Expired")
    check_station_payloads(ctx, "tc_c_07_cs")


@case21(
    id="TC_C_05_CS",
    block=BLOCK,
    title="Local start transaction - Authorization invalid - Cable lock",
    purpose="A station that authorizes before the cable is locked still starts nothing on an invalid token.",
    requirements="C01.FR.02 OR C06.FR.02",
    preconditions="the station authorizes before the cable is locked",
    assertions=(
        "the station asks the CSMS about the token before any transaction starts",
        "no transaction starts",
    ),
    fault=FaultSpec(
        name="starts_on_invalid_token_with_cable_lock",
        description="Starts a transaction although the CSMS answered Invalid.",
        expected_case="TC_C_05_CS",
        expected_check="no transaction starts",
        station_switch="authorize_accepts_invalid",
    ),
    notes="The reference station has no cable lock, so the ordering the lock would "
          "enforce is not modelled; what is checked is the authorization itself.",
)
async def tc_c_05_cs(ctx: CaseContext) -> None:
    await _refused_token(ctx, "C05", INVALID_TOKEN, "Invalid")
    check_station_payloads(ctx, "tc_c_05_cs")


CACHED_TOKEN = "04A1B2C3D4E5F6"


#: Errata 2026-11 section 6.2.13 (pages 119-161) adds AuthCtrlr.AuthorizeRemoteStart = true to
#: nineteen C cases, so that a case run with a remote RequestStartTransaction does not skip the
#: authorization step. It is set in every configuration state these cases use, because the
#: errata names the cases rather than the state they happen to share.
AUTHORIZE_REMOTE_START = ("AuthCtrlr", "AuthorizeRemoteStart")


def _cache_config(config):
    """A station that pre-authorizes from its cache, which is what these cases need."""
    variables = dict(config.variables)
    variables[AUTHORIZE_REMOTE_START] = "true"
    variables[("AuthCtrlr", "LocalPreAuthorize")] = "true"
    variables[("AuthCacheCtrlr", "Enabled")] = "true"
    return replace(config, variables=variables)


async def _prime_cache(ctx: CaseContext, token: str, status: str) -> None:
    """Put a token in a station's cache the way a CSMS can: answer it once.

    A CSMS cannot write a station's cache. What it can do is what fills that cache in normal
    operation - the station asks Authorize, the CSMS answers with an idTokenInfo, and the
    station keeps that answer while AuthCacheCtrlr.Enabled is true. So the entry is primed by
    presenting the token once and ending the session that started.

    The expectation is the idTokenInfo the CSMS answered with, which is the CSMS's own record;
    the observation is whether a later presentation asks again. Nothing here reads the cache.

    This is the 2.0.1 priming (cases/c_authorization.py::_prime_cache) carried over for the 2.1
    cases, and each of the three steps marked below is here because a case failed without it.
    """
    cache_variables = (("AuthCacheCtrlr", "Enabled"), ("AuthCtrlr", "LocalPreAuthorize"))
    # 1. Read the two cache variables before changing them, so they can be put back: the
    #    priming needs LocalPreAuthorize true to fill the cache, and a case that is about it
    #    being false would otherwise be testing a station the priming reconfigured.
    previous_values = {}
    for component, variable in cache_variables:
        result = await common.get_variable(ctx, component, variable)
        if result.get("attributeStatus") == "Accepted" and result.get("attributeValue") is not None:
            previous_values[(component, variable)] = result["attributeValue"]
    results = await common.set_variables(
        ctx, [("AuthCacheCtrlr", "Enabled", "true"), ("AuthCtrlr", "LocalPreAuthorize", "true")]
    )
    refused = [
        result
        for result in results
        if (result or {}).get("attributeStatus") not in ("Accepted", "RebootRequired")
    ]
    if refused:
        ctx.fail(
            "IdTokenCached: the station takes the cache configuration this case needs",
            f"the station refused {refused}",
        )
        raise CaseAborted("the station refused the cache configuration")
    info: dict = {"status": status}
    # 2. Both answers carry the same idTokenInfo: the station caches from the TransactionEvent
    #    response as well as the Authorize one, so an answer with no idTokenInfo in it would
    #    leave the entry decided by whichever arrived last.
    session = ctx.csms._session()
    previous_authorize = session.defaults.get("Authorize")
    previous_transaction = session.defaults.get("TransactionEvent")
    ctx.csms.set_default("Authorize", {"idTokenInfo": info})
    ctx.csms.set_default("TransactionEvent", {"idTokenInfo": info})
    transactions = len(ctx.cp_calls("TransactionEvent"))
    await ctx.cp.present_token(token)
    await ctx.settle(0.3)
    if len(ctx.cp_calls("TransactionEvent")) > transactions:
        # The priming started a session: end it, and leave the connector where the case found
        # it. Only when it did start one - an unplug that arrives after the case has started
        # its own transaction ends the case's.
        await ctx.cp.unplug()
        await ctx.wait_until(
            lambda: (ctx.cp.connector_states().get((ctx.cp.cfg.evse_id, ctx.cp.cfg.connector_id)) or "")
            != "Occupied",
            timeout=5.0,
        )
    await ctx.settle(0.8)
    # 3. The Authorize answer is taken back, and the TransactionEvent one is kept for this token
    #    only. A restore that landed while the station was still acting on the answer left it
    #    with the wrong entry, and the suite's fallback answer to a TransactionEvent carries no
    #    idTokenInfo worth caching - so a later presentation of a primed token would be answered
    #    by it and the entry replaced. A case that changes this token's status sets its own
    #    answer, which replaces this one.
    if previous_authorize is None:
        session.defaults.pop("Authorize", None)
        ctx.csms.global_defaults.pop("Authorize", None)
    else:
        ctx.csms.set_default("Authorize", previous_authorize)

    async def primed_transaction_answer(call):
        presented = (call.payload or {}).get("idToken") or {}
        if presented.get("idToken") == token:
            return {"idTokenInfo": info}
        if previous_transaction is not None:
            if callable(previous_transaction):
                return await previous_transaction(call)
            return previous_transaction
        return session._policy(call)

    ctx.csms.set_default("TransactionEvent", primed_transaction_answer)
    if previous_values:
        await common.set_variables(
            ctx,
            [
                (component, variable, previous_values[(component, variable)])
                for component, variable in cache_variables
                if (component, variable) in previous_values
            ],
        )
    await ctx.settle(0.2)


async def _seed_cache(ctx: CaseContext, token: str, status: str) -> int:
    """Authorize once so the station stores the answer, and return how many asks it made."""
    if getattr(ctx.cp, "external", False):
        await _prime_cache(ctx, token, status)
        return len(ctx.cp_calls("Authorize"))
    await _cable_in(ctx)
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": status}})
    await ctx.cp.present_token(token)
    await ctx.settle(0.3)
    return len(ctx.cp_calls("Authorize"))


@case21(
    id="TC_C_08_CS",
    block=BLOCK,
    title="Authorization through authorization cache - Accepted",
    purpose="A token the cache holds as accepted starts the charge without asking the CSMS again.",
    requirements="C12.FR.02, C12.FR.04",
    preconditions="the station has an authorization cache and pre-authorizes from it",
    assertions=(
        "the token is in the cache after the first authorization",
        "the second presentation starts the charge without another Authorize",
        "energy transfer is started",
    ),
    fault=FaultSpec(
        name="cache_not_used_for_accepted",
        description="Asks the CSMS again although its cache holds the token as accepted.",
        expected_case="TC_C_08_CS",
        expected_check="the second presentation starts the charge without another Authorize",
        station_switch="cache_ignored",
    ),
    configure=_cache_config,
)
async def tc_c_08_cs(ctx: CaseContext) -> None:
    asked = await _seed_cache(ctx, CACHED_TOKEN, "Accepted")
    if getattr(ctx.cp, "external", False):
        # The contents of the cache are not visible to a CSMS, and this check only restates the
        # setup: the station was answered Accepted for this token, which is what puts it there.
        # Its consequence is the next check - the second presentation does not ask again - so the
        # check is dropped rather than replaced with a weaker one, and the note says which.
        ctx.note(
            "the token is in the cache after the first authorization: the cache contents are not "
            "visible to a CSMS; what it can see is that it answered Accepted for this token, and "
            "the next check is the consequence of the entry being there"
        )
    else:
        ctx.check(
            "the token is in the cache after the first authorization",
            CACHED_TOKEN in ctx.cp.auth.cache.entries,
            f"cache {list(ctx.cp.auth.cache.entries)}",
            fr="Part 6 TC_C_08_CS, Memory State (IdTokenCached for the configured valid IdToken) with "
            "the Authorized (Cached idToken) reusable state",
        )
    await ctx.cp.present_token(CACHED_TOKEN)
    await ctx.settle(0.3)
    ctx.check(
        "the second presentation starts the charge without another Authorize",
        len(ctx.cp_calls("Authorize")) == asked,
        f"{len(ctx.cp_calls('Authorize')) - asked} extra AuthorizeRequest(s)",
        fr="Part 6 TC_C_08_CS, step 1 (Execute Reusable State Authorized (Cached idToken): the cache "
        "answers, so no AuthorizeRequest is sent)",
    )
    ctx.check(
        "energy transfer is started",
        _started(ctx),
        "no TransactionEvent Started",
        fr="Part 6 TC_C_08_CS, step 3 with the post-scenario validation (Energy transfer is started)",
    )
    check_station_payloads(ctx, "tc_c_08_cs")


@case21(
    id="TC_C_12_CS",
    block=BLOCK,
    title="Authorization through authorization cache - Invalid & Accepted",
    purpose="A cache entry the station holds as invalid does not decide the token: the station asks "
            "the CSMS, and an accepted answer starts the charge.",
    requirements="C10.FR.03, C12.FR.05",
    preconditions="the station has an authorization cache, pre-authorizes from it, and the cached "
                  "entry is out of date",
    assertions=(
        "the station asks the CSMS again when its cache holds the token as invalid",
        "energy transfer is started",
    ),
    fault=FaultSpec(
        name="cache_refusal_skips_authorize",
        description="Refuses the token on the cached invalid entry instead of asking the CSMS, which "
                    "would have accepted it.",
        expected_case="TC_C_12_CS",
        expected_check="the station asks the CSMS again when its cache holds the token as invalid",
        station_switch="cache_skips_authorize_for_invalid",
    ),
    configure=_cache_config,
)
async def tc_c_12_cs(ctx: CaseContext) -> None:
    asked = await _seed_cache(ctx, CACHED_TOKEN, "Invalid")
    # The entry is now out of date: the CSMS accepts this token.
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_token(CACHED_TOKEN)
    await ctx.settle(0.4)
    ctx.check(
        "the station asks the CSMS again when its cache holds the token as invalid",
        len(ctx.cp_calls("Authorize")) > asked,
        "the station decided on the cached invalid entry",
        fr="Part 6 TC_C_12_CS, step 1 note (the cache holds the token as invalid, the CSMS answers "
        "Accepted, so the station has to ask rather than decide on the stale entry)",
    )
    ctx.check(
        "energy transfer is started",
        _started(ctx),
        "no TransactionEvent Started",
        fr="Part 6 TC_C_12_CS, step 3 with the post-scenario validation (Energy transfer is started)",
    )
    check_station_payloads(ctx, "tc_c_12_cs")


def _offline_config(stop_on_invalid: bool, max_energy: int):
    """The station of these cases: a cache it trusts offline, and the invalid-token settings."""
    def configure(config):
        variables = dict(config.variables)
        variables[AUTHORIZE_REMOTE_START] = "true"
        variables[("AuthCacheCtrlr", "Enabled")] = "true"
        variables[("AuthCtrlr", "LocalPreAuthorize")] = "true"
        variables[("AuthCtrlr", "LocalAuthorizeOffline")] = "true"
        variables[("AuthCtrlr", "OfflineTxForUnknownIdEnabled")] = "true"
        variables[("TxCtrlr", "StopTxOnInvalidId")] = "true" if stop_on_invalid else "false"
        variables[("TxCtrlr", "MaxEnergyOnInvalidId")] = str(max_energy)
        variables[("OCPPCommCtrlr", "RetryBackOffWaitMinimum")] = "1"
        variables[("OCPPCommCtrlr", "OfflineThreshold")] = "60"
        variables[("OCPPCommCtrlr", "RetryBackOffRandomRange")] = "0"
        return replace(config, variables=variables)
    return configure


async def _seed_cache_memory(ctx: CaseContext, token: str, status: str) -> None:
    """Memory state IdTokenCached: the token is in the station's cache.

    Against the suite's own station that is a write to its cache. A CSMS cannot write a
    station's cache, so against a station over the wire it is primed by answering the token
    once - the same thing that fills a real cache.
    """
    if getattr(ctx.cp, "external", False):
        await _prime_cache(ctx, token, status)
        return
    ctx.cp.auth.cache.enabled = True
    ctx.cp.auth.cache.store(AuthEntry(id_token=token, status=status))


async def _offline_invalid_case(
    ctx: CaseContext, *, stop_on_invalid: bool, label: str, suspend: bool = True
) -> None:
    """The charge runs offline, and on reconnect the CSMS calls its token invalid."""
    if not suspend and not stop_on_invalid:
        # Part 6 Edition 4 (TC_C_15_CS, step 3) forbids SuspendedEVSE when MaxEnergyOnInvalidId is
        # set, where Edition 3 required it. One station cannot do both, so the edition is a station
        # setting; this case validates Edition 4's behaviour.
        ctx.cp.cfg = replace(ctx.cp.cfg, suspend_on_invalid_id=False)
    await common.booted(ctx)
    await _seed_cache_memory(ctx, ctx.cp.cfg.valid_id_token, "Accepted")
    listener = ctx.csms.listeners[0]
    before = ctx.csms.connection_count
    await ctx.csms.go_away(listener)
    await ctx.settle(0.2)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.cp.start_energy_transfer()
    await ctx.settle(0.3)
    ctx.csms.set_default("TransactionEvent", {"idTokenInfo": {"status": "Invalid"}})
    seen = len(ctx.payloads("TransactionEvent"))
    await ctx.csms.come_back(listener)
    try:
        await ctx.csms.wait_for_cp(timeout=10.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    await ctx.settle(1.5)
    events = [payload for payload in ctx.payloads("TransactionEvent")]
    offline_events = [event for event in events if event.get("offline") is True]
    # The helper's check, so the helper carries the citation: the offline flag on queued
    # TransactionEventRequests is what the C_15-C_18 tables validate, and attributing it to whichever
    # case decorator sits above it is how C_21 was once credited with C_22's work. The comment sits
    # above the call rather than inside its arguments, where the citation scan could not see it.
    ctx.check(
        f"{label}: the queued events are marked offline",
        bool(offline_events),
        f"events={[(e.get('triggerReason'), e.get('offline')) for e in events]}",
        fr="Part 6 TC_C_18_CS, step 3 tool validation (the queued TransactionEventRequests carry "
        "offline true); the same offline flag is what C_15/C_16/C_17 assert",
    )
    if stop_on_invalid:
        deauthorized = [event for event in events if event.get("triggerReason") == "Deauthorized"]
        ctx.check(
            f"{label}: the transaction is deauthorized",
            bool(deauthorized),
            f"triggerReasons={[e.get('triggerReason') for e in events]}",
            fr="Part 6 TC_C_18_CS, step 5 tool validation (a TransactionEventRequest with "
            "triggerReason Deauthorized once the CSMS calls the token invalid)",
        )
    elif suspend:
        suspended = [
            event
            for event in events
            if (event.get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        ]
        ctx.check(
            f"{label}: the transaction is suspended instead of ended",
            bool(suspended) and ctx.cp.transaction is not None,
            f"chargingStates={[(e.get('transactionInfo') or {}).get('chargingState') for e in events]}",
            fr="Part 6 TC_C_17_CS, step 2 tool validation (a TransactionEventRequest with "
            "transactionInfo.chargingState SuspendedEVSE: with no energy limit the flow stops)",
        )
    else:
        # C_15 differs from C_17 and the tables say so: with MaxEnergyOnInvalidId set the station
        # keeps the transaction and limits the energy, so step 3 expects no Deauthorized and no
        # SuspendedEVSE. A check that demanded a suspension here asserted the opposite of its own
        # table and would have failed a conformant station.
        #
        # Both absences are read over a window: a station that deauthorizes or suspends a moment
        # after the reconnect is the deviation, and an instant read here passed it.
        not_stopped = await common.absent(
            ctx,
            "TransactionEvent",
            since=seen,
            predicate=lambda payload: payload.get("triggerReason") == "Deauthorized"
            or (payload.get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE",
        )
        ctx.check(
            f"{label}: the transaction keeps running and is not suspended",
            ctx.cp.transaction is not None and not_stopped,
            f"events={[(e.get('triggerReason'), (e.get('transactionInfo') or {}).get('chargingState')) for e in events]}",
            fr="Part 6 TC_C_15_CS, step 3 tool validation (no TransactionEventRequest with "
            "triggerReason Deauthorized, and none with transactionInfo.chargingState SuspendedEVSE: "
            "with MaxEnergyOnInvalidId the station keeps the transaction and limits the energy)",
        )


@case21(
    id="TC_C_13_CS",
    block=BLOCK,
    title="Authorization through authorization cache - Accepted but cable not connected yet",
    purpose="A token the cache holds as accepted is authorized before the cable is in, and the charge "
            "starts when the EV connects.",
    requirements="C12.FR.02, C12.FR.04",
    preconditions="the station has an authorization cache and pre-authorizes from it; the cable is not connected yet",
    assertions=(
        "a TransactionEventRequest with triggerReason Authorized is sent",
        "energy transfer is started once the cable is connected",
    ),
    fault=FaultSpec(
        name="no_authorized_event_before_cable_21",
        description="Waits for the cable before it reports the authorization event.",
        expected_case="TC_C_13_CS",
        expected_check="a TransactionEventRequest with triggerReason Authorized is sent",
        station_switch="no_event_before_cable",
    ),
    configure=_cache_config,
)
async def tc_c_13_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await _seed_cache_memory(ctx, ctx.cp.cfg.valid_id_token, "Accepted")
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.settle(0.3)
    events = ctx.payloads("TransactionEvent")
    ctx.check(
        "a TransactionEventRequest with triggerReason Authorized is sent",
        any(event.get("triggerReason") == "Authorized" for event in events),
        f"triggerReasons={[event.get('triggerReason') for event in events]}",
        fr="Part 6 TC_C_13_CS, step 1 (Execute Reusable State Authorized (Cached idToken), which is "
        "where the Authorized trigger is sent)",
    )
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    await ctx.cp.start_energy_transfer()
    await ctx.settle(0.4)
    ctx.check(
        "energy transfer is started once the cable is connected",
        _started(ctx),
        "no TransactionEvent Started",
        fr="Part 6 TC_C_13_CS, steps 2-3 with the post-scenario validation (EVConnectedPreSession, "
        "then Energy transfer is started)",
    )
    check_station_payloads(ctx, "tc_c_13_cs")


# The deviation that proves the window in TC_C_15_CS: the station deauthorizes 1.5s after the CSMS
# called the token invalid, after the settle an instant read would look.
register(
    FaultSpec(
        name="invalid_deauthorizes_late_21",
        description="Deauthorizes the transaction 1.5s after the CSMS called its token invalid.",
        expected_case="TC_C_15_CS",
        expected_check="C15: the transaction keeps running and is not suspended",
        protocol="2.1",
        station_switch="invalid_deauthorizes_late",
    )
)


@case21(
    id="TC_C_15_CS",
    block=BLOCK,
    title="Authorization through authorization cache - StopTxOnInvalidId = false, MaxEnergyOnInvalidId > 0",
    purpose="The token was accepted from the cache; the CSMS now calls it invalid. With StopTxOnInvalidId "
            "false and MaxEnergyOnInvalidId set, the transaction keeps running and only its energy is "
            "limited: the table expects no Deauthorized and no SuspendedEVSE at this point.",
    requirements="C12.FR.02, C12.FR.04",
    preconditions="the token is in the cache, the charge runs offline, the CSMS answers Invalid on reconnect",
    assertions=(
        "the queued events are marked offline",
        "the transaction keeps running and is not suspended",
    ),
    fault=FaultSpec(
        name="invalid_deauthorizes_with_energy_limit_21",
        description="Deauthorizes the transaction although StopTxOnInvalidId is false and an energy limit is set.",
        expected_case="TC_C_15_CS",
        expected_check="C15: the transaction keeps running and is not suspended",
        station_switch="invalid_deauthorizes_with_energy_limit",
    ),
    configure=_offline_config(False, 500),
)
async def tc_c_15_cs(ctx: CaseContext) -> None:
    await _offline_invalid_case(ctx, stop_on_invalid=False, suspend=False, label="C15")
    check_station_payloads(ctx, "tc_c_15_cs")


@case21(
    id="TC_C_16_CS",
    block=BLOCK,
    title="Authorization through authorization cache - StopTxOnInvalidId = true",
    purpose="The token was accepted from the cache; the CSMS now calls it invalid. With StopTxOnInvalidId "
            "true the transaction ends.",
    requirements="C12.FR.02, C12.FR.04, C15.FR.04",
    preconditions="the token is in the cache, the charge runs offline, the CSMS answers Invalid on reconnect",
    assertions=(
        "the queued events are marked offline",
        "the transaction is deauthorized",
    ),
    fault=FaultSpec(
        name="no_deauthorize_after_offline_invalid_21",
        description="Keeps the transaction running when the CSMS calls the token invalid and StopTxOnInvalidId is true.",
        expected_case="TC_C_16_CS",
        expected_check="C16: the transaction is deauthorized",
        station_switch="no_deauthorize_after_offline_invalid",
    ),
    configure=_offline_config(True, 0),
)
async def tc_c_16_cs(ctx: CaseContext) -> None:
    await _offline_invalid_case(ctx, stop_on_invalid=True, label="C16")
    check_station_payloads(ctx, "tc_c_16_cs")


@case21(
    id="TC_C_17_CS",
    block=BLOCK,
    title="Authorization through authorization cache - StopTxOnInvalidId = false",
    purpose="With StopTxOnInvalidId false and no energy limit the energy flow stops and the transaction "
            "stays open.",
    requirements="C12.FR.02, C12.FR.04, C15.FR.06",
    preconditions="the token is in the cache, the charge runs offline, the CSMS answers Invalid on reconnect",
    assertions=(
        "the queued events are marked offline",
        "the transaction is suspended instead of ended",
    ),
    fault=FaultSpec(
        name="no_suspend_evse_after_offline_invalid_21",
        description="Leaves the transaction charging after the CSMS called the token invalid.",
        expected_case="TC_C_17_CS",
        expected_check="C17: the transaction is suspended instead of ended",
        station_switch="no_suspend_evse_after_offline_invalid",
    ),
    configure=_offline_config(False, 0),
    notes=(
        "Errata 2026-11 6.2.12 (page 130) prints TC_C_17_CS step 5 as triggerReason SuspendedEVSE "
        "with transactionInfo.chargingState SuspendedEVSE. SuspendedEVSE is not a value of "
        "TriggerReasonEnumType: 2.1 Part 3 TransactionEventRequest.json, from the 2025-12-03 "
        "download (OCPP-2.1_part3_JSON_schemas.zip), lists 29 trigger reasons and SuspendedEVSE is "
        "not one of them, while it is one of the transactionInfo.chargingState values. So the "
        "errata printed a charging state in the triggerReason column. The case asserts the "
        "charging state, which is what the step is about and what the schema allows, and the "
        "station sends triggerReason ChargingStateChanged. Enforcing the errata's literal value "
        "would fail every station that validates its own payloads against the schema, which is "
        "what our 2.1 station does. See docs/DOCUMENT-CONFLICTS.md."
    ),
)
async def tc_c_17_cs(ctx: CaseContext) -> None:
    await _offline_invalid_case(ctx, stop_on_invalid=False, label="C17")
    check_station_payloads(ctx, "tc_c_17_cs")


@case21(
    id="TC_C_18_CS",
    block=BLOCK,
    title="Authorization through authorization cache - StopTxOnInvalidId = true, MaxEnergyOnInvalidId > 0",
    purpose="With StopTxOnInvalidId true and an energy limit the transaction ends when the limit is reached.",
    requirements="C12.FR.02, C12.FR.04",
    preconditions="the token is in the cache, the charge runs offline, the CSMS answers Invalid on reconnect",
    assertions=(
        "the queued events are marked offline",
        "the transaction is deauthorized",
    ),
    fault=FaultSpec(
        name="no_deauthorize_with_energy_limit_21",
        description="Keeps the transaction running when StopTxOnInvalidId is true and MaxEnergyOnInvalidId is set.",
        expected_case="TC_C_18_CS",
        expected_check="C18: the transaction is deauthorized",
        station_switch="no_deauthorize_with_energy_limit",
    ),
    # It asserts on StopTxOnInvalidId and MaxEnergyOnInvalidId, which a station keeps and a
    # previous case can leave the other way round: its configuration is always sent.
    enforces_configuration=True,
    configure=_offline_config(True, 500),
)
async def tc_c_18_cs(ctx: CaseContext) -> None:
    await _offline_invalid_case(ctx, stop_on_invalid=True, label="C18")
    check_station_payloads(ctx, "tc_c_18_cs")


async def _cached_refusal(ctx: CaseContext, label: str, cached_status: str, csms_status: str) -> None:
    """The cache holds a refusal; the station must still ask the CSMS, which refuses too."""
    await common.booted(ctx)
    await _seed_cache_memory(ctx, ctx.cp.cfg.valid_id_token, cached_status)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": csms_status}})
    seen = len(ctx.cp_calls("Authorize"))
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.wait_until(lambda: len(ctx.cp_calls("Authorize")) > seen, timeout=common.ABSENCE_WINDOW)
    sent = _tokens(ctx, seen)
    ctx.check(
        f"{label}: the station asks the CSMS although its cache holds a refusal",
        bool(sent),
        "the station decided on the cached entry",
        fr="OCPP 2.1 Edition 2 (2025-12-03), Part 2 specification, C12.FR.05 (when an identifier is "
        "presented that is stored in the Authorization Cache with a status other than Accepted, and "
        "the Charging Station is online, it SHALL send an AuthorizeRequest to the CSMS)",
    )
    not_started = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    # Uncited, and the reason is in the case: C_09, C_10 and C_11 end at "Execute Reusable State
    # Authorized" with tool validations and post-scenario validations both N/a, so their tables say
    # nothing about a transaction not starting. C12.FR.05 covers the AuthorizeRequest above but not
    # this, and the reusable state's own definition is not a requirement line we can quote.
    ctx.check(f"{label}: no transaction starts", not_started, "a TransactionEvent Started was sent")


@case21(
    id="TC_C_09_CS",
    block=BLOCK,
    title="Authorization through authorization cache - Invalid & Not Accepted",
    purpose="A cache entry that says invalid does not settle the token: the station asks the CSMS, "
            "which also refuses, and nothing starts.",
    requirements="C10.FR.03, C12.FR.05",
    preconditions="the station has an authorization cache, pre-authorizes from it, and the cache holds the token as invalid",
    assertions=(
        "the station asks the CSMS although its cache holds a refusal",
        "no transaction starts",
    ),
    fault=FaultSpec(
        name="cache_refusal_skips_authorize_invalid_21",
        description="Refuses the token on the cached invalid entry without asking the CSMS.",
        expected_case="TC_C_09_CS",
        expected_check="C09: the station asks the CSMS although its cache holds a refusal",
        station_switch="cache_skips_authorize_for_invalid",
    ),
    configure=_cache_config,
)
async def tc_c_09_cs(ctx: CaseContext) -> None:
    await _cached_refusal(ctx, "C09", "Invalid", "Invalid")
    check_station_payloads(ctx, "tc_c_09_cs")


@case21(
    id="TC_C_10_CS",
    block=BLOCK,
    title="Authorization through authorization cache - Blocked",
    purpose="A cache entry that says blocked does not settle the token: the station asks the CSMS, "
            "which also refuses, and nothing starts.",
    requirements="C10.FR.03, C12.FR.05",
    preconditions="the station has an authorization cache, pre-authorizes from it, and the cache holds the token as blocked",
    assertions=(
        "the station asks the CSMS although its cache holds a refusal",
        "no transaction starts",
    ),
    fault=FaultSpec(
        name="cache_refusal_skips_authorize_blocked_21",
        description="Refuses the token on the cached blocked entry without asking the CSMS.",
        expected_case="TC_C_10_CS",
        expected_check="C10: the station asks the CSMS although its cache holds a refusal",
        station_switch="cache_skips_authorize_for_blocked",
    ),
    configure=_cache_config,
)
async def tc_c_10_cs(ctx: CaseContext) -> None:
    await _cached_refusal(ctx, "C10", "Blocked", "Blocked")
    check_station_payloads(ctx, "tc_c_10_cs")


@case21(
    id="TC_C_11_CS",
    block=BLOCK,
    title="Authorization through authorization cache - Expired",
    purpose="A cache entry that says expired does not settle the token: the station asks the CSMS, "
            "which also refuses, and nothing starts.",
    requirements="C10.FR.03, C12.FR.05",
    preconditions="the station has an authorization cache, pre-authorizes from it, and the cache holds the token as expired",
    assertions=(
        "the station asks the CSMS although its cache holds a refusal",
        "no transaction starts",
    ),
    fault=FaultSpec(
        name="cache_refusal_skips_authorize_expired_21",
        description="Refuses the token on the cached expired entry without asking the CSMS.",
        expected_case="TC_C_11_CS",
        expected_check="C11: the station asks the CSMS although its cache holds a refusal",
        station_switch="cache_skips_authorize_for_expired",
    ),
    configure=_cache_config,
)
async def tc_c_11_cs(ctx: CaseContext) -> None:
    await _cached_refusal(ctx, "C11", "Expired", "Expired")
    check_station_payloads(ctx, "tc_c_11_cs")


def _offline_list_config(config):
    """A station that authorizes offline from its local list, and not from unknown ids."""
    variables = dict(config.variables)
    variables[AUTHORIZE_REMOTE_START] = "true"
    variables[("LocalAuthListCtrlr", "Enabled")] = "true"
    variables[("LocalAuthListCtrlr", "Available")] = "true"
    variables[("AuthCtrlr", "LocalPreAuthorize")] = "true"
    variables[("AuthCtrlr", "LocalAuthorizeOffline")] = "true"
    variables[("AuthCtrlr", "OfflineTxForUnknownIdEnabled")] = "false"
    variables[("OCPPCommCtrlr", "RetryBackOffWaitMinimum")] = "1"
    variables[("OCPPCommCtrlr", "OfflineThreshold")] = "60"
    variables[("OCPPCommCtrlr", "RetryBackOffRandomRange")] = "0"
    return replace(config, variables=variables)


def _seed_local_list(ctx: CaseContext, token: str, status: str) -> None:
    """Memory state IdTokenLocalAuthList: the token is in the station's local list."""
    ctx.cp.auth.local_list.enabled = True
    ctx.cp.auth.local_list.entries[token] = AuthEntry(id_token=token, status=status)


async def _offline_local_list_start(ctx: CaseContext) -> None:
    """Go offline, then present a token the local list knows, and reconnect."""
    await common.booted(ctx)
    listener = ctx.csms.listeners[0]
    before = ctx.csms.connection_count
    await ctx.csms.go_away(listener)
    await ctx.settle(0.2)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.cp.start_energy_transfer()
    await ctx.settle(0.3)
    await ctx.csms.come_back(listener)
    try:
        await ctx.csms.wait_for_cp(timeout=10.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    await ctx.settle(1.5)


# The deviation that proves the second window in _offline_list_refusal, which C_22, C_23 and C_24
# read: back online, the station starts the session the local list refused, 0.6s later.
register(
    FaultSpec(
        name="starts_after_reconnect",
        description="Starts the refused session 0.6s after the station is back online.",
        expected_case="TC_C_22_CS",
        expected_check="no transaction starts after the reconnect either",
        protocol="2.1",
    )
)


@case21(
    id="TC_C_21_CS",
    block=BLOCK,
    title="Offline authorization through local authorization list - Accepted",
    purpose="A token the local list holds as accepted starts the charge while the station is offline, "
            "and the queued event says so when the station reconnects.",
    requirements="C13.FR.02",
    preconditions="the station has a local authorization list holding the token as accepted and is offline",
    assertions=(
        "the charge starts while the station is offline",
        "the queued events are marked offline",
    ),
    fault=FaultSpec(
        name="offline_local_list_event_not_queued",
        description="Starts the charge offline but does not queue the transaction events.",
        expected_case="TC_C_21_CS",
        expected_check="the queued events are marked offline",
        station_switch="offline_transaction_not_queued",
    ),
    configure=_offline_list_config,
)
async def tc_c_21_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _seed_local_list(ctx, ctx.cp.cfg.valid_id_token, "Accepted")
    listener = ctx.csms.listeners[0]
    before = ctx.csms.connection_count
    await ctx.csms.go_away(listener)
    await ctx.settle(0.2)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.cp.start_energy_transfer()
    await ctx.settle(0.3)
    ctx.check(
        "the charge starts while the station is offline",
        ctx.cp.transaction is not None,
        f"transaction={ctx.cp.transaction} errors={ctx.cp.errors[-2:]}",
        fr="Part 6 TC_C_21_CS, main scenario (the charge runs while the station has no connection, "
        "which is why its events are queued)",
    )
    # The table's manual actions run to the end of the session before the queue is flushed:
    # present idToken, unplug the cable, drive out of the parking bay. Presenting the token again
    # while still offline is what the table's StopAuthorized validation is about.
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.settle(0.5)
    await ctx.cp.unplug()
    await ctx.cp.leave_parking_bay()
    await ctx.settle(0.5)
    await ctx.csms.come_back(listener)
    try:
        await ctx.csms.wait_for_cp(timeout=10.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    await ctx.settle(1.5)
    events = ctx.payloads("TransactionEvent")
    stop_index = next(
        (index for index, event in enumerate(events) if event.get("triggerReason") == "StopAuthorized"),
        None,
    )
    before_stop = events if stop_index is None else events[:stop_index]
    ctx.check(
        "the queued events are marked offline",
        bool(before_stop) and all(event.get("offline") is True for event in before_stop),
        f"events={[(e.get('triggerReason'), e.get('offline')) for e in events]}",
        fr="Part 6 TC_C_21_CS, step 1 tool validation (Message(s) before the StopAuthorize: "
        "TransactionEventRequests, offline must be true)",
    )
    ctx.check(
        "one queued event stops the transaction with StopAuthorized",
        stop_index is not None,
        f"events={[e.get('triggerReason') for e in events]}",
        fr="Part 6 TC_C_21_CS, step 1 tool validation (One of the Message(s): TransactionEventRequest, "
        "TriggerReason must be StopAuthorized)",
    )
    check_station_payloads(ctx, "tc_c_21_cs")


async def _offline_list_refusal(ctx: CaseContext, label: str, status: str) -> None:
    """The local list holds a refusal: nothing may start while the station is offline."""
    await common.booted(ctx)
    _seed_local_list(ctx, ctx.cp.cfg.valid_id_token, status)
    listener = ctx.csms.listeners[0]
    before = ctx.csms.connection_count
    await ctx.csms.go_away(listener)
    await ctx.settle(0.2)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.settle(0.4)
    # No frame can reach the CSMS while it is away, so the wire half of this check could not fail
    # here: `not _started(ctx)` was a read of an empty list by construction, and it passed any
    # station that started the transaction offline and queued the TransactionEvent. What this
    # check can see at this point is the station's own state, and the wire absence is read after
    # the reconnect below over ABSENCE_WINDOW, counting every TransactionEvent of the case - which
    # is where a queued Started lands.
    ctx.check(
        f"{label}: no transaction starts while the station is offline",
        ctx.cp.transaction is None,
        f"transaction={ctx.cp.transaction} events={[e.get('eventType') for e in ctx.payloads('TransactionEvent')]}",
        fr="OCPP 2.1 Edition 2 (2025-12-03), Part 2 specification, C13.FR.02 (only identifiers in "
        "the Local Authorization List with a status Accepted are allowed to authorize a transaction)",
    )
    await ctx.csms.come_back(listener)
    try:
        await ctx.csms.wait_for_cp(timeout=10.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    await ctx.settle(1.2)
    not_started = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    ctx.check(
        f"{label}: no transaction starts after the reconnect either",
        not_started,
        "a TransactionEvent Started was sent",
        fr="OCPP 2.1 Edition 2 (2025-12-03), Part 2 specification, C13.FR.02 (only identifiers in "
        "the Local Authorization List with a status Accepted are allowed to authorize a transaction)",
    )


def _list_refusal_case(case_id: str, status: str, label: str, fault_name: str):
    return case21(
        id=case_id,
        block=BLOCK,
        title=f"Offline authorization through local authorization list - {status}",
        purpose=f"A token the local list holds as {status.lower()} starts nothing while the station is "
                "offline, and nothing after it reconnects.",
        requirements=_DOC_REQUIREMENTS.get(case_id, "C13.FR.02"),
        preconditions=f"the station has a local authorization list holding the token as {status.lower()} and is offline",
        assertions=(
            "no transaction starts while the station is offline",
            "no transaction starts after the reconnect either",
        ),
        fault=FaultSpec(
            name=fault_name,
            description=f"Starts a charge offline on a local list entry that says {status.lower()}.",
            expected_case=case_id,
            expected_check=f"{label}: no transaction starts while the station is offline",
            station_switch="offline_starts_on_refused_list_entry",
        ),
        configure=_offline_list_config,
    )


@_list_refusal_case("TC_C_22_CS", "Invalid", "C22", "offline_starts_on_invalid_list_entry_21")
async def tc_c_22_cs(ctx: CaseContext) -> None:
    await _offline_list_refusal(ctx, "C22", "Invalid")
    check_station_payloads(ctx, "tc_c_22_cs")


@_list_refusal_case("TC_C_23_CS", "Blocked", "C23", "offline_starts_on_blocked_list_entry_21")
async def tc_c_23_cs(ctx: CaseContext) -> None:
    await _offline_list_refusal(ctx, "C23", "Blocked")
    check_station_payloads(ctx, "tc_c_23_cs")


@_list_refusal_case("TC_C_24_CS", "Expired", "C24", "offline_starts_on_expired_list_entry_21")
async def tc_c_24_cs(ctx: CaseContext) -> None:
    await _offline_list_refusal(ctx, "C24", "Expired")
    check_station_payloads(ctx, "tc_c_24_cs")


@case21(
    id="TC_C_25_CS",
    block=BLOCK,
    title="Offline authorization through local authorization list - Local Authorization List > Authorization Cache",
    purpose="The local list beats the cache: a token the cache holds as accepted but the list holds as "
            "invalid starts nothing while the station is offline.",
    requirements="C13.FR.01, C14.FR.01",
    preconditions="the cache holds the token as accepted, the local list holds it as invalid, and the station is offline",
    assertions=(
        "no transaction starts while the station is offline",
        "no transaction starts after the reconnect either",
    ),
    fault=FaultSpec(
        name="offline_cache_beats_list_21",
        description="Starts a charge offline on a cache entry the local list overrules.",
        expected_case="TC_C_25_CS",
        expected_check="C25: no transaction starts while the station is offline",
        station_switch="offline_starts_on_refused_list_entry",
    ),
    configure=_offline_list_config,
)
async def tc_c_25_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.cp.auth.cache.enabled = True
    ctx.cp.auth.cache.store(AuthEntry(id_token=ctx.cp.cfg.valid_id_token, status="Accepted"))
    _seed_local_list(ctx, ctx.cp.cfg.valid_id_token, "Invalid")
    listener = ctx.csms.listeners[0]
    before = ctx.csms.connection_count
    await ctx.csms.go_away(listener)
    await ctx.settle(0.2)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.settle(0.4)
    # Over a window, not at an instant 0.4s after the token: a station that starts the charge a
    # moment later is the deviation this case is for. The transaction state is read beside it, so a
    # transaction that exists without a Started event is still caught.
    quiet = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    ctx.check(
        "C25: no transaction starts while the station is offline",
        quiet and ctx.cp.transaction is None,
        f"transaction={ctx.cp.transaction}",
        fr="Part 6 TC_C_25_CS, Memory State with the main scenario (the local list holds the token "
        "as invalid while the cache holds it as accepted, and StopTxOnInvalidId is false; the token "
        "is presented while the connection is closed)",
    )
    await ctx.csms.come_back(listener)
    try:
        await ctx.csms.wait_for_cp(timeout=10.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    await ctx.settle(1.2)
    not_started = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    ctx.check(
        "C25: no transaction starts after the reconnect either",
        not_started,
        "a TransactionEvent Started was sent",
        fr="Part 6 TC_C_25_CS, step 2 (the reconnection is accepted, and no transaction may have "
        "started for the token the local list refuses)",
    )
    check_station_payloads(ctx, "tc_c_25_cs")


@case21(
    id="TC_C_27_CS",
    block=BLOCK,
    title="Online authorization through local authorization list - Accepted",
    purpose="A token the local list holds as accepted is authorized without asking the CSMS, and the "
            "charge starts.",
    requirements="C14.FR.02",
    preconditions="the station is online and its local list holds the token as accepted",
    assertions=(
        "no AuthorizeRequest is sent for a token the local list accepts",
        "energy transfer is started",
    ),
    fault=FaultSpec(
        name="local_list_ignored_21",
        description="Asks the CSMS although the local list already accepts the token.",
        expected_case="TC_C_27_CS",
        expected_check="no AuthorizeRequest is sent for a token the local list accepts",
        station_switch="local_list_ignored",
    ),
    configure=_offline_list_config,
)
async def tc_c_27_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _seed_local_list(ctx, ctx.cp.cfg.valid_id_token, "Accepted")
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    seen = len(ctx.cp_calls("Authorize"))
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    # A window, not a 0.4s settle: a station that asks the CSMS half a second after the token
    # is presented still failed this case's subject, and the settle passed it. The count is
    # taken from `seen`, so the case keeps any AuthorizeRequest it provoked before the token.
    silent = await common.absent(ctx, "Authorize", since=seen)
    ctx.check(
        "no AuthorizeRequest is sent for a token the local list accepts",
        silent,
        f"{len(ctx.cp_calls('Authorize')) - seen} AuthorizeRequest(s)",
        fr="Part 6 TC_C_27_CS, step 1 (Execute Reusable State Authorized (Stored idToken): the "
        "local list answers, so no AuthorizeRequest is sent)",
    )
    ctx.check(
        "energy transfer is started",
        _started(ctx),
        "no TransactionEvent Started",
        fr="Part 6 TC_C_27_CS, steps 2-3 with the post-scenario validation (Energy is transferred)",
    )
    check_station_payloads(ctx, "tc_c_27_cs")


async def _online_list_refusal(ctx: CaseContext, label: str, status: str) -> None:
    """The list refuses online; the CSMS refuses too, and nothing starts."""
    await common.booted(ctx)
    _seed_local_list(ctx, ctx.cp.cfg.valid_id_token, status)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": status}})
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    # Read over a window, not at an instant 0.4s later: a station that starts the transaction half a
    # second after the refused token is exactly the deviation these cases are for, and the instant
    # read passed it. The absence audit found this one the moment its guard window stopped depending
    # on line numbers.
    started = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    ctx.check(
        f"{label}: no transaction starts",
        started,
        "a TransactionEvent Started was sent",
        fr="Part 6 TC_C_28_CS / C_29 / C_30 tables (the local list refuses the token and the CSMS "
        "refuses it too, so no transaction starts)",
    )


def _online_list_refusal_case(case_id: str, status: str, label: str, fault_name: str):
    return case21(
        id=case_id,
        block=BLOCK,
        title=f"Online authorization through local authorization list - {status}",
        purpose=f"A token the local list holds as {status.lower()} starts nothing while the station is online.",
        requirements=_DOC_REQUIREMENTS.get(case_id, "C14.FR.03"),
        preconditions=f"the station is online and its local list holds the token as {status.lower()}",
        assertions=("no transaction starts",),
        fault=FaultSpec(
            name=fault_name,
            description=f"Starts a charge on a local list entry that says {status.lower()}.",
            expected_case=case_id,
            expected_check=f"{label}: no transaction starts",
            station_switch="online_starts_on_refused_list_entry",
        ),
        configure=_offline_list_config,
    )


@_online_list_refusal_case("TC_C_28_CS", "Invalid", "C28", "online_starts_on_invalid_list_entry_21")
async def tc_c_28_cs(ctx: CaseContext) -> None:
    await _online_list_refusal(ctx, "C28", "Invalid")
    check_station_payloads(ctx, "tc_c_28_cs")


@_online_list_refusal_case("TC_C_29_CS", "Blocked", "C29", "online_starts_on_blocked_list_entry_21")
async def tc_c_29_cs(ctx: CaseContext) -> None:
    await _online_list_refusal(ctx, "C29", "Blocked")
    check_station_payloads(ctx, "tc_c_29_cs")


@_online_list_refusal_case("TC_C_30_CS", "Expired", "C30", "online_starts_on_expired_list_entry_21")
async def tc_c_30_cs(ctx: CaseContext) -> None:
    await _online_list_refusal(ctx, "C30", "Expired")
    check_station_payloads(ctx, "tc_c_30_cs")


@case21(
    id="TC_C_31_CS",
    block=BLOCK,
    title="Online authorization through local authorization list - Invalid & Accepted",
    purpose="A local list entry that says invalid does not settle the token while the station is online: "
            "the station asks the CSMS, which accepts, and the charge starts.",
    requirements="C14.FR.03",
    preconditions="the station is online, its local list holds the token as invalid, and the CSMS accepts it",
    assertions=(
        "the station asks the CSMS although its local list refuses",
        "energy transfer is started",
    ),
    fault=FaultSpec(
        name="local_list_refusal_settles_21",
        description="Refuses the token on the local list entry without asking the CSMS.",
        expected_case="TC_C_31_CS",
        expected_check="the station asks the CSMS although its local list refuses",
        station_switch="local_list_refusal_settles",
    ),
    configure=_offline_list_config,
)
async def tc_c_31_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _seed_local_list(ctx, ctx.cp.cfg.valid_id_token, "Invalid")
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    seen = len(ctx.cp_calls("Authorize"))
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.settle(0.4)
    ctx.check(
        "the station asks the CSMS although its local list refuses",
        len(ctx.cp_calls("Authorize")) > seen,
        "the station decided on the local list entry",
        fr="Part 6 TC_C_31_CS, purpose and step 1 (the local list holds the token as Invalid, and the "
        "Authorized reusable state is executed with idTokenInfo.status Accepted, so the station asks "
        "the CSMS rather than deciding on the list)",
    )
    ctx.check(
        "energy transfer is started",
        _started(ctx),
        "no TransactionEvent Started",
        fr="Part 6 TC_C_31_CS, step 3 with the post-scenario validation (EnergyTransferStarted)",
    )
    check_station_payloads(ctx, "tc_c_31_cs")


GROUP_TOKEN = "04A1B2C3D4E5F8"


def _group_config(config):
    """A station that authorizes from its local list and keeps group ids."""
    variables = dict(config.variables)
    variables[AUTHORIZE_REMOTE_START] = "true"
    # Errata 2026-11 6.2.14 (pages 143-167): the configuration state of the master-pass cases
    # requires TxCtrlr.TxStartPoint to contain Authorized or PowerPathClosed and not contain
    # ParkingBayOccupancy or EVConnected. Authorized is the value these cases' transactions
    # start on, and it excludes the other two.
    variables[("TxCtrlr", "TxStartPoint")] = "Authorized"
    variables[("LocalAuthListCtrlr", "Enabled")] = "true"
    variables[("AuthCtrlr", "LocalPreAuthorize")] = "true"
    variables[("AuthCacheCtrlr", "Enabled")] = "true"
    return replace(config, variables=variables)


async def _group_start(ctx: CaseContext, *, group: str = "GROUP-1") -> None:
    """A transaction started by the first token of the group, with the group id known."""
    await common.booted(ctx)
    ctx.cp.auth.local_list.enabled = True
    ctx.cp.auth.local_list.entries[ctx.cp.cfg.valid_id_token] = AuthEntry(
        id_token=ctx.cp.cfg.valid_id_token, status="Accepted", group_id_token=group
    )
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    ctx.csms.set_default(
        "Authorize",
        {"idTokenInfo": {"status": "Accepted", "groupIdToken": {"idToken": group, "type": ctx.cp.cfg.id_token_type}}},
    )
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.cp.start_energy_transfer()
    await ctx.settle(0.3)


@case21(
    id="TC_C_40_CS",
    block=BLOCK,
    title="Authorization by GroupId - Success with Local Authorization List",
    purpose="Two tokens share a group id: the second one, known from the cache, stops the charge the "
            "first one started.",
    requirements="C09.FR.02, C09.FR.03, C09.FR.07",
    preconditions="one token of the group is in the local list, another is in the cache, and a charge runs",
    assertions=(
        "the transaction stops with reason StopAuthorized",
        "no AuthorizeRequest is needed for a token the cache knows",
    ),
    fault=FaultSpec(
        name="group_stop_ignored_21",
        description="Keeps the charge running when another token of the same group is presented.",
        expected_case="TC_C_40_CS",
        expected_check="the transaction stops with reason StopAuthorized",
        station_switch="group_stop_ignored",
    ),
    configure=_group_config,
)
async def tc_c_40_cs(ctx: CaseContext) -> None:
    await _group_start(ctx)
    ctx.cp.auth.cache.enabled = True
    ctx.cp.auth.cache.store(AuthEntry(id_token=GROUP_TOKEN, status="Accepted", group_id_token="GROUP-1"))
    asked = len(ctx.cp_calls("Authorize"))
    await ctx.cp.present_token(GROUP_TOKEN)
    await ctx.settle(0.5)
    events = ctx.payloads("TransactionEvent")
    stopped = [event for event in events if event.get("triggerReason") == "StopAuthorized"]
    stop_token = (stopped[0].get("idToken") or {}) if stopped else {}
    ctx.check(
        "the transaction stops with reason StopAuthorized",
        bool(stopped)
        and stop_token.get("idToken") == GROUP_TOKEN
        and stop_token.get("type") == ctx.cp.cfg.id_token_type,
        f"triggerReasons={[event.get('triggerReason') for event in events]} stop={stopped[:1]}",
        fr="Part 6 TC_C_40_CS, step 4 tool validation (TransactionEventRequest with triggerReason "
        "StopAuthorized carrying idToken.idToken and idToken.type of the token that ended the session; "
        "Part 2 E07.FR.02 has the idToken as SHOULD, and the table's tool validation makes it required, "
        "so the case requires it). The table also requires eventType Updated there. Part 2 E07 describes "
        "both shapes: its main scenario sends eventType Ended with triggerReason StopAuthorized "
        "directly, and its alternative scenario 'StopAuthorized in Update event first, then end "
        "transaction' sends eventType Updated with triggerReason StopAuthorized and then Ended with "
        "ChargingStateChanged. Part 2 allows either, so the table's Updated is a narrowing it cannot "
        "make on its own and the eventType is not asserted here.",
    )
    ctx.check(
        "no AuthorizeRequest is needed for a token the cache knows",
        len(ctx.cp_calls("Authorize")) == asked,
        f"{len(ctx.cp_calls('Authorize')) - asked} AuthorizeRequest(s)",
        fr="Part 6 TC_C_40_CS, step 1 tool validation with the case's cache state: the group token is "
        "known to the cache, so the Authorized event is sent without an AuthorizeRequest",
    )
    check_station_payloads(ctx, "tc_c_40_cs")


# The deviation that proves the window in TC_C_43_CS: the same stop, 0.6s after the token. The
# case's own fault stops at once.
register(
    FaultSpec(
        name="invalid_group_token_stops_late_21",
        description="Stops the running charge 0.6s after a same-group token the CSMS refused.",
        expected_case="TC_C_43_CS",
        expected_check="the transaction keeps running",
        protocol="2.1",
        station_switch="invalid_group_token_stops_late",
    )
)


@case21(
    id="TC_C_43_CS",
    block=BLOCK,
    title="Authorization by GroupId - Invalid status with Local Authorization List",
    purpose="A second token of the same group that the list holds as invalid is checked with the CSMS, "
            "which refuses it, and the running charge is not stopped by it.",
    requirements="C09.FR.02, C09.FR.03, C09.FR.07",
    preconditions="two tokens share a group id in the local list and one of them is invalid",
    assertions=(
        "the station asks the CSMS about the refused token",
        "the transaction keeps running",
    ),
    fault=FaultSpec(
        name="invalid_group_token_stops_21",
        description="Stops the running charge on a same-group token the CSMS refused.",
        expected_case="TC_C_43_CS",
        expected_check="the transaction keeps running",
        station_switch="invalid_group_token_stops",
    ),
    configure=_group_config,
)
async def tc_c_43_cs(ctx: CaseContext) -> None:
    await _group_start(ctx)
    ctx.cp.auth.local_list.entries[GROUP_TOKEN] = AuthEntry(
        id_token=GROUP_TOKEN, status="Invalid", group_id_token="GROUP-1"
    )
    ctx.csms.set_default(
        "Authorize",
        {"idTokenInfo": {"status": "Invalid", "groupIdToken": {"idToken": "GROUP-1", "type": ctx.cp.cfg.id_token_type}}},
    )
    asked = len(ctx.cp_calls("Authorize"))
    seen = len(ctx.payloads("TransactionEvent"))
    await ctx.cp.present_token(GROUP_TOKEN)
    await ctx.settle(0.5)
    asks = [frame.payload or {} for frame in ctx.cp_calls("Authorize")][asked:]
    ask_tokens = [(ask.get("idToken") or {}) for ask in asks]
    ctx.check(
        "the station asks the CSMS about the refused token",
        any(
            token.get("idToken") == GROUP_TOKEN and token.get("type") == ctx.cp.cfg.id_token_type
            for token in ask_tokens
        ),
        f"tokens={ask_tokens}",
        fr="Part 6 TC_C_43_CS, step 4 tool validation (an AuthorizeRequest for the refused token is "
        "sent instead of a decision on the local list entry)",
    )
    # Read over a window rather than at the moment the token was presented: a station that ends
    # the charge 0.6s later is the deviation this case exists to catch, and a check read after a
    # fixed 0.5s settle passed it (fault invalid_group_token_stops_late_21).
    not_stopped = await common.absent(
        ctx,
        "TransactionEvent",
        since=seen,
        predicate=lambda payload: payload.get("eventType") == "Ended"
        or payload.get("triggerReason") == "StopAuthorized",
    )
    events = ctx.payloads("TransactionEvent")
    ctx.check(
        "the transaction keeps running",
        not_stopped and ctx.cp.transaction is not None,
        f"events={[event.get('triggerReason') for event in events]} transaction={ctx.cp.transaction}",
        fr="Part 6 TC_C_43_CS, step 1 (the group token the list refuses does not stop the running "
        "transaction; the CSMS is asked about it instead)",
    )
    check_station_payloads(ctx, "tc_c_43_cs")


@case21(
    id="TC_C_58_CS",
    block=BLOCK,
    title="Online authorization through local authorization list - LocalAuthListDisablePostAuthorize",
    purpose="With LocalAuthListCtrlr.DisablePostAuthorize the station does not ask the CSMS about a token "
            "its local list holds as invalid, and nothing starts.",
    requirements="C14.FR.03",
    preconditions="the station is online, the list holds the token as invalid, and post-authorize is disabled",
    assertions=(
        "no AuthorizeRequest is sent",
        "no transaction starts",
    ),
    fault=FaultSpec(
        name="local_list_post_authorize_ignored_21",
        description="Still asks the CSMS about a token its local list refuses when post-authorize is disabled.",
        expected_case="TC_C_58_CS",
        expected_check="no AuthorizeRequest is sent",
        station_switch="local_list_post_authorize_ignored",
    ),
    configure=lambda config: replace(
        _group_config(config),
        variables={
            **_group_config(config).variables,
            ("LocalAuthListCtrlr", "DisablePostAuthorize"): "true",
        },
    ),
)
async def tc_c_58_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _seed_local_list(ctx, ctx.cp.cfg.valid_id_token, "Invalid")
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    asked = len(ctx.cp_calls("Authorize"))
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    # Both absences are read over their own window: a station that asks the CSMS or starts a
    # transaction 0.6s after the token was presented was invisible to the old 0.4s sleep.
    no_authorize = await common.absent(ctx, "Authorize", since=asked)
    ctx.check(
        "no AuthorizeRequest is sent",
        no_authorize,
        f"{len(ctx.cp_calls('Authorize')) - asked} AuthorizeRequest(s)",
        fr="Part 6 TC_C_58_CS, step 3 tool validation (the Charging Station does NOT send an "
        "AuthorizeRequest and the authorization is refused)",
    )
    not_started = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    ctx.check(
        "no transaction starts",
        not_started,
        "a TransactionEvent Started was sent",
        fr="Part 6 TC_C_58_CS, step 3 (the authorization is refused, so no transaction starts)",
    )
    check_station_payloads(ctx, "tc_c_58_cs")


# ---------------------------------------------------------------------------
# Plug and charge: the 2.1 text asks for what the Edition 4 2.0.1 cases ask for,
# so the case bodies live once, in ``cases/c_edition4.py``.
# ---------------------------------------------------------------------------
from ..cases.c_edition4 import (  # noqa: E402 - grouped with the cases they serve
    _pnc_config,
    run_c_50_cs,
    run_c_52_cs,
    run_c_53_cs,
    run_c_51_cs,
    run_c_54_cs,
    run_c_55_cs,
)


@case21(
    id="TC_C_50_CS",
    block=BLOCK,
    title="Authorization using Contract Certificates 15118 - Online - Local contract certificate validation - Accepted",
    purpose="A station that validates a contract certificate itself starts the transaction after the CSMS accepts it.",
    requirements="C07.FR.01, C07.FR.02",
    preconditions="EVConnectedPreSession, V2GRootCertificate and MORootCertificate installed",
    assertions=(
        "an AuthorizeRequest carries the EMAID as an eMAID idToken",
        "the AuthorizeRequest carries the contract certificate hash data",
        "a TransactionEventRequest reports the transaction started, triggerReason Authorized",
        "the transaction reaches chargingState Charging",
    ),
    fault=FaultSpec(
        name="pnc_starts_without_authorize_21",
        description="Starts the transaction on the presented contract certificate without asking the CSMS.",
        expected_case="TC_C_50_CS",
        expected_check="C50: an AuthorizeRequest carries the EMAID as an eMAID idToken",
        station_switch="pnc_starts_without_authorize",
    ),
    configure=_pnc_config(central=False, offline_validation=True),
    notes="The chain checks are structural: parse, validity window, issuing mobility operator root, EMAID present.",
)
async def tc_c_50_cs(ctx: CaseContext) -> None:
    await run_c_50_cs(ctx)
    check_station_payloads(ctx, "tc_c_50_cs")


@case21(
    id="TC_C_51_CS",
    block=BLOCK,
    title="Authorization using Contract Certificates 15118 - Online - Local contract certificate validation - Rejected",
    purpose="A contract certificate the CSMS calls invalid starts nothing.",
    requirements="C07.FR.01, C07.FR.02",
    preconditions="EVConnectedPreSession, V2GRootCertificate and MORootCertificate installed",
    assertions=(
        "an AuthorizeRequest carries the EMAID as an eMAID idToken",
        "no TransactionEventRequest follows the refused contract certificate",
        "the station holds no transaction",
    ),
    fault=FaultSpec(
        name="pnc_starts_after_rejection_21",
        description="Starts the transaction although the CSMS refused the contract certificate.",
        expected_case="TC_C_51_CS",
        expected_check="C51: no TransactionEventRequest follows the refused contract certificate",
        station_switch="pnc_starts_after_rejection",
    ),
    configure=_pnc_config(central=False, offline_validation=True),
)
async def tc_c_51_cs(ctx: CaseContext) -> None:
    await run_c_51_cs(ctx)
    check_station_payloads(ctx, "tc_c_51_cs")


@case21(
    id="TC_C_54_CS",
    block=BLOCK,
    title="Authorization using Contract Certificates 15118 - Offline - ContractValidationOffline is true",
    purpose="Offline, the station authorizes a contract certificate whose EMAID it has cached.",
    requirements="C07.FR.08, C07.FR.09, C07.FR.10, C07.FR.11, C07.FR.12",
    preconditions="IdTokenCached15118, V2GRootCertificate and MORootCertificate installed",
    assertions=(
        "a TransactionEventRequest reports the cable plugged in, offline",
        "a TransactionEventRequest reports the EMAID authorized, offline",
        "no AuthorizeRequest is sent while the station is offline",
    ),
    fault=FaultSpec(
        name="pnc_offline_ignores_cached_emaid_21",
        description="Refuses a contract certificate whose EMAID is in the authorization cache while offline.",
        expected_case="TC_C_54_CS",
        expected_check="C54: a TransactionEventRequest reports the EMAID authorized, offline",
        station_switch="pnc_offline_ignores_cached_emaid",
    ),
    configure=_pnc_config(central=False, offline_validation=True, tx_start="EVConnected,Authorized"),
)
async def tc_c_54_cs(ctx: CaseContext) -> None:
    await run_c_54_cs(ctx)
    check_station_payloads(ctx, "tc_c_54_cs")


@case21(
    id="TC_C_55_CS",
    block=BLOCK,
    title="Authorization using Contract Certificates 15118 - Offline - ContractValidationOffline is false",
    purpose="Offline, a station configured not to validate contract certificates starts nothing.",
    requirements="C07.FR.07",
    preconditions="IdTokenCached15118, V2GRootCertificate and MORootCertificate installed",
    assertions=(
        "a TransactionEventRequest reports the cable plugged in, offline",
        "no TransactionEventRequest reports the EMAID authorized or the transaction charging",
        "the station holds no authorization for the EMAID",
    ),
    fault=FaultSpec(
        name="pnc_offline_accepts_when_disallowed_21",
        description="Authorizes a contract certificate offline although ContractValidationOffline is false.",
        expected_case="TC_C_55_CS",
        expected_check="C55: no TransactionEventRequest reports the EMAID authorized or the transaction charging",
        station_switch="pnc_offline_accepts_when_disallowed",
    ),
    configure=_pnc_config(central=False, offline_validation=False, tx_start="EVConnected,Authorized"),
)
async def tc_c_55_cs(ctx: CaseContext) -> None:
    await run_c_55_cs(ctx)
    check_station_payloads(ctx, "tc_c_55_cs")


@case21(
    id="TC_C_52_CS",
    block=BLOCK,
    title="Authorization using Contract Certificates 15118 - Online - Central contract certificate validation - Accepted",
    purpose="A station that cannot check the chain itself hands the certificate to the CSMS and charges on its answer.",
    requirements="C07.FR.01, C07.FR.02, C07.FR.06",
    preconditions="EVConnectedPreSession, V2GRootCertificate installed and no MORootCertificate",
    assertions=(
        "an AuthorizeRequest carries the EMAID as an eMAID idToken",
        "the AuthorizeRequest carries the contract certificate for the CSMS to validate",
        "a TransactionEventRequest reports the transaction started, triggerReason Authorized",
    ),
    fault=FaultSpec(
        name="pnc_central_validation_refused_locally_21",
        description="Refuses a chain it cannot check itself instead of handing it to the CSMS.",
        expected_case="TC_C_52_CS",
        expected_check="C52: an AuthorizeRequest carries the EMAID as an eMAID idToken",
        station_switch="pnc_central_validation_refused_locally",
    ),
    configure=_pnc_config(central=True, offline_validation=True),
)
async def tc_c_52_cs(ctx: CaseContext) -> None:
    await run_c_52_cs(ctx)
    check_station_payloads(ctx, "tc_c_52_cs")


@case21(
    id="TC_C_53_CS",
    block=BLOCK,
    title="Authorization using Contract Certificates 15118 - Online - Central contract validation fails",
    purpose="A certificate the CSMS calls revoked starts nothing.",
    requirements="",
    preconditions="EVConnectedPreSession, V2GRootCertificate installed and no MORootCertificate",
    assertions=(
        "an AuthorizeRequest carries the contract certificate for the CSMS to validate",
        "no TransactionEventRequest follows the refused contract certificate",
        "the station holds no transaction",
    ),
    fault=FaultSpec(
        name="pnc_starts_after_certificate_revoked_21",
        description="Starts the transaction although the CSMS reported the contract certificate revoked.",
        expected_case="TC_C_53_CS",
        expected_check="C53: no TransactionEventRequest follows the refused contract certificate",
        station_switch="pnc_starts_after_certificate_revoked",
    ),
    configure=_pnc_config(central=True, offline_validation=True),
)
async def tc_c_53_cs(ctx: CaseContext) -> None:
    await run_c_53_cs(ctx)
    check_station_payloads(ctx, "tc_c_53_cs")


PREPAID_TOKEN = "04A1B2C3D4E5F8"


@case21(
    id="TC_C_103_CS",
    block=BLOCK,
    title="Prepaid card - success",
    purpose=(
        "A prepaid card the CSMS answers with a cost limit has that limit applied to the transaction, and the "
        "transaction starts charging."
    ),
    requirements="C17.FR.04",
    preconditions="a prepaid card, TxCtrlr.SupportedLimits contains MaxCost",
    assertions=(
        "the station asks the CSMS about the prepaid card",
        "the transaction starts and names the same card",
        "the station applies the cost limit the CSMS set",
        "the station starts charging",
    ),
    fault=FaultSpec(
        name="prepaid_max_cost_ignored_21",
        description="Drops the transactionLimit the CSMS puts on the prepaid transaction.",
        expected_case="TC_C_103_CS",
        expected_check="TC_C_103: the station applies the cost limit the CSMS set",
        station_switch="prepaid_max_cost_ignored",
    ),
    notes=(
        "The limit in this case arrives on the response to the first TransactionEvent, not as a later "
        "LimitSet, so the station applies it to the running transaction rather than reporting a new one."
    ),
)
async def tc_c_103_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.override_next(
        "Authorize",
        {"idTokenInfo": {"status": "Accepted", "cacheExpiryDateTime": common.now()}},
    )
    ctx.csms.override_next(
        "TransactionEvent",
        {
            "idTokenInfo": {"status": "Accepted", "cacheExpiryDateTime": common.now()},
            "transactionLimit": {"maxCost": 123.32},
        },
    )
    await ctx.cp.plug_in()
    await ctx.settle(0.2)
    await ctx.cp.present_token(PREPAID_TOKEN)
    await ctx.settle(0.4)
    await ctx.cp.start_energy_transfer()
    await ctx.settle(0.3)
    authorizes = [frame.payload or {} for frame in ctx.cp_calls("Authorize")]
    tokens = [(item.get("idToken") or {}) for item in authorizes]
    prepaid = [token for token in tokens if token.get("idToken") == PREPAID_TOKEN]
    ctx.check(
        "TC_C_103: the station asks the CSMS about the prepaid card",
        bool(prepaid),
        f"tokens={tokens}",
        fr="Part 6 TC_C_103_CS, step 1 tool validation (AuthorizeRequest with idToken.idToken the "
        "prepaid card id)",
    )
    ctx.check(
        "TC_C_103: the card is presented as a contactless card",
        bool(prepaid) and prepaid[0].get("type") in ("ISO14443", "ISO15693"),
        f"token={prepaid}",
        fr="Part 6 TC_C_103_CS, step 1 tool validation (AuthorizeRequest idToken.type must be "
        "ISO14443 or ISO15693 for a prepaid card)",
    )
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    started = [event for event in events if event.get("eventType") == "Started"]
    named = [(event.get("idToken") or {}) for event in started]
    ctx.check(
        "TC_C_103: the transaction starts and names the same card",
        bool(named)
        and named[0].get("idToken") == PREPAID_TOKEN
        and named[0].get("type") == (prepaid[0].get("type") if prepaid else None),
        f"started={named}",
        fr="Part 6 TC_C_103_CS, step 3 tool validation (eventType Updated or Started, idToken.idToken "
        "the prepaid card id, idToken.type the same as step 1)",
    )
    limits = [tx.transaction_limit or {} for tx in ctx.cp.transactions.values()]
    ctx.check(
        "TC_C_103: the station applies the cost limit the CSMS set",
        any(abs(float(limit.get("maxCost", 0)) - 123.32) < 0.001 for limit in limits),
        f"limits={limits}",
        fr="Part 6 TC_C_103_CS, step 4 (the TransactionEventResponse carries "
        "transactionLimit.maxCost 123.32, which the station applies to the transaction)",
    )
    ctx.check(
        "TC_C_103: the station starts charging",
        any((event.get("transactionInfo") or {}).get("chargingState") == "Charging" for event in events)
        or any(tx.charging_state == "Charging" for tx in ctx.cp.transactions.values()),
        f"events={[(event.get('eventType'), (event.get('transactionInfo') or {}).get('chargingState')) for event in events]}",
        fr="Part 6 TC_C_103_CS, post-scenario validation "
        "(transactionInfo.chargingState must transition to Charging)",
    )
    check_station_payloads(ctx, "tc_c_103_cs_21")


# The deviation that proves the window in TC_C_104_CS: the station starts the session on a prepaid
# card the CSMS answered NoCredit, 0.6s later - after the settle the case reads behind.
register(
    FaultSpec(
        name="no_credit_card_starts_transaction_late_21",
        description="Starts a transaction 0.6s after the CSMS answered NoCredit for a prepaid card.",
        expected_case="TC_C_104_CS",
        expected_check="TC_C_104: no transaction starts",
        protocol="2.1",
        station_switch="starts_on_refused_token_late",
    )
)


@case21(
    id="TC_C_104_CS",
    block=BLOCK,
    title="Prepaid card - no credit",
    purpose=(
        "A prepaid card the CSMS answers with NoCredit is refused: the station starts no transaction and "
        "offers the EV no energy."
    ),
    requirements="C17.FR.05",
    preconditions="a prepaid card, TxCtrlr.SupportedLimits contains MaxCost",
    assertions=(
        "the station asks the CSMS about the prepaid card",
        "the token is presented as a contactless card",
        "no transaction starts",
        "no energy is offered to the EV",
    ),
    fault=FaultSpec(
        name="no_credit_card_starts_transaction_21",
        description="Starts a transaction for a prepaid card the CSMS answered with NoCredit.",
        expected_case="TC_C_104_CS",
        expected_check="TC_C_104: no transaction starts",
        station_switch="no_credit_card_starts_transaction",
    ),
    notes=(
        "The CSMS answer is scripted for this case, because the status the card comes back with is the "
        "CSMS's and not the station's: the station's part is what it does with NoCredit."
    ),
)
async def tc_c_104_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.override_next(
        "Authorize",
        {"idTokenInfo": {"status": "NoCredit", "cacheExpiryDateTime": common.now()}},
    )
    await ctx.cp.plug_in()
    await ctx.settle(0.2)
    await ctx.cp.present_token(PREPAID_TOKEN)
    await ctx.settle(0.3)
    authorizes = [frame.payload or {} for frame in ctx.cp_calls("Authorize")]
    tokens = [(item.get("idToken") or {}) for item in authorizes]
    ctx.check(
        "TC_C_104: the station asks the CSMS about the prepaid card",
        any(token.get("idToken") == PREPAID_TOKEN for token in tokens),
        f"tokens={tokens}",
        fr="Part 6 TC_C_104_CS, step 1 tool validation (AuthorizeRequest with idToken.idToken the "
        "prepaid card id)",
    )
    prepaid = [token for token in tokens if token.get("idToken") == PREPAID_TOKEN]
    ctx.check(
        "TC_C_104: the token is presented as a contactless card",
        bool(prepaid) and prepaid[0].get("type") in ("ISO14443", "ISO15693"),
        f"token={prepaid}",
        fr="Part 6 TC_C_104_CS, step 1 tool validation (idToken.type is ISO14443 or ISO15693 for a "
        "prepaid card)",
    )
    # Both absences are read over a window rather than at the instant the settle ends: a station
    # that starts the session 0.6s after NoCredit is the deviation this case is for (fault
    # no_credit_card_starts_transaction_late_21).
    not_started = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    ctx.check(
        "TC_C_104: no transaction starts",
        not_started,
        f"events={[event.get('eventType') for event in events]}",
        fr="Part 6 TC_C_104_CS, main scenario (the CSMS answers NoCredit, so no transaction starts "
        "for the prepaid card)",
    )
    not_charging = await common.absent(
        ctx,
        "TransactionEvent",
        predicate=lambda payload: (payload.get("transactionInfo") or {}).get("chargingState") == "Charging",
    )
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    ctx.check(
        "TC_C_104: no energy is offered to the EV",
        not_charging and not ctx.cp.transactions,
        f"transactions={list(ctx.cp.transactions)}",
        fr="Part 6 TC_C_104_CS, post-scenario validation (the Charging Station must not offer energy "
        "to the EV)",
    )
    check_station_payloads(ctx, "tc_c_104_cs_21")


@case21(
    id="TC_C_105_CS",
    block=BLOCK,
    title="Payment terminal - authorization rejected",
    purpose=(
        "A card tapped on the station's payment terminal reaches the CSMS as a direct payment with the last "
        "four digits, and a refused authorization releases the amount and cancels the payment."
    ),
    requirements="C18.FR.01, C18.FR.02, C18.FR.04, C18.FR.07",
    preconditions="the station has an integrated payment terminal",
    assertions=(
        "the station asks the CSMS about the payment",
        "the token is a direct payment carrying the last four digits",
        "the refused amount is released",
        "the payment is cancelled",
    ),
    fault=FaultSpec(
        name="payment_not_released_21",
        description="Keeps the amount of a refused payment authorization held.",
        expected_case="TC_C_105_CS",
        expected_check="TC_C_105: the refused amount is released",
        station_switch="payment_not_released",
    ),
    notes=(
        "The release and the cancellation are the terminal's own actions, so the case reads them from the "
        "station's record of the payment it opened; the message it checks is the one the CSMS sees."
    ),
)
async def tc_c_105_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await ctx.cp.plug_in()
    await ctx.settle(0.2)
    ctx.csms.override_next(
        "Authorize",
        {"idTokenInfo": {"status": "Invalid", "cacheExpiryDateTime": common.now()}},
    )
    await ctx.cp.present_payment_token("4242")
    await ctx.settle(0.3)
    authorizes = [frame.payload or {} for frame in ctx.cp_calls("Authorize")]
    tokens = [(item.get("idToken") or {}) for item in authorizes]
    payment = [token for token in tokens if token.get("type") == "DirectPayment"]
    ctx.check(
        "TC_C_105: the station asks the CSMS about the payment",
        bool(payment),
        f"tokens={tokens}",
        fr="Part 6 TC_C_105_CS, step 1 tool validation (AuthorizeRequest idToken.type DirectPayment)",
    )
    if payment:
        details = payment[0].get("additionalInfo") or [{}]
        ctx.check(
            "TC_C_105: the token is a direct payment carrying the last four digits",
            details[0].get("type") == "CardLast4Digits" and bool(details[0].get("additionalIdToken")),
            f"additionalInfo={details}",
            fr="Part 6 TC_C_105_CS, step 1 tool validation (additionalInfo[0].type CardLast4Digits "
            "with a non-omitted additionalIdToken)",
        )
    records = list(ctx.cp.payments.values())
    ctx.check(
        "TC_C_105: the refused amount is released",
        bool(records) and all(record.get("released") for record in records),
        f"payments={records}",
        fr="Part 6 TC_C_105_CS, post-scenario validation (the authorization amount is released and "
        "the payment is cancelled after the CSMS answered Invalid)",
    )
    ctx.check(
        "TC_C_105: the payment is cancelled",
        bool(records) and all(record.get("cancelled") for record in records),
        f"payments={records}",
        fr="Part 6 TC_C_105_CS, post-scenario validation (the authorization amount is released and "
        "the payment is cancelled)",
    )
    check_station_payloads(ctx, "tc_c_105_cs_21")


def _payment_started_event(ctx: CaseContext) -> dict:
    for frame in ctx.cp_calls("TransactionEvent"):
        payload = frame.payload or {}
        if payload.get("eventType") == "Started" and payload.get("idToken"):
            return payload
    return {}


def _payment_case(case_id: str, number: int, cost_label: str) -> None:
    async def body(ctx: CaseContext) -> None:
        await common.booted(ctx)
        ctx.csms.override_next("Authorize", {"idTokenInfo": {"status": "Accepted"}})
        await ctx.cp.plug_in()
        await ctx.settle(0.2)
        await ctx.cp.present_payment_token("4242", amount=25.0)
        await ctx.settle(0.3)
        event = _payment_started_event(ctx)
        ctx.check(
            f"C{number}: a transaction starts after the payment authorization",
            bool(event),
            "no Started event with a token",
            fr="Part 6 TC_C_106_CS, tool validation on steps 1, 2 and 3 combined (the first "
            "TransactionEventRequest carrying an idToken); C_107 validates the same event",
        )
        if event:
            token = event.get("idToken") or {}
            details = token.get("additionalInfo") or [{}]
            ctx.check_equal(
                f"C{number}: the token is a direct payment",
                token.get("type"),
                "DirectPayment",
                fr="Part 6 TC_C_106_CS, tool validation on steps 1, 2 and 3 combined "
                "(idToken.type must be DirectPayment)",
            )
            ctx.check(
                f"C{number}: the token names the card's last four digits",
                details[0].get("type") == "CardLast4Digits" and bool(details[0].get("additionalIdToken")),
                f"additionalInfo={details}",
                fr="Part 6 TC_C_106_CS, tool validation on steps 1, 2 and 3 combined "
                "(additionalInfo[0].additionalIdToken not omitted, its type CardLast4Digits)",
            )
            limit = (event.get("transactionInfo") or {}).get("transactionLimit") or {}
            ctx.check_equal(
                f"C{number}: the transaction carries the {cost_label} the terminal authorized",
                # 2.1's TransactionLimitType has no currency field: the cost limit is the
                # amount, and the currency is the tariff's. The assertion is still "the
                # amount the terminal authorized is the amount on the transaction".
                limit.get("maxCost"),
                25.0,
                fr="Part 6 TC_C_106_CS, tool validation on steps 1, 2 and 3 combined "
                "(transactionInfo.transactionLimit.maxCost must be 25.00 EUR, the amount the terminal "
                "authorized)",
            )
        check_station_payloads(ctx, "body")

    case21(
        id=case_id,
        block=BLOCK,
        title="Payment terminal - authorization starts a transaction",
        purpose=(
            "A transaction started by the payment terminal carries the card it was paid with and the amount "
            "the terminal authorized as its limit."
        ),
        requirements=_DOC_REQUIREMENTS.get(case_id, "C05.FR.01"),
        preconditions="the station has an integrated payment terminal",
        assertions=(
            "a transaction starts after the payment authorization",
            "the token is a direct payment",
            "the token names the card's last four digits",
            f"the transaction carries the {cost_label} the terminal authorized",
        ),
        fault=FaultSpec(
            name=f"payment_limit_missing_{number}_21",
            description="Starts the paid transaction without the limit the terminal authorized.",
            expected_case=case_id,
            expected_check=f"C{number}: the transaction carries the {cost_label} the terminal authorized",
            station_switch="payment_limit_missing",
        ),
    )(body)


_payment_case("TC_C_106_CS", 106, "25.00 EUR")
_payment_case("TC_C_107_CS", 107, "25.00")


@case21(
    id="TC_C_110_CS",
    block=BLOCK,
    title="Payment terminal - driver stops before the EV is connected",
    purpose=(
        "A driver who pays and then stops before the EV is connected gets the payment cancelled, and the "
        "station tells the CSMS with a settlement that names the payment and no transaction."
    ),
    requirements="C18.FR.01, C18.FR.02, C18.FR.05, C19.FR.01, C19.FR.02",
    preconditions="the station has an integrated payment terminal, TxStartPoint has no ParkingBayOccupancy",
    assertions=(
        "the station settles the cancelled payment with the CSMS",
        "the settlement names the payment the terminal opened",
        "the settlement is a cancellation and names no transaction",
        "the settlement carries the time it was made",
        "the authorization amount is released",
    ),
    fault=FaultSpec(
        name="payment_settlement_not_sent_21",
        description="Cancels the payment at the terminal and never tells the CSMS.",
        expected_case="TC_C_110_CS",
        expected_check="TC_C_110: the station settles the cancelled payment with the CSMS",
        station_switch="payment_settlement_not_sent",
    ),
    notes=(
        "The document's preparation has the driver pay at the terminal and then stop at the station; the "
        "payment is the terminal's own input, so the case drives it through the terminal interface."
    ),
)
async def tc_c_110_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.override_next("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.plug_in()
    await ctx.settle(0.2)
    await ctx.cp.present_payment_token("4242")
    await ctx.settle(0.3)
    paid = [frame.payload or {} for frame in ctx.cp_calls("Authorize")]
    psp_ref = ((paid[-1].get("idToken") or {}).get("idToken")) if paid else None
    await ctx.cp.cancel_payment()
    await ctx.settle(0.3)
    settlements = [frame.payload or {} for frame in ctx.cp_calls("NotifySettlement")]
    ctx.check(
        "TC_C_110: the station settles the cancelled payment with the CSMS",
        bool(settlements),
        "no NotifySettlement was sent",
        fr="Part 6 TC_C_110_CS, step 3 (the Charging Station sends a NotifySettlementRequest when the "
        "EV driver stops the session at the station)",
    )
    if settlements:
        latest = settlements[-1]
        ctx.check_equal(
            "TC_C_110: the settlement names the payment the terminal opened", latest.get("pspRef"), psp_ref,
            fr="Part 6 TC_C_110_CS, step 3 tool validation (pspRef must be equal to the idToken from "
            "the AuthorizeRequest)",
        )
        ctx.check_equal(
            "TC_C_110: the settlement is a cancellation and names no transaction",
            (latest.get("status"), latest.get("transactionId")),
            ("Canceled", None),
            fr="Part 6 TC_C_110_CS, step 3 tool validation (transactionId must be omitted and status "
            "must be Canceled)",
        )
        ctx.check(
            "TC_C_110: the settlement carries the time it was made",
            common.near_now(latest.get("settlementTime")),
            f"payload={latest}",
            fr="Part 6 TC_C_110_CS, step 3 tool validation (settlementTime must be near the current "
            "time)",
        )
    records = list(ctx.cp.payments.values())
    ctx.check(
        "TC_C_110: the authorization amount is released",
        bool(records) and all(record.get("released") for record in records),
        f"payments={records}",
        fr="Part 6 TC_C_110_CS, post-scenario validation (the authorization amount of 25.00 EUR is "
        "released and the payment is cancelled)",
    )
    check_station_payloads(ctx, "tc_c_110_cs_21")


@case21(
    id="TC_C_108_CS",
    block=BLOCK,
    title="Payment terminal - VAT number validation",
    purpose=(
        "A VAT number the driver types at the terminal is sent to the CSMS for validation, and the station "
        "keeps the answer it gets for each number."
    ),
    requirements="C18.FR.08",
    preconditions="the station supports VAT number validation and has an integrated payment terminal",
    assertions=(
        "the station asks the CSMS about the first VAT number",
        "the request names the EVSE it was typed at",
        "the station keeps the refusal for the first number",
        "the station keeps the acceptance for the second number",
    ),
    fault=FaultSpec(
        name="vat_result_ignored_21",
        description="Takes every VAT number as accepted, whatever the CSMS answered.",
        expected_case="TC_C_108_CS",
        expected_check="TC_C_108: the station keeps the refusal for the first number",
        station_switch="vat_result_ignored",
    ),
)
async def tc_c_108_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    invalid_number = "NL000000000B00"
    valid_number = "NL123456789B01"
    ctx.csms.override_next(
        "VatNumberValidation",
        {"vatNumber": invalid_number, "evseId": ctx.cp.cfg.evse_id, "status": "Rejected"},
    )
    await ctx.cp.validate_vat_number(invalid_number)
    await ctx.settle(0.2)
    requests = [frame.payload or {} for frame in ctx.cp_calls("VatNumberValidation")]
    ctx.check(
        "TC_C_108: the station asks the CSMS about the first VAT number",
        any(item.get("vatNumber") == invalid_number for item in requests),
        f"requests={requests}",
        fr="Part 6 TC_C_108_CS, step 1 tool validation (VatNumberValidationRequest for the number "
        "the driver typed)",
    )
    ctx.check(
        "TC_C_108: the request names the EVSE it was typed at",
        bool(requests) and requests[0].get("evseId") == ctx.cp.cfg.evse_id,
        f"requests={requests}",
        fr="Part 6 TC_C_108_CS, step 1 tool validation (evseId is the evse id or omitted)",
    )
    ctx.check_equal(
        "TC_C_108: the station keeps the refusal for the first number",
        ctx.cp.vat_results.get(invalid_number),
        "Rejected",
        fr="Part 6 TC_C_108_CS, step 2 (the VatNumberValidationResponse carries status Rejected for "
        "the first number, and the station keeps that answer)",
    )
    ctx.csms.override_next(
        "VatNumberValidation",
        {"vatNumber": valid_number, "evseId": ctx.cp.cfg.evse_id, "status": "Accepted"},
    )
    await ctx.cp.validate_vat_number(valid_number)
    await ctx.settle(0.2)
    ctx.check_equal(
        "TC_C_108: the station keeps the acceptance for the second number",
        ctx.cp.vat_results.get(valid_number),
        "Accepted",
        fr="Part 6 TC_C_108_CS, step 4 (the VatNumberValidationResponse carries status Accepted for "
        "the second number, and the station keeps that answer)",
    )
    check_station_payloads(ctx, "tc_c_108_cs_21")


# The two deviations that prove TC_C_109's windows: the station asks the CSMS about a card the
# terminal already authorized, and it settles the payment it should leave alone, each 0.6s late.
register(
    FaultSpec(
        name="payment_asks_csms_late",
        description="Asks the CSMS about a card the terminal authorized, 0.6s later.",
        expected_case="TC_C_109_CS",
        expected_check="TC_C_109: the terminal authorizes the card without asking the CSMS",
        protocol="2.1",
    )
)
register(
    FaultSpec(
        name="payment_settles_late",
        description="Settles a payment the terminal handled, 0.6s later.",
        expected_case="TC_C_109_CS",
        expected_check="TC_C_109: the station settles nothing with the CSMS",
        protocol="2.1",
    )
)


@case21(
    id="TC_C_109_CS",
    block=BLOCK,
    title="Payment terminal - no EV connects within the timeout",
    purpose=(
        "A card authorized by the terminal itself is released when no EV connects within the connection "
        "timeout, and the station asks the CSMS nothing about it."
    ),
    requirements="C18.FR.01, C18.FR.02, C18.FR.03, C19.FR.01",
    preconditions="PaymentCtrlr.AuthorizeDirectPayment is false, EVConnectionTimeOut is 5",
    assertions=(
        "the terminal authorizes the card without asking the CSMS",
        "the authorization amount is released when no EV connects",
        "the station starts no transaction",
        "the station settles nothing with the CSMS",
    ),
    fault=FaultSpec(
        name="direct_payment_not_released_21",
        description="Keeps the terminal's authorization held when no EV ever connects.",
        expected_case="TC_C_109_CS",
        expected_check="TC_C_109: the authorization amount is released when no EV connects",
        station_switch="payment_not_released",
    ),
    configure=lambda config: replace(
        config, variables={("TxCtrlr", "EVConnectionTimeOut"): "1"}
    ),
    notes=(
        "The document's configuration has the terminal authorize with the payment provider directly, so the "
        "station sends no AuthorizeRequest; the payment is the terminal's own input and the case drives it "
        "through the terminal interface."
    ),
)
async def tc_c_109_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await ctx.cp.present_payment_token("4242", direct=True)
    # Read over a window: a station that asks the CSMS 0.6s after the terminal authorized was
    # invisible to the old 0.2s sleep.
    no_authorize = await common.absent(ctx, "Authorize")
    ctx.check(
        "TC_C_109: the terminal authorizes the card without asking the CSMS",
        no_authorize,
        f"authorize calls={len(ctx.cp_calls('Authorize'))}",
        fr="Part 6 TC_C_109_CS, post-scenario validation (the Charging Station did NOT send an "
        "AuthorizeRequest: the terminal authorizes with the payment provider directly)",
    )
    await ctx.cp.ev_connect_timeout()
    await ctx.settle(0.2)
    records = list(ctx.cp.payments.values())
    ctx.check(
        "TC_C_109: the authorization amount is released when no EV connects",
        bool(records) and all(record.get("released") for record in records),
        f"payments={records}",
        fr="Part 6 TC_C_109_CS, post-scenario validation (the authorization amount of 25.00 EUR is "
        "released and the payment is cancelled when the EVConnectionTimeout occurs)",
    )
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    not_started = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Started"
    )
    ctx.check(
        "TC_C_109: the station starts no transaction",
        not_started,
        f"events={[event.get('eventType') for event in events]}",
        fr="Part 6 TC_C_109_CS, post-scenario validation (the Charging Station did NOT send a "
        "TransactionEventRequest with eventType Started)",
    )
    no_settlement = await common.absent(ctx, "NotifySettlement")
    ctx.check(
        "TC_C_109: the station settles nothing with the CSMS",
        no_settlement,
        f"settlements={len(ctx.cp_calls('NotifySettlement'))}",
        fr="Part 6 TC_C_109_CS, post-scenario validation (the Charging Station did NOT send a "
        "NotifySettlementRequest)",
    )
    check_station_payloads(ctx, "tc_c_109_cs_21")


@case21(
    id="TC_C_112_CS",
    block=BLOCK,
    title="Payment terminal - no EV connects after the CSMS authorized the payment",
    purpose=(
        "When the CSMS authorized the payment and no EV connects within the connection timeout, the station "
        "settles the cancellation with the CSMS and releases the amount."
    ),
    requirements="C18.FR.01, C18.FR.02, C18.FR.05, C19.FR.01, C19.FR.02",
    preconditions="the station has an integrated payment terminal, TxStartPoint has no ParkingBayOccupancy",
    assertions=(
        "the payment reaches the CSMS as a direct payment",
        "the station settles the cancellation with the CSMS",
        "the settlement names the payment and no transaction",
        "the authorization amount is released",
    ),
    fault=FaultSpec(
        name="cancelled_payment_not_settled_21",
        description="Gives the amount back without telling the CSMS the payment was cancelled.",
        expected_case="TC_C_112_CS",
        expected_check="TC_C_112: the station settles the cancellation with the CSMS",
        station_switch="payment_settlement_not_sent",
    ),
    configure=lambda config: replace(
        config,
        variables={
            # The document's precondition: no transaction starts on the authorization alone.
            ("TxCtrlr", "TxStartPoint"): "EVConnected",
            ("TxCtrlr", "EVConnectionTimeOut"): "1",
        },
    ),
)
async def tc_c_112_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.override_next("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_payment_token("4242", amount=50.0)
    await ctx.settle(0.2)
    authorizes = [frame.payload or {} for frame in ctx.cp_calls("Authorize")]
    tokens = [(item.get("idToken") or {}) for item in authorizes]
    ctx.check(
        "TC_C_112: the payment reaches the CSMS as a direct payment",
        bool(tokens) and tokens[0].get("type") == "DirectPayment",
        f"tokens={tokens}",
        fr="Part 6 TC_C_112_CS, step 1 tool validation (AuthorizeRequest idToken must not be empty "
        "and idToken.type must be DirectPayment)",
    )
    psp_ref = tokens[0].get("idToken") if tokens else None
    await ctx.cp.ev_connect_timeout()
    await ctx.settle(0.3)
    settlements = [frame.payload or {} for frame in ctx.cp_calls("NotifySettlement")]
    ctx.check(
        "TC_C_112: the station settles the cancellation with the CSMS",
        bool(settlements),
        "no NotifySettlement was sent",
        fr="Part 6 TC_C_112_CS, step 3 (the Charging Station sends a NotifySettlementRequest when "
        "the EVConnectionTimeout occurs)",
    )
    if settlements:
        latest = settlements[-1]
        ctx.check_equal(
            "TC_C_112: the settlement names the payment and no transaction",
            (latest.get("pspRef"), latest.get("status"), latest.get("transactionId")),
            (psp_ref, "Canceled", None),
            fr="Part 6 TC_C_112_CS, step 3 tool validation (transactionId must be omitted, pspRef must "
            "be equal to the idToken from the AuthorizeRequest and status must be Canceled)",
        )
        ctx.check(
            "TC_C_112: the settlement carries the time it was made",
            common.near_now(latest.get("settlementTime")),
            f"settlementTime={latest.get('settlementTime')}",
            fr="Part 6 TC_C_112_CS, step 3 tool validation (settlementTime must be near the current "
            "time)",
        )
    records = list(ctx.cp.payments.values())
    ctx.check(
        "TC_C_112: the authorization amount is released",
        bool(records) and all(record.get("released") for record in records),
        f"payments={records}",
        fr="Part 6 TC_C_112_CS, post-scenario validation (the authorization amount of 50.00 EUR is "
        "released and the payment is cancelled)",
    )
    check_station_payloads(ctx, "tc_c_112_cs_21")


@case21(
    id="TC_C_113_CS",
    block=BLOCK,
    title="Payment terminal - authorization cancelled after the transaction started",
    purpose=(
        "A paid session that never gets an EV ends on the connection timeout, and the station settles the "
        "cancellation against that transaction."
    ),
    requirements="C20.FR.01, C20.FR.03, C20.FR.04",
    preconditions="the station has an integrated payment terminal, TxStartPoint contains Authorized",
    assertions=(
        "the paid transaction starts with the amount the terminal authorized",
        "the session ends on the connection timeout",
        "the station settles the cancellation against the transaction",
        "the settlement names the payment and the transaction",
        "the authorization amount is released",
    ),
    fault=FaultSpec(
        name="started_payment_not_settled_21",
        description="Ends the paid session on the timeout without settling the payment.",
        expected_case="TC_C_113_CS",
        expected_check="TC_C_113: the station settles the cancellation against the transaction",
        station_switch="payment_settlement_not_sent",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("TxCtrlr", "EVConnectionTimeOut"): "1",
        },
    ),
)
async def tc_c_113_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.override_next("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_payment_token("4242", amount=50.0)
    await ctx.settle(0.3)
    started = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    first = next((event for event in started if event.get("eventType") == "Started" and event.get("idToken")), {})
    ctx.check(
        "TC_C_113: the paid transaction starts with the amount the terminal authorized",
        ((first.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") == 50.0,
        f"event={first.get('transactionInfo')}",
        fr="Part 6 TC_C_113_CS, step 1 tool validation (the first TransactionEventRequest carries "
        "transactionInfo.transactionLimit.maxCost 50.00, the amount the terminal authorized)",
    )
    transaction_id = (first.get("transactionInfo") or {}).get("transactionId")
    await ctx.cp.ev_connect_timeout()
    await ctx.settle(0.3)
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    ctx.check(
        "TC_C_113: the session ends on the connection timeout",
        any(
            event.get("eventType") == "Ended" and event.get("triggerReason") == "EVConnectTimeout"
            for event in events
        ),
        f"events={[(event.get('eventType'), event.get('triggerReason')) for event in events]}",
        fr="Part 6 TC_C_113_CS, step 2 tool validation (a TransactionEventRequest with eventType "
        "Ended and triggerReason EVConnectionTimeOut)",
    )
    settlements = [frame.payload or {} for frame in ctx.cp_calls("NotifySettlement")]
    ctx.check(
        "TC_C_113: the station settles the cancellation against the transaction",
        bool(settlements),
        "no NotifySettlement was sent",
        fr="Part 6 TC_C_113_CS, step 4 (the Charging Station sends a NotifySettlementRequest for the "
        "session the EVConnectionTimeout ended)",
    )
    if settlements:
        latest = settlements[-1]
        ctx.check(
            "TC_C_113: the settlement names the payment and the transaction",
            bool(latest.get("pspRef"))
            and latest.get("status") == "Canceled"
            and latest.get("transactionId") == transaction_id
            and common.near_now(latest.get("settlementTime")),
            f"payload={latest} transaction={transaction_id}",
            fr="Part 6 TC_C_113_CS, step 4 tool validation (transactionId must be the transaction's, "
            "pspRef equal to the idToken from the TransactionEventRequest with triggerReason "
            "Authorized or RemoteStart, status Canceled, settlementTime near the current time)",
        )
    records = list(ctx.cp.payments.values())
    ctx.check(
        "TC_C_113: the authorization amount is released",
        bool(records) and all(record.get("released") for record in records),
        f"payments={records}",
        fr="Part 6 TC_C_113_CS, post-scenario validation (the authorization amount of 50.00 EUR is "
        "released and the payment is cancelled)",
    )
    check_station_payloads(ctx, "tc_c_113_cs_21")


@case21(
    id="TC_C_127_CS",
    block=BLOCK,
    title="Ad hoc payment - QR code without parameters",
    purpose=(
        "A QR code that carries no limits starts a session paid directly, with a direct payment token and no "
        "transaction limit."
    ),
    requirements="C25.FR.01, C25.FR.26, C25.FR.27, C25.FR.28",
    preconditions="the station supports QR code payment",
    assertions=(
        "the session starts with a direct payment token",
        "the session names its transaction",
        "the session carries no transaction limit",
    ),
    fault=FaultSpec(
        name="qr_limit_invented_21",
        description="Adds a transaction limit to a session whose QR code carried none.",
        expected_case="TC_C_127_CS",
        expected_check="TC_C_127: the session carries no transaction limit",
        station_switch="qr_limit_invented",
    ),
    configure=lambda config: replace(
        config, variables={("TxCtrlr", "TxStartPoint"): "Authorized"}
    ),
)
async def tc_c_127_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await ctx.cp.present_qr_payment()
    await ctx.settle(0.3)
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    started = next((event for event in events if event.get("eventType") == "Started"), {})
    ctx.check_equal(
        "TC_C_127: the session starts with a direct payment token",
        ((started.get("idToken") or {}).get("type")),
        "DirectPayment",
        fr="Part 6 TC_C_127_CS, tool validation on steps 5, 6 and 7 combined (the first "
        "TransactionEventRequest idToken must not be empty and idToken.type must be DirectPayment)",
    )
    ctx.check(
        "TC_C_127: the session names its transaction",
        bool((started.get("transactionInfo") or {}).get("transactionId")),
        f"event={started.get('transactionInfo')}",
        fr="Part 6 TC_C_127_CS, tool validation on steps 5, 6 and 7 combined "
        "(transactionInfo.transactionId must be the transactionId)",
    )
    ctx.check(
        "TC_C_127: the session carries no transaction limit",
        "transactionLimit" not in (started.get("transactionInfo") or {}),
        f"transactionInfo={started.get('transactionInfo')}",
        fr="Part 6 TC_C_127_CS, tool validation on steps 5, 6 and 7 combined "
        "(transactionInfo.transactionLimit must be omitted: the QR code carried no URL parameters)",
    )
    check_station_payloads(ctx, "tc_c_127_cs_21")


@case21(
    id="TC_C_128_CS",
    block=BLOCK,
    title="Ad hoc payment - QR code with a maximum time",
    purpose=(
        "A QR code that carries a maximum time for the session gives the transaction that limit, and the "
        "station reports the limit to the CSMS."
    ),
    requirements="C25.FR.01, C25.FR.03, C25.FR.04",
    preconditions="the station supports QR codes with a maximum time for the session",
    assertions=(
        "the session starts with the maximum time the code carried",
        "the station reports the limit it set",
        "the limit is not repeated on the LimitSet event",
    ),
    fault=FaultSpec(
        name="qr_limit_not_reported_21",
        description="Starts the session with the code's maximum time and never reports it.",
        expected_case="TC_C_128_CS",
        expected_check="TC_C_128: the station reports the limit it set",
        station_switch="qr_limit_not_reported",
    ),
    configure=lambda config: replace(
        config, variables={("TxCtrlr", "TxStartPoint"): "Authorized"}
    ),
)
async def tc_c_128_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await ctx.cp.present_qr_payment(max_time=300)
    await ctx.settle(0.4)
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    started = next((event for event in events if event.get("eventType") == "Started"), {})
    ctx.check_equal(
        "TC_C_128: the session starts with the maximum time the code carried",
        ((started.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxTime"),
        300,
        fr="Part 6 TC_C_128_CS, tool validation on steps 5, 6 and 7 combined (the first "
        "TransactionEventRequest carries transactionInfo.transactionLimit.maxTime 300, the maximum "
        "time the QR code carried)",
    )
    limit_sets = [
        event
        for event in events
        if event.get("triggerReason") == "LimitSet"
    ]
    ctx.check(
        "TC_C_128: the station reports the limit it set",
        bool(limit_sets),
        "no LimitSet event was sent",
        fr="Part 6 TC_C_128_CS, step 8 tool validation (a TransactionEventRequest with triggerReason "
        "LimitSet)",
    )
    if limit_sets:
        ctx.check(
            "TC_C_128: the limit is not repeated on the LimitSet event",
            "transactionLimit" not in (limit_sets[-1].get("transactionInfo") or {}),
            f"limit_sets={[e.get('transactionInfo') for e in limit_sets]}",
            fr="Part 6 TC_C_128_CS, step 8 tool validation asks for the limit on the LimitSet event as "
            "well as on the Started event; Part 2 section 1.5 lists transactionInfo.transactionLimits "
            "among the fields that 'should only be sent once and should not be repeated in every "
            "TransactionEventRequest', and E16.FR.03 has the station include the limit 'once'. The "
            "limit was already carried by the Started event, so the station does not repeat it here.",
        )
    check_station_payloads(ctx, "tc_c_128_cs_21")


def _qr_limit_case(case_id: str, number: int, key: str, value, kwargs: dict, label: str) -> None:
    async def body(ctx: CaseContext) -> None:
        await common.booted(ctx)
        await ctx.cp.present_qr_payment(**kwargs)
        await ctx.settle(0.4)
        events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
        started = next((event for event in events if event.get("eventType") == "Started"), {})
        ctx.check_equal(
            f"C{number}: the session starts with the {label} the code carried",
            ((started.get("transactionInfo") or {}).get("transactionLimit") or {}).get(key),
            value,
            fr="Part 6 TC_C_129_CS, tool validation on steps 5, 6 and 7 combined (the first "
            "TransactionEventRequest carries transactionInfo.transactionLimit.maxCost 50.00, the "
            "value the QR code carried); C_130 validates the same with maxEnergy",
        )
        limit_sets = [event for event in events if event.get("triggerReason") == "LimitSet"]
        ctx.check(
            f"C{number}: the station reports the limit it set",
            bool(limit_sets),
            "no LimitSet event was sent",
            fr="Part 6 TC_C_129_CS, step 8 tool validation (a TransactionEventRequest with "
            "triggerReason LimitSet)",
        )
        if limit_sets:
            ctx.check(
                f"C{number}: the limit is not repeated on the LimitSet event",
                "transactionLimit" not in (limit_sets[-1].get("transactionInfo") or {}),
                f"limit_sets={[e.get('transactionInfo') for e in limit_sets]}",
                fr="Part 6 TC_C_129_CS, step 8 tool validation asks for the limit on the LimitSet event "
                "as well as on the Started event; Part 2 section 1.5 has the limit sent once and not "
                "repeated in every TransactionEventRequest, and E16.FR.03 has the station include it "
                "'once'. The Started event already carried it.",
            )
        check_station_payloads(ctx, "body")

    case21(
        id=case_id,
        block=BLOCK,
        title=f"Ad hoc payment - QR code with a maximum {label}",
        purpose=(
            f"A QR code that carries a maximum {label} for the session gives the transaction that limit, and "
            "the station reports it to the CSMS."
        ),
        requirements=_DOC_REQUIREMENTS.get(case_id, "C10.FR.02"),
        preconditions=f"the station supports QR codes with a maximum {label}",
        assertions=(
            f"the session starts with the {label} the code carried",
            "the station reports the limit it set",
            "the limit is not repeated on the LimitSet event",
        ),
        fault=FaultSpec(
            name=f"qr_limit_not_reported_{number}_21",
            description="Starts the session with the code's limit and never reports it.",
            expected_case=case_id,
            expected_check=f"C{number}: the station reports the limit it set",
            station_switch="qr_limit_not_reported",
        ),
        configure=lambda config: replace(
            config, variables={("TxCtrlr", "TxStartPoint"): "Authorized"}
        ),
    )(body)


_qr_limit_case("TC_C_129_CS", 129, "maxCost", 50.0, {"max_cost": 50.0}, "cost")
_qr_limit_case("TC_C_130_CS", 130, "maxEnergy", 20000, {"max_energy": 20000}, "energy")


@case21(
    id="TC_C_100_CS",
    block=BLOCK,
    title="Local start transaction - Authorization first - Cable plugin timeout",
    purpose=(
        "An idToken the station authorized locally, with no cable plugged in, has its authorization ended "
        "when EVConnectionTimeOut expires, and a transaction the authorization started ends with it."
    ),
    requirements="C01.FR.26",
    preconditions=(
        "the token is authorized by the local authorization list (state Authorized (local)), "
        "AuthCacheCtrlr.Enabled is false, AuthCtrlr.LocalPreAuthorize is false, "
        "TxStartPoint and TxStopPoint contain Authorized"
    ),
    assertions=(
        "the authorization starts a transaction before any cable is plugged in",
        "the station ends the transaction with triggerReason EVConnectTimeout",
        "the ended event carries stoppedReason Timeout",
        "no power transfer is started",
    ),
    fault=FaultSpec(
        name="ev_connect_timeout_stop_skipped_21",
        description="Keeps the authorized transaction open when the EV connection timeout expires.",
        expected_case="TC_C_100_CS",
        expected_check="TC_C_100: the station ends the transaction on the EV connection timeout",
        station_switch="no_ev_connect_timeout_stop",
    ),
    configure=lambda config: replace(
        config,
        variables={
            # The document's configuration: the authorization alone starts the transaction
            # (TxStartPoint contains Authorized), and the timeout ends it (TxStopPoint too).
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("TxCtrlr", "TxStopPoint"): "Authorized",
            ("TxCtrlr", "EVConnectionTimeOut"): "1",
            ("AuthCtrlr", "AuthEnabled"): "true",
            ("AuthCtrlr", "LocalPreAuthorize"): "false",
            ("AuthCacheCtrlr", "Enabled"): "false",
        },
    ),
    notes=(
        "C01.FR.26 is about the authorization ending; the transaction that the same authorization "
        "started is what the wire shows, so the case asserts the Ended event and then that nothing "
        "charged. The station's own authorization state is not on the wire and is not asserted from "
        "inside the station."
    ),
)
async def tc_c_100_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    token = ctx.cp.cfg.valid_id_token
    ctx.cp.auth.local_list.enabled = True
    ctx.cp.auth.local_list.entries[token] = AuthEntry(id_token=token, status="Accepted")
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_token(token)
    await ctx.settle(0.3)
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    started = [
        event
        for event in events
        if event.get("eventType") == "Started" and event.get("triggerReason") == "Authorized"
    ]
    ctx.check(
        "TC_C_100: the authorization starts a transaction before any cable is plugged in",
        bool(started),
        f"events={[(event.get('eventType'), event.get('triggerReason')) for event in events]}",
        fr="Part 6 TC_C_100_CS, step 1 note (the step applies when TxStartPoint contains Authorized: "
        "the transaction is started by the authorization, with no EV connected)",
    )
    transaction_id = ((started[0].get("transactionInfo") or {}).get("transactionId")) if started else None
    await ctx.cp.ev_connect_timeout()
    await ctx.settle(0.3)
    events = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")]
    ended = [
        event
        for event in events
        if event.get("eventType") == "Ended"
        and (transaction_id is None or (event.get("transactionInfo") or {}).get("transactionId") == transaction_id)
    ]
    ctx.check(
        "TC_C_100: the station ends the transaction on the EV connection timeout",
        bool(ended),
        f"events={[(event.get('eventType'), event.get('triggerReason')) for event in events]}",
        fr="Part 6 TC_C_100_CS, step 1 tool validation (TransactionEventRequest triggerReason must be "
        "EVConnectTimeout; with TxStopPoint containing Authorized the eventType must be Ended)",
    )
    ctx.check(
        "TC_C_100: the ended event carries stoppedReason Timeout",
        bool(ended) and (ended[0].get("transactionInfo") or {}).get("stoppedReason") == "Timeout",
        f"stoppedReason={(ended[0].get('transactionInfo') or {}).get('stoppedReason') if ended else None}",
        fr="Part 6 TC_C_100_CS, step 1 tool validation (if TxStopPoint contains Authorized then "
        "transactionInfo.stoppedReason must be Timeout)",
    )
    charging = [
        event
        for event in events
        if (event.get("transactionInfo") or {}).get("chargingState") == "Charging"
    ]
    # The absence is read over a window, not over a sleep: a station that starts transferring power
    # late is caught by waiting for it, and one that never does costs the window.
    no_energy = await common.absent(
        ctx,
        "MeterValues",
        predicate=lambda frame: any(
            (item.get("sampledValue") or {}).get("measurand") in (None, "Energy.Active.Import.Register")
            and float((item.get("sampledValue") or {}).get("value") or 0) > 0
            for item in (frame.payload or {}).get("meterValue") or []
        ),
    )
    ctx.check(
        "TC_C_100: no power transfer is started",
        not charging and no_energy,
        f"chargingEvents={len(charging)} energyMeterValues={not no_energy}",
        fr="Part 6 TC_C_100_CS, post-scenario validation (power transfer will not be started: the "
        "authorization ended before an EV was connected)",
    )
